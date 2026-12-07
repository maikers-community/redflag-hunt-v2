"""The pipeline: from the sentences of a story to judged entries (stages S2 to S8).

Breadth first (brief 6.1): one call turns the story into claims, a second one describes
the company and says what to search for. Then every checkable sentence gets a first
round of research and a judgement, several sentences at a time. What that leaves open
gets a second round with other queries, the boldest claims first, as long as there is
time (the gap analysis of stage S4). Each sentence is published as soon as it is
judged, so the output file grows while the run works (brief 6.8). A sentence that fails
stays ``not_verifiable``; it never fails the run.
"""

from __future__ import annotations

import dataclasses
import threading
import time
from collections import deque
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from functools import partial
from typing import Protocol

from redflag.claims import Claim, ClaimSet, extract_claims, fallback_claims
from redflag.deadline import RunClock
from redflag.decision import (
    ESTIMATES_TIER,
    Choice,
    Signal,
    Weights,
    borderline,
    choose,
    choose_among_facts,
)
from redflag.interfaces import PointsTable
from redflag.judge import NO_EVIDENCE, Verdict, ask_judge, context_of
from redflag.models import ModelError, Models
from redflag.output import Judgement
from redflag.planner import Lead, plan
from redflag.profile import describe
from redflag.research import Candidate, Research
from redflag.runlog import RunLog
from redflag.sources import SourcePolicy
from redflag.story import Story
from redflag.target import TargetProfile
from redflag.trace import Trace
from redflag.verdict import Basis

# Seconds for a whole call, and for one exchange of it. The first live run had a call
# that hung for its whole time, so one exchange gets at most half: there is always
# room to try again. A claims call took 9 seconds there, a judgement 3.
CLAIMS_TIMEOUT_S, CLAIMS_ATTEMPT_S = 120.0, 60.0
JUDGE_TIMEOUT_S, JUDGE_ATTEMPT_S = 90.0, 40.0
PROFILE_TIMEOUT_S, PROFILE_ATTEMPT_S = 60.0, 30.0
#: Which claims get the time that is left first: a rank is bolder than a figure, and a
#: figure bolder than anything else (feature F-090).
_BOLDNESS = {"superlative": 0, "quantity": 1}
#: How many candidates of one sentence the judge sees. Research may find more: reading
#: a page costs a hundredth of what a judgement costs.
JUDGED_AT_MOST = 5


class Publisher(Protocol):
    """Where the pipeline puts its results: the session of the run."""

    def set_claims(self, claims: Mapping[str, str]) -> None:
        """Replace the claim text of every entry. All entries stay ``not_verifiable``."""
        ...

    def publish(
        self,
        sentence_id: str,
        judgement: Judgement,
        candidate: Candidate | None,
        basis: Basis | None = None,
    ) -> None:
        """Publish the entry for one sentence. A judged entry needs its candidate.

        ``basis`` is what the judgement rests on, for the findings of the verdict.
        """
        ...


@dataclass(frozen=True, slots=True)
class Tools:
    """What a run works with."""

    models: Models
    research: Research
    clock: RunClock
    trace: Trace
    log: RunLog
    #: How many sentences are worked on at the same time.
    workers: int = 4
    #: False: every sentence stops after its research (for measuring retrieval).
    judge: bool = True
    #: How many rounds of research a sentence gets at most. With 2, what the first round
    #: left open is asked for again in another way (experiment E-06: off by default).
    rounds: int = 1
    #: Whether the first query of a claim is one that code builds from its sentence.
    fixed_query: bool = False
    #: The year of the cutoff, where a run adds a query with it for a sentence that
    #: names no period (E-34); None: no such query.
    latest_year: int | None = None
    #: How many passes a sentence gets at most. A later pass asks the analyst for
    #: the claims once more and researches, with the queries it words this time,
    #: the sentences that are still without a judgement (experiment E-23).
    passes: int = 1
    #: Whether the judge of a superlative claim is shown the other sentences of the
    #: pitch, to measure a competitor against (E-32).
    pitch_context: bool = False
    #: The story of the run, once it is read: for that judge.
    story: Story | None = None
    #: Whether a support that reports the Target's own statement reaches the decision,
    #: which weighs it by the share of its weights (E-29).
    reported_supports: bool = False
    #: Whether a source's figure that is short of a line the claim draws ("more than
    #: 100" and a source that says 90) is no support (E-39).
    strict_limits: bool = True
    #: How many of the pages that other sentences fetched a sentence reads at the end,
    #: if it is open or supported until then; 0: none (E-42).
    store_pages: int = 0
    #: How many passages of second looks the judge sees besides the others (E-25).
    judged_again: int = 0
    #: What an entry scores: the scorer's table, which the decision weighs by (brief 2.2).
    points: PointsTable = field(kw_only=True)
    #: The weights of the estimates of p and q.
    weights: Weights = field(default_factory=Weights.load)
    #: True: a borderline judgement is asked for a second time with the quote alone, and
    #: disagreement lowers its confidence (experiment E-08: off by default).
    second_judgement: bool = False
    #: How many candidates of one sentence the judge sees (experiment E-12).
    judged_at_most: int = JUDGED_AT_MOST


def run_pipeline(story: Story, tools: Tools, publisher: Publisher) -> None:
    """Work through ``story``. Returns when every sentence is done or the time is up."""
    tools = dataclasses.replace(tools, story=story)
    claim_set = _claims(story, tools)
    target = claim_set.target
    publisher.set_claims({claim.sentence_id: claim.text for claim in claim_set.claims})
    tools.trace.event("target", None, known=target.known, names=len(target.names))
    tools.log.target_names = list(target.names)
    for claim in claim_set.claims:
        tools.trace.event(
            "claim",
            claim.sentence_id,
            claim=claim.text,
            checkable=claim.checkable,
            queries=list(claim.queries),
        )
    if not target.known:
        # Without a name the Target's own pages cannot be told from independent ones,
        # and citing one of them is not allowed (invariant I5).
        tools.log.warn("the story names no company; nothing was researched")
        return
    checkable = [claim for claim in claim_set.claims if claim.checkable]
    leads: dict[str, Lead] = {}
    if checkable:
        # Only a second round needs to be told what to search for.
        leads = _describe(story, claim_set, tools) if tools.rounds > 1 else {}
        _profile(target, leads, tools)
    plans = {
        claim.sentence_id: plan(
            claim,
            leads.get(claim.sentence_id),
            target,
            fixed=tools.fixed_query,
            latest=tools.latest_year,
        )
        for claim in checkable
    }
    # The sentences that their research left without a judgement.
    left_open: set[str] = set()
    # And those it gave as supported.
    supported: set[str] = set()

    def round_of(claims: Sequence[Claim], number: int) -> None:
        tasks = []
        for claim in claims:
            planned = plans[claim.sentence_id]
            queries = planned.first if number == 1 else planned.second
            tasks.append(
                partial(
                    _sentence,
                    claim,
                    queries,
                    number,
                    target,
                    tools,
                    publisher,
                    left_open,
                    supported,
                )
            )
        _in_parallel(tasks, tools.workers, tools.clock)

    round_of(checkable, 1)
    # The gap analysis: what the first round left open is asked for in another way.
    # Only a run that was told what to search for has queries for it.
    again = [
        claim
        for claim in checkable
        if claim.sentence_id in left_open and plans[claim.sentence_id].second
    ]
    again.sort(key=lambda claim: _BOLDNESS.get(leads[claim.sentence_id].kind, 2))
    if again:
        tools.trace.event(
            "gap",
            None,
            open=[claim.sentence_id for claim in checkable if claim.sentence_id in left_open],
            second_round=[claim.sentence_id for claim in again],
        )
        round_of(again, 2)
    for number in range(2, tools.passes + 1):
        # Rounds 1 and 2 are taken; a pass is a round with a number of its own.
        if not _another_pass(story, checkable, left_open, number + 1, target, tools, publisher):
            break
    if tools.store_pages > 0:
        # Last, with every page of the run at hand: what one sentence's search found
        # is read for the others that are open or that so far only found agreement.
        tasks = [
            partial(
                _from_the_store,
                claim,
                target,
                tools,
                publisher,
                left_open,
                claim.sentence_id in supported,
            )
            for claim in checkable
            if claim.sentence_id in left_open or claim.sentence_id in supported
        ]
        _in_parallel(tasks, tools.workers, tools.clock)
    for host in target.own_domains():
        tools.trace.event("target", None, own_domain=host)


#: The number of the round in which a sentence reads pages that others fetched.
STORE_ROUND = 9


def _from_the_store(
    claim: Claim,
    target: TargetProfile,
    tools: Tools,
    publisher: Publisher,
    left_open: set[str],
    was_supported: bool,
) -> None:
    """Read for ``claim`` the pages of the run that it has not tried, and judge them.

    An open sentence takes whatever judgement they give. A sentence that is supported
    keeps its entry unless these pages contradict it: with a citable contradiction a
    sentence is never given as supported (`conflict_is_no_support`), and the pages
    that agree with a pitch are found first.
    """
    sentence = claim.sentence_id
    try:
        started = time.monotonic()
        candidates = tools.research.from_store(
            claim, target, round_no=STORE_ROUND, most=tools.store_pages
        )
        tools.log.stage("research", time.monotonic() - started)
        if not candidates or not tools.judge:
            return
        started = time.monotonic()
        verdict, candidate = _judge(claim, target, candidates, tools, STORE_ROUND)
        tools.log.stage("judgement", time.monotonic() - started)
        if candidate is None:
            return
        if was_supported and verdict.judgement is not Judgement.CONTRADICTED:
            return
        tools.trace.event(
            "decision",
            sentence,
            judgement=verdict.judgement.value,
            mechanism=verdict.mechanism,
            reason=verdict.reason,
            url=candidate.evidence.url,
            store=True,
        )
        if verdict.claim is not None:
            publisher.set_claims({sentence: verdict.claim})
        publisher.publish(
            sentence,
            verdict.judgement,
            candidate,
            Basis(verdict.mechanism, verdict.claimed, verdict.found),
        )
        left_open.discard(sentence)
    except Exception as error:  # noqa: BLE001 - one sentence must never fail the run (I2)
        tools.log.warn(f"{sentence}: the pages of the run were not read: {type(error).__name__}")
        tools.trace.event("problem", sentence, error=f"{type(error).__name__}: {error}")


def yardstick_for(claim: Claim, story: Story | None, *, on: bool) -> str:
    """The other sentences of the pitch, for the judge of a superlative claim.

    Empty for every other claim, without the story, and unless a run asks for it
    (experiment E-32): the judge's message is then what it always was.
    """
    if not on or story is None or not any(fact.kind == "superlative" for fact in claim.facts):
        return ""
    return "\n".join(
        f"{sentence.id}: {sentence.text}"
        for sentence in story.sentences
        if sentence.id != claim.sentence_id
    )


def _another_pass(
    story: Story,
    checkable: Sequence[Claim],
    left_open: set[str],
    round_no: int,
    target: TargetProfile,
    tools: Tools,
    publisher: Publisher,
) -> bool:
    """Research the sentences that are still open with freshly worded queries.

    Two runs of a story word their queries differently, read different pages and so
    settle different sentences (E-22). A pass is that second run, for the open
    sentences only and inside the first: the analyst is asked for the claims again,
    and what it words this time is searched, without the pages already read. The
    entry keeps the claim of the first pass. False when there is nothing to do, no
    time, or no answer.
    """
    still = [claim for claim in checkable if claim.sentence_id in left_open]
    if not still or not tools.clock.may_start_research():
        return False
    started = time.monotonic()
    try:
        again = extract_claims(
            story,
            tools.models,
            timeout_s=tools.clock.budget(CLAIMS_TIMEOUT_S),
            attempt_timeout_s=CLAIMS_ATTEMPT_S,
            label=f"claims{round_no - 1}",
        )
    except ModelError as error:
        tools.trace.event("problem", None, step=f"claims{round_no - 1}", error=str(error))
        return False
    finally:
        tools.log.stage("claims", time.monotonic() - started)
    worded = {claim.sentence_id: claim for claim in again.claims if claim.checkable}
    tasks = []
    for claim in still:
        other = worded.get(claim.sentence_id)
        if other is None:
            continue
        asked = {query.casefold() for query in claim.queries}
        queries = plan(other, None, target).first
        queries = tuple(query for query in queries if query.casefold() not in asked)
        if queries:
            tasks.append(
                partial(_sentence, claim, queries, round_no, target, tools, publisher, left_open)
            )
    tools.trace.event(
        "gap",
        None,
        open=[claim.sentence_id for claim in still],
        second_round=[task.args[0].sentence_id for task in tasks],
        round=round_no,
    )
    _in_parallel(tasks, tools.workers, tools.clock)
    return bool(tasks)


def _describe(story: Story, claim_set: ClaimSet, tools: Tools) -> dict[str, Lead]:
    """Stage S2, the analyst's part: what is known of the company, and what to search for."""
    started = time.monotonic()
    try:
        description, leads = describe(
            story,
            claim_set,
            tools.models,
            timeout_s=tools.clock.budget(PROFILE_TIMEOUT_S),
            attempt_timeout_s=PROFILE_ATTEMPT_S,
        )
    except ModelError as error:
        tools.log.warn(
            f"the company could not be described ({error}); there is no second research round"
        )
        tools.trace.event("problem", None, step="profile", error=str(error))
        return {}
    finally:
        tools.log.stage("profile", time.monotonic() - started)
    claim_set.target.describe(description)
    return leads


def _profile(target: TargetProfile, leads: Mapping[str, Lead], tools: Tools) -> None:
    """Stage S2, the searches' part: the company's own sites and its register numbers."""
    tools.research.profile(target)
    known = target.description
    tools.trace.event(
        "profile",
        None,
        legal_entity=known.legal_entity,
        country=known.country,
        languages=list(known.languages),
        sector=known.sector,
        competitors=list(known.competitors),
        identifiers=target.identifiers,
        own_domains=list(target.excluded),
        kinds={sentence: lead.kind for sentence, lead in leads.items()},
    )


def _claims(story: Story, tools: Tools) -> ClaimSet:
    started = time.monotonic()
    try:
        return extract_claims(
            story,
            tools.models,
            timeout_s=tools.clock.budget(CLAIMS_TIMEOUT_S),
            attempt_timeout_s=CLAIMS_ATTEMPT_S,
        )
    except ModelError as error:
        tools.log.warn(f"the claims could not be extracted ({error}); nothing was researched")
        tools.trace.event("problem", None, step="claims", error=str(error))
        return fallback_claims(story)
    finally:
        tools.log.stage("claims", time.monotonic() - started)


def _sentence(
    claim: Claim,
    queries: Sequence[str],
    round_no: int,
    target: TargetProfile,
    tools: Tools,
    publisher: Publisher,
    left_open: set[str],
    supported: set[str] | None = None,
) -> None:
    """Research one sentence with ``queries``, judge what is found and publish it.

    Afterwards the sentence is in ``left_open`` if it has no judgement yet.
    """
    sentence = claim.sentence_id
    if not tools.clock.may_start_research():
        tools.trace.event("decision", sentence, judgement="not_verifiable", reason="out of time")
        return
    try:
        started = time.monotonic()
        candidates = tools.research.candidates(claim, target, queries, round_no=round_no)
        tools.log.stage("research", time.monotonic() - started)
        if not tools.judge:
            tools.trace.event(
                "decision",
                sentence,
                judgement="not_verifiable",
                reason="research only: no judge was asked",
            )
            settled = bool(candidates)
        else:
            started = time.monotonic()
            verdict, candidate = _judge(claim, target, candidates, tools, round_no)
            tools.log.stage("judgement", time.monotonic() - started)
            tools.trace.event(
                "decision",
                sentence,
                judgement=verdict.judgement.value,
                mechanism=verdict.mechanism,
                reason=verdict.reason,
                url=candidate.evidence.url if candidate else None,
            )
            if candidate is not None:
                if verdict.claim is not None:
                    # The entry states the fact that was judged (brief 2.2, item 8).
                    publisher.set_claims({sentence: verdict.claim})
                publisher.publish(
                    sentence,
                    verdict.judgement,
                    candidate,
                    Basis(verdict.mechanism, verdict.claimed, verdict.found),
                )
            settled = candidate is not None
            if supported is not None and settled:
                is_support = verdict.judgement is Judgement.SUPPORTED
                (supported.add if is_support else supported.discard)(sentence)
        (left_open.discard if settled else left_open.add)(sentence)
    except Exception as error:  # noqa: BLE001 - one sentence must never fail the run (I2)
        tools.log.warn(f"{sentence} stays not_verifiable: {type(error).__name__}: {error}")
        tools.trace.event("problem", sentence, error=f"{type(error).__name__}: {error}")


def _judge(
    claim: Claim,
    target: TargetProfile,
    candidates: Sequence[Candidate],
    tools: Tools,
    round_no: int = 1,
) -> tuple[Verdict, Candidate | None]:
    """Judge the candidates of a sentence and decide between them (stages S7 and S8).

    Every candidate up to the limit is judged, also after one has settled the claim:
    the entry cites the quote that is the likeliest to count, and a second source may
    agree with the first or overrule it. The judgement is the one with the highest
    expected value (``redflag.decision``); it is none when nothing is to be gained.
    """
    last = NO_EVIDENCE
    judged: list[tuple[Verdict, Candidate, Signal]] = []
    #: Which of the judged candidates speak to which fact of the sentence, by its number.
    by_fact: dict[int, list[int]] = {}
    #: The label of the call that judged each of them.
    labels: list[str] = []
    part = "" if round_no == 1 else f"{round_no}."
    # The passages of first looks as before; those of second looks besides them, so
    # that they take no place from a page that was read.
    firsts = [candidate for candidate in candidates if not candidate.again]
    seconds = [candidate for candidate in candidates if candidate.again]
    chosen = [*firsts[: tools.judged_at_most], *seconds[: tools.judged_again]]
    for index, candidate in enumerate(chosen, start=1):
        try:
            verdict, answer = ask_judge(
                claim,
                target,
                url=candidate.evidence.url,
                quote=candidate.evidence.quote,
                page_text=candidate.page.text,
                speaker=candidate.speaker,
                reported_supports=tools.reported_supports,
                strict_limits=tools.strict_limits,
                pitch=yardstick_for(claim, tools.story, on=tools.pitch_context),
                models=tools.models,
                label=f"judge:{claim.sentence_id}:{part}{index}",
                timeout_s=tools.clock.budget(JUDGE_TIMEOUT_S),
                attempt_timeout_s=JUDGE_ATTEMPT_S,
                tier=tools.research.policy.counted_tier(candidate.final_url),
                published=candidate.published,
            )
        except ModelError as error:
            tools.trace.event("problem", claim.sentence_id, step="judge", error=str(error))
            continue
        signal = marked(verdict.signal, tools.research.policy, candidate.final_url)
        if signal is not None and not signal.fact_in_quote and verdict.deciding:
            # The name, the term or the figure that the judgement rests on belongs into
            # the quote; the judge may have read it beside it (E-30, E-31). Before the
            # decision, which weighs a quote by whether it holds that fact (E-33).
            wider = tools.research.holding(candidate, verdict.deciding, claim.sentence_id)
            if wider is not candidate:
                candidate = wider
                signal = dataclasses.replace(
                    signal,
                    fact_in_quote=True,
                    names_subject=signal.names_subject or verdict.mechanism == "superlative",
                )
        tools.trace.event(
            "judgement",
            claim.sentence_id,
            url=candidate.evidence.url,
            answers=dict(answer),
            speaker=candidate.speaker,
            result=verdict.judgement.value,
            mechanism=verdict.mechanism,
            reason=verdict.reason,
            signal=None if signal is None else _as_trace(signal),
        )
        last = verdict
        if signal is not None:
            by_fact.setdefault(claim.fact_number(answer.get("fact")), []).append(len(judged))
            judged.append((verdict, candidate, signal))
            labels.append(f"judge:{claim.sentence_id}:{part}{index}")
    if not judged:
        return last, None
    # One decision for each fact of the sentence that a candidate speaks to.
    choices: dict[int, Choice] = {}
    for number, places in sorted(by_fact.items()):
        signals = [judged[place][2] for place in places]
        choice = choose(signals, tools.points, tools.weights)
        if (
            tools.second_judgement
            and choice.index is not None
            and borderline(signals, choice.index, tools.weights)
        ):
            place = places[choice.index]
            verdict, candidate, signal = judged[place]
            if not _holds_alone(claim, target, verdict, candidate, tools, labels[place]):
                # The judge does not read the same from the quote alone: one doubt more.
                doubted = dataclasses.replace(signal, doubts=signal.doubts + 1)
                judged[place] = (verdict, candidate, doubted)
                signals = [judged[place][2] for place in places]
                choice = choose(signals, tools.points, tools.weights)
        if choice.index is not None:
            choice = dataclasses.replace(choice, index=places[choice.index])
        choices[number] = choice
        tools.trace.event(
            "policy",
            claim.sentence_id,
            fact=number,
            judgement=choice.judgement.value,
            p=round(choice.p, 4),
            q=round(choice.q, 4),
            value=round(choice.value, 4),
            candidates=len(places),
            cited=None if choice.index is None else judged[choice.index][1].evidence.url,
            reason=choice.reason,
        )
    reported = choose_among_facts(
        choices, {number: claim.fact(number).boldness for number in choices}
    )
    if reported is None:
        reasons = "; ".join(choice.reason for choice in choices.values())
        return Verdict(Judgement.NOT_VERIFIABLE, "none", f"nothing to gain: {reasons}"), None
    cited = choices[reported].index
    assert cited is not None  # a fact with a judgement cites a candidate
    verdict, candidate, _ = judged[cited]
    if reported != 1:
        verdict = dataclasses.replace(verdict, claim=claim.fact(reported).text)
    return verdict, candidate


def _holds_alone(
    claim: Claim,
    target: TargetProfile,
    first: Verdict,
    candidate: Candidate,
    tools: Tools,
    label: str,
) -> bool:
    """Judge a candidate a second time, shown differently: the quote without the lines
    around it. True when the judge comes to the same judgement by the same mechanism;
    also when it cannot be asked, which says nothing against the first judgement.

    A judgement that needs the context to hold rests on words the entry does not quote.
    """
    quote = candidate.evidence.quote
    if not any(context_of(candidate.page.text, quote)):
        # The quote is its whole paragraph: the judge has seen it alone already.
        return True
    try:
        second, answer = ask_judge(
            claim,
            target,
            url=candidate.evidence.url,
            quote=quote,
            page_text=quote,
            speaker=candidate.speaker,
            models=tools.models,
            label=f"{label}:alone",
            timeout_s=tools.clock.budget(JUDGE_TIMEOUT_S),
            attempt_timeout_s=JUDGE_ATTEMPT_S,
            tier=tools.research.policy.counted_tier(candidate.final_url),
            strict_limits=tools.strict_limits,
        )
    except ModelError as error:
        tools.trace.event("problem", claim.sentence_id, step="judge again", error=str(error))
        return True
    agrees = (second.judgement, second.mechanism) == (first.judgement, first.mechanism)
    tools.trace.event(
        "judgement",
        claim.sentence_id,
        url=candidate.evidence.url,
        answers=dict(answer),
        speaker=candidate.speaker,
        result=second.judgement.value,
        mechanism=second.mechanism,
        reason=second.reason,
        second=True,
        agrees=agrees,
    )
    return agrees


def marked(signal: Signal | None, policy: SourcePolicy, url: str) -> Signal | None:
    """``signal`` with the mark of an estimate aggregator's page, if ``url`` is one.

    The page is weighed as its counted tier says while such pages may be cited (Q-026);
    the mark makes it the last choice among the candidates of its stance (E-13).
    """
    if signal is None or policy.tier(url) < ESTIMATES_TIER:
        return signal
    return dataclasses.replace(signal, estimate=True)


def _as_trace(signal: Signal) -> dict[str, object]:
    return {
        "stance": signal.stance.value,
        "mechanism": signal.mechanism,
        "tier": signal.tier,
        "independent": signal.independent,
        "fact_in_quote": signal.fact_in_quote,
        "prose": signal.prose,
        "names_subject": signal.names_subject,
        "ratio": None if signal.ratio is None else round(signal.ratio, 4),
        "by_limit": signal.by_limit,
        "doubts": signal.doubts,
        "period_end": None if signal.period_end is None else signal.period_end.isoformat(),
        "period_stated": signal.period_stated,
        "understates": signal.understates,
        "estimate": signal.estimate,
    }


def _in_parallel(tasks: Sequence[Callable[[], None]], workers: int, clock: RunClock) -> None:
    """Run ``tasks`` on a few threads. Returns when all are done or the run must finalise.

    The threads are daemons: one that hangs in a call that will not return cannot hold
    up the end of the run, and the watchdog can still end the process.
    """
    if not tasks:
        return
    waiting = deque(tasks)
    lock = threading.Lock()
    all_done = threading.Event()
    unfinished = len(tasks)

    def work() -> None:
        nonlocal unfinished
        while True:
            with lock:
                if not waiting:
                    return
                task = waiting.popleft()
            try:
                task()
            finally:
                with lock:
                    unfinished -= 1
                    if unfinished == 0:
                        all_done.set()

    for number in range(min(workers, len(tasks))):
        threading.Thread(target=work, name=f"redflag-worker-{number}", daemon=True).start()
    while not all_done.wait(0.02):
        if clock.must_finalise():
            return
