"""Benchmark sets: which stories they hold and which of them count as verified.

A story counts in an evaluation only while a verifier's last word on it is ``accept``
and neither the story nor its key has changed since (brief 7.2).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from redflag import bench

ACCEPT = (
    "# Verification of dev-01, round 2\n\n## Blind solvability\n"
    "Found 7 of 8 key items (87.5%): pass.\n\n## Judgement\n- S2: pass\n\n`accept`\n"
)
REVISE = "# Verification of dev-02\n\nfound 3 of 7 key items (43%): fail\n\nrevise\n"


def a_set(tmp_path: Path, *story_ids: str) -> Path:
    directory = tmp_path / "bench" / "dev"
    (directory / "reports").mkdir(parents=True)
    for story_id in story_ids:
        (directory / f"{story_id}.json").write_text(json.dumps({"story_id": story_id}), "utf-8")
        (directory / f"{story_id}.key.json").write_text(json.dumps({"story_id": story_id}), "utf-8")
    return directory


def report(directory: Path, name: str, text: str) -> Path:
    path = directory / "reports" / name
    path.write_text(text, encoding="utf-8")
    return path


def test_a_set_holds_the_stories_that_have_a_key_beside_them(tmp_path: Path) -> None:
    directory = a_set(tmp_path, "dev-02", "dev-01")
    (directory / "dev-03.json").write_text("{}", encoding="utf-8")  # no key yet
    found = bench.stories(directory)
    assert [story.story_id for story in found] == ["dev-01", "dev-02"]
    assert found[0].story_path == directory / "dev-01.json"
    assert found[0].key_path == directory / "dev-01.key.json"
    assert bench.stories(tmp_path / "nowhere") == []


def test_a_story_is_verified_when_the_last_report_says_accept(tmp_path: Path) -> None:
    directory = a_set(tmp_path, "dev-01", "dev-02", "dev-03")
    assert {v.status for v in bench.verifications(directory).values()} == {"not verified"}
    recorded = bench.record(
        directory, "dev-01", report(directory, "dev-01.verification-2.md", ACCEPT)
    )
    assert (recorded.status, recorded.found, recorded.items) == ("verified", 7, 8)
    refused = bench.record(directory, "dev-02", report(directory, "dev-02.verification.md", REVISE))
    assert refused.status == "not verified: the verifier said revise"
    states = bench.verifications(directory)
    assert states["dev-01"].report == "reports/dev-01.verification-2.md"
    assert states["dev-03"].status == "not verified"
    assert [story.story_id for story in bench.verified(directory)] == ["dev-01"]


@pytest.mark.parametrize("changed", ["dev-01.json", "dev-01.key.json"])
def test_a_story_or_key_that_changed_after_verification_no_longer_counts(
    tmp_path: Path, changed: str
) -> None:
    directory = a_set(tmp_path, "dev-01")
    bench.record(directory, "dev-01", report(directory, "dev-01.verification.md", ACCEPT))
    (directory / changed).write_text(json.dumps({"story_id": "dev-01", "x": 1}), encoding="utf-8")
    assert bench.verifications(directory)["dev-01"].status == "changed since it was verified"
    assert bench.verified(directory) == []


def test_a_report_without_a_last_word_cannot_be_recorded(tmp_path: Path) -> None:
    directory = a_set(tmp_path, "dev-01")
    unclear = report(directory, "dev-01.verification.md", "# Verification\n\nLooks fine to me.\n")
    with pytest.raises(ValueError, match="accept, revise or drop"):
        bench.record(directory, "dev-01", unclear)
    with pytest.raises(ValueError, match="no story"):
        bench.record(directory, "dev-09", report(directory, "dev-09.verification.md", ACCEPT))


def test_the_record_is_a_file_in_the_set_that_says_what_it_is(tmp_path: Path) -> None:
    directory = a_set(tmp_path, "dev-01")
    bench.record(directory, "dev-01", report(directory, "dev-01.verification.md", ACCEPT))
    document = json.loads((directory / "VERIFIED.json").read_text(encoding="utf-8"))
    entry = document["stories"]["dev-01"]
    assert entry["result"] == "accept" and entry["blind_found"] == 7 and entry["blind_items"] == 8
    assert entry["story_sha256"].startswith("sha256:") and entry["key_sha256"].startswith("sha256:")
    assert "notice" in document


def test_the_command_shows_the_state_of_a_set(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    directory = a_set(tmp_path, "dev-01", "dev-02")
    accepted = report(directory, "dev-01.verification.md", ACCEPT)
    assert bench.main(["record", str(directory), "dev-01", str(accepted)]) == 0
    assert bench.main(["status", str(directory)]) == 1, "one story is not verified"
    shown = capsys.readouterr().out
    assert "dev-01  verified  blind 7 of 8" in shown
    assert "dev-02  not verified" in shown
    assert "1 of 2 stories verified" in shown
    bench.record(directory, "dev-02", report(directory, "dev-02.verification.md", ACCEPT))
    assert bench.main(["status", str(directory)]) == 0


# --- What a key's must_state asks of a quote ---------------------------------------------------


@pytest.mark.parametrize(
    ("quote", "alternative", "expected"),
    [
        ("Revenue rose to 243 billion dollars in the year.", "243 billion", True),
        ("Revenue rose to 243 million dollars in the year.", "243 billion", False),
        ("The figure rose by 12 percent in the year.", "12 employees", False),
        ("The group is active in 45 countries today.", "45 countries", True),
        ("The group has 45 plants in nine countries.", "45 plants", True),
        ("Die Zahl stieg auf 1.234,5 Millionen Euro.", "1,234.5 Millionen", True),
        ("Der Umsatz lag bei 4,57 Mrd. Euro.", "4,57 Milliarden", False),
        ("Der Umsatz lag bei 4,57 Mrd. Euro.", "4,57 Mrd", True),
        ("Rund 5 000 Beschäftigte arbeiten dort.", "5.000 Beschäftigte", True),
        ("Rund 5 000 Beschäftigte arbeiten dort.", "5.000 Kunden", False),
        ("Stadler won a SFr980m contract for 29 trains.", "SFr980m", True),
        ("BURGER EISENWERKE built the first one.", "Burger Eisenwerke", True),
        ("A burger chain bought the Eisenwerke site.", "Burger Eisenwerke", True),
        ("The share was 16.8 percent.", "16,8", True),
        ("The share was 168 percent.", "16,8", False),
        ("", "140", False),
        ("It employed 140 people.", "", False),
    ],
)
def test_an_alternative_is_stated_when_every_figure_and_word_of_it_is_in_the_quote(
    quote: str, alternative: str, expected: bool
) -> None:
    """A figure does not stand for its unit: the key writes "243 billion", and a quote
    with 243 million does not state it. Where the words stand in the quote is not asked."""
    assert bench.stated(quote, [alternative]) is expected


def test_one_alternative_is_enough_and_a_list_needs_all_its_parts() -> None:
    quote = "The company employed 140 people on average and reported revenue."
    assert bench.stated(quote, ["12 million", "140"])
    assert bench.stated(quote, [["140", "employed"]])
    assert not bench.stated(quote, [["140", "apprentices"]])
    assert not bench.stated(quote, [[]]), "an alternative that asks for nothing is not stated"
    assert not bench.stated(quote, []) and not bench.stated(quote, None)
    assert not bench.stated(quote, "140"), "must_state is a list of alternatives"
    assert bench.shown([["140", "employed"], "12 million"]) == "140 + employed | 12 million"


def test_a_page_states_a_fact_when_a_passage_of_it_does() -> None:
    """A long page has every word somewhere. What counts is a passage: a few sentences
    that follow each other."""
    filler = [f"Sentence {n} of the page is about something else entirely." for n in range(40)]
    apart = ["The company is active in many countries of Europe.", *filler, "It runs 45 plants."]
    assert bench.stated("\n".join(apart), ["45 countries"]), "as a quote, the whole text states it"
    assert not bench.stated_in_passage("\n".join(apart), ["45 countries"])
    near = [*filler, "Number of countries", "45 (2026)", *filler]
    assert bench.stated_in_passage("\n".join(near), ["45 countries"]), "a label and its figure"
    one = [*filler, "The network reaches 45 countries on four continents.", *filler]
    assert bench.stated_in_passage("\n".join(one), [["45", "continents"], "90 countries"])
    assert not bench.stated_in_passage("\n".join(one), ["90 countries"])
    assert not bench.stated_in_passage("", ["45 countries"])
    assert not bench.stated_in_passage("\n".join(one), [])
