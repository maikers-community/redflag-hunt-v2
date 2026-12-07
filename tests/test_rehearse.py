"""The dress rehearsal (feature F-145): what can be checked without a network.

The rehearsal itself is a real run from a fresh clone and costs what a run costs. Here:
how it handles the key file, the environment and its arguments.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest
import rehearse

CANARY = "canary-rehearsal-0123456789"  # not shaped like a real key
KEYS = (
    "# keys\n"
    f"ANTHROPIC_API_KEY={CANARY}-a\n"
    f"OPENAI_API_KEY={CANARY}-o\n"
    f"export SERPER_API_KEY={CANARY}-s\n"
    "BRAVE_API_KEY=\n"
    "REDFLAG_WORKERS=4\n"
)


def test_the_key_file_is_copied_whole_and_only_names_are_returned(tmp_path: Path) -> None:
    source = tmp_path / "keys"
    source.write_text(KEYS, encoding="utf-8")
    clone = tmp_path / "clone"
    clone.mkdir()
    names = rehearse.copy_keys(source, clone, [])
    assert names == ["ANTHROPIC_API_KEY", "OPENAI_API_KEY", "REDFLAG_WORKERS", "SERPER_API_KEY"]
    assert CANARY not in " ".join(names)
    copied = clone / rehearse.KEY_FILE
    assert copied.read_text(encoding="utf-8") == KEYS
    assert copied.stat().st_mode & 0o777 == 0o600


def test_only_the_named_keys_are_kept_for_a_rehearsal_on_other_providers(tmp_path: Path) -> None:
    """Invariant I9: only keys change. Other settings of the file stay."""
    source = tmp_path / "keys"
    source.write_text(KEYS, encoding="utf-8")
    clone = tmp_path / "clone"
    clone.mkdir()
    names = rehearse.copy_keys(source, clone, ["OPENAI_API_KEY", "SERPER_API_KEY"])
    assert names == ["OPENAI_API_KEY", "REDFLAG_WORKERS", "SERPER_API_KEY"]
    text = (clone / rehearse.KEY_FILE).read_text(encoding="utf-8")
    assert f"{CANARY}-a" not in text and f"{CANARY}-o" in text and f"{CANARY}-s" in text
    assert "REDFLAG_WORKERS=4" in text and "# keys" in text


def test_a_rehearsal_takes_no_key_and_no_setting_from_the_shell(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", CANARY)
    monkeypatch.setenv("REDFLAG_OFFLINE", "1")
    monkeypatch.setenv("VIRTUAL_ENV", "/somewhere")
    monkeypatch.setenv("HOME_OF_SOMETHING", "kept")
    environment = rehearse.clean_environment()
    assert "ANTHROPIC_API_KEY" not in environment and "REDFLAG_OFFLINE" not in environment
    assert "VIRTUAL_ENV" not in environment and environment["HOME_OF_SOMETHING"] == "kept"
    assert "PATH" in environment


def test_without_a_practice_story_or_with_a_missing_file_nothing_is_started(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert rehearse.main([]) == 2
    assert "make rehearse PRACTICE=" in capsys.readouterr().err
    assert rehearse.main(["PRACTICE=no/such/story.json"]) == 2
    assert "no story at" in capsys.readouterr().err
    missing = tmp_path / "no-keys"
    assert rehearse.main(["PRACTICE=tests/fixtures/stories/minimal.json", f"KEYS={missing}"]) == 2
    assert "no key file" in capsys.readouterr().err


def test_what_the_runs_of_the_clone_spent_is_carried_into_the_ledger(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clone = tmp_path / "clone"
    (clone / "evals").mkdir(parents=True)
    ledger = clone / "evals" / "ledger.jsonl"
    ledger.write_text('{"n": 1}\n{"n": 2}\n', encoding="utf-8")
    for command in (
        ["git", "init", "-q"],
        ["git", "add", "-A"],
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.org", "commit", "-qm", "x"],
    ):
        subprocess.run(command, cwd=clone, check=True, capture_output=True)
    ledger.write_text('{"n": 1}\n{"n": 2}\n{"n": 3}\n', encoding="utf-8")
    root = tmp_path / "root"
    (root / "evals").mkdir(parents=True)
    (root / "evals" / "ledger.jsonl").write_text('{"n": 0}\n', encoding="utf-8")
    monkeypatch.setattr(rehearse, "ROOT", root)
    assert rehearse.carry_spend(clone) == 1
    assert (root / "evals" / "ledger.jsonl").read_text(encoding="utf-8") == '{"n": 0}\n{"n": 3}\n'
    assert rehearse.carry_spend(tmp_path / "nothing") == 0


def test_the_comparison_with_a_key_gives_counts_and_nothing_of_the_story(tmp_path: Path) -> None:
    key = tmp_path / "x.key.json"
    key.write_text(
        json.dumps(
            {
                "items": [
                    {"sentence_id": "S1", "label": "none", "sentence": "A secret sentence."},
                    {"sentence_id": "S2", "label": "red_flag", "sentence": "Another secret."},
                    {"sentence_id": "S3", "label": "red_flag"},
                    {"sentence_id": "S4", "label": "true_claim"},
                    {"sentence_id": "S5", "label": "true_claim"},
                ]
            }
        ),
        encoding="utf-8",
    )
    judgements = ["supported", "contradicted", "not_verifiable", "supported", "contradicted"]
    output = {
        "entries": [
            {"sentence_id": f"S{n}", "judgement": judgement}
            for n, judgement in enumerate(judgements, start=1)
        ]
    }
    counts = rehearse.agreement(output, key)
    assert counts == {
        "key_items": 4,
        "red_flags_in_key": 2,
        "judged_as_the_key_expects": 2,
        "red_flags_caught": 1,
        "judged_against_the_key": 1,
    }
    assert "secret" not in json.dumps(counts)
    assert rehearse.agreement(output, None) == {}
    assert rehearse.agreement(output, tmp_path / "missing.key.json") == {}
