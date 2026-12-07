"""Two rounds of research, on what real providers answered (feature F-083).

``tests/fixtures/recorded/dev-01-two-rounds`` is the recording of one run of the dev
story dev-01 with ``REDFLAG_RESEARCH_ROUNDS=2``. Played back through ``./run`` it shows
what the gap analysis does with real answers: which sentences the first round left
open, and that only those are asked for again.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from redflag.trace import read_trace
from tests.conftest import FIXTURES, REPO_ROOT
from tests.helpers import assert_valid_output, read_json, run_dirs

RECORDING = FIXTURES / "recorded" / "dev-01-two-rounds"
STORY = REPO_ROOT / "bench" / "dev" / "dev-01.json"


@pytest.fixture(scope="module")
def played(tmp_path_factory: pytest.TempPathFactory) -> Path:
    out = tmp_path_factory.mktemp("two-rounds") / "out"
    env = {key: value for key, value in os.environ.items() if not key.startswith("REDFLAG_")}
    env |= {
        "REDFLAG_OUT_DIR": str(out),
        "REDFLAG_OFFLINE": "1",
        "REDFLAG_REPLAY_DIR": str(RECORDING),
        "REDFLAG_RESEARCH_ROUNDS": "2",
    }
    result = subprocess.run(
        [str(REPO_ROOT / "run"), str(STORY)],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    (run_dir,) = run_dirs(out)
    return run_dir


def test_the_second_round_asks_only_for_what_the_first_left_open(played: Path) -> None:
    events = list(read_trace(played / "trace.jsonl"))
    decisions: dict[str, list[str]] = {}
    for event in events:
        if event["kind"] == "decision":
            decisions.setdefault(str(event["sentence"]), []).append(str(event["judgement"]))
    open_after_one = {
        sentence for sentence, said in decisions.items() if said[0] == "not_verifiable"
    }
    settled_by_one = set(decisions) - open_after_one
    queries = [event for event in events if event["kind"] == "query"]
    asked_again = {str(event["sentence"]) for event in queries if event.get("round") == 2}
    assert asked_again, "the recording is of a run that had a second round"
    assert asked_again == open_after_one
    assert not asked_again & settled_by_one
    assert len(settled_by_one) >= 5, "most sentences were settled by their first round"
    (gap,) = [event for event in events if event["kind"] == "gap"]
    assert set(gap["second_round"]) == asked_again == set(gap["open"])
    # Breadth first: every query of a first round was asked before any of a second.
    first = [event["t"] for event in queries if event.get("round") is None]
    second = [event["t"] for event in queries if event.get("round") == 2]
    assert max(first) <= min(second)
    # What the second round asks is typed: none of its queries was asked in the first.
    asked_first = {event["query"] for event in queries if event.get("round") is None}
    assert not {event["query"] for event in queries if event.get("round") == 2} & asked_first


def test_what_the_second_round_finds_is_judged_and_published(played: Path) -> None:
    document = assert_valid_output(played / "output.json")
    entries = {entry["sentence_id"]: entry for entry in document["entries"]}
    events = list(read_trace(played / "trace.jsonl"))
    (gap,) = [event for event in events if event["kind"] == "gap"]
    late = [entries[sentence] for sentence in gap["second_round"]]
    assert any(entry["judgement"] != "not_verifiable" for entry in late)
    cited = {
        page["url"]: page["text"] for page in read_json(played / "run_log.json")["cited_pages"]
    }
    for entry in late:
        if entry["evidence"]:
            assert entry["evidence"]["quote"] in cited[entry["evidence"]["url"]], "invariant I1"
    labels = [
        call["label"]
        for call in read_json(played / "run_log.json")["calls"]
        if call["kind"] == "model"
    ]
    assert "profile" in labels
    assert any(":2." in str(label) for label in labels), "calls of the second round say so"
