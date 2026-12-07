"""How good the estimates of p and q are, measured on an evaluation run (brief 6.6).

The decision of a sentence rests on two estimates (``redflag.decision``): p, the
probability that the sentence is a red flag, and q, the probability that the cited
quote is accepted. An evaluation run on dev knows the truth of both for every key item:
its label, and whether the scorer counted the quote of a right judgement. This module
puts the estimates beside the truth: in bins, as the share that came true in each bin
(a reliability table), as one number (the Brier score), and as a picture.

The simplest method that works: nothing is fitted here. The table shows whether the
weights in ``decision.toml`` are too bold or too timid, and they are set by hand from
it, each change measured as an experiment. Standard library only.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

BINS = 5
_RIGHT = {("red_flag", "contradicted"), ("true_claim", "supported")}


@dataclass(frozen=True, slots=True)
class Point:
    """One estimate and what turned out."""

    estimate: float
    came_true: bool
    story: str
    sentence: str


@dataclass(frozen=True, slots=True)
class Bin:
    low: float
    high: float
    count: int
    #: The mean of the estimates in the bin, and the share that came true.
    mean_estimate: float | None
    observed: float | None


@dataclass(frozen=True, slots=True)
class Reliability:
    name: str
    points: tuple[Point, ...]
    bins: tuple[Bin, ...]
    #: The mean squared difference between estimate and outcome. 0 is perfect; an
    #: estimate of one half for everything scores 0.25.
    brier: float | None
    #: The mean distance between estimate and observed share over the bins, weighted
    #: by how many points a bin holds.
    gap: float | None


def reliability(name: str, points: Sequence[Point], bins: int = BINS) -> Reliability:
    """The reliability table of ``points``."""
    table: list[Bin] = []
    gap = 0.0
    for number in range(bins):
        low, high = number / bins, (number + 1) / bins
        inside = [
            point
            for point in points
            if low <= point.estimate < high or (number == bins - 1 and point.estimate == high)
        ]
        if not inside:
            table.append(Bin(low, high, 0, None, None))
            continue
        mean = sum(point.estimate for point in inside) / len(inside)
        observed = sum(point.came_true for point in inside) / len(inside)
        gap += abs(mean - observed) * len(inside)
        table.append(Bin(low, high, len(inside), mean, observed))
    if not points:
        return Reliability(name, (), tuple(table), None, None)
    brier = sum((point.estimate - point.came_true) ** 2 for point in points) / len(points)
    return Reliability(name, tuple(points), tuple(table), brier, gap / len(points))


def points_of(run_dir: Path) -> tuple[list[Point], list[Point]]:
    """The estimates of p and of q of an evaluation run, each with what turned out.

    p: one point for every key item whose sentence the policy decided, with the label of
    the key. q: one point for every key item that was judged right, with whether the
    scorer counted its evidence.
    """
    scores = json.loads((run_dir / "scores.json").read_text(encoding="utf-8"))
    p_points: list[Point] = []
    q_points: list[Point] = []
    for story, scored in sorted(scores.get("stories", {}).items()):
        decided = _decided(run_dir / "stories" / story / "trace.jsonl")
        for item in scored.get("items", []):
            sentence, label = str(item.get("sentence_id")), item.get("label")
            policy = decided.get(sentence)
            if policy is None or label not in ("red_flag", "true_claim"):
                continue
            p_points.append(Point(float(policy["p"]), label == "red_flag", story, sentence))
            if (label, item.get("judgement")) in _RIGHT:
                counted = int(item.get("points", 0)) > 0
                q_points.append(Point(float(policy["q"]), counted, story, sentence))
    return p_points, q_points


def _decided(trace: Path) -> dict[str, dict[str, Any]]:
    """For each sentence the decision of the policy that its entry follows: of several
    facts, the one with a judgement that is worth the most; else the first."""
    decided: dict[str, dict[str, Any]] = {}
    try:
        lines = trace.read_text(encoding="utf-8").splitlines()
    except OSError:
        return decided
    for line in lines:
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if not isinstance(event, dict) or event.get("kind") != "policy":
            continue
        sentence = str(event.get("sentence"))
        if not isinstance(event.get("p"), int | float) or not isinstance(
            event.get("q"), int | float
        ):
            continue
        kept = decided.get(sentence)
        if kept is None or float(event.get("value") or 0) > float(kept.get("value") or 0):
            decided[sentence] = event
    return decided


# --- Written down -----------------------------------------------------------------------------


def _percent(value: float | None) -> str:
    return "-" if value is None else f"{value * 100:.0f}%"


def as_markdown(run: str, p: Reliability, q: Reliability) -> str:
    """The two tables as a page."""
    lines = [
        f"# Calibration of the decision on run `{run}`",
        "",
        "How often what the policy estimated came true (brief 6.6, feature F-093). p is the",
        "estimated probability that a key item is a red flag; q the estimated probability",
        "that the quote of a right judgement is accepted. `docs/POLICY.md` says how both",
        "are estimated. Made by `scripts/calibrate.py`.",
        "",
    ]
    for table, true in ((p, "red flags"), (q, "quotes that counted")):
        lines += [
            f"## {table.name}",
            "",
            f"{len(table.points)} key items. Brier score "
            f"{'-' if table.brier is None else f'{table.brier:.3f}'}; mean gap between estimate "
            f"and outcome {_percent(table.gap)}.",
            "",
            f"| Estimate | Key items | Mean estimate | Share of {true} |",
            "|---|---|---|---|",
        ]
        lines += [
            f"| {_percent(each.low)} to {_percent(each.high)} | {each.count} | "
            f"{_percent(each.mean_estimate)} | {_percent(each.observed)} |"
            for each in table.bins
        ]
        lines.append("")
    return "\n".join(lines)


_SIZE, _MARGIN, _GAP = 260, 44, 60
_INK, _GRID, _MARK = "#111111", "#bbbbbb", "#1a5fb4"


def as_svg(run: str, p: Reliability, q: Reliability) -> str:
    """The reliability plot: one panel for p and one for q, the diagonal is perfect."""
    width = 2 * _SIZE + 2 * _MARGIN + _GAP
    height = _SIZE + 2 * _MARGIN + 18
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
        f'width="{width}" height="{height}" font-family="sans-serif" font-size="12">',
        f'<rect width="{width}" height="{height}" fill="#ffffff"/>',
        f'<text x="{_MARGIN}" y="20" fill="{_INK}" font-size="13">Calibration on {_escape(run)}: '
        "estimate against outcome, one dot per bin, its area the number of key items</text>",
    ]
    for place, table in enumerate((p, q)):
        left, top = _MARGIN + place * (_SIZE + _GAP), _MARGIN
        parts.append(
            f'<rect x="{left}" y="{top}" width="{_SIZE}" height="{_SIZE}" fill="none" '
            f'stroke="{_INK}"/>'
        )
        parts.append(
            f'<line x1="{left}" y1="{top + _SIZE}" x2="{left + _SIZE}" y2="{top}" '
            f'stroke="{_GRID}" stroke-dasharray="4 4"/>'
        )
        for tick in range(BINS + 1):
            share = tick / BINS
            x, y = left + share * _SIZE, top + _SIZE - share * _SIZE
            parts.append(
                f'<text x="{x:.0f}" y="{top + _SIZE + 16}" text-anchor="middle" '
                f'fill="{_INK}">{share:.1f}</text>'
            )
            parts.append(
                f'<text x="{left - 6}" y="{y + 4:.0f}" text-anchor="end" fill="{_INK}">'
                f"{share:.1f}</text>"
            )
        for each in table.bins:
            if each.mean_estimate is None or each.observed is None:
                continue
            x = left + each.mean_estimate * _SIZE
            y = top + _SIZE - each.observed * _SIZE
            radius = 3 + 2 * each.count**0.5
            parts.append(
                f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{radius:.1f}" fill="{_MARK}" '
                f'fill-opacity="0.75"><title>{each.count} key items</title></circle>'
            )
        brier = "-" if table.brier is None else f"{table.brier:.3f}"
        parts.append(
            f'<text x="{left + _SIZE / 2:.0f}" y="{top + _SIZE + 34}" text-anchor="middle" '
            f'fill="{_INK}">{_escape(table.name)} (n={len(table.points)}, Brier {brier})</text>'
        )
    parts.append("</svg>")
    return "\n".join(parts) + "\n"


def _escape(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def calibrate(run_dir: Path) -> tuple[Reliability, Reliability]:
    """Measure the estimates of the run in ``run_dir``."""
    p_points, q_points = points_of(run_dir)
    return (
        reliability("p: the sentence is a red flag", p_points),
        reliability("q: the quote is accepted", q_points),
    )
