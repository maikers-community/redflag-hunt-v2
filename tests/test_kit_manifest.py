"""Invariant I4: the organiser's kit under vendor/kit/ is never changed.

At kit intake a manifest with the SHA-256 of every kit file is written next to the kit.
From then on this test fails when a kit file changes, disappears or gains a neighbour.
"""

from __future__ import annotations

import json
from pathlib import Path

import kit_manifest as km
import pytest

from tests.conftest import REPO_ROOT


def make_kit(root: Path, files: dict[str, str]) -> Path:
    kit = root / "vendor" / "kit"
    for name, content in files.items():
        path = kit / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    return kit


FILES = {"README.md": "kit", "scorer.py": "print('score')", "data/practice.json": "{}"}


def test_the_repository_kit_is_untouched() -> None:
    """Passes while there is no kit; after intake it compares the kit with its manifest."""
    assert km.violations(REPO_ROOT) == []


def test_no_kit_and_no_manifest_is_fine(tmp_path: Path) -> None:
    assert km.violations(tmp_path) == []


def test_a_kit_without_a_manifest_is_a_violation(tmp_path: Path) -> None:
    make_kit(tmp_path, FILES)
    problems = km.violations(tmp_path)
    assert len(problems) == 1
    assert "kit intake" in problems[0]


def test_a_written_manifest_matches_the_kit(tmp_path: Path) -> None:
    make_kit(tmp_path, FILES)
    km.write_manifest(tmp_path)
    manifest = json.loads((tmp_path / "vendor" / "kit.manifest.json").read_text(encoding="utf-8"))
    assert sorted(manifest["files"]) == sorted(FILES)
    assert all(len(digest) == 64 for digest in manifest["files"].values())
    assert km.violations(tmp_path) == []


def test_a_changed_file_is_a_violation(tmp_path: Path) -> None:
    kit = make_kit(tmp_path, FILES)
    km.write_manifest(tmp_path)
    (kit / "scorer.py").write_text("print('score') ", encoding="utf-8")
    assert km.violations(tmp_path) == ["vendor/kit/scorer.py was changed"]


def test_a_missing_file_is_a_violation(tmp_path: Path) -> None:
    kit = make_kit(tmp_path, FILES)
    km.write_manifest(tmp_path)
    (kit / "data" / "practice.json").unlink()
    assert km.violations(tmp_path) == ["vendor/kit/data/practice.json is missing"]


def test_an_added_file_is_a_violation(tmp_path: Path) -> None:
    kit = make_kit(tmp_path, FILES)
    km.write_manifest(tmp_path)
    (kit / "patch.py").write_text("x", encoding="utf-8")
    assert km.violations(tmp_path) == ["vendor/kit/patch.py is not part of the kit as received"]


@pytest.mark.parametrize("name", ["__pycache__/scorer.cpython-312.pyc", ".DS_Store", "x.pyc"])
def test_interpreter_and_finder_litter_is_ignored(tmp_path: Path, name: str) -> None:
    kit = make_kit(tmp_path, FILES)
    km.write_manifest(tmp_path)
    (kit / name).parent.mkdir(parents=True, exist_ok=True)
    (kit / name).write_text("x", encoding="utf-8")
    assert km.violations(tmp_path) == []


def test_runtime_directories_named_at_intake_may_grow(tmp_path: Path) -> None:
    kit = make_kit(tmp_path, FILES)
    km.write_manifest(tmp_path, runtime_dirs=["cache"])
    (kit / "cache").mkdir()
    (kit / "cache" / "page-1.txt").write_text("fetched", encoding="utf-8")
    assert km.violations(tmp_path) == []
    (kit / "other").mkdir()
    (kit / "other" / "x.txt").write_text("x", encoding="utf-8")
    assert km.violations(tmp_path) != []


def test_a_manifest_is_not_overwritten_by_accident(tmp_path: Path) -> None:
    make_kit(tmp_path, FILES)
    km.write_manifest(tmp_path)
    with pytest.raises(FileExistsError):
        km.write_manifest(tmp_path)
