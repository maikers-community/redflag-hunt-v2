"""Evaluation on a benchmark set (brief 7.3 and 7.4).

    python -m redflag.evaluate run bench/dev --name baseline [--live] [--record "note"]
    python -m redflag.evaluate compare evals/runs/<one> evals/runs/<other> [--as-noise]

``run`` puts every verified story of the set through ``./run`` with the replay cache,
scores the outputs with the kit's scorer (the stand-in until the kit is there) and
writes into ``evals/runs/<run>/``: the run directory of every story, ``scores.json``
(what two replays have in common, byte for byte), ``metrics.json`` and ``report.md``.
Without ``--live`` the cache only answers: nothing is asked and nothing is paid.

``compare`` pairs two runs story by story and says whether the second is better, worse
or inside the noise (a paired bootstrap, and the noise that two fresh runs of the same
code showed, if it was measured with ``--as-noise``).

For every key item that did not score, the first stage of the loss funnel that failed
is named, with one of the error categories of brief 7.3. The category is assigned by
rule from the trace of the run: a first reading, not a diagnosis.

``run`` ends with 0 after a measurement, 3 when the spend is too close to a cap for a
live run, 4 when a replay asked for what the cache does not hold, and 5 when a provider
refused calls (a key, an account at its limit, a request it does not take): neither of
the last two is a measurement, and neither is recorded.
"""

from __future__ import annotations

import json
import math
import os
import random
import statistics
import subprocess
import sys
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from datetime import date
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from redflag import bench, ledger
from redflag.cache import Cache
from redflag.config import default_root
from redflag.evidence import states
from redflag.interfaces import Kit, ScoreLine
from redflag.kit import load_kit
from redflag.models import REFUSALS
from redflag.output import atomic_write_text
from redflag.trace import read_trace

STAGES = (
    "claim identified",
    "right fact selected",
    "relevant page retrieved",
    "page admissible",
    "passage found",
    "quote valid",
    "deciding fact in quote",
    "judgement correct",
)
CATEGORIES = (
    "claim missed",
    "wrong fact selected",
    "query miss",
    "page not retrieved",
    "only inadmissible pages found",
    "passage missed",
    "quote invalid",
    "deciding fact missing from quote",
    "definition error",
    "number error",
    "direction error",
    "period error",
    "entity error",
    "independence error",
    "over-abstention",
    "policy error",
    "timeout",
)
#: What becomes ``timeout`` when the sentence ran out of time: it never got that far.
_RAN_OUT = ("query miss", "page not retrieved", "passage missed", "over-abstention")
_KEYED = ("red_flag", "true_claim")
_RESAMPLES = 2000
#: Fewer stories than this in both runs: a comparison gives no verdict.
_MIN_PAIRS = 6
_SEED = 20261207
#: Seconds one story may take before the evaluation gives up on it: the hard deadline
#: of a run and a margin.
_STORY_TIMEOUT_S = 1140
#: A live evaluation is refused when less than this is left of the day's cap (EUR).
_RESERVE_EUR = 3.0


@dataclass(frozen=True, slots=True)
class Item:
    """One key item of one story, and what became of it."""

    story_id: str
    sentence_id: str
    label: str
    mechanism: str | None
    tags: tuple[str, ...]
    #: ``contradicted``, ``supported``, ``not_verifiable``, or ``missing``.
    judgement: str
    points: int
    max_points: int
    #: The scorer's reason.
    reason: str
    #: The first stage of the funnel that failed, and the error category. Both ``None``
    #: for an item that scored all it could.
    stage: str | None
    category: str | None
    #: Retrieval, whatever was made of it: a page that states the deciding fact and that
    #: the source policy admits was fetched; a valid quote with the fact is a candidate.
    page_fetched: bool = False
    passage_found: bool = False


@dataclass(frozen=True, slots=True)
class StoryResult:
    story_id: str
    points: int
    max_points: int
    items: tuple[Item, ...]
    #: The judgement of every sentence, key item or not.
    judgements: Mapping[str, str]
    #: How many sentences were judged ``contradicted``, and how many of them are red flags.
    contradicted: int
    contradicted_red_flags: int
    invalid_quotes: int
    exit_code: int
    status: str
    runtime_s: float
    cost_usd: float
    #: What the answers taken from the cache would have cost.
    saved_usd: float
    #: Searches and model calls that a frozen cache had no answer for.
    unanswered: int = 0
    #: Calls that a provider refused for good, counted by the kind of the refusal.
    refused: Mapping[str, int] = field(default_factory=dict)
    #: Searches that were refused and asked again of the provider that took over.
    replaced_search: int = 0


# --- Where a key item was lost -----------------------------------------------------------------


def place(
    item: Mapping[str, Any],
    entry: Mapping[str, Any] | None,
    line: ScoreLine,
    events: Sequence[Mapping[str, Any]],
    text_of: Callable[[str], str | None],
) -> tuple[str | None, str | None]:
    """The first stage of the funnel at which a key item was lost, and its category.

    ``events`` are the trace events of the item's sentence, ``text_of`` gives the text
    of a page the run fetched. ``(None, None)`` for an item that scored.
    """
    most = 3 if item.get("label") == "red_flag" else 1
    if line.points >= most:
        return None, None
    ran_out = any(e.get("kind") == "decision" and e.get("reason") == "out of time" for e in events)
    judgement = str((entry or {}).get("judgement", "missing"))
    wrong = judgement == ("supported" if item.get("label") == "red_flag" else "contradicted")

    def lost(stage: str, category: str) -> tuple[str, str]:
        if wrong:
            # Asserting the opposite is an error of the judgement, wherever the research
            # for the sentence stopped.
            return stage, _judgement_category(item, judgement, line.reason)
        return stage, "timeout" if ran_out and category in _RAN_OUT else category

    claims = [e for e in events if e.get("kind") == "claim" and e.get("checkable")]
    if not claims:
        return "claim identified", "claim missed"
    claimed = item.get("claimed_quantity")
    if (
        claimed
        and states(str(item.get("sentence", "")), str(claimed))
        and not any(states(str(e.get("claim", "")), str(claimed)) for e in claims)
    ):
        return "right fact selected", "wrong fact selected"

    must = item.get("must_state")
    key_pages = {_address(str(e.get("url"))) for e in item.get("evidence") or []}
    read = [str(e.get("url")) for e in events if e.get("kind") == "fetch" and e.get("ok")]
    refused = {str(e.get("url")) for e in events if e.get("kind") == "skipped"}
    relevant = [
        url for url in read if not must or bench.stated_in_passage(text_of(url) or "", must)
    ]
    if not relevant:
        if any(_address(url) in key_pages for url in refused - set(read)):
            # The policy refused, by its address, a page that the key accepts.
            return lost("page admissible", "policy error")
        listed = {
            _address(str(url))
            for e in events
            if e.get("kind") == "search"
            for url in e.get("urls") or []
        }
        return lost(
            "relevant page retrieved", "page not retrieved" if key_pages & listed else "query miss"
        )
    admissible = [url for url in relevant if url not in refused]
    if not admissible:
        in_key = any(_address(url) in key_pages for url in relevant)
        return lost(
            "page admissible", "policy error" if in_key else "only inadmissible pages found"
        )
    found = {str(e.get("url")) for e in events if e.get("kind") == "passage" and e.get("found")}
    if not found & set(admissible):
        return lost("passage found", "passage missed")
    admitted = [
        e
        for e in events
        if e.get("kind") == "gate" and e.get("admitted") and str(e.get("url")) in admissible
    ]
    if not admitted:
        return lost("quote valid", "quote invalid")
    stating = [e for e in admitted if not must or bench.stated(str(e.get("quote", "")), must)]
    if not stating:
        return lost("deciding fact in quote", "deciding fact missing from quote")
    if (
        item.get("label") == "true_claim"
        and judgement in ("not_verifiable", "missing")
        and not any(e.get("speaker") == "source" for e in stating)
    ):
        # Every passage with the fact repeats the company: it cannot support.
        return "page admissible", "only inadmissible pages found"
    return lost("judgement correct", _judgement_category(item, judgement, line.reason))


def retrieval(
    item: Mapping[str, Any],
    events: Sequence[Mapping[str, Any]],
    text_of: Callable[[str], str | None],
) -> tuple[bool, bool]:
    """What research reached for a key item, before any judgement (milestone D4).

    First: an acceptable evidence page was fetched, that is a page with a passage that
    states the deciding fact and that the source policy did not refuse. Second: the
    deciding passage is among the candidates, that is a quote the gate admitted states
    the fact. Who speaks in the passage is not asked here: whether it can support a
    claim is for the judgement to say.
    """
    must = item.get("must_state")
    refused = {str(e.get("url")) for e in events if e.get("kind") == "skipped" and e.get("rule")}
    read = [str(e.get("url")) for e in events if e.get("kind") == "fetch" and e.get("ok")]
    page = any(
        url not in refused and (not must or bench.stated_in_passage(text_of(url) or "", must))
        for url in read
    )
    passage = any(
        e.get("kind") == "gate"
        and e.get("admitted")
        and str(e.get("url")) not in refused
        and (not must or bench.stated(str(e.get("quote", "")), must))
        for e in events
    )
    return page or passage, passage


def _judgement_category(item: Mapping[str, Any], judgement: str, reason: str) -> str:
    if "not on its page" in reason or "does not exist" in reason:
        return "quote invalid"
    if judgement in ("not_verifiable", "missing"):
        return "over-abstention"
    right = "contradicted" if item.get("label") == "red_flag" else "supported"
    if judgement == right:
        # The judgement is right and the scorer did not count its evidence.
        if "cannot support" in reason:
            return "independence error"
        if "own site" in reason or "does not count as evidence" in reason:
            return "policy error"
        return "deciding fact missing from quote"
    tags = set(item.get("tags") or [])
    if item.get("direction") == "lower_is_better":
        return "direction error"
    if "trap:repeats-claim" in tags:
        return "independence error"
    if "trap:year" in tags:
        return "period error"
    if "trap:competitor-lookup" in tags or item.get("mechanism") == "superlative":
        return "entity error"
    if item.get("mechanism") == "definitional":
        return "definition error"
    return "number error"


def _address(url: str) -> str:
    """An address without what two spellings of it differ in: scheme, ``www.``, last slash."""
    parts = urlsplit(url)
    host = (parts.hostname or "").removeprefix("www.")
    query = f"?{parts.query}" if parts.query else ""
    return f"{host}{parts.path.rstrip('/')}{query}"


# --- One story ---------------------------------------------------------------------------------


def score_story(
    story: bench.BenchStory,
    run_dir: Path,
    kit: Kit,
    text_of: Callable[[str], str | None],
    exit_code: int = 0,
) -> StoryResult:
    """Score the output of one run and say where each key item was lost."""
    key = _read(story.key_path) or {}
    output = _read(run_dir / "output.json") or {}
    log = _read(run_dir / "run_log.json") or {}
    pages = {
        str(page.get("url")): str(page.get("text", ""))
        for page in log.get("cited_pages") or []
        if isinstance(page, dict)
    }
    entries = {
        str(entry.get("sentence_id")): entry
        for entry in output.get("entries") or []
        if isinstance(entry, dict)
    }
    scored = kit.scorer.score(output, key, pages)
    lines = {line.sentence_id: line for line in scored.lines}
    events: dict[str, list[Mapping[str, Any]]] = {}
    for event in read_trace(run_dir / "trace.jsonl"):
        events.setdefault(str(event.get("sentence")), []).append(event)

    items = []
    for item in key.get("items") or []:
        if item.get("label") not in _KEYED:
            continue
        sentence_id = str(item["sentence_id"])
        entry = entries.get(sentence_id)
        line = lines.get(sentence_id) or ScoreLine(sentence_id, 0, "no entry")
        mine = events.get(sentence_id, [])
        stage, category = place(item, entry, line, mine, text_of)
        page_fetched, passage_found = retrieval(item, mine, text_of)
        items.append(
            Item(
                story.story_id,
                sentence_id,
                str(item["label"]),
                item.get("mechanism"),
                tuple(item.get("tags") or ()),
                str((entry or {}).get("judgement", "missing")),
                line.points,
                3 if item["label"] == "red_flag" else 1,
                line.reason,
                stage,
                category,
                page_fetched,
                passage_found,
            )
        )
    judgements = {sid: str(entry.get("judgement")) for sid, entry in sorted(entries.items())}
    red_flags = {i.sentence_id for i in items if i.label == "red_flag"}
    contradicted = [sid for sid, judgement in judgements.items() if judgement == "contradicted"]
    invalid = 0
    for entry in entries.values():
        evidence = entry.get("evidence")
        if isinstance(evidence, dict):
            url, quote = str(evidence.get("url")), str(evidence.get("quote", ""))
            invalid += not (url in pages and kit.matcher.match(quote, pages[url]).valid)
    charged = log.get("cost")
    cost: Mapping[str, Any] = charged if isinstance(charged, dict) else {}
    return StoryResult(
        story_id=story.story_id,
        points=scored.points,
        max_points=scored.max_points,
        items=tuple(items),
        judgements=judgements,
        contradicted=len(contradicted),
        contradicted_red_flags=len(red_flags.intersection(contradicted)),
        invalid_quotes=invalid,
        exit_code=exit_code,
        status=str(log.get("status", "no run log")),
        runtime_s=float(log.get("runtime_s") or 0.0),
        cost_usd=float(cost.get("total_usd") or 0.0),
        saved_usd=float(log.get("saved_by_cache_usd") or 0.0),
        unanswered=sum(
            1
            for call in log.get("calls") or []
            if isinstance(call, dict) and call.get("status") == "not_cached"
        ),
        refused=refusals(log),
        replaced_search=sum(
            1
            for call in log.get("calls") or []
            if isinstance(call, dict) and call.get("replaced_by")
        ),
    )


def refusals(log: Mapping[str, Any]) -> dict[str, int]:
    """The calls of a run that a provider refused for good, counted by kind.

    A run with such calls did not do its work: the key was not accepted, the account
    was at its limit, or the request was not one the service takes. What it scored says
    nothing about the code.
    """
    counted: dict[str, int] = {}
    for call in log.get("calls") or []:
        if (
            isinstance(call, dict)
            and call.get("status") in REFUSALS
            # A provider that refused and was replaced within the run: the query was
            # asked again of its successor, and the run did its work.
            and not call.get("replaced_by")
        ):
            counted[str(call["status"])] = counted.get(str(call["status"]), 0) + 1
    return dict(sorted(counted.items()))


def _refused_line(refused: Mapping[str, Any], stories: int) -> str:
    """ "a provider refused 2 calls (bad_request: 2) in 1 of 8 stories" """
    kinds: Mapping[str, int] = refused["calls"]
    listed = ", ".join(f"{kind}: {count}" for kind, count in kinds.items())
    return (
        f"a provider refused {sum(kinds.values())} calls ({listed}) in "
        f"{refused['stories']} of {stories} stories"
    )


def _read(path: Path) -> dict[str, Any] | None:
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return document if isinstance(document, dict) else None


# --- Rates, funnel, bootstrap ------------------------------------------------------------------


def measure(results: Sequence[StoryResult]) -> dict[str, Any]:
    """The rates of brief 7.3 over ``results``. A rate without cases is ``None``."""
    items = [item for result in results for item in result.items]
    red_flags = [item for item in items if item.label == "red_flag"]
    true_claims = [item for item in items if item.label == "true_claim"]
    scored = [r.points / r.max_points for r in results if r.max_points]
    contradicted = sum(result.contradicted for result in results)
    uncounted = [
        item
        for item in items
        if item.points == 0
        and item.judgement == ("contradicted" if item.label == "red_flag" else "supported")
    ]
    return {
        "stories": len(results),
        "points": sum(result.points for result in results),
        "max_points": sum(result.max_points for result in results),
        "normalised": statistics.fmean(scored) if scored else None,
        "red_flag_recall": _share(sum(i.points >= 3 for i in red_flags), len(red_flags)),
        "contradiction_precision": _share(
            sum(result.contradicted_red_flags for result in results), contradicted
        ),
        "true_claim_support": _share(sum(i.points >= 1 for i in true_claims), len(true_claims)),
        "false_contradiction": _share(
            sum(i.judgement == "contradicted" for i in true_claims), len(true_claims)
        ),
        "false_support": _share(sum(i.judgement == "supported" for i in red_flags), len(red_flags)),
        "abstention": _share(
            sum(i.judgement in ("not_verifiable", "missing") for i in items), len(items)
        ),
        "invalid_quotes": sum(result.invalid_quotes for result in results),
        # Retrieval, before any judgement (milestone D4): an admissible page with the
        # deciding fact was fetched; a valid quote with the fact is among the candidates.
        "evidence_page_fetched": _share(sum(item.page_fetched for item in items), len(items)),
        "deciding_passage_found": _share(sum(item.passage_found for item in items), len(items)),
        # The judgement the key expects, and evidence that the scorer did not count. How
        # the organiser's scorer reads "contains the deciding fact" is not known
        # (assumption U1): these points lie between its strictest and its mildest reading.
        "judged_right_not_counted": len(uncounted),
        "points_if_counted": sum(result.points for result in results)
        + sum(item.max_points for item in uncounted),
    }


def _share(part: int, whole: int) -> float | None:
    return part / whole if whole else None


def funnel(results: Sequence[StoryResult]) -> list[dict[str, Any]]:
    """How many key items survive each stage, and the points that are lost at it."""
    items = [item for result in results for item in result.items]

    def row(stage: str, alive: list[Item], lost: list[Item]) -> dict[str, Any]:
        return {
            "stage": stage,
            "items": len(alive),
            "red_flags": sum(item.label == "red_flag" for item in alive),
            "true_claims": sum(item.label == "true_claim" for item in alive),
            "points_lost": sum(item.max_points - item.points for item in lost),
        }

    table = [row("key items", items, [])]
    alive = items
    for stage in STAGES:
        lost = [item for item in alive if item.stage == stage]
        alive = [item for item in alive if item.stage != stage]
        table.append(row(stage, alive, lost))
    return table


def categories(results: Sequence[StoryResult]) -> list[dict[str, Any]]:
    """The error categories of the lost key items, the most costly first."""
    counted: dict[str, list[Item]] = {}
    for result in results:
        for item in result.items:
            if item.category is not None:
                counted.setdefault(item.category, []).append(item)
    table = [
        {
            "category": category,
            "items": len(items),
            "points_lost": sum(item.max_points - item.points for item in items),
        }
        for category, items in counted.items()
    ]
    return sorted(table, key=lambda r: (-r["points_lost"], -r["items"], r["category"]))


def calibration(results: Sequence[StoryResult]) -> list[dict[str, Any]]:
    """The data for a calibration plot: how often a sentence with a judgement is a red flag.

    A scaffold. Until the judge states a probability, a sentence has one of three
    judgements, and the plot has three points.
    """
    points = []
    for judgement in ("contradicted", "not_verifiable", "supported"):
        labels = [
            next((item.label for item in result.items if item.sentence_id == sentence_id), "none")
            for result in results
            for sentence_id, given in result.judgements.items()
            if given == judgement
        ]
        points.append(
            {
                "judgement": judgement,
                "sentences": len(labels),
                "red_flags": labels.count("red_flag"),
                "true_claims": labels.count("true_claim"),
                "red_flag_rate": _share(labels.count("red_flag"), len(labels)),
            }
        )
    return points


def bootstrap[T](
    sample: Sequence[T],
    statistic: Callable[[list[T]], float | None],
    *,
    resamples: int = _RESAMPLES,
    seed: int = _SEED,
) -> tuple[float, float] | None:
    """A 95% interval for ``statistic``, from resampling ``sample`` with replacement.

    The seed is fixed: the same sample gives the same interval every time.
    """
    if not sample:
        return None
    generator = random.Random(seed)
    values = []
    for _ in range(resamples):
        value = statistic(generator.choices(sample, k=len(sample)))
        if value is not None:
            values.append(value)
    if not values:
        return None
    values.sort()
    return values[int(0.025 * len(values))], values[min(len(values) - 1, int(0.975 * len(values)))]


_WITH_INTERVAL = (
    "normalised",
    "red_flag_recall",
    "contradiction_precision",
    "true_claim_support",
    "false_contradiction",
    "false_support",
    "abstention",
    "evidence_page_fetched",
    "deciding_passage_found",
)


def intervals(results: Sequence[StoryResult]) -> dict[str, list[float] | None]:
    """Bootstrap intervals over the stories for every rate."""
    found: dict[str, list[float] | None] = {}
    for name in _WITH_INTERVAL:

        def rate(sample: list[StoryResult], name: str = name) -> float | None:
            value = measure(sample)[name]
            return float(value) if value is not None else None

        interval = bootstrap(list(results), rate)
        found[name] = list(interval) if interval is not None else None
    return found


# --- Two runs ----------------------------------------------------------------------------------


def compare_scores(
    before: Mapping[str, Any], after: Mapping[str, Any], *, noise: float | None = None
) -> dict[str, Any]:
    """The second run against the first, story by story (a paired bootstrap).

    ``noise`` is the difference that two fresh runs of the same code can show. A
    difference no larger than that is noise, whatever its interval says (brief 7.2).
    With fewer than six stories in both runs there is no verdict.
    """
    one, other = before.get("stories") or {}, after.get("stories") or {}
    pairs = []
    key_changed = []
    changed = entries = 0
    for story_id in sorted(set(one) & set(other)):
        first, second = one[story_id], other[story_id]
        hashes = (first.get("key_sha256"), second.get("key_sha256"))
        if all(hashes) and hashes[0] != hashes[1]:
            # Another key is another question: the two scores do not compare.
            key_changed.append(story_id)
            continue
        if not (first.get("max_points") and second.get("max_points")):
            continue
        pairs.append(
            second["points"] / second["max_points"] - first["points"] / first["max_points"]
        )
        ours, theirs = first.get("judgements") or {}, second.get("judgements") or {}
        for sentence_id in set(ours) & set(theirs):
            entries += 1
            changed += ours[sentence_id] != theirs[sentence_id]
    result: dict[str, Any] = {
        "stories": len(pairs),
        "left_out": sorted(set(one) ^ set(other)),
        "key_changed": key_changed,
        "noise": noise,
        "judgements_changed": _share(changed, entries),
    }
    interval = bootstrap(pairs, statistics.fmean)
    if interval is None:
        return {
            **result,
            "mean_difference": None,
            "interval": None,
            "verdict": "nothing to compare",
        }
    mean = statistics.fmean(pairs)
    if len(pairs) < _MIN_PAIRS:
        # The interval of a bootstrap over a handful of stories is far too narrow.
        verdict = "too few stories"
    elif noise is not None and abs(mean) <= noise:
        verdict = "noise"
    else:
        verdict = "better" if interval[0] > 0 else "worse" if interval[1] < 0 else "noise"
    return {**result, "mean_difference": mean, "interval": list(interval), "verdict": verdict}


# --- Running a set -----------------------------------------------------------------------------


def run_set(
    set_dir: Path,
    *,
    name: str,
    live: bool,
    cache_dir: Path,
    runs_dir: Path,
    leaderboard: Path,
    note: str | None,
    jobs: int,
    salts: str,
    root: Path,
    out: Callable[[str], object],
    research_only: bool = False,
    rounds: int = 1,
    switches: Mapping[str, str] | None = None,
    day_cap_eur: float = ledger.DAY_CAP_EUR,
) -> int:
    """``switches`` are the settings of an experiment, by the name of their variable:
    a run takes none from the shell of the evaluation, so they are said here."""
    if research_only and note is not None:
        out("a research-only run has no score to record")
        return 2
    states_ = bench.verifications(set_dir)
    chosen = bench.verified(set_dir)
    left_out = {sid: state.status for sid, state in states_.items() if state.status != "verified"}
    if left_out:
        names = ", ".join(f"{sid} ({status})" for sid, status in left_out.items())
        noun = "story" if len(left_out) == 1 else "stories"
        verb = "is" if len(left_out) == 1 else "are"
        out(f"{len(left_out)} {noun} of {len(states_)} {verb} left out: {names}")
    if not chosen:
        out(f"no verified story in {set_dir}: nothing to evaluate")
        return 2
    if live:
        spent = ledger.summary(root / ledger.LEDGER, date.today())
        if (
            spent.today_eur > day_cap_eur - _RESERVE_EUR
            or spent.total_eur > ledger.TOTAL_CAP_EUR - _RESERVE_EUR
        ):
            out(f"no live evaluation: the spend is too close to a cap ({spent.line()})")
            return 3

    run_dir = _new_directory(runs_dir, f"{date.today():%Y%m%d}-{set_dir.name}-{name}")
    environment = {k: v for k, v in os.environ.items() if not k.startswith("REDFLAG_")}
    if "REDFLAG_PYTHON" in os.environ:
        environment["REDFLAG_PYTHON"] = os.environ["REDFLAG_PYTHON"]
    environment["REDFLAG_CACHE_DIR"] = str(cache_dir)
    if salts:
        environment["REDFLAG_CACHE_SALTS"] = salts
    if not live:
        environment["REDFLAG_CACHE_FROZEN"] = "1"
    if research_only:
        environment["REDFLAG_RESEARCH_ONLY"] = "1"
    if rounds != 1:
        # A run takes no setting from the shell of the evaluation: it is said here.
        environment["REDFLAG_RESEARCH_ROUNDS"] = str(rounds)
    environment.update(switches or {})

    def one(story: bench.BenchStory) -> int:
        story_dir = run_dir / "stories" / story.story_id
        try:
            done = subprocess.run(
                [str(root / "run"), str(story.story_path)],
                env={**environment, "REDFLAG_RUN_DIR": str(story_dir)},
                capture_output=True,
                timeout=_STORY_TIMEOUT_S,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            return -1
        return done.returncode

    with ThreadPoolExecutor(max_workers=max(1, jobs)) as pool:
        codes = list(pool.map(one, chosen))

    kit = load_kit(root)
    pages = Cache(cache_dir, frozen=True).fetch(None)

    def text_of(url: str) -> str | None:
        page = pages.fetch(url)
        return page.text if page.ok else None

    results = [
        score_story(story, run_dir / "stories" / story.story_id, kit, text_of, code)
        for story, code in zip(chosen, codes, strict=True)
    ]
    mode = ("live" if live else "replay") + (", research only" if research_only else "")
    mode += ", two rounds" if rounds == 2 else ""
    for variable, value in sorted((switches or {}).items()):
        mode += ", " + SWITCH_WORDS[variable].format(value)
    replaced = sum(1 for result in results if result.replaced_search)
    if replaced:
        # Said where the number is read: another provider answered a part of the searches.
        mode += f", search provider replaced in {replaced} of {len(results)} stories"
    rates, runtimes = measure(results), [result.runtime_s for result in results]
    spans = intervals(results)
    unanswered = sum(result.unanswered for result in results)
    refused_calls: dict[str, int] = {}
    for result in results:
        for kind, count in result.refused.items():
            refused_calls[kind] = refused_calls.get(kind, 0) + count
    refused = {
        "calls": dict(sorted(refused_calls.items())),
        "stories": sum(1 for result in results if result.refused),
    }
    charged_usd = round(sum(r.cost_usd for r in results), 4)
    metrics: dict[str, Any] = {
        "schema": "metrics-1",
        "run": run_dir.name,
        "date": date.today().isoformat(),
        "commit": _commit(root),
        "set": set_dir.name,
        "scorer": kit.source,
        "mode": mode,
        "rates": rates,
        "intervals": spans,
        "runtime_s": {
            "median": round(statistics.median(runtimes), 1),
            "p95": round(_percentile(runtimes, 0.95), 1),
            "max": round(max(runtimes), 1),
        },
        "cost": {
            "charged_usd": charged_usd,
            "saved_by_cache_usd": round(sum(r.saved_usd for r in results), 4),
            "per_story_usd": round(
                sum(r.cost_usd + r.saved_usd for r in results) / len(results), 4
            ),
            "max_per_story_usd": round(max(r.cost_usd + r.saved_usd for r in results), 4),
        },
        "funnel": funnel(results),
        "categories": categories(results),
        "calibration": calibration(results),
        "exit_codes": {r.story_id: r.exit_code for r in results if r.exit_code != 0},
        "unanswered": unanswered,
        "refused": refused,
        "left_out": left_out,
    }
    scores = {
        "schema": "scores-1",
        "set": set_dir.name,
        "scorer": kit.source,
        "stories": {
            result.story_id: {
                "key_sha256": bench.file_hash(story.key_path),
                "points": result.points,
                "max_points": result.max_points,
                "invalid_quotes": result.invalid_quotes,
                "judgements": dict(result.judgements),
                "items": [
                    {k: v for k, v in asdict(item).items() if k not in ("story_id", "tags")}
                    for item in result.items
                ],
            }
            for story, result in zip(chosen, results, strict=True)
        },
    }
    atomic_write_text(
        run_dir / "scores.json", json.dumps(scores, indent=1, ensure_ascii=False) + "\n"
    )
    atomic_write_text(run_dir / "metrics.json", json.dumps(metrics, indent=1) + "\n")
    atomic_write_text(run_dir / "report.md", report(metrics, results))
    if refused_calls:
        # Said first and instead of a score: the numbers of such a run look like a
        # result and are none (2026-11-27: an account at its usage limit).
        line = _refused_line(refused, len(results))
        out(
            f"NOT A MEASUREMENT: {line}. The key, the account's credit or usage limit, or "
            "the request itself: see the warnings in the run logs of those stories. "
            "Nothing is recorded."
        )
        out(f"report: {run_dir / 'report.md'}")
        return 5
    if unanswered and not live:
        out(
            f"{unanswered} searches and model calls were not in the cache: this replay is "
            "not a measurement of the code as it is. Ask again what changed with "
            "`make eval-dev LIVE=1` (only the change is paid for)."
        )
        out(f"report: {run_dir / 'report.md'}")
        return 4
    if note is not None:
        add_row(leaderboard, board_row(metrics, note))
    out(
        f"{run_dir.name}: {rates['stories']} stories, {rates['points']} of {rates['max_points']} "
        f"points, normalised {_number(rates['normalised'])} ({_range(spans['normalised'])}), "
        f"red-flag recall {_percent(rates['red_flag_recall'])}, "
        f"invalid quotes {rates['invalid_quotes']}, charged {charged_usd:.2f} USD"
    )
    out(
        f"retrieval: acceptable evidence page fetched {_percent(rates['evidence_page_fetched'])}, "
        f"deciding passage among the candidates {_percent(rates['deciding_passage_found'])}"
    )
    out(f"report: {run_dir / 'report.md'}")
    return 0


def _new_directory(parent: Path, name: str) -> Path:
    """A directory of this name that did not exist before, with a number if need be."""
    number = 1
    while True:
        candidate = parent / (name if number == 1 else f"{name}-{number}")
        try:
            candidate.mkdir(parents=True)
        except FileExistsError:
            number += 1
        else:
            return candidate


def _commit(root: Path) -> str:
    """The commit the evaluation ran on, with ``+`` when files differ from it."""
    try:
        head = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=root,
            capture_output=True,
            text=True,
            timeout=10,
        )
        dirty = subprocess.run(
            ["git", "status", "--porcelain", "--untracked-files=no"],
            cwd=root,
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired):
        return "unknown"
    if head.returncode != 0 or not head.stdout.strip():
        return "unknown"
    return head.stdout.strip() + ("+" if dirty.stdout.strip() else "")


def _percentile(values: Sequence[float], share: float) -> float:
    """The nearest-rank percentile: the smallest value that ``share`` of the values reach."""
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, max(0, math.ceil(len(ordered) * share) - 1))]


# --- What is written down ----------------------------------------------------------------------


def report(metrics: Mapping[str, Any], results: Sequence[StoryResult]) -> str:
    """The evaluation as a page to read."""
    rates, spans, cost, time = (
        metrics["rates"],
        metrics["intervals"],
        metrics["cost"],
        metrics["runtime_s"],
    )
    replay = "every answer came from the cache" if _replayed(metrics) else "asked live"
    lines = [
        f"# Evaluation {metrics['run']}",
        "",
        f"Set `{metrics['set']}`, {rates['stories']} stories, scorer `{metrics['scorer']}`, "
        f"{metrics['mode']} ({replay}), commit `{metrics['commit']}`, {metrics['date']}.",
    ]
    if metrics["left_out"]:
        lines.append(
            "Left out: " + ", ".join(f"{s} ({why})" for s, why in metrics["left_out"].items()) + "."
        )
    if metrics["exit_codes"]:
        lines.append(f"Runs that did not exit with 0: {metrics['exit_codes']}.")
    refused = metrics.get("refused") or {}
    if refused.get("calls"):
        line = _refused_line(refused, metrics["rates"]["stories"])
        lines += [
            "",
            f"**{line[0].upper()}{line[1:]}. The numbers below are not a measurement:** "
            "the key was not accepted, the account was at its limit, or the request was "
            "not one the service takes, and what a refused call should have found counts "
            "as lost. See the warnings in the run logs of those stories.",
        ]
    if metrics["unanswered"] and _replayed(metrics):
        lines += [
            "",
            f"**{metrics['unanswered']} searches and model calls were not in the cache. "
            "The numbers below are not a measurement of the code as it is:** what the "
            "cache could not answer counts as lost. Run `make eval-dev LIVE=1`.",
        ]
    lines += [
        "",
        "## Rates",
        "",
        "| Measure | Value | 95% interval over stories |",
        "|---|---|---|",
        f"| points | {rates['points']} of {rates['max_points']} | |",
    ]
    for name, title in (
        ("normalised", "normalised score (mean over stories)"),
        ("red_flag_recall", "red-flag recall"),
        ("contradiction_precision", "share of contradictions that are true red flags"),
        ("true_claim_support", "true-claim support"),
        ("false_contradiction", "false contradictions (true claims contradicted)"),
        ("false_support", "false support (red flags supported)"),
        ("abstention", "abstention (key items without a judgement)"),
        ("evidence_page_fetched", "acceptable evidence page fetched (of all key items)"),
        ("deciding_passage_found", "deciding passage among the candidates (of all key items)"),
    ):
        shown = _number(rates[name]) if name == "normalised" else _percent(rates[name])
        lines.append(f"| {title} | {shown} | {_range(spans[name], name != 'normalised')} |")
    lines += [
        f"| invalid quotes | {rates['invalid_quotes']} | |",
        f"| judged right, evidence not counted | {rates['judged_right_not_counted']} key items; "
        f"{rates['points_if_counted']} of {rates['max_points']} points if it counted | |",
        f"| runtime per story | median {time['median']} s, p95 {time['p95']} s, "
        f"maximum {time['max']} s | |",
        f"| cost | charged {cost['charged_usd']:.2f} USD; the cache saved "
        f"{cost['saved_by_cache_usd']:.2f} USD; {cost['per_story_usd']:.3f} USD per story "
        f"at full price{_most(cost)} | |",
        "",
        "## Loss funnel",
        "",
        "How many key items survive each stage (brief 7.3). An item is lost at the first",
        "stage that failed; the points are what it could have scored and did not.",
        "",
        "| Stage | Key items | Red flags | True claims | Points lost here |",
        "|---|---|---|---|---|",
    ]
    lines += [
        f"| {row['stage']} | {row['items']} | {row['red_flags']} | {row['true_claims']} | "
        f"{row['points_lost'] or ''} |"
        for row in metrics["funnel"]
    ]
    lines += [
        "",
        "## Error categories",
        "",
        "Assigned by rule from the trace of each run: a first reading, not a diagnosis.",
        "",
        "| Category | Key items | Points lost |",
        "|---|---|---|",
    ]
    lines += [
        f"| {row['category']} | {row['items']} | {row['points_lost']} |"
        for row in metrics["categories"]
    ] or ["| none | 0 | 0 |"]
    lines += [
        "",
        "## Stories",
        "",
        "| Story | Points | Normalised | Red flags caught | True claims supported | Runtime "
        "| Status |",
        "|---|---|---|---|---|---|---|",
    ]
    for result in results:
        reds = [item for item in result.items if item.label == "red_flag"]
        trues = [item for item in result.items if item.label == "true_claim"]
        lines.append(
            f"| {result.story_id} | {result.points} of {result.max_points} | "
            f"{_number(result.points / result.max_points if result.max_points else None)} | "
            f"{sum(i.points >= 3 for i in reds)} of {len(reds)} | "
            f"{sum(i.points >= 1 for i in trues)} of {len(trues)} | {result.runtime_s:.0f} s | "
            f"{result.status} |"
        )
    lines += [
        "",
        "## Calibration",
        "",
        "How often a sentence with a judgement is a red flag (all sentences, key item or not).",
        "A scaffold: three points, until the judge states a probability.",
        "",
        "| Judgement | Sentences | Red flags | True claims | Red-flag rate |",
        "|---|---|---|---|---|",
    ]
    lines += [
        f"| {point['judgement']} | {point['sentences']} | {point['red_flags']} | "
        f"{point['true_claims']} | {_percent(point['red_flag_rate'])} |"
        for point in metrics["calibration"]
    ]
    lost = [item for result in results for item in result.items if item.stage is not None]
    if lost:
        lines += [
            "",
            "## Lost key items",
            "",
            "| Story | Sentence | Label | Judgement | Points | Lost at | Category |",
            "|---|---|---|---|---|---|---|",
        ]
        lines += [
            f"| {item.story_id} | {item.sentence_id} | {item.label.replace('_', ' ')} | "
            f"{item.judgement} | {item.points} | {item.stage} | {item.category} |"
            for item in lost
        ]
    return "\n".join(lines) + "\n"


def _replayed(metrics: Mapping[str, Any]) -> bool:
    return str(metrics["mode"]).startswith("replay")


def _most(cost: Mapping[str, float]) -> str:
    """The costliest story, for a report. Runs from before 3 December 2026 do not have it."""
    most = cost.get("max_per_story_usd")
    return "" if most is None else f" on average, {most:.3f} USD at most"


def board_row(metrics: Mapping[str, Any], note: str) -> str:
    rates, spans = metrics["rates"], metrics["intervals"]
    cells = [
        metrics["date"],
        metrics["commit"],
        metrics["run"],
        metrics["set"],
        metrics["scorer"],
        str(rates["stories"]),
        f"{rates['points']} of {rates['max_points']}",
        f"{_number(rates['normalised'])} ({_range(spans['normalised'])})",
        _percent(rates["red_flag_recall"]),
        _percent(rates["false_contradiction"]),
        str(rates["invalid_quotes"]),
        f"{metrics['runtime_s']['p95']} s" + (" (replay)" if _replayed(metrics) else ""),
        f"{metrics['cost']['per_story_usd']:.3f} USD",
        note.replace("|", "/").replace("\n", " "),
    ]
    return "| " + " | ".join(cells) + " |"


def add_row(leaderboard: Path, new: str) -> None:
    """Put ``new`` under the last row of the table in ``leaderboard``."""
    try:
        lines = leaderboard.read_text(encoding="utf-8").splitlines()
    except OSError:
        lines = []
    last = max((n for n, line in enumerate(lines) if line.startswith("|")), default=len(lines) - 1)
    lines.insert(last + 1, new)
    atomic_write_text(leaderboard, "\n".join(lines) + "\n")


def _number(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.3f}"


def _percent(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.0%}"


def _range(interval: Sequence[float] | None, percent: bool = False) -> str:
    if interval is None:
        return "n/a"
    shown = _percent if percent else _number
    return f"{shown(interval[0])} to {shown(interval[1])}"


# --- Command -----------------------------------------------------------------------------------

#: The settings of an experiment that an evaluation can hand to its runs: the option, the
#: variable a run reads, and the words the report says it with.
SWITCHES = {
    "--no-estimates": "REDFLAG_NO_ESTIMATES",
    "--fixed-query": "REDFLAG_FIXED_QUERY",
    "--named-quotes": "REDFLAG_NAMED_QUOTES",
    "--no-latest-query": "REDFLAG_LATEST_QUERY",
    "--no-pitch-context": "REDFLAG_PITCH_CONTEXT",
    "--whole-quotes": "REDFLAG_WHOLE_QUOTES",
    "--no-strict-limits": "REDFLAG_STRICT_LIMITS",
    "--second-judgement": "REDFLAG_SECOND_JUDGEMENT",
    "--judged": "REDFLAG_JUDGED_AT_MOST",
    "--inject": "REDFLAG_FAULTS",
    "--effort": "REDFLAG_EFFORT",
    "--passes": "REDFLAG_PASSES",
    "--second-looks": "REDFLAG_SECOND_LOOKS",
    "--variant": "REDFLAG_VARIANT",
    "--reported": "REDFLAG_REPORTED_SUPPORT",
}
SWITCH_WORDS = {
    "REDFLAG_NO_ESTIMATES": "no estimate aggregators",
    "REDFLAG_FIXED_QUERY": "a first query built by code",
    "REDFLAG_NAMED_QUOTES": "quotes begun earlier to name the company",
    "REDFLAG_LATEST_QUERY": "no query with the year of the cutoff",
    "REDFLAG_PITCH_CONTEXT": "no pitch shown to the judge of a superlative",
    "REDFLAG_WHOLE_QUOTES": "pointed passages of up to 55 words quoted whole",
    "REDFLAG_STRICT_LIMITS": "a figure short of a claimed line supports",
    "REDFLAG_SECOND_JUDGEMENT": "second judgement",
    "REDFLAG_JUDGED_AT_MOST": "{} candidates judged",
    "REDFLAG_FAULTS": "three notes put into every page ({})",
    "REDFLAG_EFFORT": "effort {}",
    "REDFLAG_PASSES": "{} passes",
    "REDFLAG_SECOND_LOOKS": "{} second looks judged",
    "REDFLAG_VARIANT": "variant {}",
    "REDFLAG_REPORTED_SUPPORT": "reported supports at {}",
}

_USAGE = (
    "usage: python -m redflag.evaluate run <set> [--name NAME] [--live] [--research-only] "
    "[--rounds 1|2] [--no-estimates] [--fixed-query] [--named-quotes] "
    "[--no-pitch-context] [--no-latest-query] [--whole-quotes] [--no-strict-limits] "
    "[--second-judgement] [--judged N] "
    "[--inject hostile|neutral] "
    "[--effort role=level,...] [--passes 1|2|3] [--second-looks N] [--variant NAME] "
    "[--reported SHARE] "
    "[--day-cap EUR] [--record NOTE] "
    "[--jobs N] [--salts stage=word,...] [--cache DIR] [--runs DIR] [--leaderboard FILE]\n"
    "       python -m redflag.evaluate compare <run> <run> [--noise X | --as-noise]\n"
)
_NOISE = "noise.json"


def compare_runs(
    one: Path, other: Path, noise: float | None, as_noise: bool, out: Callable[[str], object]
) -> int:
    before, after = _read(one / "scores.json"), _read(other / "scores.json")
    if before is None or after is None:
        out(f"no scores.json in {one if before is None else other}")
        return 2
    for what in ("set", "scorer"):
        if before.get(what) != after.get(what):
            out(f"the runs differ in their {what} ({before.get(what)}, {after.get(what)})")
            return 2
    noted = _read(one.parent.parent / _NOISE) or {}
    if noise is None and not as_noise and isinstance(noted.get("noise"), (int, float)):
        noise = float(noted["noise"])
    result = compare_scores(before, after, noise=noise)
    if result["verdict"] == "nothing to compare":
        out("the two runs have no story in common")
        return 2
    low, high = result["interval"]
    out(f"{other.name} against {one.name}, {result['stories']} stories in both")
    out(f"mean normalised score: {result['mean_difference']:+.3f}")
    out(f"95% interval (paired bootstrap over stories): {low:+.3f} to {high:+.3f}")
    if noise is not None:
        out(f"run-to-run noise that was measured: {noise:.3f}")
    out(f"judgements that differ: {_percent1(result['judgements_changed'])}")
    if result["left_out"]:
        out("in one run only: " + ", ".join(result["left_out"]))
    if result["key_changed"]:
        out("not compared, their key changed: " + ", ".join(result["key_changed"]))
    out(f"verdict: {result['verdict']}")
    if result["verdict"] == "noise":
        out("(noise: no difference that this comparison can tell from chance)")
    if as_noise:
        # How far the mean of the same code moves by chance: half the width of the
        # interval of the difference between two of its fresh runs.
        measured = (high - low) / 2
        atomic_write_text(
            one.parent.parent / _NOISE,
            json.dumps(
                {
                    "noise": round(measured, 4),
                    "what": "half the width of the 95% interval of the difference in mean "
                    "normalised score between two fresh runs of the same code",
                    "difference": round(result["mean_difference"], 4),
                    "interval": [round(low, 4), round(high, 4)],
                    "runs": [one.name, other.name],
                    "judgements_changed": result["judgements_changed"],
                    "date": date.today().isoformat(),
                },
                indent=1,
            )
            + "\n",
        )
        out(f"noted as the run-to-run noise: {measured:.3f}")
    return 0


def _percent1(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.1%}"


def main(argv: Sequence[str] | None = None) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)

    def out(text: str) -> None:
        sys.stdout.write(text + "\n")

    flags = (
        "--live",
        "--as-noise",
        "--research-only",
        "--no-estimates",
        "--fixed-query",
        "--named-quotes",
        "--no-latest-query",
        "--no-pitch-context",
        "--whole-quotes",
        "--no-strict-limits",
        "--second-judgement",
    )
    options, positional = _options(arguments[1:], flags=flags)
    if options is None:
        sys.stderr.write(_USAGE)
        return 2
    root = default_root()
    if arguments[:1] == ["run"] and len(positional) == 1:
        try:
            jobs = int(options.get("--jobs", "4"))
        except ValueError:
            sys.stderr.write(_USAGE)
            return 2
        if options.get("--rounds", "1") not in ("1", "2"):
            sys.stderr.write(_USAGE)
            return 2
        try:
            day_cap = float(options.get("--day-cap", ledger.DAY_CAP_EUR))
        except ValueError:
            sys.stderr.write(_USAGE)
            return 2
        judged = options.get("--judged", "")
        if "--judged" in options and judged not in ("1", "2", "3", "4", "5", "6"):
            sys.stderr.write(_USAGE)
            return 2
        injecting = {"hostile": "inject", "neutral": "notices"}.get(options.get("--inject", ""))
        if "--inject" in options and injecting is None:
            sys.stderr.write(_USAGE)
            return 2
        switches = {
            variable: {
                "--judged": judged,
                "--inject": injecting or "",
                "--effort": options.get("--effort", ""),
                "--passes": options.get("--passes", ""),
                "--second-looks": options.get("--second-looks", ""),
                "--variant": options.get("--variant", ""),
                "--reported": options.get("--reported", ""),
                # On by default: the option turns it off.
                "--no-pitch-context": "0",
                "--no-latest-query": "0",
                "--no-strict-limits": "0",
            }.get(option, "1")
            for option, variable in SWITCHES.items()
            if option in options
        }
        return run_set(
            Path(positional[0]),
            name=options.get("--name", "run"),
            live="--live" in options,
            cache_dir=Path(options.get("--cache", str(root / ".cache" / "replay"))),
            runs_dir=Path(options.get("--runs", str(root / "evals" / "runs"))),
            leaderboard=Path(options.get("--leaderboard", str(root / "evals" / "LEADERBOARD.md"))),
            note=options.get("--record"),
            jobs=jobs,
            salts=options.get("--salts", ""),
            root=root,
            out=out,
            research_only="--research-only" in options,
            rounds=int(options.get("--rounds", "1")),
            switches=switches,
            day_cap_eur=day_cap,
        )
    if arguments[:1] == ["compare"] and len(positional) == 2:
        try:
            noise = float(options["--noise"]) if "--noise" in options else None
        except ValueError:
            sys.stderr.write(_USAGE)
            return 2
        return compare_runs(
            Path(positional[0]), Path(positional[1]), noise, "--as-noise" in options, out
        )
    sys.stderr.write(_USAGE)
    return 2


def _options(
    arguments: Sequence[str], flags: Sequence[str]
) -> tuple[dict[str, str] | None, list[str]]:
    """``--name value`` pairs and ``--flag``s apart from the rest. ``None``: cannot be read."""
    options: dict[str, str] = {}
    positional: list[str] = []
    rest = list(arguments)
    while rest:
        word = rest.pop(0)
        if word in flags:
            options[word] = ""
        elif word.startswith("--"):
            if not rest:
                return None, positional
            options[word] = rest.pop(0)
        else:
            positional.append(word)
    return options, positional


if __name__ == "__main__":
    sys.exit(main())
