"""Puts a run together: which providers answer, and what the pipeline works with.

The one place that turns settings and keys into live objects. Three cases:

* ``REDFLAG_REPLAY_DIR`` is set: everything is answered from recordings, nothing is sent.
* ``REDFLAG_OFFLINE`` is set: nothing is used at all, and the run says so. Tests set it,
  so that a key in the developer's ``.env`` can never make a test reach the network or
  spend money.
* Otherwise: the providers whose keys are present, in the order of ``providers.toml``
  (invariant I9).

With ``REDFLAG_RECORD_DIR`` the answers of the run are also written down as recordings.
"""

from __future__ import annotations

import dataclasses
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from redflag.cache import NAME as CACHE
from redflag.cache import Cache, Description
from redflag.config import DEFAULT_JUDGED_AT_MOST, DEFAULT_PASSES, ENV_VARS, STEPS, Settings
from redflag.deadline import RunClock
from redflag.decision import Weights
from redflag.evidence import EvidenceGate
from redflag.faults import Faulty, TimingOutFetch
from redflag.interfaces import FetchPort, Kit, SearchPort
from redflag.models import REFUSALS, ROLES, ModelCall, ModelProvider, Models, ProviderError
from redflag.net import HttpTransport, Transport
from redflag.pipeline import Tools
from redflag.providers import (
    ConfigError,
    ModelProviderConfig,
    SearchProviderConfig,
    load_config,
    select,
)
from redflag.providers.anthropic import AnthropicProvider
from redflag.providers.brave import BraveSearch
from redflag.providers.openai import OpenAIProvider
from redflag.providers.serper import SerperSearch
from redflag.record import Recorder
from redflag.replay import NAME as REPLAY
from redflag.replay import Replay
from redflag.research import Engine, Research
from redflag.runlog import RunLog
from redflag.sources import SourcePolicy
from redflag.trace import Trace

#: The adapters that exist, by the name ``providers.toml`` uses for them.
MODEL_PROVIDERS: dict[str, Callable[[str, Transport, ModelProviderConfig], ModelProvider]] = {
    "anthropic": AnthropicProvider,
    "openai": OpenAIProvider,
}
SEARCH_PROVIDERS: dict[str, Callable[[str, Transport, SearchProviderConfig], SearchPort]] = {
    "serper": SerperSearch,
    "brave": BraveSearch,
}


@dataclass(frozen=True, slots=True)
class Assembly:
    #: What the pipeline works with, or ``None`` when it cannot run.
    tools: Tools | None
    #: What the run log should say about the choice.
    notes: tuple[str, ...] = ()
    #: Which providers and models were chosen, for the run log.
    providers: dict[str, str] = field(default_factory=dict)


def assemble(
    settings: Settings, kit: Kit, *, log: RunLog, trace: Trace, clock: RunClock
) -> Assembly:
    """Choose the providers for this run and build what the pipeline needs."""
    notes: list[str] = []
    provider: ModelProvider
    search: SearchPort | None
    fetch: FetchPort
    #: Search providers that are asked besides the first one.
    more_search: list[Engine] = []
    #: Search providers that take over when the one that is asked refuses for good.
    standby_search: list[Engine] = []
    #: Model providers that take over when the one that is asked is out.
    standby_models: list[ModelProvider] = []
    if settings.replay_dir is not None:
        replay = Replay(settings.replay_dir, delay_s=settings.faults.slow_s)
        provider, search, fetch = replay, replay, replay
        search_name, usd_per_query = REPLAY, 0.0
        chosen = {"models": REPLAY, "search": REPLAY, "fetch": REPLAY}
        notes.append(
            f"REPLAY: every answer comes from recordings in {settings.replay_dir}; "
            "this is not a real run"
        )
    elif settings.cache_dir is not None and settings.cache_frozen:
        # A replay from the cache: no key, no network, the same answers every time.
        cache = Cache(settings.cache_dir, salts=settings.cache_salts, frozen=True)
        described = cache.described()
        provider = cache.provider(None)
        search, fetch = cache.search(None, described.search), cache.fetch(None)
        search_name, usd_per_query = described.search, described.usd_per_query
        chosen = {"models": described.models}
        chosen.update({role: spec.model for role, spec in described.specs.items()})
        chosen.update({"search": described.search, "fetch": CACHE, "cache": "frozen"})
        notes.append(
            f"CACHE REPLAY: every answer comes from the cache in {settings.cache_dir}; nothing "
            "is asked and nothing is paid; this is not a real run"
            + ("" if described.specs else "; the cache has no description, so it answers nothing")
        )
    elif settings.cache_frozen:
        # Whoever sets the switch wants nothing to be paid for. Without a directory
        # there is nothing to answer from, and a live run would be the opposite.
        return Assembly(
            None,
            (
                "CACHE: REDFLAG_CACHE_FROZEN is set and REDFLAG_CACHE_DIR is not, so no "
                "provider is used and every sentence stays not_verifiable; this is not a "
                "real run",
            ),
        )
    elif settings.offline:
        # Said out loud: a switch left over from a test session must not turn a real
        # run into an empty one without a word.
        return Assembly(
            None,
            (
                "OFFLINE: REDFLAG_OFFLINE is set, so no provider is used and every sentence "
                "stays not_verifiable; this is not a real run",
            ),
        )
    else:
        try:
            config = load_config()
        except ConfigError as error:
            return Assembly(None, (f"the provider file cannot be used: {error}",))
        known = [variable.name for variable in ENV_VARS if variable.secret]
        selection = select(config, settings.secrets.names(), known)
        notes.extend(selection.notes)
        model_config = selection.model
        if model_config is None or model_config.name not in MODEL_PROVIDERS:
            if model_config is not None:
                notes.append(f"there is no adapter for the model provider {model_config.name!r}")
            return Assembly(None, tuple(notes))
        for variant in settings.variants:
            # An experiment: another model in a role, as the provider file names it.
            if variant not in model_config.variants:
                notes.append(
                    f"REDFLAG_VARIANT: {model_config.name} has no variant {variant!r}; ignored"
                )
                continue
            role, other = model_config.variants[variant]
            model_config = dataclasses.replace(
                model_config, roles={**model_config.roles, role: other}
            )
            notes.append(
                f"EXPERIMENT: the {role} is {other.model} with effort {other.effort} "
                f"(variant {variant}, E-27)"
            )
        if settings.efforts:
            # An experiment: the same models, asked to think more or less (E-10).
            model_config = dataclasses.replace(
                model_config,
                roles={
                    role: dataclasses.replace(
                        found, effort=settings.efforts.get(role, found.effort)
                    )
                    for role, found in model_config.roles.items()
                },
            )
        transport = HttpTransport()
        provider = MODEL_PROVIDERS[model_config.name](
            settings.secrets.get(model_config.key) or "", transport, model_config
        )
        chosen = {"models": model_config.name, "fetch": kit.source}
        if settings.cache_dir is None and settings.record_dir is None:
            # Not where answers are kept: a cache or a recording holds one provider's.
            standby_models = [
                MODEL_PROVIDERS[spare.name](settings.secrets.get(spare.key) or "", transport, spare)
                for spare in selection.standby_models
                if spare.name in MODEL_PROVIDERS
            ]
        chosen.update({role: role_config.model for role, role_config in model_config.roles.items()})
        search, search_name, usd_per_query = None, "", 0.0
        search_config = selection.search
        if search_config is not None and search_config.name in SEARCH_PROVIDERS:
            search = SEARCH_PROVIDERS[search_config.name](
                settings.secrets.get(search_config.key) or "", transport, search_config
            )
            search_name, usd_per_query = search_config.name, search_config.usd_per_query
            chosen["search"] = search_config.name
            # The providers that are asked besides the first (providers.toml: ask = "all").
            for second in selection.more_search:
                if second.name in SEARCH_PROVIDERS:
                    port = SEARCH_PROVIDERS[second.name](
                        settings.secrets.get(second.key) or "", transport, second
                    )
                    more_search.append(Engine(port, second.name, second.usd_per_query))
                    chosen["search"] += f"+{second.name}"
            for spare in selection.standby_search:
                if spare.name in SEARCH_PROVIDERS:
                    port = SEARCH_PROVIDERS[spare.name](
                        settings.secrets.get(spare.key) or "", transport, spare
                    )
                    standby_search.append(Engine(port, spare.name, spare.usd_per_query))
        fetch = kit.fetch

    if settings.cache_dir is not None and not settings.cache_frozen:
        cache = Cache(settings.cache_dir, salts=settings.cache_salts, warn=log.warn)
        if not settings.efforts and not settings.variants:
            # What a replay will take the cache for. A run that asks a role with another
            # effort is an experiment: its answers are kept, under that effort, and the
            # description stays that of an ordinary run. (E-10 wrote "medium" in here,
            # and every replay after it asked for answers that were never given.)
            cache.describe(
                Description(
                    models=provider.name,
                    search=search_name,
                    usd_per_query=usd_per_query,
                    specs={role: provider.spec(role) for role in ROLES},
                )
            )
        provider = cache.provider(provider)
        search = cache.search(search, search_name) if search is not None else None
        more_search = [
            Engine(cache.search(engine.port, engine.name), engine.name, engine.usd_per_query)
            for engine in more_search
        ]
        standby_search = [
            Engine(cache.search(engine.port, engine.name), engine.name, engine.usd_per_query)
            for engine in standby_search
        ]
        fetch = cache.fetch(fetch)
        chosen["cache"] = "read and write"
        notes.append(
            f"CACHE: answers are taken from {settings.cache_dir} where it holds them, and "
            "new ones are kept there"
        )
    if settings.record_dir is not None and _same_directory(
        settings.record_dir, settings.replay_dir
    ):
        # The recorder starts empty and writes its files anew: it would replace the
        # recording that is being played back with a part of itself.
        notes.append(
            "this run is not recorded: REDFLAG_RECORD_DIR is the directory that is played back"
        )
    elif settings.record_dir is not None:
        recorder = Recorder(settings.record_dir, warn=log.warn)
        provider = recorder.provider(provider)
        search = recorder.search(search) if search is not None else None
        fetch = recorder.fetch(fetch)
        notes.append(f"RECORDING: the answers of this run are written to {settings.record_dir}")
        if more_search:
            # A recording holds one list of results for a query, and a playback has one
            # search to ask: a run that is written down asks the first provider only.
            names = ", ".join(engine.name for engine in more_search)
            notes.append(f"RECORDING: {names} is not asked while a run is recorded")
            chosen["search"] = search_name
            more_search = []
        # Nor does another provider take over: the playback could not follow it.
        standby_search = []
    if settings.faults.fetch_timeout_s > 0:
        fetch = TimingOutFetch(settings.faults.fetch_timeout_s)
    if settings.faults.providers and search is not None:
        faulty = Faulty(
            settings.faults, provider=provider, search=search, fetch=fetch, failed=ProviderError
        )
        provider, search, fetch = faulty, faulty, faulty

    said_refused: list[str] = []
    refused_once = threading.Lock()

    def record(call: ModelCall) -> None:
        if call.status in REFUSALS:
            with refused_once:
                first = not said_refused
                said_refused.append(call.label)
            if first:
                log.warn(
                    f"REFUSED: {call.provider} does not accept the calls of this run "
                    f"({call.status}, first at the step {call.label}): the key, the "
                    "account's credit or usage limit, or the request itself. Every "
                    "sentence that needs such a call stays not_verifiable; this is not a "
                    "complete run"
                )
        log.call(
            "model",
            call.provider,
            call.cost_usd,
            label=call.label,
            role=call.role,
            model=call.model,
            input_tokens=call.input_tokens,
            output_tokens=call.output_tokens,
            latency_s=call.latency_s,
            status=call.status,
            request_id=call.request_id,
            saved_usd=call.saved_usd,
            **(
                {"cached_input_tokens": call.cached_input_tokens}
                if call.cached_input_tokens
                else {}
            ),
            **({"cached": True} if call.cached else {}),
        )

    models = Models(
        provider,
        record=record,
        warn=log.warn,
        standby=standby_models,
        step_efforts={step: settings.efforts[step] for step in STEPS if step in settings.efforts},
        may_spend=lambda: log.cost_usd() < settings.max_run_cost_usd,
    )
    research = Research(
        search=search,
        search_provider=search_name,
        usd_per_query=usd_per_query,
        fetch=fetch,
        models=models,
        gate=EvidenceGate(kit.matcher),
        policy=SourcePolicy.load(blocklist=kit.blocklist, cite_estimates=not settings.no_estimates),
        clock=clock,
        trace=trace,
        log=log,
        more_search=tuple(more_search),
        standby_search=tuple(standby_search),
        name_quotes=settings.named_quotes,
        second_looks=settings.second_looks > 0,
        whole_quotes=settings.whole_quotes,
    )
    if settings.research_only:
        notes.append(
            "RESEARCH ONLY: REDFLAG_RESEARCH_ONLY is set, so no sentence is judged and every "
            "entry stays not_verifiable; this is not a real run"
        )
    # What a run does differently from the usual is said in its log: an experiment must
    # be told from a real run by its files alone.
    if settings.passes != DEFAULT_PASSES:
        notes.append(
            f"EXPERIMENT: up to {settings.passes} passes for a sentence that stays open, not "
            f"{DEFAULT_PASSES} (E-23)"
        )
    if settings.second_looks:
        notes.append(
            "EXPERIMENT: a page that gave a passage is read once more, and up to "
            f"{settings.second_looks} such passages are judged besides the others (E-25)"
        )
    if settings.whole_quotes:
        notes.append("EXPERIMENT: a pointed passage of up to 55 words is quoted whole (E-26)")
    if not settings.pitch_context:
        notes.append(
            "EXPERIMENT: the judge of a superlative claim is not shown the other "
            "sentences of the pitch (E-32)"
        )
    if not settings.latest_query:
        notes.append(
            "EXPERIMENT: no query with the year of the cutoff for a sentence that names "
            "no year (E-34)"
        )
    if settings.named_quotes:
        notes.append("EXPERIMENT: a quote is begun earlier to name the company (E-24)")
    if settings.fixed_query:
        notes.append("EXPERIMENT: the first query of a claim is built by code (E-19)")
    if settings.no_estimates:
        notes.append("EXPERIMENT: pages of estimate aggregators are never cited (E-07)")
    if settings.second_judgement:
        notes.append("EXPERIMENT: a borderline judgement is asked for a second time (E-08)")
    for role, effort in sorted(settings.efforts.items()):
        notes.append(f"EXPERIMENT: {role} is asked with effort {effort} (E-10)")
    if settings.judged_at_most != DEFAULT_JUDGED_AT_MOST:
        notes.append(
            f"EXPERIMENT: the judge sees up to {settings.judged_at_most} candidates of a "
            f"sentence, not {DEFAULT_JUDGED_AT_MOST} (E-12)"
        )
    if not settings.strict_limits:
        notes.append(
            "EXPERIMENT: a figure that is short of a line the claim draws supports the claim (E-39)"
        )
    weights = Weights.load()
    if settings.reported_support is not None:
        weights = dataclasses.replace(weights, reported=settings.reported_support)
        notes.append(
            "EXPERIMENT: a support that reports the company's own statement is worth "
            f"{settings.reported_support:g} of an independent one (E-29)"
        )
    tools = Tools(
        models,
        research,
        clock,
        trace,
        log,
        workers=settings.workers,
        judge=not settings.research_only,
        rounds=settings.research_rounds,
        fixed_query=settings.fixed_query,
        passes=settings.passes,
        judged_again=settings.second_looks,
        latest_year=research.policy.cutoff.year if settings.latest_query else None,
        pitch_context=settings.pitch_context,
        weights=weights,
        reported_supports=weights.reported > 0,
        strict_limits=settings.strict_limits,
        points=kit.scorer.points,
        second_judgement=settings.second_judgement,
        judged_at_most=settings.judged_at_most,
    )
    return Assembly(tools, tuple(notes), chosen)


def _same_directory(one: Path, other: Path | None) -> bool:
    if other is None:
        return False
    try:
        return one.resolve() == other.resolve()
    except OSError:
        return one == other
