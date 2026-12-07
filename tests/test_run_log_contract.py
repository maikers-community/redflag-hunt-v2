"""What the challenge asks of the run log, checked on a run of the one command (F-129).

The challenge text (``docs/challenge/challenge.txt``): "Outputs: schema JSON for both
stories plus a run log with cost, runtime and the fetched text of each cited page.
Produced unedited by your one command". And, on evidence: "the quote appears in the
text the fetch helper extracts (blocked pages: your logged copy, spot-checked)".

The kit may ask for more, or for another form. It has not arrived: the last test here
fails on the day ``vendor/kit`` holds one, so that this contract is read against it.
"""

from __future__ import annotations

import hashlib
import os
import subprocess
from pathlib import Path
from typing import Any

import pytest

from kit_shim.matcher import ShimMatcher
from tests.conftest import FIXTURES, REPO_ROOT
from tests.helpers import assert_valid_output, read_json, run_dirs

RUN = REPO_ROOT / "run"
CHALLENGE = REPO_ROOT / "docs" / "challenge" / "challenge.txt"
NAMES = ["fx-en-1", "fx-de-1"]


@pytest.fixture(scope="module", params=NAMES)
def run_dir(request: pytest.FixtureRequest, tmp_path_factory: pytest.TempPathFactory) -> Path:
    """One story run by ``./run`` and nothing else, from recorded answers."""
    name = request.param
    tmp_path = tmp_path_factory.mktemp(name)
    settings = {k: v for k, v in os.environ.items() if not k.startswith("REDFLAG_")}
    settings.update(
        REDFLAG_OUT_DIR=str(tmp_path / "out"),
        REDFLAG_OFFLINE="1",
        REDFLAG_REPLAY_DIR=str(FIXTURES / "recorded" / name),
    )
    done = subprocess.run(
        [str(RUN), str(FIXTURES / "stories" / f"{name}.json")],
        env=settings,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    (made,) = run_dirs(tmp_path / "out")
    return made


def log_of(run_dir: Path) -> dict[str, Any]:
    document: dict[str, Any] = read_json(run_dir / "run_log.json")
    return document


def test_the_challenge_still_asks_for_what_this_file_checks() -> None:
    text = " ".join(CHALLENGE.read_text(encoding="utf-8").split())
    assert "a run log with cost, runtime and the fetched text of each cited page" in text
    assert "Produced unedited by your one command" in text
    assert "blocked pages: your logged copy" in text


def test_the_one_command_writes_the_log_beside_the_output_and_says_where(run_dir: Path) -> None:
    assert (run_dir / "output.json").is_file() and (run_dir / "run_log.json").is_file()
    log = log_of(run_dir)
    assert log["status"] == "completed"
    assert log["story_id"] == assert_valid_output(run_dir / "output.json")["story_id"]


def test_the_log_states_the_cost(run_dir: Path) -> None:
    log = log_of(run_dir)
    cost = log["cost"]
    assert isinstance(cost["total_usd"], int | float) and cost["total_usd"] >= 0
    assert set(cost["by_provider"]) and cost["total_eur"] >= 0
    calls = [call for call in log["calls"] if call["kind"] in ("model", "search")]
    assert calls, "every call that could cost is listed"
    for call in calls:
        assert isinstance(call["cost_usd"], int | float) and call["provider"] and call["status"]
    listed = sum(call["cost_usd"] for call in log["calls"])
    assert cost["total_usd"] == pytest.approx(listed, abs=1e-6), "the total is the sum of the calls"


def test_the_log_states_the_runtime(run_dir: Path) -> None:
    log = log_of(run_dir)
    assert 0 < log["runtime_s"] < 60 and log["started_at"].endswith("Z")
    assert sum(stage["seconds"] for stage in log["stages"]) <= log["runtime_s"] + 0.5


def test_the_log_holds_the_fetched_text_of_each_cited_page(run_dir: Path) -> None:
    document = assert_valid_output(run_dir / "output.json")
    pages = {page["url"]: page for page in log_of(run_dir)["cited_pages"]}
    cited = [entry["evidence"] for entry in document["entries"] if entry["evidence"]]
    assert cited, "the recorded stories cite pages"
    assert {evidence["url"] for evidence in cited} == set(pages), "each cited page, and no other"
    for evidence in cited:
        page = pages[evidence["url"]]
        assert page["text"].strip()
        digest = hashlib.sha256(page["text"].encode("utf-8")).hexdigest()
        assert page["sha256"] == f"sha256:{digest}", "the text is the text that was hashed"
        assert ShimMatcher().match(evidence["quote"], page["text"]).valid, (
            "the logged copy is what a quote can be checked against"
        )


def test_the_log_is_not_edited_after_the_run(run_dir: Path) -> None:
    """ "Produced unedited": nothing but the run writes the file; it is complete JSON, and
    it holds no key (the names of the key variables at most)."""
    raw = (run_dir / "run_log.json").read_text(encoding="utf-8")
    assert raw.endswith("\n") and log_of(run_dir)["schema"] == "runlog-1"
    assert "x-api-key" not in raw and "Authorization" not in raw


def test_the_kit_builds_its_own_run_log_from_the_stored_steps() -> None:
    """The kit arrived on 7 December 2026 (docs/KIT_NOTES.md). What it asks of a run log:
    cost, runtime and, for every cited page, its address, the time it was fetched and its
    text. It builds that log itself from step 04 and step 07 (`rfh.pipeline.runlog`), so
    the entry point for the kit owes those fields in its stored steps and nothing else.
    The contract above stays that of `./run`."""
    import sys

    sys.path.insert(0, str(REPO_ROOT / "vendor" / "kit"))
    try:
        from rfh import pipeline
    finally:
        sys.path.pop(0)
    steps = {
        "04_pages": [
            {"url": "https://a.example/", "fetched_at": "2026-12-07T09:00:00Z", "text": "t"},
            {"url": "https://b.example/", "fetched_at": "2026-12-07T09:00:01Z", "text": "u"},
        ],
        "07_check": [{"sentence_id": "S1", "evidence": [{"url": "https://a.example/"}]}],
    }
    log = pipeline.runlog({"story_id": "x"}, steps, {"cost_usd": 0.5, "runtime_seconds": 12.0})
    assert log["cost_usd"] == 0.5 and log["runtime_seconds"] == 12.0
    assert log["pages"] == [
        {"url": "https://a.example/", "fetched_at": "2026-12-07T09:00:00Z", "text": "t"}
    ], "the cited pages only, with their stored text"
