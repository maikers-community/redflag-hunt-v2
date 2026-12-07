"""The interface every model call goes through: retries, time limit, accounting, repair."""

from __future__ import annotations

import threading
import time

import pytest

from redflag.models import (
    Completion,
    ModelCall,
    ModelError,
    ModelRequest,
    Models,
    ModelSpec,
    ProviderError,
    Role,
    Usage,
)

SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["stance", "segment"],
    "properties": {
        "stance": {"enum": ["supports", "contradicts", "neither"]},
        "segment": {"type": "integer"},
    },
}
GOOD = '{"stance": "contradicts", "segment": 12}'
SPECS = {
    "reader": ModelSpec("small-model", usd_per_mtok_in=1.0, usd_per_mtok_out=5.0),
    "analyst": ModelSpec("strong-model", usd_per_mtok_in=4.0, usd_per_mtok_out=20.0),
}


class FakeTime:
    def __init__(self) -> None:
        self.now = 500.0
        self.slept: list[float] = []

    def clock(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += seconds


class ScriptedProvider:
    """Answers with the next item of its script: a text, or an error to raise."""

    name = "scripted"

    def __init__(
        self, *script: str | Exception, takes_s: float = 0.0, time: FakeTime | None = None
    ) -> None:
        self.script = list(script)
        self.seen: list[dict[str, object]] = []
        self.takes_s = takes_s
        self.time = time

    def spec(self, role: Role) -> ModelSpec:
        return SPECS[role]

    def complete(self, request: ModelRequest, user: str, timeout_s: float) -> Completion:
        role = request.role
        self.seen.append(
            {"role": role, "label": request.label, "user": user, "timeout_s": timeout_s}
        )
        if self.time is not None:
            if self.takes_s > timeout_s:
                self.time.now += timeout_s
                raise ProviderError("timeout", "no answer within the time given", retryable=True)
            self.time.now += self.takes_s
        step = self.script.pop(0)
        if isinstance(step, Exception):
            raise step
        return Completion(step, Usage(1000, 200), SPECS[role].model, f"req_{len(self.seen)}")


def request(role: Role = "analyst", **changes: object) -> ModelRequest:
    values: dict[str, object] = {
        "role": role,
        "label": "judge:S3",
        "system": "You judge.",
        "user": "Claim and passage.",
        "schema": SCHEMA,
        "timeout_s": 60.0,
    }
    values.update(changes)
    return ModelRequest(**values)  # type: ignore[arg-type]


def models(
    provider: ScriptedProvider, fake: FakeTime | None = None, **options: object
) -> tuple[Models, list[ModelCall]]:
    fake = fake or FakeTime()
    calls: list[ModelCall] = []
    return Models(
        provider, record=calls.append, clock=fake.clock, sleep=fake.sleep, **options
    ), calls  # type: ignore[arg-type]


def test_an_answer_that_fits_the_schema_comes_back_as_data() -> None:
    provider = ScriptedProvider(GOOD)
    ask, calls = models(provider)
    answer = ask.ask(request())
    assert answer.data == {"stance": "contradicts", "segment": 12}
    assert (answer.provider, answer.model, answer.exchanges) == ("scripted", "strong-model", 1)
    assert answer.usage == Usage(1000, 200)
    assert answer.cost_usd == pytest.approx(1000 * 4.0 / 1e6 + 200 * 20.0 / 1e6)
    assert provider.seen[0]["user"] == "Claim and passage."
    assert calls == [
        ModelCall(
            label="judge:S3",
            role="analyst",
            provider="scripted",
            model="strong-model",
            input_tokens=1000,
            output_tokens=200,
            cost_usd=pytest.approx(0.008),
            latency_s=0.0,
            status="ok",
            request_id="req_1",
        )
    ]


def test_each_role_has_its_own_model_and_price() -> None:
    ask, calls = models(ScriptedProvider(GOOD))
    answer = ask.ask(request("reader"))
    assert answer.model == "small-model"
    assert answer.cost_usd == pytest.approx(1000 * 1.0 / 1e6 + 200 * 5.0 / 1e6)
    assert calls[0].role == "reader"


@pytest.mark.parametrize(
    "text",
    [
        "```json\n" + GOOD + "\n```",
        "Here is the answer: " + GOOD + " I hope it helps.",
        "\n\n  " + GOOD + "  \n",
    ],
)
def test_json_inside_a_sentence_or_a_code_fence_is_still_an_answer(text: str) -> None:
    ask, _calls = models(ScriptedProvider(text))
    assert ask.ask(request()).data["segment"] == 12


@pytest.mark.parametrize(
    "bad",
    [
        "I cannot answer in JSON, sorry.",
        "",
        '{"stance": "contradicts"',
        '{"stance": "maybe", "segment": 12}',
        '{"stance": "contradicts"}',
        '{"stance": "contradicts", "segment": 12, "quote": "words the model made up"}',
        '["contradicts", 12]',
    ],
)
def test_an_answer_that_does_not_fit_gets_one_repair_attempt(bad: str) -> None:
    provider = ScriptedProvider(bad, GOOD)
    ask, calls = models(provider)
    answer = ask.ask(request())
    assert answer.data == {"stance": "contradicts", "segment": 12}
    assert answer.exchanges == 2
    assert answer.usage == Usage(2000, 400), "both exchanges are counted"
    assert answer.cost_usd == pytest.approx(0.016)
    repair = str(provider.seen[1]["user"])
    assert repair.startswith("Claim and passage.")
    assert "could not be used" in repair
    if bad:
        assert bad in repair
    assert [call.status for call in calls] == ["ok", "ok"]


@pytest.mark.parametrize(
    ("bad", "problem"),
    [
        ("no json at all", "the answer is not JSON"),
        ('{"stance": "maybe", "segment": 12}', "stance: 'maybe' is not one of"),
        ('{"stance": "contradicts"}', "the answer: 'segment' is a required property"),
        ('["contradicts", 12]', "the answer is not a JSON object"),
    ],
)
def test_the_repair_request_says_what_was_wrong(bad: str, problem: str) -> None:
    provider = ScriptedProvider(bad, GOOD)
    ask, _calls = models(provider)
    ask.ask(request())
    assert f"Problem: {problem}" in str(provider.seen[1]["user"])


def test_only_the_start_of_a_long_unusable_answer_is_shown_back() -> None:
    """A model that rambles for a megabyte must not make the repair request a megabyte."""
    provider = ScriptedProvider("#" * 50_000, GOOD)
    ask, _calls = models(provider)
    ask.ask(request())
    assert str(provider.seen[1]["user"]).count("#") == 4000


def test_a_second_answer_that_does_not_fit_ends_the_call() -> None:
    provider = ScriptedProvider("no json", "still no json", GOOD)
    ask, calls = models(provider)
    with pytest.raises(ModelError) as caught:
        ask.ask(request())
    assert caught.value.kind == "invalid_answer"
    assert len(provider.seen) == 2, "one repair attempt, not two"
    assert len(calls) == 2


def test_a_failure_that_may_pass_is_tried_again_with_growing_pauses() -> None:
    fake = FakeTime()
    provider = ScriptedProvider(
        ProviderError("overloaded", "529", retryable=True),
        ProviderError("timeout", "no answer in time", retryable=True),
        GOOD,
    )
    ask, calls = models(provider, fake)
    answer = ask.ask(request())
    assert answer.data["segment"] == 12
    assert answer.exchanges == 3
    assert fake.slept == [1.0, 2.0]
    assert [call.status for call in calls] == ["overloaded", "timeout", "ok"]
    assert answer.usage == Usage(1000, 200), "failed exchanges cost nothing here"


def test_the_pause_a_provider_asks_for_is_kept() -> None:
    fake = FakeTime()
    provider = ScriptedProvider(
        ProviderError("rate_limit", "429", retryable=True, retry_after_s=7.5), GOOD
    )
    ask, _calls = models(provider, fake)
    ask.ask(request())
    assert fake.slept == [7.5]


def test_after_three_failures_the_call_gives_up() -> None:
    fake = FakeTime()
    provider = ScriptedProvider(*[ProviderError("overloaded", "529", retryable=True)] * 5)
    ask, calls = models(provider, fake)
    with pytest.raises(ModelError) as caught:
        ask.ask(request())
    assert caught.value.kind == "overloaded"
    assert len(provider.seen) == 3
    assert len(calls) == 3


@pytest.mark.parametrize("kind", ["auth", "bad_request", "not_found", "refusal", "truncated"])
def test_a_failure_that_will_not_pass_is_not_tried_again(kind: str) -> None:
    provider = ScriptedProvider(ProviderError(kind, "no", retryable=False), GOOD)
    ask, calls = models(provider)
    with pytest.raises(ModelError) as caught:
        ask.ask(request())
    assert caught.value.kind == kind
    assert len(provider.seen) == 1
    assert [call.status for call in calls] == [kind]


def test_what_a_failed_exchange_was_billed_for_is_counted() -> None:
    billed = ProviderError("truncated", "max_tokens", usage=Usage(900, 16000))
    ask, calls = models(ScriptedProvider(billed))
    with pytest.raises(ModelError):
        ask.ask(request())
    assert (calls[0].input_tokens, calls[0].output_tokens) == (900, 16000)
    assert calls[0].cost_usd == pytest.approx(900 * 4.0 / 1e6 + 16000 * 20.0 / 1e6)


def test_the_answer_carries_what_every_exchange_cost_failed_ones_included() -> None:
    billed = ProviderError("malformed", "half an answer", retryable=True, usage=Usage(500, 40))
    ask, _calls = models(ScriptedProvider(billed, GOOD))
    answer = ask.ask(request())
    assert answer.usage == Usage(1500, 240)
    assert answer.cost_usd == pytest.approx((1500 * 4.0 + 240 * 20.0) / 1e6)
    assert answer.exchanges == 2


def test_one_time_limit_covers_the_whole_call() -> None:
    fake = FakeTime()
    provider = ScriptedProvider(
        ProviderError("timeout", "slow", retryable=True),
        ProviderError("timeout", "slow", retryable=True),
        GOOD,
        takes_s=25.0,
        time=fake,
    )
    ask, _calls = models(provider, fake)
    with pytest.raises(ModelError) as caught:
        ask.ask(request(timeout_s=60.0))
    assert caught.value.kind == "timeout"
    # 60 seconds in all: each exchange may use what the ones before it and the pauses left.
    assert [seen["timeout_s"] for seen in provider.seen] == [60.0, 34.0, 7.0]
    assert fake.now - 500.0 == 60.0


def test_an_exchange_that_hangs_is_cut_off_and_tried_again() -> None:
    """Found in the first live run on 2026-11-26: one call to the reader got no answer
    for 60 seconds, which was the time for the whole call. So there was nothing left to
    try again with, and the page was lost. Such a call normally takes two seconds."""
    fake = FakeTime()

    class HangsOnce(ScriptedProvider):
        def complete(self, request: ModelRequest, user: str, timeout_s: float) -> Completion:
            self.takes_s = 1000.0 if not self.seen else 2.0
            return super().complete(request, user, timeout_s)

    provider = HangsOnce(GOOD, time=fake)
    ask, calls = models(provider, fake)
    answer = ask.ask(request(timeout_s=60.0, attempt_timeout_s=20.0))
    assert answer.data["segment"] == 12
    assert [seen["timeout_s"] for seen in provider.seen] == [20.0, 20.0]
    assert [call.status for call in calls] == ["timeout", "ok"]
    assert fake.now - 500.0 == 20.0 + 1.0 + 2.0, "the hang, one pause, the answer"


def test_the_limit_for_one_exchange_never_exceeds_what_is_left_of_the_call() -> None:
    fake = FakeTime()
    hang = [ProviderError("timeout", "slow", retryable=True)] * 5
    provider = ScriptedProvider(*hang, takes_s=1000.0, time=fake)
    ask, _calls = models(provider, fake)
    with pytest.raises(ModelError) as caught:
        ask.ask(request(timeout_s=50.0, attempt_timeout_s=20.0))
    assert caught.value.kind == "timeout"
    # 20 s, a pause of 1 s, 20 s, a pause of 2 s, and 7 s are what is left of 50.
    assert [seen["timeout_s"] for seen in provider.seen] == [20.0, 20.0, 7.0]
    assert fake.now - 500.0 == 50.0


@pytest.mark.parametrize("limit", [None, 0.0, -5.0])
def test_without_a_limit_for_one_exchange_it_may_take_the_whole_call(limit: float | None) -> None:
    """Zero or less is no time at all: every exchange would time out before it began."""
    provider = ScriptedProvider(GOOD)
    ask, _calls = models(provider)
    ask.ask(request(timeout_s=60.0, attempt_timeout_s=limit))
    assert provider.seen[0]["timeout_s"] == 60.0


def test_no_retry_is_started_when_the_pause_would_pass_the_time_limit() -> None:
    fake = FakeTime()
    provider = ScriptedProvider(
        ProviderError("rate_limit", "429", retryable=True, retry_after_s=120.0), GOOD
    )
    ask, _calls = models(provider, fake)
    with pytest.raises(ModelError) as caught:
        ask.ask(request(timeout_s=60.0))
    assert caught.value.kind == "timeout"
    assert fake.slept == []
    assert len(provider.seen) == 1


def test_a_run_that_has_spent_its_budget_asks_nothing_more() -> None:
    provider = ScriptedProvider(GOOD)
    ask, calls = models(provider, may_spend=lambda: False)
    with pytest.raises(ModelError) as caught:
        ask.ask(request())
    assert caught.value.kind == "budget"
    assert provider.seen == []
    assert calls == []


def test_the_budget_is_asked_again_before_a_repair() -> None:
    allowed = iter([True, False])
    provider = ScriptedProvider("no json", GOOD)
    ask, _calls = models(provider, may_spend=lambda: next(allowed))
    with pytest.raises(ModelError) as caught:
        ask.ask(request())
    assert caught.value.kind == "budget"
    assert len(provider.seen) == 1


def test_no_more_than_the_allowed_number_of_calls_run_at_once() -> None:
    running = 0
    most = 0
    lock = threading.Lock()

    class Slow:
        name = "slow"

        def spec(self, role: Role) -> ModelSpec:
            return SPECS[role]

        def complete(self, request: ModelRequest, user: str, timeout_s: float) -> Completion:
            nonlocal running, most
            with lock:
                running += 1
                most = max(most, running)
            time.sleep(0.02)
            with lock:
                running -= 1
            return Completion(GOOD, Usage(1, 1), "m")

    ask = Models(Slow(), max_concurrency=2)
    threads = [threading.Thread(target=ask.ask, args=(request(),)) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert most == 2


# --- The limit that adapts, and the breaker (feature F-125, brief 6.8) ------------------------


def limited() -> ProviderError:
    return ProviderError("rate_limit", "HTTP 429", retryable=True, retry_after_s=0.5)


def down() -> ProviderError:
    return ProviderError("overloaded", "HTTP 529", retryable=False)


def test_a_refusal_for_the_rate_halves_the_number_of_calls_at_once() -> None:
    ask, _ = models(ScriptedProvider(limited(), GOOD, limited(), GOOD, limited(), GOOD))
    assert ask.concurrency == 4
    ask.ask(request())
    assert ask.concurrency == 2
    ask.ask(request())
    assert ask.concurrency == 1
    ask.ask(request())
    assert ask.concurrency == 1, "never below one"


def test_the_limit_grows_back_by_one_after_a_row_of_answers() -> None:
    ask, _ = models(ScriptedProvider(limited(), *[GOOD] * 17))
    ask.ask(request())
    assert ask.concurrency == 2
    for _ in range(7):
        ask.ask(request())
    assert ask.concurrency == 3, "eight answers in a row"
    for _ in range(8):
        ask.ask(request())
    assert ask.concurrency == 4
    ask.ask(request())
    assert ask.concurrency == 4, "never above what it began with"


def test_a_shrunk_limit_holds_calls_back() -> None:
    ask = Models(ScriptedProvider(limited(), GOOD), sleep=lambda seconds: None)
    ask.ask(request())
    assert ask.concurrency == 2
    running, most, lock = 0, 0, threading.Lock()

    def complete(request: ModelRequest, user: str, timeout_s: float) -> Completion:
        nonlocal running, most
        with lock:
            running += 1
            most = max(most, running)
        time.sleep(0.02)
        with lock:
            running -= 1
        return Completion(GOOD, Usage(1, 1), "m")

    ask._provider.complete = complete  # type: ignore[method-assign]
    threads = [threading.Thread(target=ask.ask, args=(request(),)) for _ in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert most == 2


def test_an_open_breaker_pauses_a_call_and_then_lets_it_through_as_the_trial() -> None:
    """Review of D8: an open breaker used to fail every call at once. It pauses them."""
    fake = FakeTime()
    provider = ScriptedProvider(*[down() for _ in range(5)], GOOD, GOOD)
    warned: list[str] = []
    ask, calls = models(provider, fake, warn=warned.append)
    for _ in range(5):
        with pytest.raises(ModelError) as failed:
            ask.ask(request())
        assert failed.value.kind == "overloaded"
    assert len(warned) == 1 and "BREAKER" in warned[0] and "pause for 15 s" in warned[0]
    before = fake.now
    assert ask.ask(request()).data["segment"] == 12, "it waited, then it was the trial"
    assert fake.now - before == pytest.approx(15.0)
    before = fake.now
    assert ask.ask(request()).data["segment"] == 12
    assert fake.now == before, "closed again: no wait"
    assert len(calls) == 7


def test_a_call_without_the_time_to_wait_for_the_breaker_fails_and_is_not_sent() -> None:
    fake = FakeTime()
    provider = ScriptedProvider(*[down() for _ in range(5)], GOOD)
    ask, _ = models(provider, fake)
    for _ in range(5):
        with pytest.raises(ModelError):
            ask.ask(request())
    with pytest.raises(ModelError) as refused:
        ask.ask(request(timeout_s=5.0))
    assert refused.value.kind == "unavailable" and len(provider.seen) == 5


def test_a_trial_that_fails_opens_the_breaker_again() -> None:
    fake = FakeTime()
    provider = ScriptedProvider(*[down() for _ in range(6)], GOOD)
    ask, _ = models(provider, fake)
    for _ in range(5):
        with pytest.raises(ModelError):
            ask.ask(request())
    with pytest.raises(ModelError) as trial:
        ask.ask(request())
    assert trial.value.kind == "overloaded" and len(provider.seen) == 6
    before = fake.now
    assert ask.ask(request()).data["segment"] == 12
    assert fake.now - before == pytest.approx(15.0), "another pause, another trial"


def test_refusals_for_the_rate_shrink_the_limit_and_never_open_the_breaker() -> None:
    """Review of D8: a burst of 429 is ridden out with pauses, as before the breaker."""
    script = [limited() for _ in range(6)]  # two calls of three attempts each
    provider = ScriptedProvider(*script, GOOD)
    warned: list[str] = []
    ask, _ = models(provider, warn=warned.append)
    for _ in range(2):
        with pytest.raises(ModelError) as failed:
            ask.ask(request(timeout_s=600.0))
        assert failed.value.kind == "rate_limit"
    assert warned == [] and ask.concurrency == 1
    assert ask.ask(request()).data["segment"] == 12


def test_an_answer_in_between_keeps_the_breaker_closed() -> None:
    provider = ScriptedProvider(down(), down(), down(), down(), GOOD, down(), down(), down(), GOOD)
    ask, _ = models(provider)
    results = []
    for _ in range(9):
        try:
            ask.ask(request())
            results.append("ok")
        except ModelError as error:
            results.append(error.kind)
    assert "unavailable" not in results and results.count("ok") == 2


def test_an_answer_that_does_not_fit_is_no_failure_of_the_provider() -> None:
    provider = ScriptedProvider(*["no json"] * 12, GOOD)
    ask, _ = models(provider)
    for _ in range(6):
        with pytest.raises(ModelError) as failed:
            ask.ask(request())
        assert failed.value.kind == "invalid_answer"
    assert ask.ask(request()).data["segment"] == 12


def test_a_failure_of_one_request_is_no_failure_of_the_provider() -> None:
    cut = [ProviderError("truncated", "the answer was cut short") for _ in range(8)]
    ask, _ = models(ScriptedProvider(*cut, GOOD))
    for _ in range(8):
        with pytest.raises(ModelError) as failed:
            ask.ask(request())
        assert failed.value.kind == "truncated"
    assert ask.ask(request()).data["segment"] == 12


def test_tokens_read_from_the_providers_cache_cost_their_own_price() -> None:
    """Feature F-163. Of 10,000 input tokens 6,000 were read from the cache and 1,000
    written into it: 3,000 at the input price, the read ones at theirs, the written ones
    at a quarter more."""
    spec = ModelSpec("m", usd_per_mtok_in=4.0, usd_per_mtok_out=20.0, usd_per_mtok_cache_read=0.2)
    usage = Usage(10_000, 500, cache_read_tokens=6_000, cache_write_tokens=1_000)
    expected = (3_000 * 4.0 + 6_000 * 0.2 + 1_000 * 4.0 * 1.25 + 500 * 20.0) / 1_000_000
    assert spec.cost_usd(usage) == pytest.approx(expected)
    plain = ModelSpec("m", usd_per_mtok_in=4.0, usd_per_mtok_out=20.0)
    assert plain.cost_usd(Usage(10_000, 500, 6_000, 0)) == pytest.approx(0.05), (
        "without a price of its own a cached token costs what any token costs"
    )
    assert Usage(1, 2, 3, 4) + Usage(10, 20, 30, 40) == Usage(11, 22, 33, 44)


def test_the_record_of_a_call_says_how_much_of_its_input_came_from_the_cache() -> None:
    class Cached(ScriptedProvider):
        def complete(self, request: ModelRequest, user: str, timeout_s: float) -> Completion:
            return Completion(GOOD, Usage(1200, 50, cache_read_tokens=900), "strong-model")

    ask, calls = models(Cached())
    ask.ask(request())
    assert calls[0].cached_input_tokens == 900 and calls[0].input_tokens == 1200


# --- A provider that stands by (features F-125 and F-123) ------------------------------------


class Second(ScriptedProvider):
    name = "second"

    def spec(self, role: Role) -> ModelSpec:
        return ModelSpec("other-model", usd_per_mtok_in=2.0, usd_per_mtok_out=10.0)

    def complete(self, request: ModelRequest, user: str, timeout_s: float) -> Completion:
        self.seen.append({"role": request.role, "user": user})
        step = self.script.pop(0)
        if isinstance(step, Exception):
            raise step
        return Completion(step, Usage(1000, 200), "other-model", "req_second")


def test_a_provider_that_refuses_for_its_key_is_replaced_by_the_one_that_stands_by() -> None:
    first = ScriptedProvider(ProviderError("auth", "invalid x-api-key"))
    second = Second(GOOD, GOOD)
    warned: list[str] = []
    ask, calls = models(first, standby=[second], warn=warned.append)
    answer = ask.ask(request())
    assert answer.data["segment"] == 12 and answer.provider == "second"
    assert answer.model == "other-model" and answer.exchanges == 2
    assert [(call.provider, call.status) for call in calls] == [
        ("scripted", "auth"),
        ("second", "ok"),
    ]
    assert calls[1].cost_usd == pytest.approx((1000 * 2.0 + 200 * 10.0) / 1e6), "its own prices"
    assert warned == [
        "MODEL PROVIDER REPLACED: scripted failed (auth); second answers the calls from here on"
    ]
    assert ask.provider == "second"
    ask.ask(request())
    assert len(first.seen) == 1, "the first provider is not asked again"


def test_a_provider_that_keeps_failing_is_replaced_when_its_breaker_would_open() -> None:
    first = ScriptedProvider(*[down() for _ in range(5)])
    second = Second(GOOD)
    ask, calls = models(first, standby=[second])
    for _ in range(4):
        with pytest.raises(ModelError):
            ask.ask(request())
    assert ask.ask(request()).provider == "second", "the fifth failure hands the call over"
    assert [call.provider for call in calls].count("scripted") == 5


def test_a_standby_that_has_never_answered_is_sent_away_and_the_first_comes_back() -> None:
    """Review of D8: the provider that stands by may be one no live call has checked. If
    it fails three times before it has answered once, whatever the kind of failure, the
    provider that only failed to answer gets the calls again."""
    wrong = ProviderError("not_found", "no such model")
    first = ScriptedProvider(*[down() for _ in range(5)], GOOD, GOOD)
    second = Second(wrong, wrong, wrong)
    warned: list[str] = []
    ask, calls = models(first, standby=[second], warn=warned.append)
    kinds = []
    for _ in range(8):
        try:
            kinds.append(ask.ask(request()).provider)
        except ModelError as error:
            kinds.append(error.kind)
    assert kinds[-2:] == ["scripted", "scripted"], kinds
    assert ask.provider == "scripted"
    assert [text.split(":")[1].split(" failed")[0].strip() for text in warned] == [
        "scripted",
        "second",
    ]
    assert [call.provider for call in calls].count("second") == 3


def test_a_provider_that_refused_for_its_key_does_not_come_back() -> None:
    first = ScriptedProvider(ProviderError("auth", "invalid key"))
    wrong = ProviderError("not_found", "no such model")
    second = Second(wrong, wrong, wrong, wrong, wrong)
    ask, _calls = models(first, standby=[second])
    for _ in range(4):
        with pytest.raises(ModelError):
            ask.ask(request())
    assert ask.provider == "second", "nobody is left to take over"
    assert len(first.seen) == 1


def test_a_request_that_one_provider_cannot_take_does_not_replace_it() -> None:
    first = ScriptedProvider(ProviderError("bad_request", "schema"), GOOD)
    second = Second(GOOD)
    ask, _ = models(first, standby=[second])
    with pytest.raises(ModelError) as failed:
        ask.ask(request())
    assert failed.value.kind == "bad_request"
    assert ask.ask(request()).provider == "scripted" and second.seen == []


def test_when_the_last_provider_is_out_the_call_fails_as_before() -> None:
    first = ScriptedProvider(ProviderError("billing", "no credit"))
    second = Second(ProviderError("auth", "no key"))
    ask, calls = models(first, standby=[second])
    with pytest.raises(ModelError) as failed:
        ask.ask(request())
    assert failed.value.kind == "auth"
    assert [(call.provider, call.status) for call in calls] == [
        ("scripted", "billing"),
        ("second", "auth"),
    ]


def test_the_calls_of_one_step_can_be_asked_with_an_effort_of_their_own() -> None:
    """Experiment E-10 for the judge alone: the claims keep their effort, so that the
    queries are not worded anew by the experiment."""
    seen: list[tuple[str, str | None]] = []

    class Watching(ScriptedProvider):
        def complete(self, request: ModelRequest, user: str, timeout_s: float) -> Completion:
            seen.append((request.label, request.effort))
            return Completion(GOOD, Usage(1, 1), "m")

    ask, _ = models(Watching(), step_efforts={"judge": "high"})
    ask.ask(request(label="judge:S3:1"))
    ask.ask(request(label="claims"))
    ask.ask(request(label="judge:S4:2", effort="low"))
    assert seen == [("judge:S3:1", "high"), ("claims", None), ("judge:S4:2", "low")]
