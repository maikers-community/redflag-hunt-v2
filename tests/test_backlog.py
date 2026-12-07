"""The feature list is the definition of done (brief 9.2). It must validate, cover every
milestone, and stay append-only: only `passes` and `evidence` of an entry may change."""

from __future__ import annotations

import copy
import json
import subprocess
from pathlib import Path
from typing import Any

import check_backlog as cb
import pytest

Feature = dict[str, Any]


@pytest.fixture(scope="module")
def document(repo_root_module: Path) -> dict[str, Any]:
    return cb.load(repo_root_module / "backlog" / "features.json")


@pytest.fixture(scope="module")
def repo_root_module() -> Path:
    return Path(__file__).resolve().parent.parent


def feature(number: int, **changes: Any) -> Feature:
    base: Feature = {
        "id": f"F-{number:03d}",
        "milestone": "D1",
        "area": "run",
        "tier": "build",
        "description": "A capability that can be verified by a command.",
        "acceptance": ["pytest tests/test_something.py passes"],
        "refs": ["10.D1"],
        "passes": False,
        "evidence": "",
    }
    base.update(changes)
    return base


# --- The real file -------------------------------------------------------------------------


def test_the_feature_list_validates_against_its_schema(
    document: dict[str, Any], repo_root_module: Path
) -> None:
    assert cb.schema_violations(document, repo_root_module / "backlog") == []


def test_the_feature_list_is_numbered_and_covers_every_milestone(document: dict[str, Any]) -> None:
    assert cb.structure_violations(document["features"]) == []


def test_the_size_is_in_the_expected_order_of_magnitude(document: dict[str, Any]) -> None:
    assert 80 <= len(document["features"]) <= 200


def test_d1_to_d11_each_have_exit_criteria(document: dict[str, Any]) -> None:
    for milestone in [f"D{n}" for n in range(1, 12)]:
        exits = [
            f for f in document["features"] if f["milestone"] == milestone and f["tier"] == "exit"
        ]
        assert len(exits) >= 3, milestone


def test_the_history_in_git_is_append_only(repo_root_module: Path) -> None:
    inside = subprocess.run(
        ["git", "rev-parse", "--is-inside-work-tree"],
        cwd=repo_root_module,
        capture_output=True,
        text=True,
        check=False,
    )
    if inside.returncode != 0:
        pytest.skip("not a git checkout")
    assert cb.history_violations(repo_root_module) == []


def test_the_amendments_file_is_well_formed(repo_root_module: Path) -> None:
    amendments = json.loads(
        (repo_root_module / "backlog" / "amendments.json").read_text(encoding="utf-8")
    )
    for entry in amendments["amendments"]:
        assert set(entry) == {"id", "decision", "agreed", "sha256"}, entry
        assert entry["decision"].startswith("D-")


# --- Schema rules --------------------------------------------------------------------------


def as_document(features: list[Feature]) -> dict[str, Any]:
    padding = [feature(n) for n in range(len(features) + 1, 81)]
    return {"about": "x", "features": features + padding}


def test_a_passing_entry_needs_evidence(repo_root_module: Path) -> None:
    schema_dir = repo_root_module / "backlog"
    assert cb.schema_violations(as_document([feature(1, passes=True)]), schema_dir) != []
    with_evidence = feature(1, passes=True, evidence="$ pytest -q tests/x.py\n3 passed in 0.1s")
    assert cb.schema_violations(as_document([with_evidence]), schema_dir) == []


def test_an_open_entry_carries_no_evidence(repo_root_module: Path) -> None:
    document = as_document([feature(1, evidence="looks done to me")])
    assert cb.schema_violations(document, repo_root_module / "backlog") != []


@pytest.mark.parametrize(
    "changes",
    [
        {"id": "F-1"},
        {"milestone": "D12"},
        {"area": "misc"},
        {"tier": "nice-to-have"},
        {"description": "too short"},
        {"acceptance": []},
        {"refs": []},
        {"extra": 1},
    ],
)
def test_malformed_entries_are_rejected(repo_root_module: Path, changes: dict[str, Any]) -> None:
    document = as_document([feature(1, **changes)])
    assert cb.schema_violations(document, repo_root_module / "backlog") != []


# --- Structure -----------------------------------------------------------------------------


def covering_features() -> list[Feature]:
    features: list[Feature] = []
    for milestone in cb.MILESTONES:
        for tier in ("exit", "build", "build"):
            features.append(feature(len(features) + 1, milestone=milestone, tier=tier))
    return features


def test_a_covering_list_has_no_structure_violations() -> None:
    assert cb.structure_violations(covering_features()) == []


def test_ids_must_count_up_without_gaps() -> None:
    features = covering_features()
    features[3]["id"] = "F-099"
    assert any("F-004" in v for v in cb.structure_violations(features))


def test_every_milestone_needs_entries_and_an_exit_criterion() -> None:
    without_d7 = [f for f in covering_features() if f["milestone"] != "D7"]
    for number, entry in enumerate(without_d7, start=1):
        entry["id"] = f"F-{number:03d}"
    assert any("D7" in v for v in cb.structure_violations(without_d7))

    no_exit = covering_features()
    for entry in no_exit:
        if entry["milestone"] == "D4":
            entry["tier"] = "build"
    assert any("D4" in v and "exit" in v for v in cb.structure_violations(no_exit))


# --- Append-only ---------------------------------------------------------------------------


OLD = [feature(1), feature(2), feature(3)]


def test_no_change_is_fine() -> None:
    assert cb.append_only_violations(OLD, copy.deepcopy(OLD), {}) == []


def test_passes_and_evidence_may_change() -> None:
    new = copy.deepcopy(OLD)
    new[1]["passes"] = True
    new[1]["evidence"] = "$ make check\nexit 0"
    assert cb.append_only_violations(OLD, new, {}) == []


def test_entries_may_be_appended() -> None:
    assert cb.append_only_violations(OLD, [*copy.deepcopy(OLD), feature(4)], {}) == []


def test_removing_an_entry_is_a_violation() -> None:
    violations = cb.append_only_violations(OLD, [OLD[0], OLD[2]], {})
    assert any("F-002" in v and "removed" in v for v in violations)


def test_reordering_is_a_violation() -> None:
    violations = cb.append_only_violations(OLD, [OLD[1], OLD[0], OLD[2]], {})
    assert violations != []


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("description", "A weaker capability that is easier to claim as done."),
        ("acceptance", ["it seems to work"]),
        ("milestone", "D11"),
        ("tier", "depth"),
        ("area", "docs"),
        ("refs", ["12"]),
    ],
)
def test_changing_a_fixed_field_is_a_violation(field: str, value: Any) -> None:
    new = copy.deepcopy(OLD)
    new[2][field] = value
    violations = cb.append_only_violations(OLD, new, {})
    assert len(violations) == 1
    assert "F-003" in violations[0] and field in violations[0]


def test_an_amendment_with_the_matching_hash_allows_the_change() -> None:
    new = copy.deepcopy(OLD)
    new[2]["acceptance"] = ["pytest tests/test_renamed.py passes"]
    assert cb.append_only_violations(OLD, new, {"F-003": cb.fixed_hash(new[2])}) == []


def test_an_amendment_does_not_cover_a_later_change() -> None:
    amended = copy.deepcopy(OLD)
    amended[2]["acceptance"] = ["pytest tests/test_renamed.py passes"]
    amendments = {"F-003": cb.fixed_hash(amended[2])}
    later = copy.deepcopy(amended)
    later[2]["acceptance"] = ["nothing to check"]
    assert cb.append_only_violations(OLD, later, amendments) != []


def test_the_fixed_hash_ignores_passes_and_evidence() -> None:
    done = feature(1, passes=True, evidence="$ make check\nexit 0")
    assert cb.fixed_hash(done) == cb.fixed_hash(feature(1))
    assert cb.fixed_hash(feature(1, description="Another capability, also verifiable.")) != (
        cb.fixed_hash(feature(1))
    )


# --- Listing open features -----------------------------------------------------------------


def test_open_features_of_a_milestone_are_listed_exit_criteria_first() -> None:
    features = [
        feature(1, milestone="D1", tier="build"),
        feature(2, milestone="D1", tier="exit"),
        feature(3, milestone="D1", tier="exit", passes=True, evidence="$ make check -> exit 0, ok"),
        feature(4, milestone="D2", tier="exit"),
        feature(5, milestone="D1", tier="depth"),
    ]
    lines = cb.open_features(features, "D1")
    assert [line.split()[0] for line in lines] == ["F-002", "F-001", "F-005"]
    assert "exit" in lines[0] and "build" in lines[1] and "depth" in lines[2]


def test_a_milestone_without_open_features_gives_an_empty_list() -> None:
    assert cb.open_features([feature(1, milestone="D1")], "D9") == []


# --- History across several commits ---------------------------------------------------------


def git_in(root: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.org", *args],
        cwd=root,
        check=True,
        capture_output=True,
    )


def write_backlog(root: Path, features: list[Feature], amendments: list[dict[str, str]]) -> None:
    (root / "backlog").mkdir(exist_ok=True)
    (root / "backlog" / "features.json").write_text(
        json.dumps({"about": "x", "features": features}), encoding="utf-8"
    )
    (root / "backlog" / "amendments.json").write_text(
        json.dumps({"about": "x", "amendments": amendments}), encoding="utf-8"
    )


@pytest.fixture
def tagged_repo(tmp_path: Path) -> Path:
    """A repository whose feature list was tagged `m0` and then weakened two commits ago."""
    root = tmp_path / "repo"
    root.mkdir()
    git_in(root, "init", "-q", "-b", "main")
    write_backlog(root, copy.deepcopy(OLD), [])
    git_in(root, "add", "-A")
    git_in(root, "commit", "-q", "-m", "features")
    git_in(root, "tag", "m0")

    weakened = copy.deepcopy(OLD)
    weakened[1]["acceptance"] = ["it seems to work"]
    write_backlog(root, weakened, [])
    git_in(root, "commit", "-q", "-am", "weaken F-002")
    for number in (1, 2):  # two more commits: the change is now older than HEAD~1
        (root / f"note{number}.txt").write_text("x", encoding="utf-8")
        git_in(root, "add", "-A")
        git_in(root, "commit", "-q", "-m", f"note {number}")
    return root


def test_a_change_made_several_commits_ago_is_found_through_the_milestone_tag(
    tagged_repo: Path,
) -> None:
    violations = cb.history_violations(tagged_repo)
    assert len(violations) == 1
    assert "since m0" in violations[0]
    assert "F-002" in violations[0] and "acceptance" in violations[0]


def test_the_newest_milestone_tag_is_the_baseline(tagged_repo: Path) -> None:
    assert cb.history_refs(tagged_repo) == ["HEAD", "HEAD~1", "m0"]
    git_in(tagged_repo, "tag", "m1")  # the weakened list is now the tagged state
    assert cb.history_refs(tagged_repo)[-1] == "m1"
    assert cb.history_violations(tagged_repo) == []


def test_an_approved_amendment_also_satisfies_the_tag_baseline(tagged_repo: Path) -> None:
    current = cb.load(tagged_repo / "backlog" / "features.json")["features"]
    amendment = {
        "id": "F-002",
        "decision": "D-099",
        "agreed": "2026-11-30",
        "sha256": cb.fixed_hash(current[1]),
    }
    write_backlog(tagged_repo, current, [amendment])
    assert cb.history_violations(tagged_repo) == []


def test_a_repository_without_tags_compares_with_the_last_commits_only(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    git_in(root, "init", "-q", "-b", "main")
    write_backlog(root, copy.deepcopy(OLD), [])
    git_in(root, "add", "-A")
    git_in(root, "commit", "-q", "-m", "features")
    assert cb.history_refs(root) == ["HEAD", "HEAD~1"]
    assert cb.history_violations(root) == []


def test_a_milestone_tag_that_lies_ahead_of_the_checked_out_commit_is_no_baseline(
    tmp_path: Path,
) -> None:
    """Found on 2026-11-26. The tag `m0` was set on an older commit after `m1` existed,
    and the run of continuous integration for that older commit failed: its feature list
    was compared with `m1`, a later state, and every entry appended since looked removed.
    The same would happen to anyone who checks out an older commit."""
    root = tmp_path / "repo"
    root.mkdir()
    git_in(root, "init", "-q", "-b", "main")
    write_backlog(root, copy.deepcopy(OLD), [])
    git_in(root, "add", "-A")
    git_in(root, "commit", "-q", "-m", "features")
    git_in(root, "tag", "m0")
    longer = [*copy.deepcopy(OLD), {**copy.deepcopy(OLD[-1]), "id": f"F-{len(OLD) + 1:03d}"}]
    write_backlog(root, longer, [])
    git_in(root, "commit", "-q", "-am", "append a feature")
    git_in(root, "tag", "m1")
    assert cb.history_refs(root)[-1] == "m1"
    assert cb.history_violations(root) == []

    git_in(root, "checkout", "-q", "m0")  # an older state, with a newer tag in the repository
    assert cb.history_refs(root) == ["HEAD", "HEAD~1", "m0"]
    assert cb.history_violations(root) == []
