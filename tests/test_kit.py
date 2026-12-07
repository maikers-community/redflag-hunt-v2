"""The composition root hands the system one implementation of each of the five interfaces."""

from __future__ import annotations

from pathlib import Path

import pytest

from redflag.interfaces import FetchPort, MatcherPort, SchemaPort, ScorerPort, SearchPort
from redflag.kit import kit_present, load_kit
from redflag.output import placeholder_output
from redflag.story import Story


def test_without_a_kit_the_shim_fills_all_five_interfaces(tmp_path: Path) -> None:
    kit = load_kit(tmp_path)
    assert kit.source == "shim"
    assert kit.warnings == ()
    assert isinstance(kit.search, SearchPort)
    assert isinstance(kit.fetch, FetchPort)
    assert isinstance(kit.matcher, MatcherPort)
    assert isinstance(kit.schema, SchemaPort)
    assert isinstance(kit.scorer, ScorerPort)


def test_the_shim_schema_accepts_a_placeholder(tmp_path: Path) -> None:
    document = placeholder_output(Story("t", (), (), None)).to_dict()
    assert load_kit(tmp_path).schema.violations(document) == []


@pytest.mark.parametrize("files", [[], [".gitkeep"], [".DS_Store", "sub/.hidden"]])
def test_an_empty_kit_directory_is_not_a_kit(tmp_path: Path, files: list[str]) -> None:
    kit_dir = tmp_path / "vendor" / "kit"
    kit_dir.mkdir(parents=True)
    for name in files:
        (kit_dir / name).parent.mkdir(parents=True, exist_ok=True)
        (kit_dir / name).write_text("", encoding="utf-8")
    assert kit_present(tmp_path) is False


def test_no_vendor_directory_is_not_a_kit(tmp_path: Path) -> None:
    assert kit_present(tmp_path) is False


@pytest.mark.parametrize("name", ["README.md", "kit/scorer.py", "deep/er/file.json"])
def test_any_real_file_makes_the_kit_present(tmp_path: Path, name: str) -> None:
    target = tmp_path / "vendor" / "kit" / name
    target.parent.mkdir(parents=True)
    target.write_text("x", encoding="utf-8")
    assert kit_present(tmp_path) is True


def test_with_the_kit_present_run_keeps_the_stand_ins(tmp_path: Path) -> None:
    """Until 7 December 2026 this said: a kit without adapters gives a warning. The kit
    that arrived brings its own pipeline and entry point (`analyst.py`, D-110), so `./run`
    stays on the stand-ins without a warning that would send someone to an intake that
    has happened."""
    target = tmp_path / "vendor" / "kit" / "README.md"
    target.parent.mkdir(parents=True)
    target.write_text("x", encoding="utf-8")
    kit = load_kit(tmp_path)
    assert kit.source == "shim"
    assert kit.warnings == ()
