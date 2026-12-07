"""Scans the files git would commit for strings that look like keys (invariant I6).

Run by ``tests/test_repo_hygiene.py`` as part of ``make check``. A finding names the
file, the line and the kind of key, never the string itself.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

PATTERNS: dict[str, re.Pattern[str]] = {
    "Anthropic API key": re.compile(r"sk-ant-[A-Za-z0-9_\-]{20,}"),
    "OpenAI API key": re.compile(r"sk-(?:proj-)?[A-Za-z0-9_\-]{32,}"),
    "Google API key": re.compile(r"AIza[0-9A-Za-z_\-]{35}"),
    "Tavily API key": re.compile(r"tvly-[A-Za-z0-9_\-]{20,}"),
    "Brave API key": re.compile(r"BSA[A-Za-z0-9_\-]{24,}"),
    "GitHub token": re.compile(r"gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{50,}"),
    "private key": re.compile(r"-----BEGIN (?:[A-Z ]+ )?PRIVATE KEY-----"),
    "quoted secret": re.compile(
        r"""(?i)(?:api[_-]?key|secret|token|passw(?:or)?d)["']?\s*[:=]\s*["'][A-Za-z0-9_\-/+]{32,}["']"""
    ),
}
MAX_BYTES = 2_000_000


def find_secrets(text: str) -> list[tuple[int, str]]:
    """Line numbers and kinds of the key-like strings in ``text``."""
    found = []
    for number, line in enumerate(text.splitlines(), start=1):
        for kind, pattern in PATTERNS.items():
            if pattern.search(line):
                found.append((number, kind))
    return found


def committable_files(root: Path) -> list[Path]:
    """Tracked files plus untracked files that are not ignored."""
    listed = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        cwd=root,
        capture_output=True,
        check=True,
    )
    names = [name for name in listed.stdout.decode("utf-8", "replace").split("\0") if name]
    return [root / name for name in names if (root / name).is_file()]


def scan(root: Path) -> list[str]:
    findings: list[str] = []
    for path in committable_files(root):
        if path.stat().st_size > MAX_BYTES:
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        findings.extend(
            f"{path.relative_to(root).as_posix()}:{number}: looks like a {kind}"
            for number, kind in find_secrets(text)
        )
    return findings


def main() -> int:
    findings = scan(Path(__file__).resolve().parent.parent)
    for finding in findings:
        sys.stdout.write(finding + "\n")
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
