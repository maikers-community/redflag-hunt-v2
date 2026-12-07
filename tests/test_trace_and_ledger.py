"""The trace of a run and the ledger of what runs cost."""

from __future__ import annotations

import json
import threading
from datetime import date
from pathlib import Path

import pytest

from redflag import ledger
from redflag.trace import KINDS, Trace, read_trace

# --- Trace -----------------------------------------------------------------------------------


def test_events_are_written_one_per_line_with_their_time(tmp_path: Path) -> None:
    ticks = iter([0.5, 1.25])
    trace = Trace(tmp_path / "trace.jsonl", lambda: next(ticks))
    trace.event("query", "S3", query="sensor market growth")
    trace.event("decision", "S3", judgement="contradicted", reason="11% against 25%")
    lines = (tmp_path / "trace.jsonl").read_text(encoding="utf-8").splitlines()
    assert [json.loads(line) for line in lines] == [
        {"t": 0.5, "kind": "query", "sentence": "S3", "query": "sensor market growth"},
        {
            "t": 1.25,
            "kind": "decision",
            "sentence": "S3",
            "judgement": "contradicted",
            "reason": "11% against 25%",
        },
    ]
    assert read_trace(tmp_path / "trace.jsonl") == [json.loads(line) for line in lines]


def test_an_event_is_on_disk_as_soon_as_it_is_recorded(tmp_path: Path) -> None:
    """A run that is killed must not take its trace with it."""
    trace = Trace(tmp_path / "trace.jsonl", lambda: 0.0)
    trace.event("fetch", "S1", url="https://a.example/", ok=True)
    assert len(read_trace(tmp_path / "trace.jsonl")) == 1  # read while still open


def test_an_unknown_kind_is_a_programming_error() -> None:
    with pytest.raises(ValueError, match="unknown kind"):
        Trace(None, lambda: 0.0).event("something else")


def test_a_trace_that_cannot_be_written_does_not_disturb_the_run(tmp_path: Path) -> None:
    trace = Trace(tmp_path / "no-such-directory" / "trace.jsonl", lambda: 0.0)
    trace.event("problem", None, detail="first")
    trace.event("problem", None, detail="second")
    Trace(None, lambda: 0.0).event("problem", None, detail="nowhere to write")
    assert read_trace(tmp_path / "no-such-directory" / "trace.jsonl") == []


def test_values_that_json_does_not_know_are_written_as_text(tmp_path: Path) -> None:
    trace = Trace(tmp_path / "trace.jsonl", lambda: 0.0)
    trace.event("problem", None, error=RuntimeError("boom"), path=tmp_path)
    (event,) = read_trace(tmp_path / "trace.jsonl")
    assert event["error"] == "boom"


def test_a_torn_last_line_is_skipped_when_reading(tmp_path: Path) -> None:
    path = tmp_path / "trace.jsonl"
    path.write_text('{"t": 0, "kind": "query"}\n{"t": 1, "kind": "fet', encoding="utf-8")
    assert read_trace(path) == [{"t": 0, "kind": "query"}]


def test_threads_do_not_tear_each_others_lines(tmp_path: Path) -> None:
    trace = Trace(tmp_path / "trace.jsonl", lambda: 0.0)

    def write(worker: int) -> None:
        for number in range(200):
            trace.event("passage", f"S{worker}", number=number, text="word " * 50)

    threads = [threading.Thread(target=write, args=(worker,)) for worker in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    trace.close()
    events = read_trace(tmp_path / "trace.jsonl")
    assert len(events) == 1200
    assert len((tmp_path / "trace.jsonl").read_text(encoding="utf-8").splitlines()) == 1200


def test_nothing_is_written_after_the_trace_is_closed(tmp_path: Path) -> None:
    trace = Trace(tmp_path / "trace.jsonl", lambda: 0.0)
    trace.event("claim", "S1", claim="x")
    trace.close()
    trace.event("claim", "S2", claim="late")
    assert len(read_trace(tmp_path / "trace.jsonl")) == 1


def test_the_kinds_cover_what_the_brief_asks_to_trace() -> None:
    for kind in ("query", "search", "fetch", "passage", "judgement", "decision"):
        assert kind in KINDS


# --- Ledger ----------------------------------------------------------------------------------

TODAY = date(2026, 11, 26)


def run_log(run_id: str, started: str, total: float, **by_provider: float) -> dict[str, object]:
    return {
        "run_id": run_id,
        "story_id": "fx-en-1",
        "started_at": started,
        "cost": {"total_usd": total, "by_provider": by_provider},
    }


def test_two_runs_are_added_and_read_back_by_day_and_in_total(tmp_path: Path) -> None:
    path = tmp_path / "evals" / "ledger.jsonl"
    assert ledger.add_run(
        path, run_log("r1", "2026-11-25T11:00:00Z", 0.40, anthropic=0.39, serper=0.01)
    )
    assert ledger.add_run(path, run_log("r2", "2026-11-26T11:00:00Z", 1.25, anthropic=1.25))
    result = ledger.summary(path, TODAY)
    assert result.entries == 2
    assert result.today_usd == pytest.approx(1.25)
    assert result.total_usd == pytest.approx(1.65)
    assert result.today_eur == pytest.approx(1.25), "counted one to one until a rate is named"
    lines = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    assert lines[0]["run_id"] == "r1" and lines[0]["by_provider"] == {
        "anthropic": 0.39,
        "serper": 0.01,
    }
    assert lines[1]["day"] == "2026-11-26" and lines[1]["purpose"] == "run"


def test_a_run_that_cost_nothing_is_left_out(tmp_path: Path) -> None:
    path = tmp_path / "ledger.jsonl"
    assert not ledger.add_run(path, run_log("r0", "2026-11-26T11:00:00Z", 0.0))
    assert not ledger.add_run(path, {"run_id": "r0"})
    assert not path.exists()


def test_spend_outside_a_run_can_be_added(tmp_path: Path) -> None:
    path = tmp_path / "ledger.jsonl"
    ledger.add(path, day=TODAY, purpose="authoring", cost_usd=2.0)
    assert ledger.summary(path, TODAY).today_usd == 2.0


def test_an_empty_or_damaged_ledger_still_gives_a_figure(tmp_path: Path) -> None:
    path = tmp_path / "ledger.jsonl"
    assert ledger.summary(path, TODAY) == ledger.Summary(0.0, 0.0, 0)
    ledger.add(path, day=TODAY, purpose="run", cost_usd=1.0)
    with path.open("a", encoding="utf-8") as handle:
        handle.write('not json\n{"day": "2026-11-26"}\n')
    ledger.add(path, day=date(2026, 11, 20), purpose="run", cost_usd=0.5)
    result = ledger.summary(path, TODAY)
    assert (result.entries, result.today_usd, result.total_usd) == (2, 1.0, 1.5)


def test_the_command_prints_today_and_total_against_the_caps(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "ledger.jsonl"
    ledger.add(path, day=date(2026, 1, 1), purpose="run", cost_usd=12.5)
    assert ledger.main([str(path)]) == 0
    out = capsys.readouterr().out
    assert "today \N{EURO SIGN}0.00 of \N{EURO SIGN}25" in out
    assert "total \N{EURO SIGN}12.50 of \N{EURO SIGN}300" in out
    assert "1 entries" in out
