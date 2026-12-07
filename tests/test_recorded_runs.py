"""Three live runs of 2026-11-26, played back from what they recorded.

The hand-written recordings in `tests/fixtures/replay/` walk every decision path. These
here are what real providers answered: Serper for the searches, `claude-haiku-5-5` as
the reader and `claude-opus-5-5` as the analyst (`tests/fixtures/recorded/README.md`).
A playback sends nothing and costs nothing.

Two things are held fast. The output of a playback, entry for entry, so that a change in
the pipeline that changes a judgement or a quote is seen. And how the judgements compare
with the answer keys, which includes what the walking skeleton gets wrong: nothing here
says that these judgements are right.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Any

import pytest

from kit_shim.matcher import ShimMatcher, word_count
from tests.conftest import FIXTURES, REPO_ROOT
from tests.helpers import assert_valid_output, read_json, run_dirs

RUN = REPO_ROOT / "run"
STORIES = FIXTURES / "stories"
RECORDED = FIXTURES / "recorded"
NAMES = ["fx-en-1", "fx-de-1", "fx-de-2"]
JUDGEMENT_FOR = {"red_flag": "contradicted", "true_claim": "supported", "none": "not_verifiable"}

#: How each live run compares with the answer key of its story. `right`: the judgement
#: the key asks for. `wrong`: the opposite one, which costs points. `missed`: a key item
#: left as not_verifiable, which scores nothing. `extra`: a judgement for a sentence
#: that is no key item, which scores nothing either.
AGAINST_THE_KEY = {
    "fx-en-1": {
        # In the recorded run all four key items came out right. In five of ten runs of
        # that day S3, a true claim, was contradicted with a ranking of the year before:
        # nothing in a run knows which data is the latest (docs/JOURNAL.md).
        "right": ["S2", "S3", "S5", "S6"],
        "wrong": [],
        "missed": [],
        "extra": [],
    },
    "fx-de-1": {
        # S2 is right as a judgement, and its quote states a figure. The figure is a data
        # broker's estimate, far from the one of the answer key: brief 6.4 puts such a
        # source in the lowest tier, which nothing in the run knows yet (D5).
        "right": ["S2", "S3", "S4"],
        "wrong": [],
        "missed": [],
        "extra": ["S1"],
    },
    "fx-de-2": {
        # S2 was missed by the first live runs: the reader found the figure in the fact
        # box of an encyclopaedia page, a line of four words. The sentence of the same
        # page that states it is quoted now (feature F-178, decision D-051).
        "right": ["S2", "S5"],
        "wrong": [],
        "missed": ["S4"],
        "extra": [],
    },
}


#: What the quote of each right judgement has to contain to count as evidence: the
#: figure or the name that settles the claim, read off the answer key by eye. A right
#: judgement with a quote that does not state its fact scores nothing; one of the first
#: runs produced such an entry before the cut of long selections was corrected.
DECIDING = {
    ("fx-en-1", "S2"): "\N{POUND SIGN}2,151 million",
    ("fx-en-1", "S3"): "2,737 Greggs outlets versus 2,707 Costa",
    ("fx-en-1", "S5"): "2,559 locations",
    ("fx-en-1", "S6"): "47%",
    # Not the figure of the answer key (see above): what this quote rests on.
    ("fx-de-1", "S2"): "5,609 total employees",
    ("fx-de-1", "S3"): "the most successful German optician chain in 2024",
    ("fx-de-1", "S4"): "Umsatzmarktanteil von 25 Prozent",
    ("fx-de-2", "S2"): "rund 5.000 Mitarbeiter",
    ("fx-de-2", "S5"): "818,8",
}


def play_back(name: str, tmp_path: Path) -> Path:
    """Run the story ``name`` from its recording. Returns the run directory."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("REDFLAG_")}
    env |= {
        "REDFLAG_OUT_DIR": str(tmp_path / "out"),
        "REDFLAG_OFFLINE": "1",
        "REDFLAG_REPLAY_DIR": str(RECORDED / name),
    }
    result = subprocess.run(
        [str(RUN), str(STORIES / f"{name}.json")],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    (run_dir,) = run_dirs(tmp_path / "out")
    return run_dir


@pytest.fixture(scope="module", params=NAMES)
def played(request: pytest.FixtureRequest, tmp_path_factory: pytest.TempPathFactory) -> Any:
    name = request.param
    return name, play_back(name, tmp_path_factory.mktemp(name))


def test_a_recorded_run_plays_back_to_the_entries_that_are_written_down(played: Any) -> None:
    name, run_dir = played
    document = assert_valid_output(run_dir / "output.json")
    expected = read_json(RECORDED / name / "expected.json")
    assert document["entries"] == expected["entries"]


def test_every_quote_of_a_recorded_run_is_on_its_logged_page(played: Any) -> None:
    """Invariant I1, on what real models pointed at."""
    _name, run_dir = played
    document = assert_valid_output(run_dir / "output.json")
    pages = {
        page["url"]: page["text"] for page in read_json(run_dir / "run_log.json")["cited_pages"]
    }
    judged = [entry for entry in document["entries"] if entry["evidence"]]
    assert judged, "each of the three runs found evidence for at least one sentence"
    for entry in judged:
        url, quote = entry["evidence"]["url"], entry["evidence"]["quote"]
        assert quote in pages[url]
        assert ShimMatcher().match(quote, pages[url]).valid
        assert "\n" not in quote
        assert 6 <= word_count(quote) <= 45


def test_how_a_recorded_run_compares_with_the_answer_key(played: Any) -> None:
    name, run_dir = played
    document = assert_valid_output(run_dir / "output.json")
    key = {
        item["sentence_id"]: JUDGEMENT_FOR[item["label"]]
        for item in read_json(STORIES / f"{name}.key.json")["items"]
    }
    found: dict[str, list[str]] = {"right": [], "wrong": [], "missed": [], "extra": []}
    for entry in document["entries"]:
        wanted, got = key[entry["sentence_id"]], entry["judgement"]
        if wanted == "not_verifiable":
            if got != "not_verifiable":
                found["extra"].append(entry["sentence_id"])
        elif got == "not_verifiable":
            found["missed"].append(entry["sentence_id"])
        else:
            found["right" if got == wanted else "wrong"].append(entry["sentence_id"])
    assert found == AGAINST_THE_KEY[name]
    quotes = {entry["sentence_id"]: entry["evidence"] for entry in document["entries"]}
    for sentence in found["right"]:
        assert DECIDING[name, sentence] in quotes[sentence]["quote"], (
            f"{name} {sentence}: the judgement is right, but the quote does not state the fact"
        )


def test_the_company_s_own_sites_were_passed_over_in_the_recorded_runs(played: Any) -> None:
    name, run_dir = played
    own = read_json(STORIES / f"{name}.key.json")["company"]["own_domains"]
    document = assert_valid_output(run_dir / "output.json")
    for entry in document["entries"]:
        if entry["evidence"]:
            host = entry["evidence"]["url"].split("/")[2].lower()
            assert not any(host == domain or host.endswith("." + domain) for domain in own)


def test_no_key_is_in_a_recording() -> None:
    """A recording holds answers, never what was sent. Checked by shape, for both kinds."""
    import re

    anthropic = re.compile(r"sk-ant-[A-Za-z0-9_-]{20,}")
    for path in RECORDED.rglob("*.json"):
        text = path.read_text(encoding="utf-8")
        assert not anthropic.search(text), path
        assert "X-API-KEY" not in text and "x-api-key" not in text, path
