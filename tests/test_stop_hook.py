"""The Stop hook (.claude/hooks/stop_check.py) runs `make check` when a turn ends and
sends Claude Code back to work while it fails (brief 9.6), at most three times in a row
per session (brief 9.8). A state that has already passed is not checked twice."""

from __future__ import annotations

import ast
import importlib.util
import json
import subprocess
import sys
import time
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from tests.conftest import REPO_ROOT

HOOK = REPO_ROOT / ".claude" / "hooks" / "stop_check.py"


def load_hook() -> ModuleType:
    spec = importlib.util.spec_from_file_location("redflag_stop_hook", HOOK)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


stop = load_hook()


def git(root: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.org", *args],
        cwd=root,
        check=True,
        capture_output=True,
    )


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-q", "-b", "main")
    (root / "Makefile").write_text("check:\n\t@true\n", encoding="utf-8")
    (root / "code.py").write_text("x = 1\n", encoding="utf-8")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "init")
    return root


class Check:
    """A stand-in for `make check` with a scripted outcome."""

    def __init__(self, *outcomes: bool) -> None:
        self.outcomes = list(outcomes)
        self.calls = 0

    def __call__(self, root: Path) -> tuple[bool, str]:
        self.calls += 1
        ok = self.outcomes.pop(0) if len(self.outcomes) > 1 else self.outcomes[0]
        return ok, "all good" if ok else "line one\nFAILED tests/test_x.py::test_y - boom"


def decide(
    repo: Path, check: Check, session: str = "s1", *, continuing: bool = False
) -> dict[str, Any] | None:
    """One stop attempt. ``continuing`` is what Claude Code reports as `stop_hook_active`:
    true when it is already continuing because a stop hook sent it back."""
    payload = {"session_id": session, "stop_hook_active": continuing}
    result: dict[str, Any] | None = stop.decide(payload, repo, check)
    return result


# --- Fingerprint ---------------------------------------------------------------------------


def test_the_fingerprint_is_stable_and_follows_every_kind_of_change(repo: Path) -> None:
    first = stop.fingerprint(repo)
    assert first is not None
    assert stop.fingerprint(repo) == first

    (repo / "code.py").write_text("x = 2\n", encoding="utf-8")
    modified = stop.fingerprint(repo)
    assert modified != first

    (repo / "new.py").write_text("y = 1\n", encoding="utf-8")
    untracked = stop.fingerprint(repo)
    assert untracked != modified

    (repo / "new.py").write_text("y = 2\n", encoding="utf-8")
    untracked_changed = stop.fingerprint(repo)
    assert untracked_changed != untracked

    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "second")
    assert stop.fingerprint(repo) not in (first, modified, untracked, untracked_changed)


def test_outside_a_git_repository_there_is_no_fingerprint(tmp_path: Path) -> None:
    assert stop.fingerprint(tmp_path) is None


# --- Decisions -----------------------------------------------------------------------------


def test_a_passing_check_lets_the_turn_end(repo: Path) -> None:
    check = Check(True)
    assert decide(repo, check) is None
    assert check.calls == 1


def test_a_state_that_passed_is_not_checked_again(repo: Path) -> None:
    check = Check(True)
    assert decide(repo, check) is None
    assert decide(repo, check) is None
    assert check.calls == 1


def test_a_change_after_a_pass_is_checked_again(repo: Path) -> None:
    check = Check(True)
    assert decide(repo, check) is None
    (repo / "code.py").write_text("x = 3\n", encoding="utf-8")
    assert decide(repo, check) is None
    assert check.calls == 2


def test_a_failing_check_blocks_and_shows_the_end_of_the_output(repo: Path) -> None:
    result = decide(repo, Check(False))
    assert result is not None
    assert result["decision"] == "block"
    assert "make check" in result["reason"]
    assert "FAILED tests/test_x.py::test_y - boom" in result["reason"]
    assert "1 of 3" in result["reason"]


def test_a_failing_state_is_checked_every_time(repo: Path) -> None:
    check = Check(False)
    decide(repo, check)
    decide(repo, check)
    assert check.calls == 2


def blocked(result: dict[str, Any] | None) -> bool:
    return result is not None and result.get("decision") == "block"


def test_after_three_blocks_in_a_turn_the_stop_is_allowed_with_a_message(repo: Path) -> None:
    check = Check(False)
    assert blocked(decide(repo, check))
    assert blocked(decide(repo, check, continuing=True))
    third = decide(repo, check, continuing=True)
    assert blocked(third) and "3 of 3" in third["reason"]  # type: ignore[index]
    fourth = decide(repo, check, continuing=True)
    assert fourth is not None
    assert "decision" not in fourth
    assert "still failing" in fourth["systemMessage"]


def test_the_next_turn_is_blocked_again(repo: Path) -> None:
    """Giving up once must not switch the hook off for the rest of the session."""
    check = Check(False)
    decide(repo, check)
    for _ in range(3):
        decide(repo, check, continuing=True)
    result = decide(repo, check)  # a new turn: Claude Code is not continuing from a hook
    assert blocked(result)
    assert "1 of 3" in result["reason"]  # type: ignore[index]


def test_a_new_session_is_blocked_again(repo: Path) -> None:
    check = Check(False)
    decide(repo, check, session="monday")
    for _ in range(3):
        decide(repo, check, session="monday", continuing=True)
    result = decide(repo, check, session="tuesday")
    assert blocked(result)
    assert "1 of 3" in result["reason"]  # type: ignore[index]


def test_a_pass_resets_the_count(repo: Path) -> None:
    assert blocked(decide(repo, Check(False)))
    assert blocked(decide(repo, Check(False), continuing=True))
    assert decide(repo, Check(True), continuing=True) is None
    (repo / "code.py").write_text("x = 4\n", encoding="utf-8")
    result = decide(repo, Check(False), continuing=True)
    assert blocked(result)
    assert "1 of 3" in result["reason"]  # type: ignore[index]


def test_a_session_cannot_be_trapped_even_without_the_continuation_flag(repo: Path) -> None:
    """If `stop_hook_active` never arrived, the per-turn count would restart every time.
    A cap per session ends the blocking in that case."""
    check = Check(False)
    results = [decide(repo, check) for _ in range(stop.MAX_SESSION_BLOCKS + 1)]
    assert all(blocked(result) for result in results[:-1])
    last = results[-1]
    assert last is not None and "decision" not in last
    assert "this session" in last["systemMessage"]


@pytest.mark.parametrize("git_entry", ["none", "file"])
def test_the_count_works_without_a_git_directory(tmp_path: Path, git_entry: str) -> None:
    """In a git worktree `.git` is a file, and a directory may not be a repository at all.
    The count must still advance, or a failing check would block for ever."""
    (tmp_path / "Makefile").write_text("check:\n\t@false\n", encoding="utf-8")
    if git_entry == "file":
        (tmp_path / ".git").write_text("gitdir: /somewhere/else\n", encoding="utf-8")
    check = Check(False)
    try:
        assert blocked(stop.decide({"session_id": "s", "stop_hook_active": False}, tmp_path, check))
        for _ in range(2):
            assert blocked(
                stop.decide({"session_id": "s", "stop_hook_active": True}, tmp_path, check)
            )
        fourth = stop.decide({"session_id": "s", "stop_hook_active": True}, tmp_path, check)
        assert fourth is not None and "decision" not in fourth
    finally:
        stop.state_path(tmp_path).unlink(missing_ok=True)


def test_without_a_makefile_nothing_is_checked(tmp_path: Path) -> None:
    check = Check(False)
    assert stop.decide({"session_id": "s"}, tmp_path, check) is None
    assert check.calls == 0


def test_a_corrupt_state_file_is_ignored(repo: Path) -> None:
    stop.state_path(repo).write_text("{not json", encoding="utf-8")
    assert decide(repo, Check(True)) is None


def test_long_output_is_cut_to_its_end(repo: Path) -> None:
    def noisy(root: Path) -> tuple[bool, str]:
        return False, "\n".join(f"line {n}" for n in range(1000))

    result = stop.decide({"session_id": "s"}, repo, noisy)
    assert result is not None
    assert "line 999" in result["reason"]
    assert "line 100\n" not in result["reason"]


# --- The real check and the script ---------------------------------------------------------


def test_run_make_check_reports_success_and_failure(repo: Path) -> None:
    ok, _ = stop.run_make_check(repo)
    assert ok is True
    (repo / "Makefile").write_text("check:\n\t@echo boom; exit 1\n", encoding="utf-8")
    ok, output = stop.run_make_check(repo)
    assert ok is False
    assert "boom" in output


def test_a_check_that_hangs_is_stopped_together_with_its_children(repo: Path) -> None:
    """`make` starts children. Killing only `make` would leave them holding the pipe."""
    (repo / "Makefile").write_text("check:\n\t@sh -c 'sleep 60 & sleep 60'\n", encoding="utf-8")
    started = time.monotonic()
    ok, output = stop.run_make_check(repo, timeout_s=1)
    assert ok is False
    assert "did not finish" in output
    assert time.monotonic() - started < 15


def run_script(repo: Path, payload: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(HOOK)],
        input=payload,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
        env={
            "CLAUDE_PROJECT_DIR": str(repo),
            "PATH": "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin",
        },
    )


def test_the_script_prints_a_block_decision_and_exits_zero(repo: Path) -> None:
    (repo / "Makefile").write_text("check:\n\t@echo boom; exit 1\n", encoding="utf-8")
    result = run_script(repo, json.dumps({"session_id": "s1", "stop_hook_active": False}))
    assert result.returncode == 0
    decision = json.loads(result.stdout)
    assert decision["decision"] == "block"
    assert "boom" in decision["reason"]


def test_the_script_is_silent_when_the_check_passes(repo: Path) -> None:
    result = run_script(repo, json.dumps({"session_id": "s1"}))
    assert result.returncode == 0
    assert result.stdout == ""


@pytest.mark.parametrize("payload", ["", "not json", "[1]"])
def test_the_script_never_traps_the_session_on_bad_input(repo: Path, payload: str) -> None:
    result = run_script(repo, payload)
    assert result.returncode == 0


def test_the_script_is_executable_and_runs_on_old_interpreters() -> None:
    assert HOOK.stat().st_mode & 0o111
    source = HOOK.read_text(encoding="utf-8")
    assert source.startswith("#!/usr/bin/env python3\n")
    ast.parse(source, feature_version=(3, 9))
