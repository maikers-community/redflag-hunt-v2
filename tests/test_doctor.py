"""`make doctor` shows what a run would find, without ever showing a secret."""

from __future__ import annotations

from pathlib import Path

import pytest

from redflag.config import ENV_VARS
from redflag.doctor import report

CANARY = "canary-secret-value-51c0de"


def root_with(tmp_path: Path, dotenv: str | None, *, venv: bool = True) -> Path:
    if dotenv is not None:
        (tmp_path / ".env").write_text(dotenv, encoding="utf-8")
    if venv:
        (tmp_path / ".venv" / "bin").mkdir(parents=True)
        (tmp_path / ".venv" / "bin" / "python").write_text("", encoding="utf-8")
    return tmp_path


def test_a_complete_setup_is_ready(tmp_path: Path) -> None:
    root = root_with(tmp_path, f"ANTHROPIC_API_KEY={CANARY}\nSERPER_API_KEY={CANARY}\n")
    lines, ready = report(root, {})
    text = "\n".join(lines)
    assert ready is True
    assert "ANTHROPIC_API_KEY: set (.env)" in text
    assert "SERPER_API_KEY: set (.env)" in text
    assert "OPENAI_API_KEY: missing" in text
    assert "READY" in lines[-1] and "NOT READY" not in lines[-1]


def test_no_secret_value_is_ever_printed(tmp_path: Path) -> None:
    dotenv = "".join(f"{v.name}={CANARY}\n" for v in ENV_VARS)
    lines, _ = report(root_with(tmp_path, dotenv), {v.name: CANARY for v in ENV_VARS if v.secret})
    assert CANARY not in "\n".join(lines)


def test_the_environment_takes_precedence_over_dotenv(tmp_path: Path) -> None:
    root = root_with(tmp_path, f"ANTHROPIC_API_KEY={CANARY}\n")
    lines, _ = report(root, {"ANTHROPIC_API_KEY": "other", "BRAVE_API_KEY": "x"})
    text = "\n".join(lines)
    assert "ANTHROPIC_API_KEY: set (environment)" in text
    assert "BRAVE_API_KEY: set (environment)" in text


def test_an_empty_value_counts_as_missing(tmp_path: Path) -> None:
    lines, ready = report(root_with(tmp_path, "ANTHROPIC_API_KEY=\nSERPER_API_KEY=  \n"), {})
    text = "\n".join(lines)
    assert "ANTHROPIC_API_KEY: missing" in text
    assert ready is False
    assert "NOT READY" in lines[-1]
    assert "no model provider key" in lines[-1]
    assert "no search provider key" in lines[-1]


def test_a_missing_dotenv_and_venv_are_reported(tmp_path: Path) -> None:
    lines, ready = report(root_with(tmp_path, None, venv=False), {})
    text = "\n".join(lines)
    assert ".env: missing" in text
    assert ".venv: missing" in text
    assert ready is False


def test_the_kit_status_is_reported(tmp_path: Path) -> None:
    lines, _ = report(root_with(tmp_path, ""), {})
    assert any(line.startswith("kit: not received") for line in lines)
    (tmp_path / "vendor" / "kit").mkdir(parents=True)
    (tmp_path / "vendor" / "kit" / "README.md").write_text("x", encoding="utf-8")
    lines, _ = report(tmp_path, {})
    assert any(line.startswith("kit: present") for line in lines)


def test_the_chosen_providers_and_their_models_are_named(tmp_path: Path) -> None:
    root = root_with(tmp_path, f"ANTHROPIC_API_KEY={CANARY}\nSERPER_API_KEY={CANARY}\n")
    text = "\n".join(report(root, {})[0])
    assert "models: anthropic (reader claude-haiku-5-5, analyst claude-opus-5-5)" in text
    assert "search: serper" in text


def test_a_key_that_no_adapter_uses_does_not_make_the_setup_ready(tmp_path: Path) -> None:
    """A key for a provider without an adapter must not look like a working setup."""
    root = root_with(tmp_path, f"EXA_API_KEY={CANARY}\nTAVILY_API_KEY={CANARY}\n")
    lines, ready = report(root, {})
    text = "\n".join(lines)
    assert ready is False
    assert "EXA_API_KEY: set (.env), but no adapter uses it yet" in text
    assert "TAVILY_API_KEY: set (.env), but no adapter uses it yet" in text
    assert "models: none" in text and "search: none" in text
    assert "no model provider key" in lines[-1] and "no search provider key" in lines[-1]
    assert CANARY not in text


KEYS = f"ANTHROPIC_API_KEY={CANARY}\nSERPER_API_KEY={CANARY}\n"


@pytest.mark.parametrize(
    ("name", "value", "problem"),
    [
        ("REDFLAG_OFFLINE", "1", "REDFLAG_OFFLINE is set"),
        ("REDFLAG_REPLAY_DIR", "tests/fixtures/replay/fx-en-1", "REDFLAG_REPLAY_DIR is set"),
        ("REDFLAG_FAULTS", "slow=1", "REDFLAG_FAULTS is set"),
    ],
)
@pytest.mark.parametrize("where", ["environment", ".env"])
def test_a_switch_that_makes_a_run_unreal_is_not_ready(
    tmp_path: Path, name: str, value: str, problem: str, where: str
) -> None:
    """Found by review on 2026-11-26: with REDFLAG_OFFLINE left over from a test session,
    a run answers nothing, and this command said READY."""
    if where == ".env":
        lines, ready = report(root_with(tmp_path, KEYS + f"{name}={value}\n"), {})
    else:
        lines, ready = report(root_with(tmp_path, KEYS), {name: value})
    assert ready is False
    assert f"{name}: set ({where})" in lines
    if len(value) > 3:
        assert value not in "\n".join(lines), "no value from the environment is printed"
    assert lines[-1].startswith("NOT READY") and problem in lines[-1]


def test_an_offline_switch_that_is_off_changes_nothing(tmp_path: Path) -> None:
    lines, ready = report(root_with(tmp_path, KEYS), {"REDFLAG_OFFLINE": "0", "REDFLAG_FAULTS": ""})
    assert ready is True
    assert "REDFLAG_OFFLINE: set (environment)" in lines
    assert not any(line.startswith("REDFLAG_FAULTS") for line in lines), "empty is not set"


def test_settings_that_differ_from_the_defaults_are_shown(tmp_path: Path) -> None:
    """On the day of the event nothing left over from development should go unseen."""
    root = root_with(tmp_path, KEYS + "REDFLAG_WORKERS=1\n")
    lines, ready = report(root, {"REDFLAG_HARD_DEADLINE_S": "600", "REDFLAG_ROOT": str(root)})
    text = "\n".join(lines)
    assert "REDFLAG_WORKERS: set (.env)" in lines
    assert "REDFLAG_HARD_DEADLINE_S: set (environment)" in lines
    assert "REDFLAG_ROOT" not in text, "set by ./run for itself: not worth a line"
    assert (
        "a run would: stop research at 459 s, finalise at 529 s, end at 600 s at the latest, "
        "use 1 worker, spend at most 5.00 USD"
    ) in lines
    assert ready is True, "tuning is allowed; it is shown, not refused"


def test_the_defaults_are_shown_as_a_run_would_use_them(tmp_path: Path) -> None:
    lines, _ready = report(root_with(tmp_path, KEYS), {})
    assert (
        "a run would: stop research at 780 s, finalise at 900 s, end at 1020 s at the latest, "
        "use 4 workers, spend at most 5.00 USD"
    ) in lines


def test_a_setting_that_cannot_be_used_is_named_without_its_value(tmp_path: Path) -> None:
    lines, _ready = report(root_with(tmp_path, KEYS), {"REDFLAG_FINALISE_S": CANARY})
    assert "warning: REDFLAG_FINALISE_S cannot be used as given" in lines
    assert CANARY not in "\n".join(lines)


@pytest.mark.parametrize("bad", ['"abc', "ab cd", "abc\u00e9", "abc\tdef"])
def test_a_key_that_cannot_be_a_key_is_not_ready(tmp_path: Path, bad: str) -> None:
    """A quote, a space or a letter outside ASCII in a key: a slip of the hand in the file.
    Such a key is refused by its provider, or cannot be sent at all."""
    root = root_with(tmp_path, f"SERPER_API_KEY={CANARY}\n")
    lines, ready = report(root, {"ANTHROPIC_API_KEY": bad})
    text = "\n".join(lines)
    assert ready is False
    assert "ANTHROPIC_API_KEY: set (environment), but it has a character no key has" in text
    assert bad not in text
    assert "ANTHROPIC_API_KEY looks damaged" in lines[-1]


@pytest.mark.parametrize(
    ("name", "value", "problem"),
    [
        ("REDFLAG_HARD_DEADLINE_S", "30", "research would stop after 23 s"),
        ("REDFLAG_RESEARCH_STOP_S", "0.02", "research would stop after 0 s"),
        ("REDFLAG_MAX_RUN_COST_USD", "0.01", "model calls would stop after 0.01 USD"),
    ],
)
def test_tuning_that_makes_a_run_useless_is_not_ready(
    tmp_path: Path, name: str, value: str, problem: str
) -> None:
    """Found when the fixes of the review were reviewed: a value left over from a test
    gives a run without research or without model calls, and this command said READY."""
    lines, ready = report(root_with(tmp_path, KEYS), {name: value})
    assert ready is False
    assert problem in lines[-1], lines[-1]


def test_a_run_cannot_be_set_to_last_longer_than_the_rules_allow(tmp_path: Path) -> None:
    """The rules allow 20 minutes. The settings cap the hard deadline at 19, and say so."""
    lines, ready = report(root_with(tmp_path, KEYS), {"REDFLAG_HARD_DEADLINE_S": "3600"})
    assert "warning: REDFLAG_HARD_DEADLINE_S cannot be used as given" in lines
    assert any("end at 1140 s at the latest" in line for line in lines)
    assert ready is True


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("REDFLAG_HARD_DEADLINE_S", "1140"),
        ("REDFLAG_HARD_DEADLINE_S", "300"),
        ("REDFLAG_RESEARCH_STOP_S", "60"),
        ("REDFLAG_MAX_RUN_COST_USD", "0.5"),
        ("REDFLAG_WORKERS", "1"),
    ],
)
def test_tuning_within_reason_stays_ready(tmp_path: Path, name: str, value: str) -> None:
    _lines, ready = report(root_with(tmp_path, KEYS), {name: value})
    assert ready is True
