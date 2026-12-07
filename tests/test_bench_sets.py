"""The benchmark sets in this repository (brief 7.2, features F-064, F-068, F-069, F-159).

What needs the network was checked when a story was verified, by a session that did not
write it; its report lies beside the story. Here: what can be checked on every run of
the tests, so that a story or key cannot change without notice.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import verify_key
from jsonschema import Draft202012Validator

from redflag import bench

NOTICE = "Exercise material with deliberately altered facts"
OPEN_SETS = ("dev", "adversarial", "human", "validation")


def open_sets(repo_root: Path) -> list[Path]:
    return [
        repo_root / "bench" / name for name in OPEN_SETS if (repo_root / "bench" / name).is_dir()
    ]


def open_stories(repo_root: Path) -> list[bench.BenchStory]:
    return [story for directory in open_sets(repo_root) for story in bench.stories(directory)]


def test_no_story_or_key_changed_after_it_was_verified(repo_root: Path) -> None:
    for directory in open_sets(repo_root):
        changed = [
            state.story_id
            for state in bench.verifications(directory).values()
            if state.status == "changed since it was verified"
        ]
        assert changed == [], (
            f"verify again and record it (bench/AUTHORING.md, section 7): {changed}"
        )


def test_eight_dev_stories_are_verified_and_were_solvable_blind(repo_root: Path) -> None:
    """Feature F-064: the verifier found acceptable evidence for at least 80% of the key
    items of each story before it opened the key."""
    directory = repo_root / "bench" / "dev"
    states = bench.verifications(directory)
    good = [state for state in states.values() if state.status == "verified"]
    assert len(good) >= 8, {state.story_id: state.status for state in states.values()}
    for state in good:
        assert state.found is not None and state.items, state
        assert state.found * 5 >= state.items * 4, (
            f"{state.story_id}: {state.found} of {state.items}"
        )


def test_every_verified_story_has_its_reports_beside_it(repo_root: Path) -> None:
    """Feature F-069. Every round is kept, and the last one ends with ``accept``."""
    for directory in open_sets(repo_root):
        for story in bench.verified(directory):
            state = bench.verifications(directory)[story.story_id]
            assert state.report is not None
            last = (directory / state.report).read_text(encoding="utf-8")
            assert last.startswith(f"# Verification of {story.story_id}")
            assert last.rstrip().splitlines()[-1].strip(" `") == "accept"
            assert (directory / "reports" / f"{story.story_id}.verification.md").is_file()


def test_every_story_and_key_says_that_it_is_exercise_material(repo_root: Path) -> None:
    for story in open_stories(repo_root):
        for path in (story.story_path, story.key_path):
            assert str(json.loads(path.read_text(encoding="utf-8")).get("notice", "")).startswith(
                NOTICE
            ), path


def test_every_key_fits_the_schema_and_its_story(repo_root: Path) -> None:
    """Feature F-068. A key has one item per sentence, with the sentence's own words."""
    schema = json.loads((repo_root / "bench" / "key.schema.json").read_text(encoding="utf-8"))
    validator = Draft202012Validator(schema)
    for story in open_stories(repo_root):
        text = json.loads(story.story_path.read_text(encoding="utf-8"))
        key = json.loads(story.key_path.read_text(encoding="utf-8"))
        assert [error.message for error in validator.iter_errors(key)] == [], story.key_path
        assert key["story_id"] == text["story_id"] == story.story_id
        assert [(item["sentence_id"], item["sentence"]) for item in key["items"]] == [
            (sentence["id"], sentence["text"]) for sentence in text["sentences"]
        ], story.story_id


def test_every_story_has_the_size_and_the_mix_of_the_specification(repo_root: Path) -> None:
    """Feature F-159: 10 to 12 sentences, 4 or 5 red flags of at least two mechanisms,
    2 or 3 true claims."""
    for story in open_stories(repo_root):
        if story.story_path.parent.name == "adversarial":
            continue  # short stories, each built around one trap
        text = json.loads(story.story_path.read_text(encoding="utf-8"))
        key = json.loads(story.key_path.read_text(encoding="utf-8"))
        report = verify_key.Report()
        report.red_flags = sum(item["label"] == "red_flag" for item in key["items"])
        report.true_claims = sum(item["label"] == "true_claim" for item in key["items"])
        verify_key._check_specification(len(text["sentences"]), key["items"], report)
        assert report.problems == [], story.story_id


def test_the_companies_of_the_dev_set_are_spread_as_the_brief_asks(repo_root: Path) -> None:
    """Brief 7.2: countries, sizes and sectors differ, and both ways of naming occur."""
    tags: dict[str, set[str]] = {}
    for story in bench.stories(repo_root / "bench" / "dev"):
        for tag in json.loads(story.key_path.read_text(encoding="utf-8")).get("tags", []):
            kind, _, value = tag.partition(":")
            tags.setdefault(kind, set()).add(value)
    assert len(tags["country"]) >= 4, tags["country"]
    assert len(tags["sector"]) >= 5, tags["sector"]
    assert len(tags["size"]) >= 2, tags["size"]
    assert tags["names"] == {"in-text", "target"}


@pytest.mark.parametrize("sealed", ["heldout", "rehearsal"])
def test_this_file_reads_no_sealed_set(sealed: str) -> None:
    assert sealed not in OPEN_SETS
