"""The run log: cost, runtime and the fetched text of each cited page (challenge rules)."""

from __future__ import annotations

import json
import threading
from pathlib import Path

import pytest

from redflag.runlog import MAX_CALLS, MAX_WARNINGS, RunLog


def make(tmp_path: Path, clock: list[float] | None = None) -> RunLog:
    ticks = clock if clock is not None else [100.0]
    return RunLog(
        path=tmp_path / "run_log.json",
        run_id="20261125T120000Z-1",
        story_path="stories/s.json",
        clock=lambda: ticks[0],
        wall=lambda: 0.0,  # a fixed wall clock keeps the runtime figures exact
    )


def test_a_fresh_log_has_every_field_the_challenge_asks_for(tmp_path: Path) -> None:
    log = make(tmp_path)
    document = log.to_dict()
    assert document["schema"] == "runlog-1"
    assert document["run_id"] == "20261125T120000Z-1"
    assert document["story_path"] == "stories/s.json"
    assert document["status"] == "running"
    assert document["runtime_s"] == 0.0
    assert document["cost"] == {
        "total_usd": 0.0,
        "by_provider": {},
        "eur_per_usd": 1.0,
        "total_eur": 0.0,
    }
    assert document["counts"] == {
        "model_calls": 0,
        "searches": 0,
        "pages_fetched": 0,
        "pages_cited": 0,
    }
    assert document["providers"] == {}
    assert document["cited_pages"] == []
    assert document["calls"] == []
    assert document["stages"] == []
    assert document["warnings"] == []
    assert isinstance(document["started_at"], str) and document["started_at"].endswith("Z")


def test_runtime_follows_the_clock(tmp_path: Path) -> None:
    clock = [100.0]
    log = make(tmp_path, clock)
    clock[0] = 103.25
    assert log.to_dict()["runtime_s"] == 3.25


def test_runtime_counts_time_the_machine_slept(tmp_path: Path) -> None:
    wall = [5000.0]
    log = RunLog(
        path=tmp_path / "run_log.json",
        run_id="r",
        story_path=None,
        clock=lambda: 100.0,  # the monotonic clock stood still
        wall=lambda: wall[0],
    )
    wall[0] += 90.5
    assert log.to_dict()["runtime_s"] == 90.5


def test_write_produces_json_on_disk(tmp_path: Path) -> None:
    log = make(tmp_path)
    log.story_id = "s"
    log.sentences = 3
    log.status = "completed"
    log.warn("something odd")
    log.write()
    on_disk = json.loads((tmp_path / "run_log.json").read_text(encoding="utf-8"))
    assert on_disk == log.to_dict()
    assert on_disk["story_id"] == "s"
    assert on_disk["sentences"] == 3
    assert on_disk["warnings"] == ["something odd"]


def test_repeated_warnings_are_recorded_once(tmp_path: Path) -> None:
    log = make(tmp_path)
    for _ in range(5):
        log.warn("same")
    assert log.to_dict()["warnings"] == ["same"]


def test_warnings_are_capped(tmp_path: Path) -> None:
    log = make(tmp_path)
    for n in range(MAX_WARNINGS + 50):
        log.warn(f"warning {n}")
    warnings = log.to_dict()["warnings"]
    assert isinstance(warnings, list)
    assert len(warnings) == MAX_WARNINGS + 1
    assert "more warnings" in warnings[-1]


def test_unencodable_text_cannot_break_the_log(tmp_path: Path) -> None:
    log = make(tmp_path)
    log.warn("lone surrogate \ud800 here")
    log.write()
    json.loads((tmp_path / "run_log.json").read_text(encoding="utf-8"))


# --- Cost, calls, stages and cited pages (what the challenge asks of a run log) ----------------


def filled(tmp_path: Path) -> RunLog:
    log = RunLog(path=tmp_path / "run_log.json", run_id="r1", story_path="s.json")
    log.providers.update({"models": "anthropic", "search": "serper"})
    log.call(
        "model",
        "anthropic",
        0.008,
        label="judge:S3",
        model="strong",
        input_tokens=1000,
        output_tokens=200,
        latency_s=3.2,
        status="ok",
    )
    log.call(
        "model",
        "anthropic",
        0.0,
        label="judge:S4",
        model="strong",
        input_tokens=0,
        output_tokens=0,
        latency_s=10.0,
        status="timeout",
    )
    log.call(
        "search",
        "serper",
        0.001,
        query="sensor market growth",
        results=6,
        latency_s=0.9,
        status="ok",
    )
    log.fetched()
    log.fetched()
    log.stage("research", 4.0)
    log.stage("research", 1.5)
    log.stage("judgement", 3.25)
    log.cite("https://b.example/2", "https://b.example/2", "sha256:" + "b" * 64, "second page text")
    log.cite("https://a.example/1", "https://a.example/final", "sha256:" + "a" * 64, "first page")
    return log


def test_cost_is_summed_per_provider_in_dollars_and_shown_in_euros(tmp_path: Path) -> None:
    log = filled(tmp_path)
    assert log.cost_usd() == pytest.approx(0.009)
    assert log.to_dict()["cost"] == {
        "total_usd": 0.009,
        "by_provider": {"anthropic": 0.008, "serper": 0.001},
        "eur_per_usd": 1.0,
        "total_eur": 0.009,
    }


def test_every_call_is_listed_with_what_it_cost_and_how_it_ended(tmp_path: Path) -> None:
    document = filled(tmp_path).to_dict()
    calls = document["calls"]
    assert isinstance(calls, list)
    assert [(call["kind"], call["provider"], call["status"]) for call in calls] == [
        ("model", "anthropic", "ok"),
        ("model", "anthropic", "timeout"),
        ("search", "serper", "ok"),
    ]
    assert calls[0]["label"] == "judge:S3" and calls[0]["input_tokens"] == 1000
    assert calls[2]["query"] == "sensor market growth"
    assert document["counts"] == {
        "model_calls": 2,
        "searches": 1,
        "pages_fetched": 2,
        "pages_cited": 2,
    }


def test_stage_times_add_up(tmp_path: Path) -> None:
    assert filled(tmp_path).to_dict()["stages"] == [
        {"name": "research", "seconds": 5.5},
        {"name": "judgement", "seconds": 3.25},
    ]


def test_the_text_of_each_cited_page_is_kept_with_its_hash(tmp_path: Path) -> None:
    log = filled(tmp_path)
    assert log.page_text("https://a.example/1") == "first page"
    assert log.page_text("https://nowhere.example/") is None
    assert log.to_dict()["cited_pages"] == [
        {
            "url": "https://a.example/1",
            "final_url": "https://a.example/final",
            "sha256": "sha256:" + "a" * 64,
            "words": 2,
            "text": "first page",
        },
        {
            "url": "https://b.example/2",
            "final_url": "https://b.example/2",
            "sha256": "sha256:" + "b" * 64,
            "words": 3,
            "text": "second page text",
        },
    ]


def test_the_filled_log_survives_the_disk(tmp_path: Path) -> None:
    log = filled(tmp_path)
    log.cite(
        "https://c.example/3",
        "https://c.example/3",
        "sha256:" + "c" * 64,
        "Gr\N{LATIN SMALL LETTER O WITH DIAERESIS}\N{LATIN SMALL LETTER SHARP S}e \ud83d",
    )
    log.write()
    on_disk = json.loads(log.path.read_text(encoding="utf-8"))
    assert on_disk["cost"]["total_usd"] == 0.009
    assert len(on_disk["cited_pages"]) == 3


def test_a_loop_cannot_bloat_the_list_of_calls_but_every_cent_is_counted(tmp_path: Path) -> None:
    log = RunLog(path=tmp_path / "run_log.json", run_id="r1", story_path=None)
    for _ in range(MAX_CALLS + 25):
        log.call("search", "serper", 0.001, query="q", status="ok")
    document = log.to_dict()
    calls, warnings = document["calls"], document["warnings"]
    assert isinstance(calls, list) and isinstance(warnings, list)
    assert len(calls) == MAX_CALLS
    assert log.cost_usd() == pytest.approx((MAX_CALLS + 25) * 0.001)
    assert any("25 more calls" in str(warning) for warning in warnings)


def test_a_write_that_started_earlier_never_replaces_a_later_state(tmp_path: Path) -> None:
    """Found by review on 2026-11-26. One thread took its snapshot of the log, another
    cited a page and wrote the log, and then the first one wrote its older snapshot over
    it: the page was gone from the disk while the output named it."""
    log = RunLog(path=tmp_path / "run_log.json", run_id="r1", story_path=None)
    snapshot_taken = threading.Event()
    go_on = threading.Event()
    original = log.to_dict
    first_call = [True]

    def slow_snapshot() -> dict[str, object]:
        document = original()
        if first_call[0]:
            first_call[0] = False
            snapshot_taken.set()
            go_on.wait(0.5)  # the first writer dawdles between snapshot and write
        return document

    log.to_dict = slow_snapshot  # type: ignore[method-assign]
    early = threading.Thread(target=log.write)
    early.start()
    assert snapshot_taken.wait(5)
    log.cite("https://a.example/1", "https://a.example/1", "sha256:" + "a" * 64, "page text")
    log.write()
    go_on.set()
    early.join()
    on_disk = json.loads(log.path.read_text(encoding="utf-8"))
    assert [page["url"] for page in on_disk["cited_pages"]] == ["https://a.example/1"]


def test_the_log_says_whom_the_run_was_about_and_when_a_cited_page_was_published(
    tmp_path: Path,
) -> None:
    """An audit of a finished run applies the source policy again. It needs both."""
    log = make(tmp_path)
    assert log.to_dict()["target_names"] == []
    log.target_names = ["Acme Sensors GmbH", "Acme"]
    log.cite(
        "https://a.example/1", "https://a.example/1", "sha256:" + "a" * 64, "text", "2026-02-12"
    )
    log.cite("https://b.example/2", "https://b.example/2", "sha256:" + "b" * 64, "text")
    document = log.to_dict()
    assert document["target_names"] == ["Acme Sensors GmbH", "Acme"]
    assert [page.get("published") for page in document["cited_pages"]] == ["2026-02-12", None]


def test_a_log_says_how_long_the_machine_slept(tmp_path: Path) -> None:
    """Found on 4 December: a run stood still for 902 seconds and ended at its deadline.
    The lid had been closed. Nothing in the log said so, and the gap read like a defect
    of the pipeline."""
    ticks, wall = [100.0], [5000.0]
    log = RunLog(
        path=tmp_path / "run_log.json",
        run_id="r",
        story_path=None,
        clock=lambda: ticks[0],
        wall=lambda: wall[0],
    )
    ticks[0] += 185
    wall[0] += 185
    assert log.slept_s() == 0
    wall[0] += 902  # asleep: only the wall clock goes on
    assert log.slept_s() == 902
    log.write()
    written = json.loads(log.path.read_text(encoding="utf-8"))
    assert any("SLEPT for about 902 s" in warning for warning in written["warnings"])
    # A wall clock that is set back, or a second of drift, is no sleep.
    wall[0] -= 2000
    assert log.slept_s() == 0
