"""The Claude Code configuration of this repository (brief 9.5 to 9.7 and section 13):
guards in settings.json, the three session skills, the three subagents, and CLAUDE.md."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest

from tests.conftest import REPO_ROOT

CLAUDE = REPO_ROOT / ".claude"


def mentions(text: str, phrase: str) -> bool:
    """Whether ``text`` contains ``phrase``, whatever the line wrapping and letter case."""
    return " ".join(phrase.split()).lower() in " ".join(text.split()).lower()


def front_matter(path: Path) -> tuple[dict[str, str], str]:
    """The `key: value` lines between the first two `---` lines, and the text after them."""
    text = path.read_text(encoding="utf-8")
    assert text.startswith("---\n"), f"{path} has no front matter"
    header, _, body = text[4:].partition("\n---\n")
    fields = dict(line.split(": ", 1) for line in header.splitlines() if line.strip())
    for key, value in fields.items():
        # Claude Code skips a file whose front matter is not valid YAML. These values are
        # plain scalars, so they must not contain what YAML would read as syntax.
        assert ": " not in value and " #" not in value, f"{path}: {key} needs quoting"
        assert value[0] not in "[]{}*&!|>'\"%@`", f"{path}: {key} starts with YAML syntax"
    return fields, body


# --- settings.json -------------------------------------------------------------------------


@pytest.fixture(scope="module")
def settings() -> dict[str, Any]:
    document: dict[str, Any] = json.loads((CLAUDE / "settings.json").read_text(encoding="utf-8"))
    return document


@pytest.mark.parametrize(
    "rule",
    [
        "Read(.env)",
        "Read(/bench/heldout/**)",
        "Read(/bench/rehearsal/**)",
        "Edit(/bench/heldout/**)",
        "Edit(/bench/rehearsal/**)",
        "Edit(/vendor/kit/**)",
        "Edit(/docs/MASTERPLAN.md)",
        "Bash(git push --force *)",
        "Bash(git push -f *)",
        "Bash(gh repo edit *)",
        "Bash(gh repo delete *)",
    ],
)
def test_the_deny_rules_of_brief_9_6_are_present(settings: dict[str, Any], rule: str) -> None:
    assert rule in settings["permissions"]["deny"]


def test_the_env_example_file_is_not_denied(settings: dict[str, Any]) -> None:
    deny = settings["permissions"]["deny"]
    assert "Read(.env.example)" not in deny
    # A wildcard over `.env.*` would also hide the example file unless it is carved out.
    if "Read(.env.*)" in deny:
        assert deny.index("Read(!.env.example)") > deny.index("Read(.env.*)")


def test_nothing_is_allowed_wholesale(settings: dict[str, Any]) -> None:
    allow = settings["permissions"].get("allow", [])
    assert not {"Bash", "Bash(*)", "Read", "Edit", "*"}.intersection(allow)
    assert settings["permissions"].get("defaultMode") != "bypassPermissions"
    assert "sandbox" not in settings  # see docs/DECISIONS.md: the pipeline needs the network


def hook_commands(settings: dict[str, Any], event: str) -> list[dict[str, Any]]:
    return [hook for group in settings["hooks"][event] for hook in group["hooks"]]


def test_the_guard_runs_before_every_file_and_shell_tool(settings: dict[str, Any]) -> None:
    (group,) = settings["hooks"]["PreToolUse"]
    matched = set(group["matcher"].split("|"))
    assert {"Bash", "Read", "Edit", "Write", "NotebookEdit", "Glob", "Grep"} <= matched
    (hook,) = group["hooks"]
    assert hook["type"] == "command"
    assert hook["command"] == "${CLAUDE_PROJECT_DIR}/.claude/hooks/guard.py"
    assert hook["args"] == []  # exec form: no shell between Claude Code and the guard
    assert hook["onFailure"] == "block"  # a guard that cannot run refuses


def test_the_stop_hook_runs_make_check_with_enough_time(settings: dict[str, Any]) -> None:
    (hook,) = hook_commands(settings, "Stop")
    assert hook["command"] == "${CLAUDE_PROJECT_DIR}/.claude/hooks/stop_check.py"
    assert hook["timeout"] >= 240


def test_hook_scripts_exist(settings: dict[str, Any]) -> None:
    for event in ("PreToolUse", "Stop"):
        for hook in hook_commands(settings, event):
            script = hook["command"].replace("${CLAUDE_PROJECT_DIR}", str(REPO_ROOT))
            assert Path(script).is_file(), script


# --- Skills --------------------------------------------------------------------------------

SKILLS = {
    "session-start": ["git status", "docs/STATE.md", "docs/JOURNAL.md", "docs/QUESTIONS.md",
                      "make check", "kit-intake", "make smoke", "German"],
    "session-end": ["make check", "reviewer", "backlog/features.json", "docs/STATE.md",
                    "docs/JOURNAL.md", "git push", "tag", "German", "25 lines", "spend"],
    "kit-intake": ["vendor/kit/", "kit_manifest.py --write", "docs/KIT_NOTES.md",
                   "docs/ASSUMPTIONS.md", "adapters", "1,000", "baseline", "LEADERBOARD",
                   "key format"],
}  # fmt: skip


@pytest.mark.parametrize("name", sorted(SKILLS))
def test_each_skill_has_front_matter_and_its_steps(name: str) -> None:
    fields, body = front_matter(CLAUDE / "skills" / name / "SKILL.md")
    assert fields["name"] == name
    # The description says when to use the skill and nothing about how it works, so that
    # the steps are read from the body and not guessed from the description.
    assert fields["description"].startswith("Use when ")
    assert len(fields["description"]) <= 500
    for required in SKILLS[name]:
        assert mentions(body, required), f"{name} does not mention {required!r}"
    assert len(body.split()) <= 700


# --- Subagents -----------------------------------------------------------------------------

AGENTS = {
    "reviewer": ["correctness", "docs/MASTERPLAN.md", "backlog/features.json", "style",
                 "invariant"],
    "bench-author": ["bench/AUTHORING.md", "exercise material", "identifiers and tags",
                     "sealed", "real compan"],
    "bench-verifier": ["did not write", "matcher", "admissib", "independent source",
                       "blind", "80%", "15 queries"],
}  # fmt: skip


@pytest.mark.parametrize("name", sorted(AGENTS))
def test_each_subagent_is_defined(name: str) -> None:
    fields, body = front_matter(CLAUDE / "agents" / f"{name}.md")
    assert fields["name"] == name
    assert fields["description"].strip()
    assert fields["tools"].strip()
    for required in AGENTS[name]:
        assert mentions(body, required), f"{name} does not mention {required!r}"


def test_the_reviewer_has_read_only_tools() -> None:
    fields, _ = front_matter(CLAUDE / "agents" / "reviewer.md")
    tools = {tool.strip() for tool in fields["tools"].split(",")}
    assert tools <= {"Read", "Grep", "Glob"}


def test_the_verifier_cannot_edit_what_it_checks() -> None:
    fields, _ = front_matter(CLAUDE / "agents" / "bench-verifier.md")
    tools = {tool.strip() for tool in fields["tools"].split(",")}
    assert not tools.intersection({"Edit", "Write", "NotebookEdit"})


# --- CLAUDE.md -----------------------------------------------------------------------------


def test_claude_md_is_short_and_points_to_the_right_places() -> None:
    text = (REPO_ROOT / "CLAUDE.md").read_text(encoding="utf-8")
    assert len(text.splitlines()) < 80
    required_phrases = [
        "docs/MASTERPLAN.md",
        "docs/STATE.md",
        "backlog/features.json",
        "make check",
        "session-start",
        "session-end",
        "kit-intake",
        "German",
    ]
    for required in required_phrases:
        assert required in text, required
    for number in range(1, 10):
        assert re.search(rf"\bI{number}\b", text), f"invariant I{number} is missing"
