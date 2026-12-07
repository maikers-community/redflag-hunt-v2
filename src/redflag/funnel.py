"""Where an evaluation run loses its points, stage by stage.

A key item scores in full, or it is lost at one stage of the pipeline: no page that was
fetched states the deciding fact; a page that was read states it and no quote that
counts came of it; such a quote was a candidate and was not judged; it was judged and
not the way the key expects; or it was judged that way and the entry cites another.
The stage says where to look, which the points alone do not: a search that finds
nothing and a judge that reads a quote wrongly lose the same three points.

It reads what a run wrote (``scores.json``, the traces), the keys of the set and, where
there are any, the texts of the pages in a cache. Standard library and this package
only; it asks nobody.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from redflag.bench import stated, stated_in_passage

#: The stages, in the order of the pipeline. An item is lost at the first that holds.
NOT_FETCHED = "no page fetched for the sentence states the fact"
NOT_QUOTED = "a page that was read states it; no quote that counts came of it"
NOT_JUDGED = "a quote that counts was a candidate and was not judged"
JUDGED_OTHERWISE = "a quote that counts was judged, and not the way the key expects"
NOT_CITED = "a quote that counts was judged as the key expects; the entry cites another"
UNKNOWN = "no quote that counts among the candidates (the pages' texts are not at hand)"
STAGES = (NOT_FETCHED, NOT_QUOTED, UNKNOWN, NOT_JUDGED, JUDGED_OTHERWISE, NOT_CITED)

_WANTED = {"red_flag": ("contradicts", 3), "true_claim": ("supports", 1)}


@dataclass(frozen=True, slots=True)
class Lost:
    """One key item that did not score in full."""

    story: str
    sentence: str
    label: str
    mechanism: str
    judgement: str
    points: int
    best: int
    stage: str


@dataclass(frozen=True, slots=True)
class Funnel:
    run: str
    #: How many key items there are, and how many of them scored in full.
    items: int
    full: int
    lost: tuple[Lost, ...]

    def by_stage(self) -> dict[str, tuple[int, int]]:
        """For each stage that lost something: how many items, and how many points."""
        items: Counter[str] = Counter()
        points: Counter[str] = Counter()
        for row in self.lost:
            items[row.stage] += 1
            points[row.stage] += row.best - row.points
        return {stage: (items[stage], points[stage]) for stage in STAGES if items[stage]}


def pages_of(cache_dir: Path | None) -> dict[str, str]:
    """The texts of the pages in a cache, by address. Empty without a cache."""
    texts: dict[str, str] = {}
    if cache_dir is None:
        return texts
    for path in sorted((cache_dir / "pages").glob("*.json")):
        try:
            page = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(page, dict) and isinstance(page.get("url"), str):
            texts[page["url"]] = str(page.get("text") or "")
    return texts


def funnel(run_dir: Path, set_dir: Path, pages: Mapping[str, str] | None = None) -> Funnel:
    """The key items of ``run_dir`` that did not score in full, each with its stage."""
    pages = pages or {}
    scores = json.loads((run_dir / "scores.json").read_text(encoding="utf-8"))["stories"]
    lost: list[Lost] = []
    items = full = 0
    for story in sorted(scores):
        key = _key(set_dir / f"{story}.key.json")
        trace = _trace(run_dir / "stories" / story)
        for scored in scores[story]["items"]:
            sentence = str(scored["sentence_id"])
            item = key.get(sentence)
            if item is None or item.get("label") not in _WANTED or not item.get("must_state"):
                continue
            stance, best = _WANTED[item["label"]]
            points = int(scored.get("points") or 0)
            items += 1
            if points >= best:
                full += 1
                continue
            events = [event for event in trace if event.get("sentence") == sentence]
            lost.append(
                Lost(
                    story,
                    sentence,
                    str(item["label"]),
                    str(item.get("mechanism") or ""),
                    str(scored.get("judgement") or ""),
                    points,
                    best,
                    _stage(events, item["must_state"], stance, pages),
                )
            )
    return Funnel(run_dir.name, items, full, tuple(lost))


def _stage(
    events: Sequence[Mapping[str, Any]], must_state: object, stance: str, pages: Mapping[str, str]
) -> str:
    counting = {
        event["url"]
        for event in events
        if event.get("kind") == "gate"
        and event.get("admitted")
        and stated(str(event.get("quote") or ""), must_state)
    }
    judged = [e for e in events if e.get("kind") == "judgement" and e.get("url") in counting]
    if any((e.get("signal") or {}).get("stance") == stance for e in judged):
        return NOT_CITED
    if judged:
        return JUDGED_OTHERWISE
    if counting:
        return NOT_JUDGED
    if not pages:
        return UNKNOWN
    read = {e["url"] for e in events if e.get("kind") == "passage"}
    if any(stated_in_passage(pages.get(url, ""), must_state) for url in read):
        return NOT_QUOTED
    return NOT_FETCHED


def _key(path: Path) -> dict[str, dict[str, Any]]:
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {str(item["sentence_id"]): item for item in document.get("items", [])}


def _trace(story_dir: Path) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    for path in sorted(story_dir.rglob("trace.jsonl")):
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if isinstance(event, dict):
                events.append(event)
    return events


def as_text(result: Funnel) -> str:
    """The funnel as a short report: the stages, then the items of each."""
    lost = sum(row.best - row.points for row in result.lost)
    lines = [
        f"{result.run}: {result.full} of {result.items} key items score in full; "
        f"{lost} points are lost on the other {len(result.lost)}",
        "",
    ]
    for stage, (count, points) in result.by_stage().items():
        lines.append(f"{count:3d} items  {points:3d} points  {stage}")
        for row in result.lost:
            if row.stage == stage:
                kind = f"{row.label} {row.mechanism}".strip()
                lines.append(
                    f"       {row.story} {row.sentence}  {kind}: {row.judgement or 'no entry'}, "
                    f"{row.points} of {row.best}"
                )
    return "\n".join(lines) + "\n"
