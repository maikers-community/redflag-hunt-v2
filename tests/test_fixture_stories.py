"""The fixture stories of milestone D1 and their answer keys: one with English sources,
one with German ones, and a second German one from the depth backlog.

Exercise material with deliberately altered facts, written by one subagent and verified
by another on 2026-11-26 (journal). These checks need no network: they keep story and
key together. That every quote is on its page is checked by ``scripts/verify_key.py``
against freshly fetched pages, and without a network by the recorded runs.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator

from redflag.story import load_story
from tests.conftest import FIXTURES, REPO_ROOT

STORIES = FIXTURES / "stories"
NAMES = ["fx-en-1", "fx-de-1", "fx-de-2"]
IDS = ["S1", "S2", "S3", "S4", "S5", "S6"]


def read(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def key_of(name: str) -> dict[str, Any]:
    key: dict[str, Any] = read(STORIES / f"{name}.key.json")
    return key


@pytest.mark.parametrize("name", NAMES)
def test_the_story_parses_into_its_six_sentences(name: str) -> None:
    story = load_story(str(STORIES / f"{name}.json"))
    assert story.story_id == name
    assert [sentence.id for sentence in story.sentences] == IDS
    assert all(sentence.text for sentence in story.sentences)
    assert story.warnings == ()


@pytest.mark.parametrize("name", NAMES)
def test_story_and_key_carry_the_exercise_material_notice(name: str) -> None:
    for file in (f"{name}.json", f"{name}.key.json"):
        notice = read(STORIES / file)["notice"]
        assert "Exercise material with deliberately altered facts" in notice
        assert "Not a statement of the company" in notice


@pytest.mark.parametrize("name", NAMES)
def test_the_key_fits_its_schema_and_its_story(name: str) -> None:
    key = key_of(name)
    schema = read(REPO_ROOT / "bench" / "key.schema.json")
    assert sorted(Draft202012Validator(schema).iter_errors(key), key=str) == []
    story = load_story(str(STORIES / f"{name}.json"))
    assert key["story_id"] == story.story_id
    assert [(item["sentence_id"], item["sentence"]) for item in key["items"]] == [
        (sentence.id, sentence.text) for sentence in story.sentences
    ]


@pytest.mark.parametrize("name", NAMES)
def test_each_story_has_red_flags_of_two_kinds_and_a_true_claim(name: str) -> None:
    items = key_of(name)["items"]
    mechanisms = {item["mechanism"] for item in items if item["label"] == "red_flag"}
    assert len(mechanisms) == 2
    assert sum(item["label"] == "true_claim" for item in items) >= 1
    assert sum(item["label"] == "none" for item in items) >= 1


@pytest.mark.parametrize("name", NAMES)
def test_no_evidence_comes_from_the_companys_own_domains(name: str) -> None:
    key = key_of(name)
    own = key["company"]["own_domains"]
    assert own
    for item in key["items"]:
        for evidence in item["evidence"]:
            host = evidence["url"].split("/")[2].lower()
            assert not any(host == domain or host.endswith("." + domain) for domain in own)
            assert 6 <= len(evidence["quote"].split()) <= 60


def test_one_story_names_the_company_in_metadata_and_one_in_its_text() -> None:
    """Assumption U2: the organiser may do either. The system has to cope with both."""
    english, german = (load_story(str(STORIES / f"{name}.json")) for name in NAMES[:2])
    english_names = [key_of("fx-en-1")["company"]["name"], *key_of("fx-en-1")["company"]["aliases"]]
    assert english.company_hint == key_of("fx-en-1")["company"]["name"]
    for sentence in english.sentences:
        assert not any(name.lower() in sentence.text.lower() for name in english_names)
    assert any("Target" in sentence.text for sentence in english.sentences)

    assert german.company_hint is None
    assert key_of("fx-de-1")["company"]["name"] in german.sentences[0].text


def test_there_is_english_and_german_evidence() -> None:
    languages = {
        name: {e["language"] for item in key_of(name)["items"] for e in item["evidence"]}
        for name in NAMES
    }
    assert languages == {"fx-en-1": {"en"}, "fx-de-1": {"de"}, "fx-de-2": {"de"}}
