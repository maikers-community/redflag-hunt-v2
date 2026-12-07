"""`python -m redflag.validate` answers one question: is this output file valid?"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from redflag.output import Decision, Entry, Evidence, Judgement, Output, Verdict
from redflag.validate import main

OUTPUT = Output(
    story_id="t",
    entries=(
        Entry("S1", "c1", Judgement.CONTRADICTED, Evidence("https://example.org/a", "a quote")),
        Entry("S2", "c2", Judgement.SUPPORTED, Evidence("https://example.org/b", "b quote")),
        Entry("S3", "c3", Judgement.NOT_VERIFIABLE, None),
        Entry("S4", "c4", Judgement.NOT_VERIFIABLE, None),
    ),
    verdict=Verdict(Decision.NO, ("finding",)),
)


def write(path: Path, document: object) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document), encoding="utf-8")
    return path


def test_a_valid_file_is_reported_with_its_judgement_counts(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = write(tmp_path / "output.json", OUTPUT.to_dict())
    assert main([str(path)]) == 0
    out = capsys.readouterr().out
    assert out.startswith(f"valid: {path}")
    assert "4 entries" in out
    assert "1 contradicted, 1 supported, 2 not_verifiable" in out


def test_a_schema_violation_is_listed(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    document = OUTPUT.to_dict()
    document["verdict"] = {"decision": "maybe", "findings": []}
    path = write(tmp_path / "output.json", document)
    assert main([str(path)]) == 1
    out = capsys.readouterr().out
    assert out.startswith(f"INVALID: {path}")
    assert "verdict/decision" in out


@pytest.mark.parametrize("content", ["", "{not json", "[1, 2"])
def test_a_file_that_is_not_json_is_invalid(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], content: str
) -> None:
    path = tmp_path / "output.json"
    path.write_text(content, encoding="utf-8")
    assert main([str(path)]) == 1
    assert "INVALID" in capsys.readouterr().out


def test_a_missing_file_is_invalid(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main([str(tmp_path / "nope.json")]) == 1
    assert "INVALID" in capsys.readouterr().out


def test_a_run_directory_stands_for_its_output_file(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write(tmp_path / "run-1" / "output.json", OUTPUT.to_dict())
    assert main([str(tmp_path / "run-1")]) == 0
    assert "valid: " in capsys.readouterr().out


def test_a_story_directory_stands_for_its_latest_run(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write(tmp_path / "story" / "run-1" / "output.json", OUTPUT.to_dict())
    (tmp_path / "story" / "latest").symlink_to("run-1")
    assert main([str(tmp_path / "story")]) == 0
    assert "valid: " in capsys.readouterr().out


def test_every_path_is_checked_and_one_bad_file_fails_the_command(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    good = write(tmp_path / "good.json", OUTPUT.to_dict())
    bad = write(tmp_path / "bad.json", {"entries": []})
    assert main([str(good), str(bad)]) == 1
    out = capsys.readouterr().out
    assert f"valid: {good}" in out
    assert f"INVALID: {bad}" in out


def test_without_arguments_it_prints_usage(capsys: pytest.CaptureFixture[str]) -> None:
    assert main([]) == 2
    assert "usage" in capsys.readouterr().err.lower()
