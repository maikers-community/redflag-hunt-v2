"""Nothing secret or confidential leaves the private repository (invariant I6), and the
supply chain stays pinned (brief 6.9)."""

from __future__ import annotations

import os
import re
import subprocess
import time
import tomllib
from pathlib import Path

import check_secrets
import pytest

from tests.conftest import REPO_ROOT

PRE_PUSH = REPO_ROOT / ".githooks" / "pre-push"


def git(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args], cwd=REPO_ROOT, capture_output=True, text=True, check=False
    )


needs_git = pytest.mark.skipif(
    git("rev-parse", "--is-inside-work-tree").returncode != 0, reason="not a git checkout"
)


# --- Ignore files --------------------------------------------------------------------------


@needs_git
@pytest.mark.parametrize("name", [".env", ".env.local", ".env.event", "out/x/output.json"])
def test_secret_files_and_run_outputs_are_ignored_by_git(name: str) -> None:
    assert git("check-ignore", "-q", name).returncode == 0, name


@needs_git
@pytest.mark.parametrize("name", [".env.example", "src/redflag/cli.py", "docs/STATE.md"])
def test_ordinary_files_are_not_ignored(name: str) -> None:
    assert git("check-ignore", "-q", name).returncode == 1, name


def test_the_search_ignore_file_covers_secrets_and_sealed_sets() -> None:
    lines = (REPO_ROOT / ".ignore").read_text(encoding="utf-8").splitlines()
    for required in ("bench/heldout/", "bench/rehearsal/", ".env", ".env.*", "!.env.example"):
        assert required in lines, required


def test_sealed_sets_never_show_in_diffs() -> None:
    lines = (REPO_ROOT / ".gitattributes").read_text(encoding="utf-8").splitlines()
    assert "bench/heldout/** -diff" in lines
    assert "bench/rehearsal/** -diff" in lines


# --- Key-like strings ----------------------------------------------------------------------


def fake(prefix: str, length: int) -> str:
    """A key-shaped string that never appears literally in this file."""
    return prefix + "aB3x" * (length // 4)


@pytest.mark.parametrize(
    "line",
    [
        "ANTHROPIC_API_KEY=" + fake("sk-ant-", 40),
        "OPENAI_API_KEY=" + fake("sk-proj-", 48),
        "key: " + fake("sk-", 48),
        "GOOGLE=" + fake("AIza", 36)[:39],
        "TAVILY=" + fake("tvly-", 32),
        "BRAVE=" + fake("BSA", 28),
        "token " + fake("ghp_", 36),
        "-----BEGIN " + "RSA PRIVATE KEY-----",
        "-----BEGIN " + "PRIVATE KEY-----",
        'api_key = "' + fake("", 40) + '"',
        '"secret": \'' + fake("", 36) + "'",
    ],
)
def test_the_scanner_recognises_key_like_strings(line: str) -> None:
    assert check_secrets.find_secrets("first line\n" + line + "\n") != []


@pytest.mark.parametrize(
    "line",
    [
        "ANTHROPIC_API_KEY=",
        "uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1",
        'hash = "sha256:' + "ab12" * 16 + '"',
        "api_key = load_key()",
        "the secret is in .env",
        "token = 'short'",
        "sk-ant-[A-Za-z0-9_-]{20,}",
    ],
)
def test_the_scanner_leaves_ordinary_lines_alone(line: str) -> None:
    assert check_secrets.find_secrets(line) == []


@needs_git
def test_no_committable_file_holds_a_key_like_string() -> None:
    assert check_secrets.scan(REPO_ROOT) == []


@needs_git
def test_no_committable_file_is_large() -> None:
    large = [
        str(path.relative_to(REPO_ROOT))
        for path in check_secrets.committable_files(REPO_ROOT)
        if path.stat().st_size > 2_000_000
    ]
    assert large == []


# --- Entry points --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "name", ["run", ".githooks/pre-push", ".claude/hooks/guard.py", ".claude/hooks/stop_check.py"]
)
def test_entry_points_are_executable(name: str) -> None:
    assert os.access(REPO_ROOT / name, os.X_OK), name


# --- The pre-push hook ---------------------------------------------------------------------


def push(
    tmp_path: Path, gh_script: str | None, **extra_env: str
) -> subprocess.CompletedProcess[str]:
    """Run the hook with a stand-in `gh` (or none) on the PATH."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    if gh_script is not None:
        gh = bin_dir / "gh"
        gh.write_text("#!/bin/sh\n" + gh_script + "\n", encoding="utf-8")
        gh.chmod(0o755)
    env = {"PATH": f"{bin_dir}:/usr/bin:/bin", **extra_env}
    return subprocess.run(
        ["sh", str(PRE_PUSH), "origin", "https://github.com/someone/redflag-hunt.git"],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def test_pre_push_allows_a_private_repository(tmp_path: Path) -> None:
    result = push(tmp_path, 'echo "true"')
    assert result.returncode == 0, result.stderr


def test_pre_push_asks_about_the_remote_it_is_pushing_to(tmp_path: Path) -> None:
    result = push(tmp_path, 'echo "$@" > "$(dirname "$0")/args"; echo "true"')
    assert result.returncode == 0
    args = (tmp_path / "bin" / "args").read_text(encoding="utf-8")
    assert "repo view https://github.com/someone/redflag-hunt.git" in args
    assert "isPrivate" in args


@pytest.mark.parametrize("gh_script", ['echo "false"', "exit 1", 'echo ""', 'echo "True"'])
def test_pre_push_refuses_when_privacy_is_not_confirmed(tmp_path: Path, gh_script: str) -> None:
    result = push(tmp_path, gh_script)
    assert result.returncode == 1
    assert "refused" in result.stderr


def test_pre_push_refuses_without_the_github_cli(tmp_path: Path) -> None:
    result = push(tmp_path, None)
    assert result.returncode == 1
    assert "refused" in result.stderr


def test_pre_push_can_be_overridden_explicitly(tmp_path: Path) -> None:
    result = push(tmp_path, 'echo "false"', REDFLAG_PUSH_UNVERIFIED="1")
    assert result.returncode == 0
    assert "WARNING" in result.stderr


def test_pre_push_does_not_wait_for_ever_for_github(tmp_path: Path) -> None:
    """Without network the GitHub CLI can hang. The push is then refused, not stuck."""
    started = time.monotonic()
    result = push(tmp_path, "sleep 60", REDFLAG_PREPUSH_TIMEOUT_S="1")
    assert result.returncode == 1
    assert "refused" in result.stderr
    assert time.monotonic() - started < 15


def test_pre_push_parses_as_posix_sh() -> None:
    subprocess.run(["sh", "-n", str(PRE_PUSH)], check=True)


# --- Supply chain --------------------------------------------------------------------------


def test_direct_dependencies_are_pinned_exactly() -> None:
    project = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    requirements = [
        *project["project"]["dependencies"],
        *project["dependency-groups"]["dev"],
    ]
    assert requirements
    for requirement in requirements:
        assert re.fullmatch(r"[A-Za-z0-9_.\-]+==[0-9][A-Za-z0-9.]*", requirement), requirement


def test_every_locked_package_has_hashes() -> None:
    lock = tomllib.loads((REPO_ROOT / "uv.lock").read_text(encoding="utf-8"))
    packages = [p for p in lock["package"] if "registry" in p.get("source", {})]
    assert len(packages) >= 5
    for package in packages:
        files = [*package.get("wheels", []), *([package["sdist"]] if "sdist" in package else [])]
        assert files, package["name"]
        assert all(f["hash"].startswith("sha256:") for f in files), package["name"]


def test_no_llm_gateway_package_is_locked() -> None:
    lock = tomllib.loads((REPO_ROOT / "uv.lock").read_text(encoding="utf-8"))
    names = {package["name"].lower() for package in lock["package"]}
    assert names.isdisjoint({"litellm", "portkey-ai", "openrouter", "aisuite", "langchain"})


def test_ci_pins_its_actions_and_uses_no_secrets() -> None:
    workflow = (REPO_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    uses = re.findall(r"uses:\s*(\S+)", workflow)
    assert uses
    for action in uses:
        assert re.fullmatch(r"[\w.\-]+/[\w.\-]+@[0-9a-f]{40}", action), action
    assert "secrets." not in workflow
    assert re.search(r"^permissions:\s*\n\s+contents: read\s*$", workflow, re.MULTILINE)
