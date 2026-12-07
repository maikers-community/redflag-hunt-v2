"""The audit of finished runs: is every quote on its page, and is every page admissible?

The two numbers that must be zero (brief 7.3): ``invalid_quotes`` and
``inadmissible_citations``. The audit reads only what a run left behind: its output and
its run log with the text of every cited page.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from redflag import audit

REGISTRY = "https://registry.example/acme"
TEXT = (
    "Register of companies\n"
    "In the financial year 2025 Acme Sensors GmbH employed 140 people on average and"
    " reported revenue of 12.4 million euros.\n"
)
QUOTE = (
    "In the financial year 2025 Acme Sensors GmbH employed 140 people on average and"
    " reported revenue of 12.4 million euros."
)


def write_run(
    directory: Path,
    *,
    url: str = REGISTRY,
    final_url: str | None = None,
    text: str | None = TEXT,
    quote: str = QUOTE,
    judgement: str = "contradicted",
    names: list[str] | None = None,
    published: str | None = None,
) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    entries: list[dict[str, Any]] = [
        {
            "sentence_id": "S1",
            "claim": "Target leads.",
            "judgement": "not_verifiable",
            "evidence": None,
        },
        {
            "sentence_id": "S2",
            "claim": "Target employs 200 people.",
            "judgement": judgement,
            "evidence": {"url": url, "quote": quote},
        },
    ]
    output = {"story_id": "s", "entries": entries, "verdict": {"decision": "no", "findings": []}}
    (directory / "output.json").write_text(json.dumps(output), encoding="utf-8")
    pages = []
    if text is not None:
        page = {"url": url, "final_url": final_url or url, "sha256": "sha256:x", "text": text}
        pages.append({**page, **({"published": published} if published else {})})
    log = {
        "target_names": ["Acme Sensors GmbH"] if names is None else names,
        "cited_pages": pages,
    }
    (directory / "run_log.json").write_text(json.dumps(log), encoding="utf-8")
    return directory


def result(directory: Path) -> audit.RunAudit:
    kit, policy = audit.tools()
    return audit.audit_run(directory, kit, policy)


def test_a_clean_run_has_neither(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run = write_run(tmp_path / "run")
    found = result(run)
    assert (found.entries, found.cited) == (2, 1)
    assert found.invalid_quotes == [] and found.inadmissible == [] and found.auditable
    assert audit.main([str(run)]) == 0
    out = capsys.readouterr().out
    assert "invalid_quotes == 0" in out and "inadmissible_citations == 0" in out
    assert "1 run, 2 entries, 1 cited" in out


@pytest.mark.parametrize(
    "broken",
    [
        {"quote": QUOTE.replace("140", "150")},
        {"quote": "employed 140 people on average"},
        {"quote": QUOTE.upper()},
        {"text": None},
        {"text": "Another page altogether, which says nothing about the staff of anyone."},
    ],
)
def test_a_quote_that_is_not_on_its_logged_page_is_counted(
    tmp_path: Path, broken: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    """Changed, too short, not letter for letter, without its page, on another page."""
    run = write_run(tmp_path / "run", **broken)
    found = result(run)
    assert len(found.invalid_quotes) == 1 and "S2" in found.invalid_quotes[0]
    assert audit.main([str(run)]) == 1
    assert "invalid_quotes == 1" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("changed", "rule"),
    [
        ({"url": "https://www.acme-sensors.com/about"}, "target_domain"),
        ({"final_url": "https://www.acme-sensors.com/about"}, "target_domain"),
        ({"url": "https://www.linkedin.com/company/acme-sensors"}, "social_profile"),
        ({"url": "https://www.stepstone.de/stellenangebote--Ingenieur--1.html"}, "job_ads"),
        ({"published": "2026-12-02"}, "after_cutoff"),
        (
            {"text": "Press release\n" + TEXT + "About Acme Sensors GmbH\nA maker of sensors.\n"},
            "press_release",
        ),
    ],
)
def test_a_citation_the_source_policy_does_not_admit_is_counted(
    tmp_path: Path, changed: dict[str, Any], rule: str, capsys: pytest.CaptureFixture[str]
) -> None:
    run = write_run(tmp_path / "run", **changed)
    found = result(run)
    assert found.invalid_quotes == []
    assert len(found.inadmissible) == 1 and rule in found.inadmissible[0]
    assert audit.main([str(run)]) == 1
    assert "inadmissible_citations == 1" in capsys.readouterr().out


def test_a_passage_that_reports_the_targets_words_may_contradict_but_not_support(
    tmp_path: Path,
) -> None:
    text = TEXT.replace("on average and", "on average, according to the company, and")
    quote = QUOTE.replace("on average and", "on average, according to the company, and")
    contradicted = write_run(tmp_path / "a", text=text, quote=quote, judgement="contradicted")
    supported = write_run(tmp_path / "b", text=text, quote=quote, judgement="supported")
    assert result(contradicted).inadmissible == []
    (finding,) = result(supported).inadmissible
    assert "S2" in finding and "repeats_target" in finding
    paid = write_run(tmp_path / "c", text="Sponsored Content\n" + TEXT, judgement="supported")
    assert len(result(paid).inadmissible) == 1


def test_a_run_whose_log_names_no_target_cannot_be_audited(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Without the names nobody can tell the company's own pages from the others."""
    run = write_run(tmp_path / "run", names=[])
    assert not result(run).auditable
    assert audit.main([str(run)]) == 1
    assert "names no Target" in capsys.readouterr().out
    silent = write_run(tmp_path / "nothing-cited", names=[], text=None)
    output = json.loads((silent / "output.json").read_text(encoding="utf-8"))
    output["entries"] = output["entries"][:1]
    (silent / "output.json").write_text(json.dumps(output), encoding="utf-8")
    assert result(silent).auditable, "a run that cites nothing has nothing to audit"


def test_a_directory_of_runs_is_audited_run_by_run(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "out"
    write_run(out / "story-a" / "20261126T100000Z-1")
    write_run(out / "story-a" / "20261126T110000Z-2", quote=QUOTE.replace("140", "150"))
    write_run(out / "story-b" / "20261126T120000Z-3")
    (out / "story-a" / "latest").symlink_to("20261126T110000Z-2")
    (out / "story-a" / "notes.txt").write_text("not a run", encoding="utf-8")
    assert audit.main([str(out)]) == 1
    text = capsys.readouterr().out
    assert "3 runs, 6 entries, 3 cited" in text, "the link to the latest run is not a fourth"
    assert "invalid_quotes == 1" in text and "inadmissible_citations == 0" in text
    assert audit.main([str(out / "story-b")]) == 0
    assert audit.main([str(out / "story-a" / "20261126T100000Z-1"), str(out / "story-b")]) == 0
    assert "2 runs" in capsys.readouterr().out


def test_nothing_to_audit_is_not_a_pass(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert audit.main([]) == 2
    assert audit.main([str(tmp_path / "nowhere")]) == 1
    (tmp_path / "empty").mkdir()
    assert audit.main([str(tmp_path / "empty")]) == 1
    assert "no run" in capsys.readouterr().out


def test_a_run_that_cannot_be_read_is_counted_as_failed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run = write_run(tmp_path / "run")
    (run / "run_log.json").write_text("{ not json", encoding="utf-8")
    assert audit.main([str(run)]) == 1
    assert "cannot be read" in capsys.readouterr().out


def test_a_run_that_left_no_output_is_counted_as_failed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Review of D2. Invariant I2 says that this never happens. If it does, an audit must
    not pass over it in silence."""
    out = tmp_path / "out"
    write_run(out / "story" / "20261126T100000Z-1")
    crashed = out / "story" / "20261126T110000Z-2"
    crashed.mkdir()
    (crashed / "run_log.json").write_text("{}", encoding="utf-8")
    only_a_trace = out / "story" / "20261126T120000Z-3"
    only_a_trace.mkdir()
    (only_a_trace / "trace.jsonl").write_text("", encoding="utf-8")
    assert audit.main([str(out)]) == 1
    text = capsys.readouterr().out
    assert "3 runs" in text and text.count("NOT AUDITED") == 2
    assert audit.main([str(crashed)]) == 1
