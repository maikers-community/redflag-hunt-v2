"""State lives in files (brief 9.1). They exist, they are seeded, and the brief itself
is the text Johannes handed over."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

import pytest

from tests.conftest import REPO_ROOT

DOCS = REPO_ROOT / "docs"
#: docs/MASTERPLAN.md, version 1.0 of 25 November 2026. The brief is never edited; a new
#: version from Johannes changes this hash together with a decision entry.
MASTERPLAN_SHA256 = "b0090768179bc9cb7d9cf5810b1c2478b93b49a3f25c8082879754455e70a692"


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_the_brief_is_unchanged() -> None:
    digest = hashlib.sha256((DOCS / "MASTERPLAN.md").read_bytes()).hexdigest()
    assert digest == MASTERPLAN_SHA256


def test_the_challenge_document_is_in_the_repository() -> None:
    files = list((DOCS / "challenge").iterdir())
    assert any(path.suffix == ".docx" for path in files)
    text = read(DOCS / "challenge" / "challenge.txt")
    assert "Red Flag Hunt" in text
    assert "not_verifiable" in text


@pytest.mark.parametrize(
    "label",
    ["Milestone:", "Last session:", "Kit:", "Scores:", "Spend:", "Next:", "Provisional:",
     "Open questions:"],
)  # fmt: skip
def test_state_has_every_line_of_the_brief_example(label: str) -> None:
    lines = read(DOCS / "STATE.md").splitlines()
    assert lines[0] == "# State"
    assert any(line.startswith(label) for line in lines), label


def test_state_fits_on_one_page() -> None:
    assert len(read(DOCS / "STATE.md").splitlines()) <= 60


def test_the_journal_has_an_entry_for_the_first_session() -> None:
    assert re.search(r"^## 2026-11-25\b", read(DOCS / "JOURNAL.md"), re.MULTILINE)


def test_assumptions_are_seeded_with_a_status_per_row() -> None:
    text = read(DOCS / "ASSUMPTIONS.md")
    for number in range(1, 15):
        rows = [line for line in text.splitlines() if line.startswith(f"| U{number} |")]
        assert len(rows) == 1, f"U{number}"
        status = rows[0].rstrip("|").rsplit("|", 1)[-1].strip()
        assert status in {"open", "confirmed", "refuted"}, rows[0]


def test_experiments_are_seeded() -> None:
    text = read(DOCS / "EXPERIMENTS.md")
    for number in range(1, 11):
        assert re.search(rf"^## E-{number:02d}\b", text, re.MULTILINE), f"E-{number:02d}"


def test_decisions_are_dated_and_numbered_without_gaps() -> None:
    headings = re.findall(
        r"^## (D-\d{3}) · (\d{4}-\d{2}-\d{2}) · .+$", read(DOCS / "DECISIONS.md"), re.MULTILINE
    )
    assert len(headings) >= 15
    assert [h[0] for h in headings] == [f"D-{n:03d}" for n in range(1, len(headings) + 1)]


def test_every_dependency_has_a_decision_line_with_its_licence() -> None:
    import tomllib

    project = tomllib.loads(read(REPO_ROOT / "pyproject.toml"))
    names = [
        requirement.split("==")[0]
        for requirement in [
            *project["project"]["dependencies"],
            *project["dependency-groups"]["dev"],
        ]
    ]
    decisions = read(DOCS / "DECISIONS.md")
    for name in names:
        assert re.search(rf"^\| `{re.escape(name)}` \| .+ \| .+ \|$", decisions, re.MULTILINE), name


def test_every_question_carries_a_default_assumption() -> None:
    text = read(DOCS / "QUESTIONS.md")
    blocks = re.split(r"^## ", text, flags=re.MULTILINE)[1:]
    questions = [block for block in blocks if block.startswith("Q-")]
    assert questions
    for block in questions:
        assert "**Default:**" in block, block.splitlines()[0]
        assert "**Answer:**" in block, block.splitlines()[0]


def test_the_leaderboard_exists() -> None:
    assert "| Date |" in read(REPO_ROOT / "evals" / "LEADERBOARD.md")
