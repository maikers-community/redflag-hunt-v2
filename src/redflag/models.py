"""The one interface every model call goes through (brief 6.9).

A stage of the pipeline asks a *role* a question and gets back data that fits a JSON
schema. Which provider and which model fill the role is configuration
(``redflag/providers``); nothing here knows a provider's wire format.

This layer does what is the same for every provider: one time limit for the whole call,
bounded retries with backoff, a limit on concurrent calls, token and cost accounting for
every exchange, and validation of the answer with one repair attempt.
"""

from __future__ import annotations

import dataclasses
import json
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

from jsonschema import Draft202012Validator

type Role = Literal["reader", "analyst"]
ROLES: tuple[Role, ...] = ("reader", "analyst")
"""``reader``: cheap, fast, high volume. ``analyst``: strong, for judgement."""

MAX_ATTEMPTS = 3
MAX_CONCURRENCY = 4
_BACKOFF_S = (1.0, 2.0, 4.0, 8.0)
#: Writing into a provider's cache costs this many times the price of an input token
#: (five minutes of keeping; Claude API reference, read on 2026-12-03).
CACHE_WRITE_FACTOR = 1.25
#: After so many answers in a row a limit that was halved grows by one again.
_GROW_AFTER = 8
#: After so many failed exchanges in a row nothing is sent for ``_BREAKER_PAUSE_S``; then
#: one exchange is let through, and its outcome closes the breaker or opens it again.
_BREAKER_FAILURES = 5
_BREAKER_PAUSE_S = 15.0
#: The failures that say something about the provider. A refusal of one request, or an
#: answer cut short, says something about that request.
#: The failures after which a provider answers nothing for the rest of a run.
_OUT_FOR_GOOD = frozenset({"auth", "billing", "spend_limit"})
_PROVIDER_FAILS = frozenset({"overloaded", "timeout", "transport"})
#: A provider that took over and has not answered yet is sent away after so many
#: failures in a row, of whatever kind.
_UNPROVEN_FAILURES = 3
#: How much of an answer that could not be used is shown back to the model.
_MAX_ANSWER_SHOWN = 4000


@dataclass(frozen=True, slots=True)
class ModelRequest:
    role: Role
    #: Names the step, for the trace and for replays: ``claims``, ``passage:S3:1``, ``judge:S3``.
    label: str
    system: str
    user: str
    #: JSON schema of the answer. Keep to what providers can enforce: objects with
    #: ``additionalProperties: false``, no numeric or length limits.
    schema: Mapping[str, object]
    #: Seconds for the whole call, retries and repair included.
    timeout_s: float = 90.0
    #: Seconds for one exchange. A request that hangs is cut off after this long and
    #: tried again while the time for the whole call lasts. ``None``, zero or less: no
    #: limit of its own, so that one exchange that hangs uses up the whole call. What a
    #: cut-off exchange cost is not known and is counted as nothing (decision D-047).
    attempt_timeout_s: float | None = None
    #: The effort to ask with, where it is not the one of the role (an experiment
    #: on one step: E-10). ``None``: the role's.
    effort: str | None = None


@dataclass(frozen=True, slots=True)
class Usage:
    #: Every token of the input, also those a provider's cache held or took in.
    input_tokens: int = 0
    output_tokens: int = 0
    #: Of the input: what the provider read from its cache of repeated instructions,
    #: and what it wrote into it. Both are billed at prices of their own.
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0

    def __add__(self, other: Usage) -> Usage:
        return Usage(
            self.input_tokens + other.input_tokens,
            self.output_tokens + other.output_tokens,
            self.cache_read_tokens + other.cache_read_tokens,
            self.cache_write_tokens + other.cache_write_tokens,
        )


@dataclass(frozen=True, slots=True)
class ModelSpec:
    """The model that fills a role, and what its tokens cost in USD per million."""

    model: str
    usd_per_mtok_in: float
    usd_per_mtok_out: float
    #: What else decides an answer besides the model and the request: the effort and
    #: the like. Two specs with the same model and prices are equal whatever it says;
    #: the replay cache keeps the answers of different settings apart.
    settings: str = field(default="", compare=False)
    #: What a token costs that the provider read from its cache of repeated
    #: instructions. ``None``: the price of any input token.
    usd_per_mtok_cache_read: float | None = field(default=None, compare=False)

    def cost_usd(self, usage: Usage) -> float:
        read = self.usd_per_mtok_cache_read
        read = self.usd_per_mtok_in if read is None else read
        plain = usage.input_tokens - usage.cache_read_tokens - usage.cache_write_tokens
        return (
            max(0, plain) * self.usd_per_mtok_in
            + usage.cache_read_tokens * read
            + usage.cache_write_tokens * self.usd_per_mtok_in * CACHE_WRITE_FACTOR
            + usage.output_tokens * self.usd_per_mtok_out
        ) / 1_000_000


@dataclass(frozen=True, slots=True)
class Completion:
    """What one exchange with a provider returned."""

    text: str
    usage: Usage
    #: The model that answered. It can differ from the one asked (a provider's fallback).
    model: str
    request_id: str = ""
    #: True when a cache answered and nothing was sent or paid for.
    cached: bool = False


#: The kinds of error with which a provider refuses a call for good: the key is not
#: accepted, the account has no credit or is at its usage limit, the request is not one
#: the service takes. Another try gets the same answer, and so does the next call of the
#: run. One provider answers an account at its limit with 400, which is ``bad_request``.
REFUSALS = frozenset({"auth", "billing", "bad_request", "not_found"})


class ProviderError(Exception):
    """One exchange with a provider failed.

    ``kind`` is a short word for the log: ``rate_limit``, ``overloaded``, ``timeout``,
    ``transport``, ``auth``, ``bad_request``, ``not_found``, ``refusal``, ``truncated``,
    ``malformed``. ``usage`` is what the failed exchange was billed for, if anything.
    """

    def __init__(
        self,
        kind: str,
        detail: str,
        *,
        retryable: bool = False,
        retry_after_s: float | None = None,
        usage: Usage | None = None,
    ) -> None:
        super().__init__(f"{kind}: {detail}")
        self.kind = kind
        self.detail = detail
        self.retryable = retryable
        self.retry_after_s = retry_after_s
        self.usage = usage or Usage()


class ModelProvider(Protocol):
    name: str

    def spec(self, role: Role) -> ModelSpec:
        """The model that fills ``role`` and its prices."""
        ...

    def complete(self, request: ModelRequest, user: str, timeout_s: float) -> Completion:
        """One exchange for ``request``. Raises ``ProviderError`` when it yields no answer text.

        ``user`` is the message to send: the request's own, or one that asks for a repair.
        """
        ...


class ModelError(Exception):
    """A model call yielded no usable answer. The stage that asked degrades, the run goes on."""

    def __init__(self, kind: str, detail: str) -> None:
        super().__init__(f"{kind}: {detail}")
        self.kind = kind
        self.detail = detail


@dataclass(frozen=True, slots=True)
class ModelCall:
    """One exchange, for the run log (brief 6.11: model, tokens, cost, latency per call)."""

    label: str
    role: str
    provider: str
    model: str
    input_tokens: int
    output_tokens: int
    cost_usd: float
    latency_s: float
    #: ``ok``, or the kind of the error.
    status: str
    request_id: str = ""
    #: True when a cache answered. Then nothing was charged (``cost_usd`` is 0) and
    #: ``saved_usd`` is what the exchange would have cost.
    cached: bool = False
    saved_usd: float = 0.0
    #: Of the input tokens: read from the provider's cache of repeated instructions.
    cached_input_tokens: int = 0


@dataclass(frozen=True, slots=True)
class ModelAnswer:
    data: Mapping[str, Any]
    provider: str
    model: str
    #: Summed over every exchange of the call.
    usage: Usage
    cost_usd: float
    latency_s: float
    exchanges: int


class _Slots:
    """How many exchanges may run at once: a limit that shrinks and grows (brief 6.8).

    A refusal for the rate halves it, down to one; ``_GROW_AFTER`` answers in a row add
    one, up to what it began with.
    """

    def __init__(self, most: int) -> None:
        self._most = max(1, most)
        self.limit = self._most
        self._running = 0
        self._answers = 0
        self._free = threading.Condition()

    def acquire(self, timeout: float) -> bool:
        with self._free:
            if not self._free.wait_for(lambda: self._running < self.limit, timeout=timeout):
                return False
            self._running += 1
            return True

    def release(self) -> None:
        with self._free:
            self._running -= 1
            self._free.notify_all()

    def refused_for_the_rate(self) -> None:
        with self._free:
            self.limit, self._answers = max(1, self.limit // 2), 0

    def answered(self) -> None:
        with self._free:
            self._answers += 1
            if self._answers >= _GROW_AFTER and self.limit < self._most:
                self.limit, self._answers = self.limit + 1, 0
                self._free.notify_all()


class Models:
    """Asks roles questions. Safe to share between threads."""

    def __init__(
        self,
        provider: ModelProvider,
        *,
        record: Callable[[ModelCall], object] = lambda call: None,
        warn: Callable[[str], object] = lambda text: None,
        standby: Sequence[ModelProvider] = (),
        step_efforts: Mapping[str, str] | None = None,
        may_spend: Callable[[], bool] = lambda: True,
        max_attempts: int = MAX_ATTEMPTS,
        max_concurrency: int = MAX_CONCURRENCY,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], object] = time.sleep,
    ) -> None:
        """``record`` is told about every exchange. ``may_spend`` says whether the run's
        budget still allows a call; it is asked before each exchange."""
        self._provider = provider
        #: Providers that take over, in this order, when the one that is asked keeps
        #: failing or refuses for its key or the account's credit.
        self._standby = list(standby)
        #: An effort for the calls of one step, by the first word of their label.
        self._step_efforts = dict(step_efforts or {})
        self._record = record
        self._may_spend = may_spend
        self._max_attempts = max_attempts
        self._warn = warn
        self._slots = _Slots(max_concurrency)
        #: Failed exchanges in a row, and until when the breaker is open (``None``: closed).
        self._failed_in_a_row = 0
        self._open_until: float | None = None
        self._breaker = threading.Lock()
        #: The names of the providers that answered in this run, and of those that
        #: took over from another.
        self._answered: set[str] = set()
        self._took_over: set[str] = set()
        self._clock = clock
        self._sleep = sleep

    @property
    def provider(self) -> str:
        return self._provider.name

    @property
    def concurrency(self) -> int:
        """How many exchanges may run at once just now."""
        return self._slots.limit

    def _wait_for_the_breaker(self, deadline: float) -> None:
        """Hold a call back while the breaker is open; the first after its pause is a trial.

        An open breaker pauses calls, it does not fail them: a call waits for the pause
        to end as long as its own time allows, and fails only when that runs out.
        """
        while True:
            with self._breaker:
                until = self._open_until
                now = self._clock()
                if until is None:
                    return
                if now >= until:
                    # One trial; until it has ended, the others still wait.
                    self._open_until = now + _BREAKER_PAUSE_S
                    return
            if until >= deadline:
                raise ModelError("unavailable", "the provider keeps failing; its breaker is open")
            self._sleep(until - now)

    def _outcome(self, kind: str | None) -> bool:
        """Count an exchange that answered (``None``) or failed with ``kind``.

        True when the failure made another provider take over.
        """
        if kind is None:
            self._slots.answered()
        elif kind == "rate_limit":
            # A limit of the rate is answered by asking less at once, not by a breaker.
            self._slots.refused_for_the_rate()
            return False
        with self._breaker:
            name = self._provider.name
            if kind is None:
                self._failed_in_a_row, self._open_until = 0, None
                self._answered.add(name)
                return False
            # A provider that took over and has never answered is not trusted with the
            # run: whatever it fails with counts, and three failures send it away.
            unproven = name in self._took_over and name not in self._answered
            if kind not in _PROVIDER_FAILS and kind not in _OUT_FOR_GOOD and not unproven:
                return False
            self._failed_in_a_row += 1
            limit = _UNPROVEN_FAILURES if unproven else _BREAKER_FAILURES
            gone_for_good = kind in _OUT_FOR_GOOD or unproven
            if (self._failed_in_a_row >= limit or kind in _OUT_FOR_GOOD) and self._standby:
                gone, self._provider = self._provider, self._standby.pop(0)
                if not gone_for_good:
                    # It may be well again later: the way back, behind the others.
                    self._standby.append(gone)
                self._took_over.add(self._provider.name)
                self._failed_in_a_row, self._open_until = 0, None
                self._warn(
                    f"MODEL PROVIDER REPLACED: {gone.name} failed ({kind}); "
                    f"{self._provider.name} answers the calls from here on"
                )
                return True
            opened = self._failed_in_a_row == _BREAKER_FAILURES
            if self._failed_in_a_row >= _BREAKER_FAILURES:
                self._open_until = self._clock() + _BREAKER_PAUSE_S
        if opened:
            self._warn(
                f"BREAKER: {name} failed {_BREAKER_FAILURES} exchanges in a row "
                f"(the last: {kind}); calls to it pause for {_BREAKER_PAUSE_S:g} s, then "
                "one call tries again"
            )
        return False

    def ask(self, request: ModelRequest) -> ModelAnswer:
        """The answer to ``request`` as data that fits its schema. Raises ``ModelError``."""
        wanted = self._step_efforts.get(request.label.split(":", 1)[0])
        if wanted is not None and request.effort is None:
            request = dataclasses.replace(request, effort=wanted)
        started = self._clock()
        deadline = started + request.timeout_s
        user = request.user
        usage, cost, exchanges, failures, repaired = Usage(), 0.0, 0, 0, False
        model = self._provider.spec(request.role).model
        while True:
            # Asked anew each time: another provider may have taken over.
            spec = self._provider.spec(request.role)
            try:
                completion = self._exchange(request, spec, user, deadline)
            except ProviderError as error:
                exchanges += 1
                usage, cost = usage + error.usage, cost + spec.cost_usd(error.usage)
                failures += 1
                if not error.retryable or failures >= self._max_attempts:
                    raise ModelError(error.kind, error.detail) from error
                pause = error.retry_after_s
                if pause is None:
                    pause = _BACKOFF_S[min(failures, len(_BACKOFF_S)) - 1]
                if self._clock() + pause >= deadline:
                    raise ModelError("timeout", f"no time left to retry after: {error}") from error
                self._sleep(pause)
                continue
            exchanges += 1
            usage = usage + completion.usage
            cost += 0.0 if completion.cached else spec.cost_usd(completion.usage)
            model = completion.model or model
            data, problem = _parse(completion.text, request.schema)
            if data is not None:
                return ModelAnswer(
                    data=data,
                    provider=self._provider.name,
                    model=model,
                    usage=usage,
                    cost_usd=cost,
                    latency_s=self._clock() - started,
                    exchanges=exchanges,
                )
            if repaired:
                raise ModelError("invalid_answer", f"after one repair attempt: {problem}")
            repaired = True
            user = request.user + "\n\n" + _repair_message(problem, completion.text)

    def _exchange(
        self, request: ModelRequest, spec: ModelSpec, user: str, deadline: float
    ) -> Completion:
        """One exchange with the provider, counted and recorded."""
        if not self._may_spend():
            raise ModelError("budget", "the cost limit of this run is reached")
        self._wait_for_the_breaker(deadline)
        remaining = deadline - self._clock()
        if remaining <= 0 or not self._slots.acquire(timeout=remaining):
            raise ModelError("timeout", "the time for this call is used up")
        began = self._clock()
        try:
            remaining = deadline - began
            if remaining <= 0:
                raise ModelError("timeout", "the time for this call is used up")
            if request.attempt_timeout_s is not None and request.attempt_timeout_s > 0:
                remaining = min(remaining, request.attempt_timeout_s)
            completion = self._provider.complete(request, user, remaining)
        except ProviderError as error:
            self._note(request, spec, spec.model, error.usage, began, error.kind, "")
            if self._outcome(error.kind):
                # Another provider took over: the same question, to it, at once.
                raise ProviderError(
                    error.kind, error.detail, retryable=True, retry_after_s=0.0, usage=error.usage
                ) from error
            raise
        finally:
            self._slots.release()
        self._note(
            request,
            spec,
            completion.model or spec.model,
            completion.usage,
            began,
            "ok",
            completion.request_id,
            cached=completion.cached,
        )
        self._outcome(None)
        return completion

    def _note(
        self,
        request: ModelRequest,
        spec: ModelSpec,
        model: str,
        usage: Usage,
        began: float,
        status: str,
        request_id: str,
        *,
        cached: bool = False,
    ) -> None:
        price = spec.cost_usd(usage)
        self._record(
            ModelCall(
                label=request.label,
                role=request.role,
                provider=self._provider.name,
                model=model,
                input_tokens=usage.input_tokens,
                output_tokens=usage.output_tokens,
                cost_usd=0.0 if cached else price,
                latency_s=round(self._clock() - began, 3),
                status=status,
                request_id=request_id,
                cached=cached,
                saved_usd=price if cached else 0.0,
                cached_input_tokens=usage.cache_read_tokens,
            )
        )


def _repair_message(problem: str, answer: str) -> str:
    """What follows the request when its answer could not be used (prompt file ``repair``)."""
    # Imported here: the prompts module needs this module's ``Role`` when it is loaded.
    from redflag import prompts

    return prompts.load("repair").render(problem=problem, answer=answer[:_MAX_ANSWER_SHOWN])


def _parse(text: str, schema: Mapping[str, object]) -> tuple[dict[str, Any] | None, str]:
    """The answer as data, or ``None`` and what is wrong with it."""
    candidates = [text.strip()]
    first, last = text.find("{"), text.rfind("}")
    if 0 <= first < last:
        # A model that wraps its JSON in a sentence or a code fence still gave an answer.
        candidates.append(text[first : last + 1])
    data: object = None
    problem = "the answer is empty"
    for candidate in candidates:
        try:
            data = json.loads(candidate)
        except ValueError as exc:
            problem = f"the answer is not JSON ({exc})"
            continue
        break
    else:
        return None, problem
    if not isinstance(data, dict):
        return None, "the answer is not a JSON object"
    errors = sorted(Draft202012Validator(schema).iter_errors(data), key=lambda e: list(e.path))
    if errors:
        where = "/".join(str(part) for part in errors[0].absolute_path) or "the answer"
        return None, f"{where}: {errors[0].message}"
    return data, ""
