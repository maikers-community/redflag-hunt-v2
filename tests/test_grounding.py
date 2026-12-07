"""The grounding suite (brief 7.5, feature F-092): no judgement survives its evidence.

A judgement that is still there when the page it cites is gone was never made from
that page: it came from a model's memory, which is no evidence (brief 6.1). Each test
starts the real ``./run`` on recordings, takes pages away and runs again.

Two sets of recordings are used: the hand-written ones, in which every decision path is
walked, and the recordings of live runs, in which real providers answered.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

from kit_shim.matcher import ShimMatcher
from redflag.cache import Cache
from redflag.trace import read_trace
from tests.conftest import FIXTURES, REPO_ROOT
from tests.helpers import assert_valid_output, read_json, run_dirs

RUN = REPO_ROOT / "run"
STORIES = FIXTURES / "stories"
SETS = {"replay": FIXTURES / "replay", "recorded": FIXTURES / "recorded"}
NAMES = ["fx-en-1", "fx-de-1", "fx-de-2"]
CASES = [(kind, name) for kind in SETS for name in NAMES]


def run(tmp_path: Path, name: str, label: str, **settings: str) -> Path:
    """Run the story ``name`` with ``settings``. Returns the run directory."""
    environment = {k: v for k, v in os.environ.items() if not k.startswith("REDFLAG_")}
    environment["REDFLAG_OUT_DIR"] = str(tmp_path / label)
    environment["REDFLAG_OFFLINE"] = "1"
    environment.update(settings)
    result = subprocess.run(
        [str(RUN), str(STORIES / f"{name}.json")],
        env=environment,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    (run_dir,) = run_dirs(tmp_path / label)
    return run_dir


def entries_of(run_dir: Path) -> dict[str, dict[str, Any]]:
    document = assert_valid_output(run_dir / "output.json")
    return {entry["sentence_id"]: entry for entry in document["entries"]}


def events_of(run_dir: Path, kind: str) -> list[dict[str, Any]]:
    return [event for event in read_trace(run_dir / "trace.jsonl") if event["kind"] == kind]


@pytest.mark.parametrize(("kind", "name"), CASES)
def test_an_entry_does_not_survive_the_removal_of_the_page_it_cites(
    tmp_path: Path, kind: str, name: str
) -> None:
    """The replay cache finds an answer by what was asked. A run from recordings fills
    one; then the pages that the entries cite are taken out of it, and a run from the
    cache alone shows what is left: a judge is only answered for a passage it was shown
    before, so nothing can be judged that the first run did not judge from a page."""
    cache_dir = tmp_path / "cache"
    filled = run(
        tmp_path,
        name,
        "filled",
        REDFLAG_REPLAY_DIR=str(SETS[kind] / name),
        REDFLAG_CACHE_DIR=str(cache_dir),
    )
    frozen = {"REDFLAG_CACHE_DIR": str(cache_dir), "REDFLAG_CACHE_FROZEN": "1"}
    before = entries_of(run(tmp_path, name, "before", **frozen))
    assert before == entries_of(filled), "the cache plays the run back"
    cited = {entry["evidence"]["url"] for entry in before.values() if entry["evidence"]}
    judged = {sid for sid, entry in before.items() if entry["judgement"] != "not_verifiable"}
    assert len(judged) >= 2 and cited, "the recording leads to judgements"

    cache = Cache(cache_dir, frozen=True)
    for url in cited:
        kept = cache_dir / "pages" / f"{cache.key('fetch', url)}.json"
        assert kept.is_file(), "the cited page is in the cache"
        kept.unlink()

    run_dir = run(tmp_path, name, "after", **frozen)
    after = entries_of(run_dir)
    assert set(after) == set(before)
    read = {event["url"] for event in events_of(run_dir, "fetch") if event["ok"]}
    assert not cited & read, "the pages are gone"
    pages = {
        page["url"]: page["text"] for page in read_json(run_dir / "run_log.json")["cited_pages"]
    }
    lost = 0
    for sentence, entry in after.items():
        if entry["judgement"] == "not_verifiable":
            assert entry["evidence"] is None
            lost += sentence in judged
            continue
        # A judgement that is still there rests on another page that the run read, and
        # on a judge's answer about that very passage.
        assert sentence in judged, "a page that is gone gives no new judgement"
        url, quote = entry["evidence"]["url"], entry["evidence"]["quote"]
        assert url not in cited and url in read
        assert ShimMatcher().match(quote, pages[url]).valid
        answered = [e for e in events_of(run_dir, "judgement") if e["sentence"] == sentence]
        assert url in {event["url"] for event in answered}
    assert lost >= 1, "a judgement whose only evidence is gone is gone too"
    assert all(event["url"] in read for event in events_of(run_dir, "judgement"))


def without_pages(tmp_path: Path, source: Path) -> Path:
    """A copy of the recordings in ``source`` without any page."""
    copy = tmp_path / "recordings"
    shutil.copytree(source, copy)
    shutil.rmtree(copy / "pages")
    (copy / "pages").mkdir()
    return copy


@pytest.mark.parametrize(("kind", "name"), CASES)
def test_without_any_evidence_every_claim_is_not_verifiable_and_no_judge_is_asked(
    tmp_path: Path, kind: str, name: str
) -> None:
    """The model answers of the recording are all still there: a judge that was asked
    would answer. It is not asked, because there is nothing to show it."""
    source = SETS[kind] / name
    recorded = read_json(source / "models.json")
    assert any(label.startswith("judge:") for label in recorded)
    recordings = without_pages(tmp_path, source)
    run_dir = run(tmp_path, name, "none", REDFLAG_REPLAY_DIR=str(recordings))
    for entry in entries_of(run_dir).values():
        assert entry["judgement"] == "not_verifiable"
        assert entry["evidence"] is None
    for kind_of_event in ("judgement", "policy", "gate"):
        assert not events_of(run_dir, kind_of_event)
    claims = [event for event in events_of(run_dir, "claim") if event["checkable"]]
    assert len(claims) >= 3, "the claims were extracted and are checkable"
    decisions = {event["sentence"]: event for event in events_of(run_dir, "decision")}
    assert set(decisions) == {event["sentence"] for event in claims}
    for decision in decisions.values():
        assert decision["judgement"] == "not_verifiable"
        assert decision["reason"] == "no validated evidence was found"
    log = read_json(run_dir / "run_log.json")
    assert not [call for call in log["calls"] if str(call.get("label", "")).startswith("judge:")]
