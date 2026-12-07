"""`python -m redflag.inspect`: a run, sentence by sentence, from what it left on disk."""

from __future__ import annotations

from pathlib import Path

import pytest

from redflag import cli
from redflag import inspect as inspect_command
from tests.conftest import FIXTURES
from tests.helpers import run_dirs


@pytest.fixture
def run_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, repo_root: Path) -> Path:
    """A finished run of a fixture story, answered from recordings."""
    monkeypatch.setenv("REDFLAG_ROOT", str(repo_root))
    monkeypatch.setenv("REDFLAG_OUT_DIR", str(tmp_path / "out"))
    monkeypatch.setenv("REDFLAG_REPLAY_DIR", str(FIXTURES / "replay" / "fx-de-1"))
    for name in ("REDFLAG_RUN_DIR", "REDFLAG_FAULTS", "REDFLAG_HARD_DEADLINE_S"):
        monkeypatch.delenv(name, raising=False)
    assert cli.main([str(FIXTURES / "stories" / "fx-de-1.json")]) == 0
    (found,) = run_dirs(tmp_path / "out")
    return found


def test_one_line_per_sentence_with_judgement_mechanism_and_source(
    run_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    capsys.readouterr()
    assert inspect_command.main([str(run_dir)]) == 0
    head, *lines = capsys.readouterr().out.splitlines()
    assert head.startswith("fx-de-1: completed, ")
    assert "3 of 6 sentences judged" in head
    assert [line.split()[:3] for line in lines] == [
        ["S1", "not_verifiable", "-"],
        ["S2", "contradicted", "numeric"],
        ["S3", "supported", "none"],
        ["S4", "contradicted", "definitional"],
        ["S5", "not_verifiable", "-"],
        ["S6", "not_verifiable", "-"],
    ]
    assert "fashionunited.de" in lines[1]
    assert "www.zva.de" in lines[2]
    assert "de.wikipedia.org" in lines[3]
    assert lines[0].endswith("nothing to check in this sentence")
    assert '"' in lines[1] and lines[1].rstrip().endswith('..."')


def test_the_story_directory_shows_its_latest_run(
    run_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    capsys.readouterr()
    assert inspect_command.main([str(run_dir.parent)]) == 0
    assert capsys.readouterr().out.startswith("fx-de-1: completed")


def test_a_run_without_a_trace_or_a_log_is_still_shown(
    run_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (run_dir / "trace.jsonl").unlink()
    (run_dir / "run_log.json").unlink()
    capsys.readouterr()
    assert inspect_command.main([str(run_dir)]) == 0
    head, *lines = capsys.readouterr().out.splitlines()
    assert "no run log" in head
    assert lines[1].split()[:3] == ["S2", "contradicted", "none"]
    assert lines[0].endswith("not researched")


def test_what_is_not_a_run_is_said_plainly(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert inspect_command.main([str(tmp_path)]) == 1
    assert "cannot read a run" in capsys.readouterr().out
    (tmp_path / "output.json").write_text("{ not json", encoding="utf-8")
    assert inspect_command.main([str(tmp_path)]) == 1
    assert inspect_command.main([]) == 2
    assert inspect_command.main(["a", "b"]) == 2
