"""Invariant I3 (feature F-075): nothing story-specific in the system.

No distinctive token of a story or key may appear in code, prompts or configuration: not
the company, not its figures, not the addresses of the evidence. A model that was shown
a fact of a benchmark story in its prompt would be measured on what it was told.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

from redflag import bench
from tests.conftest import FIXTURES

STORY: dict[str, Any] = {
    "story_id": "x",
    "company": "Nordwind Pumpen",
    "sentences": [
        {"id": "S1", "text": "Target sold 48,250 pumps in 2025 and employs 3,400 people."},
        {"id": "S2", "text": "Its people are its strength."},
    ],
}
KEY: dict[str, Any] = {
    "company": {
        "name": "Nordwind Pumpen GmbH",
        "aliases": ["Nordwind", "NWP Group"],
        "own_domains": ["nordwind-pumpen.example"],
    },
    "items": [
        {
            "sentence_id": "S1",
            "label": "red_flag",
            "claimed_quantity": "48,250",
            "source_quantity": "31.940",
            "must_state": ["31.940", ["31,940", "pumps"], ["2028", "Verband"], "1.26 billion"],
            "evidence": [{"url": "https://stat.example/pumps-2025", "quote": "..."}],
        },
        {"sentence_id": "S2", "label": "none", "evidence": []},
    ],
}


def test_the_tokens_of_a_story_are_its_company_its_figures_and_its_sources() -> None:
    tokens = bench.distinctive_tokens(STORY, KEY)
    assert tokens == {
        "Nordwind Pumpen GmbH",
        "Nordwind Pumpen",
        "Nordwind",
        "NWP Group",
        "nordwind-pumpen.example",
        "48,250",
        "31.940",
        "31,940",
        "https://stat.example/pumps-2025",
    }, "no year, no figure of fewer than four significant digits, no ordinary word"


def test_a_name_and_a_figure_count_as_whole_words(tmp_path: Path) -> None:
    (tmp_path / "code.py").write_text(
        'x = "Nordwinds are cold"\ny = "148,250 and 48,2501"\n', "utf-8"
    )
    assert bench.leaks({"Nordwind", "48,250"}, [tmp_path]) == []
    prompt = tmp_path / "prompts" / "reader.md"
    prompt.parent.mkdir()
    prompt.write_text("Rules.\nExample: Nordwind sold 48,250 pumps.\n", encoding="utf-8")
    assert bench.leaks({"Nordwind", "48,250"}, [tmp_path]) == [
        f"'48,250' in {prompt}:2",
        f"'Nordwind' in {prompt}:2",
    ]


def test_a_domain_and_an_address_count_in_any_case_and_inside_a_longer_address(
    tmp_path: Path,
) -> None:
    config = tmp_path / "policy.toml"
    config.write_text(
        'hosts = ["www.Nordwind-Pumpen.example/jobs"]\nother = "wind-pumpen.example"\n', "utf-8"
    )
    assert bench.leaks({"nordwind-pumpen.example"}, [config]) == [
        f"'nordwind-pumpen.example' in {config}:1"
    ]


def test_a_name_counts_in_any_case_and_a_file_that_is_named_is_searched_whatever_it_is_called(
    tmp_path: Path,
) -> None:
    script = tmp_path / "run"
    script.write_text("#!/bin/sh\n# special case for nordwind pumpen\n", encoding="utf-8")
    assert bench.leaks({"Nordwind Pumpen"}, [script]) == [f"'Nordwind Pumpen' in {script}:2"]
    assert bench.leaks({"Nordwind Pumpen"}, [tmp_path]) == [], "in a directory: text files only"


def test_bytecode_and_files_that_are_no_text_are_not_searched(tmp_path: Path) -> None:
    (tmp_path / "__pycache__").mkdir()
    (tmp_path / "__pycache__" / "x.cpython-314.pyc").write_bytes(b"Nordwind")
    (tmp_path / "picture.png").write_bytes(b"Nordwind")
    assert bench.leaks({"Nordwind"}, [tmp_path, tmp_path / "missing"]) == []


def every_token(repo_root: Path) -> set[str]:
    """The tokens of every story this session may read: the open sets and the fixtures."""
    sets = [repo_root / "bench" / name for name in ("dev", "adversarial", "human")]
    tokens: set[str] = set()
    for directory in [*sets, FIXTURES / "stories"]:
        for story in bench.stories(directory):
            tokens |= bench.distinctive_tokens(
                json.loads(story.story_path.read_text(encoding="utf-8")),
                json.loads(story.key_path.read_text(encoding="utf-8")),
            )
    return tokens


def the_system(repo_root: Path) -> list[Path]:
    """Code, prompts and configuration: what answers a story, what builds and checks it,
    and what instructs the sessions that work on it."""
    named = ("src", "kit_shim", "scripts", ".claude", ".github", ".githooks", "run", "Makefile")
    return [*(repo_root / name for name in named), *sorted(repo_root.glob("*.toml"))]


def test_no_distinctive_token_of_a_story_or_key_is_in_code_prompts_or_configuration(
    repo_root: Path,
) -> None:
    tokens = every_token(repo_root)
    assert len(tokens) > 150, "the stories were read"
    assert bench.leaks(tokens, the_system(repo_root)) == []


def test_the_check_fails_when_a_company_of_a_dev_story_is_put_into_a_prompt(
    repo_root: Path, tmp_path: Path
) -> None:
    """Shown as the feature asks: the system's own prompts, and one sentence more."""
    prompts = tmp_path / "prompts"
    shutil.copytree(repo_root / "src" / "redflag" / "prompts", prompts)
    tokens = every_token(repo_root)
    assert bench.leaks(tokens, [prompts]) == []
    key = json.loads((repo_root / "bench" / "dev" / "dev-04.key.json").read_text(encoding="utf-8"))
    name = key["company"]["aliases"][-1]
    reader = prompts / "passage.md"
    lines = reader.read_text(encoding="utf-8").count("\n")
    reader.write_text(
        reader.read_text(encoding="utf-8") + f"For example, {name} states its orders.\n", "utf-8"
    )
    assert bench.leaks(tokens, [prompts]) == [f"{name!r} in {reader}:{lines + 1}"]
