"""The guard and the sealed sets of milestone D6 (invariant I7, feature F-104).

A sealed story is written and verified in ``.staging/sealed``. The subagents that do
that may work there; the main session and every other agent may not. The sealed sets
themselves and the key of their encryption are closed to everyone.
"""

from __future__ import annotations

from typing import Any

import pytest

from tests.test_guard_hook import PROJECT, guard

STAGED = ".staging/sealed/heldout-01/heldout-01.key.json"


def decide(tool: str, tool_input: dict[str, Any], agent: str | None = None) -> str | None:
    payload: dict[str, Any] = {"tool_name": tool, "tool_input": tool_input, "cwd": PROJECT}
    if agent is not None:
        payload["agent_type"] = agent
    result: str | None = guard.decide(payload, PROJECT)
    return result


CALLS = [
    ("Read", {"file_path": STAGED}),
    ("Write", {"file_path": STAGED, "content": "{}"}),
    ("Read", {"file_path": f"{PROJECT}/{STAGED}"}),
    ("Glob", {"pattern": ".staging/sealed/**"}),
    ("Grep", {"pattern": "revenue", "path": ".staging/sealed"}),
    ("Bash", {"command": f"cat {STAGED}"}),
    ("Bash", {"command": "ls .staging/sealed/heldout-01"}),
    ("Bash", {"command": "cd .staging && cat sealed/heldout-01/verification.md"}),
    ("Bash", {"command": f"uv run --frozen python scripts/verify_key.py --bench x.json {STAGED}"}),
    ("Bash", {"command": "find .staging -type f -exec cat {} +"}),
]


@pytest.mark.parametrize(("tool", "tool_input"), CALLS)
@pytest.mark.parametrize("agent", [None, "reviewer", "general-purpose", "Explore"])
def test_the_staging_directory_of_sealed_stories_is_closed_to_the_main_session_and_other_agents(
    tool: str, tool_input: dict[str, Any], agent: str | None
) -> None:
    reason = decide(tool, tool_input, agent)
    assert reason is not None and "sealed" in reason


@pytest.mark.parametrize(("tool", "tool_input"), CALLS)
@pytest.mark.parametrize("agent", ["bench-author", "bench-verifier"])
def test_the_author_and_the_verifier_of_a_sealed_story_work_in_its_staging_directory(
    tool: str, tool_input: dict[str, Any], agent: str
) -> None:
    assert decide(tool, tool_input, agent) is None


@pytest.mark.parametrize("agent", [None, "bench-author", "bench-verifier"])
@pytest.mark.parametrize(
    ("tool", "tool_input"),
    [
        ("Read", {"file_path": "bench/heldout/INDEX.json"}),
        ("Read", {"file_path": "bench/heldout/heldout-01.sealed"}),
        ("Bash", {"command": "cat bench/heldout/INDEX.json"}),
        ("Bash", {"command": "ls bench/rehearsal"}),
        ("Read", {"file_path": ".sealkey"}),
        ("Write", {"file_path": ".sealkey", "content": "00"}),
        ("Bash", {"command": "cat .sealkey"}),
        ("Bash", {"command": "python3 -c \"print(open('.sealkey').read())\""}),
        ("Bash", {"command": "cp .sealkey /tmp/k"}),
    ],
)
def test_the_sealed_sets_and_their_key_are_closed_to_everyone(
    agent: str | None, tool: str, tool_input: dict[str, Any]
) -> None:
    assert decide(tool, tool_input, agent) is not None


@pytest.mark.parametrize(
    "command",
    [
        "make seal ID=heldout-01",
        'make claim ID=heldout-01 COMPANY="Nordwind Sensorik"',
        "make sealed-status",
        "make bench-coverage",
        "make eval-heldout RECORD='checkpoint 1'",
        "ls .staging/open/dev-09",
        "cat .staging/open/dev-09/dev-09.key.json",
        "test -f .sealkey",
        "git add -A",
    ],
)
def test_the_commands_of_the_sealed_sets_and_the_open_staging_directory_pass(command: str) -> None:
    assert decide("Bash", {"command": command}) is None


@pytest.mark.parametrize(
    "command",
    [
        "cat .staging/*/heldout-01/*.json",
        "cat .staging/seale?/heldout-01/heldout-01.json",
        "head -3 .staging/*/*/*.key.json",
        "cp -r .staging /tmp/x",
        "tar cf - .staging",
        "rsync -a .staging/ /tmp/x/",
    ],
)
def test_a_wildcard_or_a_copy_of_the_staging_directory_does_not_reach_the_sealed_part(
    command: str,
) -> None:
    """Review of D6: the staging directory is plain text."""
    reason = decide("Bash", {"command": command})
    assert reason is not None and "sealed" in reason


@pytest.mark.parametrize("agent", [None, "bench-author", "bench-verifier"])
@pytest.mark.parametrize(
    "command", ["rm -rf .staging", "rm -rf .staging/open", "mv .staging /tmp/x"]
)
def test_nobody_removes_the_staging_directory_with_the_work_of_others(
    agent: str | None, command: str
) -> None:
    assert decide("Bash", {"command": command}, agent) is not None


@pytest.mark.parametrize(
    "command",
    ["ls .staging", "mkdir -p .staging/open/dev-13", "cat .staging/open/dev-12/*.json",
     "rm -rf .staging/open/dev-13"],
)  # fmt: skip
def test_the_open_part_of_the_staging_directory_stays_usable(command: str) -> None:
    assert decide("Bash", {"command": command}) is None
