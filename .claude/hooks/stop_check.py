#!/usr/bin/env python3
"""Stop hook for Claude Code sessions in this repository (brief 9.6).

When a turn is about to end, this runs ``make check``. If it fails, the turn does not
end: Claude Code is sent back to work with the end of the output. After three blocks in
a row within one turn the stop is allowed, because the brief (9.8) says to stop and
report after failing three times at the same problem. The next turn is checked again.

Claude Code reports with ``stop_hook_active`` whether it is already continuing because
a stop hook sent it back; that is what "in a row" is counted by. In case the flag ever
goes missing, a cap per session ends the blocking as well, so a session cannot be
trapped.

A working-tree state that has already passed is not checked again, so turns that change
nothing end at once.

Claude Code passes the event as JSON on stdin. Printing ``{"decision": "block", ...}``
keeps the turn open; printing nothing lets it end. The exit code is always 0: a broken
hook must not trap a session.

Standard library only, and Python 3.9 syntax. Tested by tests/test_stop_hook.py.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import signal
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Callable

STATE_NAME = "redflag-stop-hook.json"
#: Blocks in a row within one turn before the stop is allowed.
MAX_BLOCKS = 3
#: Blocks in one session without a passing check before the hook stops blocking.
MAX_SESSION_BLOCKS = 12
CHECK_TIMEOUT_S = 240
TAIL_LINES = 40
_MAX_HASHED_BYTES = 5_000_000

Check = Callable[[Path], "tuple[bool, str]"]


def run_make_check(root: Path, timeout_s: int = CHECK_TIMEOUT_S) -> tuple[bool, str]:
    """Run ``make check`` in ``root``. Returns whether it passed, and its output."""
    try:
        process = subprocess.Popen(
            ["make", "check"],
            cwd=str(root),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            universal_newlines=True,
            start_new_session=True,  # its own process group, so that all of it can be stopped
        )
    except OSError as error:
        return False, "make check could not be started: %s" % error
    try:
        output, _ = process.communicate(timeout=timeout_s)
    except subprocess.TimeoutExpired:
        # `make` has children, and a child that survives would keep the pipe open.
        with contextlib.suppress(OSError):
            os.killpg(process.pid, signal.SIGKILL)
        with contextlib.suppress(subprocess.TimeoutExpired):
            process.communicate(timeout=5)
        return False, "make check did not finish within %d seconds" % timeout_s
    return process.returncode == 0, output or ""


def _git(root: Path, *args: str) -> bytes | None:
    try:
        done = subprocess.run(
            ["git", *args],
            cwd=str(root),
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return done.stdout if done.returncode == 0 else None


def fingerprint(root: Path) -> str | None:
    """A hash of the commit and of every changed or untracked file. None outside git."""
    status = _git(root, "status", "--porcelain=v1", "-z", "--untracked-files=all")
    if status is None:
        return None
    digest = hashlib.sha256()
    digest.update(_git(root, "rev-parse", "HEAD") or b"no commit yet")
    digest.update(status)
    entries = status.split(b"\0")
    index = 0
    while index < len(entries):
        entry = entries[index]
        index += 1
        if len(entry) < 4:
            continue
        if entry[:1] in (b"R", b"C"):
            index += 1  # the next entry is the path the file was renamed from
        path = root / os.fsdecode(entry[3:])
        try:
            with open(str(path), "rb") as handle:
                digest.update(handle.read(_MAX_HASHED_BYTES))
        except OSError:
            digest.update(b"<unreadable>")
    return digest.hexdigest()


def state_path(root: Path) -> Path:
    """Where the hook remembers what passed and how often it blocked.

    Inside ``.git`` when that is a directory. In a git worktree ``.git`` is a file, and
    some directories are no repository at all: then the state lives in the temporary
    directory, under a name derived from the path. It must live somewhere, or the count
    of blocks would never advance.
    """
    git_dir = root / ".git"
    if git_dir.is_dir():
        return git_dir / STATE_NAME
    digest = hashlib.sha256(str(root.resolve()).encode("utf-8", "replace")).hexdigest()[:16]
    return Path(tempfile.gettempdir()) / ("redflag-stop-hook-%s.json" % digest)


def _load(path: Path) -> dict[str, object]:
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return state if isinstance(state, dict) else {}


def _save(path: Path, state: dict[str, object]) -> None:
    with contextlib.suppress(OSError):  # losing the state costs a repeated check, no more
        path.write_text(json.dumps(state), encoding="utf-8")


def _counts(state: dict[str, object], session: str) -> tuple[int, int]:
    """Blocks in a row in the current turn, and blocks in this session since a pass."""
    failures = state.get("failures")
    record = failures.get(session) if isinstance(failures, dict) else None
    if not isinstance(record, dict):
        return 0, 0
    chain, total = record.get("chain"), record.get("total")
    return (chain if isinstance(chain, int) else 0, total if isinstance(total, int) else 0)


def decide(
    payload: dict[str, object], root: Path, check: Check = run_make_check
) -> dict[str, str] | None:
    """What to print for this stop event: a block decision, a message, or nothing."""
    if not (root / "Makefile").is_file():
        return None
    path = state_path(root)
    state = _load(path)
    mark = fingerprint(root)
    if mark is not None and state.get("passed") == mark:
        return None

    ok, output = check(root)
    if ok:
        _save(path, {"passed": mark, "failures": {}})
        return None

    session = str(payload.get("session_id") or "unknown")
    chain, total = _counts(state, session)
    if not payload.get("stop_hook_active"):
        chain = 0  # a new turn: Claude Code is not continuing because of a stop hook
    chain += 1
    total += 1
    _save(
        path,
        {"passed": state.get("passed"), "failures": {session: {"chain": chain, "total": total}}},
    )

    if total > MAX_SESSION_BLOCKS:
        return {
            "systemMessage": (
                "make check has failed at %d stops in this session without passing once. "
                "The stop hook no longer blocks until it passes (brief 9.8): report the "
                "failure plainly." % total
            )
        }
    if chain > MAX_BLOCKS:
        return {
            "systemMessage": (
                "make check is still failing after %d attempts in this turn. The stop is "
                "allowed (brief 9.8): write down what was tried and report the failure plainly."
                % MAX_BLOCKS
            )
        }
    tail = "\n".join(output.splitlines()[-TAIL_LINES:])
    return {
        "decision": "block",
        "reason": (
            "`make check` fails (block %d of %d before the stop is allowed). Repair it before "
            "ending the turn (brief 9.6). Never weaken a test to get there (invariant I8). If "
            "the same problem has failed three times, write down what you tried and report it "
            "(brief 9.8).\n\nEnd of the output:\n%s" % (chain, MAX_BLOCKS, tail)
        ),
    }


def main() -> int:
    try:
        payload = json.loads(sys.stdin.read() or "{}")
    except ValueError:
        payload = {}
    root = Path(os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd())
    try:
        result = decide(payload if isinstance(payload, dict) else {}, root)
    except Exception as error:  # noqa: BLE001 - a broken hook must not trap the session
        result = {"systemMessage": "the stop hook failed: %s: %s" % (type(error).__name__, error)}
    if result:
        sys.stdout.write(json.dumps(result) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
