"""Where a run loses its points: each key item at the stage that lost it."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

from redflag import funnel as stages
from redflag.funnel import as_text, funnel, pages_of
from tests.conftest import REPO_ROOT

SCRIPT = REPO_ROOT / "scripts" / "funnel.py"
FACT = "Acme Sensors GmbH employed 140 people on average in 2025."
OTHER = "The register lists Acme Sensors GmbH among the makers of sensors."
PAGE = "https://registry.example/acme"
ELSEWHERE = "https://news.example/acme"


def scored(sentence: str, judgement: str, points: int, best: int) -> dict[str, Any]:
    return {"sentence_id": sentence, "judgement": judgement, "points": points, "max_points": best}


def gate(sentence: str, url: str, quote: str) -> dict[str, Any]:
    return {"kind": "gate", "sentence": sentence, "url": url, "admitted": True, "quote": quote}


def judged(sentence: str, url: str, stance: str | None) -> dict[str, Any]:
    signal = None if stance is None else {"stance": stance}
    return {"kind": "judgement", "sentence": sentence, "url": url, "signal": signal}


def read(sentence: str, url: str) -> dict[str, Any]:
    return {"kind": "passage", "sentence": sentence, "url": url}


def a_run(tmp_path: Path) -> tuple[Path, Path, Path]:
    """A run of one story with a key item lost at every stage, and one that scores."""
    run_dir = tmp_path / "runs" / "20261204-dev-made-up"
    story = run_dir / "stories" / "dev-01" / "r1"
    story.mkdir(parents=True)
    set_dir = tmp_path / "set"
    set_dir.mkdir()
    items = [
        {"sentence_id": s, "label": "red_flag", "mechanism": "numeric", "must_state": ["140"]}
        for s in ("S1", "S2", "S3", "S4", "S5", "S6")
    ]
    items.append({"sentence_id": "S7", "label": "true_claim", "must_state": ["140"]})
    items.append({"sentence_id": "S8", "label": "none"})
    (set_dir / "dev-01.key.json").write_text(json.dumps({"story_id": "dev-01", "items": items}))
    scores = [
        scored("S1", "contradicted", 3, 3),
        scored("S2", "not_verifiable", 0, 3),
        scored("S3", "contradicted", 0, 3),
        scored("S4", "contradicted", 0, 3),
        scored("S5", "supported", -1, 3),
        scored("S6", "contradicted", 0, 3),
        scored("S7", "supported", 1, 1),
        scored("S8", "supported", 0, 0),
    ]
    (run_dir / "scores.json").write_text(json.dumps({"stories": {"dev-01": {"items": scores}}}))
    events = [
        # S2: nothing that was read states the fact.
        read("S2", ELSEWHERE),
        # S3: the page that states it was read, and the quote taken from it does not.
        read("S3", PAGE),
        gate("S3", PAGE, OTHER),
        judged("S3", PAGE, "contradicts"),
        # S4: a quote that counts was a candidate; another one was judged.
        read("S4", PAGE),
        gate("S4", PAGE, FACT),
        gate("S4", ELSEWHERE, OTHER),
        judged("S4", ELSEWHERE, "contradicts"),
        # S5: a quote that counts was judged, as a support.
        gate("S5", PAGE, FACT),
        judged("S5", PAGE, "supports"),
        # S6: a quote that counts was judged as the key expects; the other one is cited.
        gate("S6", PAGE, FACT),
        gate("S6", ELSEWHERE, OTHER),
        judged("S6", PAGE, "contradicts"),
        judged("S6", ELSEWHERE, "contradicts"),
    ]
    lines = [json.dumps(event) for event in events]
    (story / "trace.jsonl").write_text("\n".join([*lines, "not json", ""]))
    cache = tmp_path / "cache"
    (cache / "pages").mkdir(parents=True)
    (cache / "pages" / "a.json").write_text(json.dumps({"url": PAGE, "text": f"Register\n{FACT}"}))
    (cache / "pages" / "b.json").write_text(json.dumps({"url": ELSEWHERE, "text": OTHER}))
    (cache / "pages" / "c.json").write_text("not json")
    return run_dir, set_dir, cache


def test_every_lost_item_is_put_at_the_stage_that_lost_it(tmp_path: Path) -> None:
    run_dir, set_dir, cache = a_run(tmp_path)
    result = funnel(run_dir, set_dir, pages_of(cache))
    assert (result.items, result.full) == (7, 2), "the item without a label is no key item"
    assert {row.sentence: row.stage for row in result.lost} == {
        "S2": stages.NOT_FETCHED,
        "S3": stages.NOT_QUOTED,
        "S4": stages.NOT_JUDGED,
        "S5": stages.JUDGED_OTHERWISE,
        "S6": stages.NOT_CITED,
    }
    assert result.by_stage()[stages.JUDGED_OTHERWISE] == (1, 4), "3 that were to gain, and the -1"
    assert list(result.by_stage()) == [s for s in stages.STAGES if s in result.by_stage()]


def test_without_the_pages_the_first_two_stages_are_one(tmp_path: Path) -> None:
    run_dir, set_dir, _cache = a_run(tmp_path)
    result = funnel(run_dir, set_dir)
    by_sentence = {row.sentence: row.stage for row in result.lost}
    assert by_sentence["S2"] == by_sentence["S3"] == stages.UNKNOWN
    assert by_sentence["S6"] == stages.NOT_CITED
    assert pages_of(None) == {}


def test_the_report_names_each_item_under_its_stage(tmp_path: Path) -> None:
    run_dir, set_dir, cache = a_run(tmp_path)
    text = as_text(funnel(run_dir, set_dir, pages_of(cache)))
    assert text.startswith("20261204-dev-made-up: 2 of 7 key items score in full; 16 points")
    under = text.split(stages.NOT_CITED)[1]
    assert "dev-01 S6  red_flag numeric: contradicted, 0 of 3" in under


def test_a_story_without_a_key_or_a_trace_is_passed_over(tmp_path: Path) -> None:
    run_dir, set_dir, cache = a_run(tmp_path)
    (set_dir / "dev-01.key.json").write_text("not json")
    assert funnel(run_dir, set_dir, pages_of(cache)).items == 0


def test_the_script_prints_the_funnel_of_a_run(tmp_path: Path) -> None:
    run_dir, set_dir, cache = a_run(tmp_path)
    done = subprocess.run(
        [sys.executable, str(SCRIPT), str(run_dir), "--set", str(set_dir), "--cache", str(cache)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    assert stages.NOT_QUOTED in done.stdout and "dev-01 S3" in done.stdout
    without = subprocess.run(
        [sys.executable, str(SCRIPT), str(tmp_path)], capture_output=True, text=True, check=False
    )
    assert without.returncode == 1 and "scores.json" in without.stderr
    usage = subprocess.run(
        [sys.executable, str(SCRIPT)], capture_output=True, text=True, check=False
    )
    assert usage.returncode == 2 and "usage:" in usage.stderr
