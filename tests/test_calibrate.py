"""Calibration of the decision's estimates on an evaluation run (feature F-093).

The run directory here is made up: scores as an evaluation writes them and traces with
the ``policy`` events of the pipeline. What is tested is the arithmetic and that the
script writes its page and its plot.
"""

from __future__ import annotations

import json
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

import pytest

from redflag.calibrate import Point, as_markdown, as_svg, calibrate, points_of, reliability
from tests.conftest import REPO_ROOT

SCRIPT = REPO_ROOT / "scripts" / "calibrate.py"


def item(sentence: str, label: str, judgement: str, points: int) -> dict[str, Any]:
    return {"sentence_id": sentence, "label": label, "judgement": judgement, "points": points}


def policy(sentence: str, p: float, q: float, value: float = 1.0, **more: Any) -> dict[str, Any]:
    return {"kind": "policy", "sentence": sentence, "p": p, "q": q, "value": value, **more}


def a_run(tmp_path: Path, events: list[dict[str, Any]] | None = None) -> Path:
    run_dir = tmp_path / "20261127-dev-made-up"
    story = run_dir / "stories" / "dev-01"
    story.mkdir(parents=True)
    items = [
        item("S1", "red_flag", "contradicted", 3),
        item("S2", "red_flag", "contradicted", 0),  # right, and the quote did not count
        item("S3", "true_claim", "supported", 1),
        item("S4", "true_claim", "contradicted", -2),
        item("S5", "red_flag", "not_verifiable", 0),
        item("S6", "none", "supported", 0),  # no key item
        item("S7", "red_flag", "not_verifiable", 0),  # never decided: no candidate
    ]
    (run_dir / "scores.json").write_text(json.dumps({"stories": {"dev-01": {"items": items}}}))
    if events is None:
        events = [
            {"kind": "decision", "sentence": "S1", "judgement": "contradicted"},
            policy("S1", 0.95, 0.9),
            policy("S2", 0.9, 0.3),
            policy("S3", 0.05, 0.85),
            policy("S4", 0.7, 0.9),
            policy("S5", 0.5, 0.0, value=0.0),
            policy("S6", 0.1, 0.9),
        ]
    lines = [json.dumps(event) for event in events]
    (story / "trace.jsonl").write_text("\n".join([*lines, "not json", ""]))
    return run_dir


def test_p_is_set_against_the_label_and_q_against_whether_the_quote_counted(
    tmp_path: Path,
) -> None:
    p_points, q_points = points_of(a_run(tmp_path))
    assert [(point.sentence, point.estimate, point.came_true) for point in p_points] == [
        ("S1", 0.95, True),
        ("S2", 0.9, True),
        ("S3", 0.05, False),
        ("S4", 0.7, False),
        ("S5", 0.5, True),
    ], "every key item the policy decided, and nothing else"
    assert [(point.sentence, point.estimate, point.came_true) for point in q_points] == [
        ("S1", 0.9, True),
        ("S2", 0.3, False),
        ("S3", 0.85, True),
    ], "only a right judgement says whether its quote counted"
    assert {point.story for point in p_points} == {"dev-01"}


def test_of_several_facts_of_a_sentence_the_decision_that_is_worth_most_counts(
    tmp_path: Path,
) -> None:
    events = [
        policy("S1", 0.2, 0.8, value=0.4, fact=1),
        policy("S1", 0.9, 0.7, value=1.6, fact=2),
        policy("S1", 0.5, 0.1, value=0.0, fact=3),
        {"kind": "policy", "sentence": "S2", "p": "high", "q": 0.5},  # not a number: left out
    ]
    p_points, q_points = points_of(a_run(tmp_path, events))
    assert [(point.sentence, point.estimate) for point in p_points] == [("S1", 0.9)]
    assert [(point.sentence, point.estimate) for point in q_points] == [("S1", 0.7)]


def test_the_reliability_table_bins_the_estimates_and_counts_what_came_true() -> None:
    points = [
        Point(0.05, False, "s", "S1"),
        Point(0.15, False, "s", "S2"),
        Point(0.15, True, "s", "S3"),
        Point(0.9, True, "s", "S4"),
        Point(1.0, True, "s", "S5"),
        Point(0.2, False, "s", "S6"),  # an edge belongs to the bin above it
    ]
    table = reliability("p", points)
    assert [each.count for each in table.bins] == [3, 1, 0, 0, 2]
    lowest, second, empty, _, highest = table.bins
    assert (lowest.low, lowest.high) == (0.0, 0.2)
    assert lowest.mean_estimate == pytest.approx(0.35 / 3)
    assert lowest.observed == pytest.approx(1 / 3)
    assert second.observed == 0 and empty.observed is None and empty.mean_estimate is None
    assert highest.count == 2 and highest.observed == 1, "an estimate of 1 is in the last bin"
    brier = (0.05**2 + 0.15**2 + 0.85**2 + 0.1**2 + 0 + 0.2**2) / 6
    assert table.brier == pytest.approx(brier)
    gap = (abs(0.35 / 3 - 1 / 3) * 3 + 0.2 * 1 + abs(0.95 - 1) * 2) / 6
    assert table.gap == pytest.approx(gap)


def test_perfect_estimates_score_zero_and_a_coin_a_quarter() -> None:
    sure = [Point(1.0, True, "s", "a"), Point(0.0, False, "s", "b")]
    assert reliability("p", sure).brier == 0 and reliability("p", sure).gap == 0
    coin = [Point(0.5, True, "s", "a"), Point(0.5, False, "s", "b")]
    assert reliability("p", coin).brier == pytest.approx(0.25)
    assert reliability("p", coin).gap == 0, "half of what a coin calls comes true"
    nothing = reliability("p", [])
    assert nothing.brier is None and nothing.gap is None and len(nothing.bins) == 5


def test_the_page_and_the_plot_show_both_estimates(tmp_path: Path) -> None:
    p, q = calibrate(a_run(tmp_path))
    page = as_markdown("made-up", p, q)
    assert "# Calibration of the decision on run `made-up`" in page
    assert "## p: the sentence is a red flag" in page and "## q: the quote is accepted" in page
    assert "5 key items." in page and "3 key items." in page
    assert "| 80% to 100% | 2 | 92% | 100% |" in page
    assert "| 40% to 60% | 1 | 50% | 100% |" in page
    plot = as_svg("made-up <run>", p, q)
    root = ET.fromstring(plot)  # well-formed, whatever the run is called
    circles = [node for node in root.iter() if node.tag.endswith("circle")]
    assert len(circles) == sum(each.count > 0 for each in (*p.bins, *q.bins))
    assert "http://" not in plot.replace("http://www.w3.org/2000/svg", ""), "nothing is loaded"


def script(*arguments: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *arguments],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def test_the_script_writes_the_page_into_the_run_and_the_plot_where_it_is_told(
    tmp_path: Path,
) -> None:
    run_dir = a_run(tmp_path)
    plot = tmp_path / "docs" / "calibration.svg"
    result = script(str(run_dir), "--plot", str(plot))
    assert result.returncode == 0, result.stderr
    page = (run_dir / "calibration.md").read_text(encoding="utf-8")
    assert page == result.stdout and "20261127-dev-made-up" in page
    assert plot.read_text(encoding="utf-8").startswith("<svg ")


def test_the_script_says_when_a_run_has_nothing_to_calibrate(tmp_path: Path) -> None:
    old = a_run(tmp_path, events=[{"kind": "decision", "sentence": "S1"}])
    result = script(str(old))
    assert result.returncode == 1
    assert "older than milestone D5" in result.stderr
    assert not (old / "calibration.md").exists()
    assert script(str(tmp_path / "nowhere")).returncode == 2
    assert script().returncode == 2
    assert script(str(old), "--plot").returncode == 2
