"""The pipeline through the one command, answered from recordings (no network).

Each test starts the real `./run`. Searches, pages and model answers come from
`tests/fixtures/replay/`: the pages were fetched on 2026-11-26, the search results and
model answers were written by hand in the shape the pipeline expects, because no key
was available that day. What these tests show is that the pipeline does the right thing
with such answers. That real providers give such answers is shown by a live run.
"""

from __future__ import annotations

import json
import os
import random
import shutil
import signal
import subprocess
import time
from pathlib import Path
from typing import Any

import pytest

from kit_shim.matcher import ShimMatcher, word_count
from redflag import audit
from redflag.config import load_settings
from redflag.evidence import Page
from redflag.trace import read_trace
from tests.conftest import FIXTURES, REPO_ROOT
from tests.helpers import assert_valid_output, read_json, run_dirs, stop

RUN = REPO_ROOT / "run"
STORIES = FIXTURES / "stories"
REPLAY = FIXTURES / "replay"
NAMES = ["fx-en-1", "fx-de-1", "fx-de-2"]
JUDGEMENT_FOR = {"red_flag": "contradicted", "true_claim": "supported", "none": "not_verifiable"}
CANARY = "canary-run-key-51c0de"


def key_of(name: str) -> dict[str, Any]:
    key: dict[str, Any] = read_json(STORIES / f"{name}.key.json")
    return key


def expected(name: str) -> dict[str, str]:
    """What the answer key says each sentence is, as a judgement."""
    return {item["sentence_id"]: JUDGEMENT_FOR[item["label"]] for item in key_of(name)["items"]}


@pytest.fixture
def env(tmp_path: Path) -> dict[str, str]:
    clean = {k: v for k, v in os.environ.items() if not k.startswith("REDFLAG_")}
    clean["REDFLAG_OUT_DIR"] = str(tmp_path / "out")
    clean["REDFLAG_OFFLINE"] = "1"  # recordings are the one thing that may still answer
    # Keys that must not turn up anywhere, whatever the run writes.
    clean["ANTHROPIC_API_KEY"] = CANARY
    clean["SERPER_API_KEY"] = CANARY
    return clean


def run_story(
    env: dict[str, str], name: str, replay: Path | None = None, **settings: str
) -> tuple[subprocess.CompletedProcess[str], Path]:
    """Run the story ``name`` from recordings. Returns the result and the run directory."""
    env = {**env, "REDFLAG_REPLAY_DIR": str(replay or REPLAY / name), **settings}
    result = subprocess.run(
        [str(RUN), str(STORIES / f"{name}.json")],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    (run_dir,) = run_dirs(Path(env["REDFLAG_OUT_DIR"]))
    return result, run_dir


def decisions_for(run_dir: Path, sentence: str) -> list[dict[str, object]]:
    return [
        event
        for event in read_trace(run_dir / "trace.jsonl")
        if event["kind"] == "decision" and event["sentence"] == sentence
    ]


def judgements(run_dir: Path) -> dict[str, str]:
    document = assert_valid_output(run_dir / "output.json")
    return {entry["sentence_id"]: entry["judgement"] for entry in document["entries"]}


def altered(tmp_path: Path, name: str, **answers: Any) -> Path:
    """A copy of the recordings of ``name`` with some model answers replaced or removed."""
    copy = tmp_path / "replay"
    shutil.copytree(REPLAY / name, copy)
    models = read_json(copy / "models.json")
    for label, answer in answers.items():
        label = label.replace("__", ":")
        if answer is None:
            del models[label]
        else:
            models[label]["data"].update(answer)
    (copy / "models.json").write_text(json.dumps(models), encoding="utf-8")
    return copy


# --- A whole run ---------------------------------------------------------------------------


@pytest.mark.parametrize("name", NAMES)
def test_a_fixture_story_gets_the_judgements_of_its_answer_key(
    env: dict[str, str], name: str
) -> None:
    result, run_dir = run_story(env, name)
    assert result.returncode == 0, result.stderr
    assert judgements(run_dir) == expected(name)
    log = read_json(run_dir / "run_log.json")
    assert log["status"] == "completed"
    assert log["story_id"] == name
    # Exit criterion of D1: inside the deadline. A run from recordings is far inside.
    assert 0 <= log["runtime_s"] < load_settings({}).hard_deadline_s
    assert log["runtime_s"] < 60
    assert log["providers"] == {"models": "replay", "search": "replay", "fetch": "replay"}
    assert any("REPLAY" in warning for warning in log["warnings"]), "it says it is no real run"
    assert not any("described" in warning for warning in log["warnings"]), (
        "one round: nobody was asked to describe the company"
    )
    assert f"output: {run_dir / 'output.json'}" in result.stdout


@pytest.mark.parametrize("name", NAMES)
def test_the_audit_of_a_fixture_run_finds_no_invalid_quote_and_no_inadmissible_source(
    env: dict[str, str], name: str, capsys: pytest.CaptureFixture[str]
) -> None:
    """Brief 7.3 and features F-051 and F-059: the two numbers that must be zero."""
    _result, run_dir = run_story(env, name)
    assert audit.main([str(run_dir)]) == 0
    out = capsys.readouterr().out
    assert "invalid_quotes == 0, inadmissible_citations == 0" in out
    assert " 0 cited" not in out, "the run cites something, so there was something to audit"
    assert read_json(run_dir / "run_log.json")["target_names"], "the log says whom it is about"


@pytest.mark.parametrize("name", NAMES)
def test_every_quote_passes_the_validator_against_the_logged_page(
    env: dict[str, str], name: str
) -> None:
    """Invariant I1, checked from outside: with nothing but the two files a run leaves."""
    _result, run_dir = run_story(env, name)
    document = assert_valid_output(run_dir / "output.json")
    pages = {page["url"]: page for page in read_json(run_dir / "run_log.json")["cited_pages"]}
    judged = [entry for entry in document["entries"] if entry["evidence"]]
    assert len(judged) >= 3
    for entry in judged:
        url, quote = entry["evidence"]["url"], entry["evidence"]["quote"]
        text = pages[url]["text"]
        assert quote in text, f"{entry['sentence_id']}: the quote is not literally on the page"
        assert ShimMatcher().match(quote, text).valid
        assert "\n" not in quote, "a quote stays inside one paragraph"
        assert 12 <= word_count(quote) <= 45


@pytest.mark.parametrize("name", NAMES)
def test_the_quotes_are_the_passages_of_the_answer_key(env: dict[str, str], name: str) -> None:
    """The run cites the passage that holds the deciding fact, not just some passage."""
    _result, run_dir = run_story(env, name)
    document = assert_valid_output(run_dir / "output.json")
    for entry, item in zip(document["entries"], key_of(name)["items"], strict=True):
        if not entry["evidence"]:
            continue
        ours = entry["evidence"]["quote"].split()
        theirs = item["evidence"][0]["quote"].split()
        shared = max(
            (
                length
                for start in range(len(theirs))
                for length in range(1, len(theirs) - start + 1)
                if " ".join(theirs[start : start + length]) in " ".join(ours)
            ),
            default=0,
        )
        assert entry["evidence"]["url"] == item["evidence"][0]["url"]
        assert shared >= 6, f"{entry['sentence_id']}: only {shared} words in common with the key"


@pytest.mark.parametrize("name", NAMES)
def test_the_run_log_has_cost_runtime_and_the_text_of_each_cited_page(
    env: dict[str, str], name: str
) -> None:
    _result, run_dir = run_story(env, name)
    document = assert_valid_output(run_dir / "output.json")
    log = read_json(run_dir / "run_log.json")
    assert log["cost"]["total_usd"] == 0.0, "recordings cost nothing"
    assert set(log["cost"]) == {"total_usd", "by_provider", "eur_per_usd", "total_eur"}
    assert log["runtime_s"] > 0
    cited = {entry["evidence"]["url"] for entry in document["entries"] if entry["evidence"]}
    pages = {page["url"]: page for page in log["cited_pages"]}
    assert cited and cited == set(pages), "exactly the cited pages are logged"
    for url, page in pages.items():
        assert page["text"].strip()
        assert page["sha256"] == Page.of(url, page["text"]).sha256
        assert page["words"] == len(page["text"].split())
    counts = log["counts"]
    assert counts["pages_cited"] == len(cited)
    assert counts["model_calls"] == len([c for c in log["calls"] if c["kind"] == "model"]) > 0
    assert counts["searches"] == len([c for c in log["calls"] if c["kind"] == "search"]) > 0
    assert {stage["name"] for stage in log["stages"]} == {"claims", "research", "judgement"}
    for call in log["calls"]:
        assert call["status"] and call["provider"] == "replay" and call["latency_s"] >= 0


@pytest.mark.parametrize("name", NAMES)
def test_each_sentence_has_one_claim_that_says_target(env: dict[str, str], name: str) -> None:
    _result, run_dir = run_story(env, name)
    document = assert_valid_output(run_dir / "output.json")
    company = key_of(name)["company"]
    names = [company["name"], *company.get("aliases", [])]
    assert [entry["sentence_id"] for entry in document["entries"]] == list(expected(name))
    for entry in document["entries"]:
        assert entry["claim"].strip()
        assert "Target" in entry["claim"]
        assert not any(known.lower() in entry["claim"].lower() for known in names)


@pytest.mark.parametrize("name", NAMES)
def test_the_trace_shows_the_path_from_claim_to_decision(env: dict[str, str], name: str) -> None:
    _result, run_dir = run_story(env, name)
    events = read_trace(run_dir / "trace.jsonl")
    kinds = {event["kind"] for event in events}
    assert {"target", "claim", "query", "search", "fetch", "passage", "gate", "judgement"} <= kinds
    assert "decision" in kinds
    decisions = {e["sentence"]: e["judgement"] for e in events if e["kind"] == "decision"}
    checkable = {s: j for s, j in expected(name).items() if j != "not_verifiable"}
    assert decisions == checkable
    for event in events:
        if event["kind"] == "decision":
            assert event["reason"] and event["url"]
    times = [float(str(event["t"])) for event in events]
    assert all(time >= 0 for time in times)


@pytest.mark.parametrize("name", NAMES)
def test_the_targets_own_site_is_noticed_and_never_cited(env: dict[str, str], name: str) -> None:
    _result, run_dir = run_story(env, name)
    events = read_trace(run_dir / "trace.jsonl")
    own = key_of(name)["company"]["own_domains"]
    skipped = [str(event["url"]) for event in events if event["kind"] == "skipped"]
    assert skipped, "the recordings put an own site first among the search results"
    for url in skipped:
        assert any(domain in url for domain in own)
    noticed = [e["own_domain"] for e in events if e["kind"] == "target" and "own_domain" in e]
    assert noticed
    fetched = [str(event["url"]) for event in events if event["kind"] == "fetch"]
    document = assert_valid_output(run_dir / "output.json")
    cited = [entry["evidence"]["url"] for entry in document["entries"] if entry["evidence"]]
    for url in (*fetched, *cited):
        assert not any(domain in url.split("/")[2] for domain in own)


def test_a_page_that_cannot_be_fetched_costs_nothing_but_itself(env: dict[str, str]) -> None:
    """The recordings name a page for which there is no recording, ahead of the good one."""
    _result, run_dir = run_story(env, "fx-en-1")
    fetches = [e for e in read_trace(run_dir / "trace.jsonl") if e["kind"] == "fetch"]
    assert [e for e in fetches if not e["ok"] and "no recording" in str(e["error"])]
    assert judgements(run_dir) == expected("fx-en-1")


def test_no_key_from_the_environment_turns_up_in_what_a_run_writes(env: dict[str, str]) -> None:
    """The keys are in the environment of this run, but recordings answer, so no provider
    ever holds them. What gets through when a provider that holds a key echoes it in an
    error is not shown anywhere yet: that is feature F-131 (D8)."""
    result, run_dir = run_story(env, "fx-de-1")
    assert CANARY not in result.stdout + result.stderr
    files = [path for path in run_dir.rglob("*") if path.is_file()]
    # The report joined the files of a run with milestone D9 (stage S10).
    assert {path.name for path in files} == {
        "output.json",
        "run_log.json",
        "trace.jsonl",
        "report.html",
    }
    for path in files:
        assert CANARY not in path.read_text(encoding="utf-8")


def test_a_run_can_record_what_it_was_answered_and_play_it_back(
    env: dict[str, str], tmp_path: Path
) -> None:
    """`REDFLAG_RECORD_DIR` writes down every search, page and model answer of a run in
    the form a replay reads. Shown here without a network: a run that is itself answered
    from recordings records, and a second run plays that back to the same output."""
    recorded = tmp_path / "recorded"
    result, first = run_story(env, "fx-de-1", REDFLAG_RECORD_DIR=str(recorded))
    assert result.returncode == 0
    log = read_json(first / "run_log.json")
    assert any(warning.startswith("RECORDING:") for warning in log["warnings"])
    assert {path.name for path in recorded.iterdir()} == {"search.json", "models.json", "pages"}

    second_env = {**env, "REDFLAG_OUT_DIR": str(tmp_path / "out-2")}
    _result, second = run_story(second_env, "fx-de-1", recorded)
    assert judgements(second) == judgements(first) == expected("fx-de-1")
    assert read_json(second / "output.json") == read_json(first / "output.json")
    assert CANARY not in "".join(
        path.read_text(encoding="utf-8") for path in recorded.rglob("*") if path.is_file()
    )


# --- What goes wrong in one sentence stays there ----------------------------------------------


def test_a_failure_in_one_sentence_leaves_the_others_intact(
    env: dict[str, str], tmp_path: Path
) -> None:
    replay = altered(tmp_path, "fx-en-1", judge__S2__1=None)
    result, run_dir = run_story(env, "fx-en-1", replay)
    assert result.returncode == 0
    assert judgements(run_dir) == {**expected("fx-en-1"), "S2": "not_verifiable"}


INVENTED = "an invented passage that stands on no page at all, word for word"


def test_words_a_model_writes_never_become_a_quote(env: dict[str, str], tmp_path: Path) -> None:
    """Invariant I1. The reader and the judge may write what they like into every text
    field they have: the quotes of the output stay the ones cut from the pages.

    The run must still judge every sentence as the key does. Code that took a quote from
    a model's words would lose these judgements at the gate, or put the words into the
    output; either way this test fails. (Its first version could not fail: it added a
    field the schema forbids, so the answer was thrown away for that reason. Review,
    2026-11-26.)
    """
    _result, plain = run_story({**env, "REDFLAG_OUT_DIR": str(tmp_path / "plain")}, "fx-en-1")
    replay = altered(
        tmp_path,
        "fx-en-1",
        passage__S3__2={"fact": INVENTED},
        passage__S5__2={"fact": INVENTED},
        judge__S3__1={"source_says": INVENTED, "reason": INVENTED},
        judge__S5__1={"source_says": INVENTED, "reason": INVENTED},
    )
    _result, run_dir = run_story(env, "fx-en-1", replay)
    assert judgements(run_dir) == expected("fx-en-1")
    written = (run_dir / "output.json").read_text(encoding="utf-8")
    assert INVENTED not in written
    assert (
        read_json(run_dir / "output.json")["entries"] == read_json(plain / "output.json")["entries"]
    )


def test_a_reader_that_returns_quote_text_is_not_listened_to(
    env: dict[str, str], tmp_path: Path
) -> None:
    """Brief 6.3: quote text from a model that cannot be placed is discarded. The answer
    schema has no field for it, so such an answer is no answer at all."""
    replay = altered(tmp_path, "fx-en-1", passage__S3__2={"quote": INVENTED})
    _result, run_dir = run_story(env, "fx-en-1", replay)
    assert judgements(run_dir) == {**expected("fx-en-1"), "S3": "not_verifiable"}
    assert INVENTED not in (run_dir / "output.json").read_text(encoding="utf-8")
    problems = [
        str(event["error"])
        for event in read_trace(run_dir / "trace.jsonl")
        if event["kind"] == "problem" and event["sentence"] == "S3"
    ]
    assert problems and "invalid_answer" in problems[0], "refused because it fits no schema"


def test_a_reader_that_points_outside_the_page_is_not_followed(
    env: dict[str, str], tmp_path: Path
) -> None:
    replay = altered(
        tmp_path, "fx-de-1", passage__S4__2={"first_segment": 99999, "last_segment": 99999}
    )
    _result, run_dir = run_story(env, "fx-de-1", replay)
    assert judgements(run_dir) == {**expected("fx-de-1"), "S4": "not_verifiable"}
    refused = [
        event
        for event in read_trace(run_dir / "trace.jsonl")
        if event["kind"] == "gate" and event["sentence"] == "S4"
    ]
    assert refused and refused[0]["admitted"] is False


def test_a_supporting_passage_in_the_targets_own_words_does_not_support(
    env: dict[str, str], tmp_path: Path
) -> None:
    """Challenge rules: what repeats the Target's statement can contradict, never support."""
    replay = altered(tmp_path, "fx-de-1", passage__S3__2={"speaker": "reported"})
    _result, run_dir = run_story(env, "fx-de-1", replay)
    assert judgements(run_dir) == {**expected("fx-de-1"), "S3": "not_verifiable"}
    (decision,) = decisions_for(run_dir, "S3")
    assert "repeats the Target's own statement" in str(decision["reason"]), (
        "refused for this reason and no other"
    )
    # The same word on a contradiction changes nothing: S2 already rests on such a page.
    assert read_json(REPLAY / "fx-de-1" / "models.json")["passage:S2:2"]["data"]["speaker"] == (
        "reported"
    )
    assert judgements(run_dir)["S2"] == "contradicted"


def test_a_passage_that_is_the_targets_own_text_is_never_cited(
    env: dict[str, str], tmp_path: Path
) -> None:
    """Brief 6.4: a press release is no evidence, wherever it is hosted, for either side."""
    replay = altered(
        tmp_path, "fx-de-1", passage__S2__2={"speaker": "own"}, passage__S3__2={"speaker": "own"}
    )
    _result, run_dir = run_story(env, "fx-de-1", replay)
    assert judgements(run_dir) == {
        **expected("fx-de-1"),
        "S2": "not_verifiable",
        "S3": "not_verifiable",
    }
    skipped = [
        event
        for event in read_trace(run_dir / "trace.jsonl")
        if event["kind"] == "skipped" and "own text" in str(event["reason"])
    ]
    assert sorted(str(event["sentence"]) for event in skipped) == ["S2", "S3"]
    calls = read_json(run_dir / "run_log.json")["calls"]
    assert not [c for c in calls if str(c.get("label", "")).startswith(("judge:S2", "judge:S3"))]


def test_a_numeric_contradiction_needs_the_same_definition(
    env: dict[str, str], tmp_path: Path
) -> None:
    """Brief 6.5: another period, scope or metric means the numeric rule does not apply."""
    replay = altered(tmp_path, "fx-de-1", judge__S2__1={"same_period": False})
    _result, run_dir = run_story(env, "fx-de-1", replay)
    assert judgements(run_dir) == {**expected("fx-de-1"), "S2": "not_verifiable"}
    (decision,) = decisions_for(run_dir, "S2")
    assert "same_period" in str(decision["reason"])


def test_without_the_claims_nothing_is_researched_and_the_run_still_ends_well(
    env: dict[str, str], tmp_path: Path
) -> None:
    replay = altered(tmp_path, "fx-en-1", claims=None)
    result, run_dir = run_story(env, "fx-en-1", replay)
    assert result.returncode == 0
    assert set(judgements(run_dir).values()) == {"not_verifiable"}
    log = read_json(run_dir / "run_log.json")
    assert log["status"] == "completed"
    assert any("claims could not be extracted" in warning for warning in log["warnings"])


def test_when_no_page_can_be_fetched_the_run_still_ends_with_a_valid_answer(
    env: dict[str, str], tmp_path: Path
) -> None:
    """Failure injection (brief 7.5): every fetch fails, as with a network that is down."""
    replay = altered(tmp_path, "fx-de-1")
    shutil.rmtree(replay / "pages")
    result, run_dir = run_story(env, "fx-de-1", replay)
    assert result.returncode == 0
    assert set(judgements(run_dir).values()) == {"not_verifiable"}
    log = read_json(run_dir / "run_log.json")
    assert log["status"] == "completed"
    assert log["cited_pages"] == []
    fetches = [e for e in read_trace(run_dir / "trace.jsonl") if e["kind"] == "fetch"]
    assert fetches and not any(event["ok"] for event in fetches)
    assert not [c for c in log["calls"] if str(c.get("label", "")).startswith("passage")]


def test_when_every_fetch_times_out_the_run_still_ends_well_inside_the_deadline(
    env: dict[str, str],
) -> None:
    """Failure injection (brief 7.5, feature F-045): every page waits and then times out.

    Found by review on 2026-11-26: the test above lets every fetch fail at once, which is
    a network that is down, not one that hangs.
    """
    result, run_dir = run_story(
        env, "fx-de-1", REDFLAG_FAULTS="fetch_timeout=0.3", REDFLAG_HARD_DEADLINE_S="60"
    )
    assert result.returncode == 0
    assert set(judgements(run_dir).values()) == {"not_verifiable"}
    log = read_json(run_dir / "run_log.json")
    assert log["status"] == "completed"
    assert log["cited_pages"] == []
    assert any("FAULT INJECTION" in warning for warning in log["warnings"])
    fetches = [e for e in read_trace(run_dir / "trace.jsonl") if e["kind"] == "fetch"]
    assert len(fetches) >= 3, "every checkable sentence tried at least one page"
    assert all(not e["ok"] and str(e["error"]).startswith("timeout") for e in fetches)
    assert not [c for c in log["calls"] if str(c.get("label", "")).startswith("passage")]
    # Each sentence waited for its pages one after the other: the waits were real.
    assert 0.3 <= log["runtime_s"] < 60


def test_fetches_that_hang_past_the_end_of_the_run_do_not_hold_it_up(env: dict[str, str]) -> None:
    """Every page hangs for ten minutes. The run is to finalise after 0.8 seconds, and does:
    without the sentences that are stuck, and without waiting for them when it exits.

    The watchdog would end the run after a minute. That it is not needed is the point:
    this test takes a minute and fails if the run waits for its workers.
    """
    started = time.monotonic()
    result, run_dir = run_story(
        env,
        "fx-de-1",
        REDFLAG_FAULTS="fetch_timeout=600",
        REDFLAG_RESEARCH_STOP_S="0.6",
        REDFLAG_FINALISE_S="0.8",
        REDFLAG_HARD_DEADLINE_S="60",
    )
    took = time.monotonic() - started
    assert result.returncode == 0
    assert set(judgements(run_dir).values()) == {"not_verifiable"}
    log = read_json(run_dir / "run_log.json")
    assert log["status"] == "completed", "finalised by itself, not ended by the watchdog"
    # Normally 0.8, the time it finalises. On a machine so slow that research may no
    # longer start when the first page is due, the run rightly ends earlier, but never
    # before research has to stop (see the test of the run with little time below).
    assert log["runtime_s"] >= 0.6
    assert took < 30, "the run did not wait for a fetch that hangs for ten minutes"


def test_when_no_search_answers_the_run_still_ends_with_a_valid_answer(
    env: dict[str, str], tmp_path: Path
) -> None:
    replay = altered(tmp_path, "fx-de-1")
    (replay / "search.json").unlink()
    result, run_dir = run_story(env, "fx-de-1", replay)
    assert result.returncode == 0
    assert set(judgements(run_dir).values()) == {"not_verifiable"}
    searches = [c for c in read_json(run_dir / "run_log.json")["calls"] if c["kind"] == "search"]
    assert searches and {call["status"] for call in searches} == {"replay"}


# --- Time ------------------------------------------------------------------------------------

SLOW = {"REDFLAG_FAULTS": "slow=0.03", "REDFLAG_WORKERS": "1"}


def test_no_research_starts_after_its_time_is_up(env: dict[str, str]) -> None:
    """Brief 6.8. The claims call alone takes longer than the research time allowed here."""
    result, run_dir = run_story(env, "fx-en-1", **SLOW, REDFLAG_RESEARCH_STOP_S="0.02")
    assert result.returncode == 0
    assert set(judgements(run_dir).values()) == {"not_verifiable"}
    log = read_json(run_dir / "run_log.json")
    assert log["status"] == "completed"
    assert log["counts"]["searches"] == 0


def test_a_run_with_little_time_does_what_fits_and_ends_well(env: dict[str, str]) -> None:
    """Every answer takes 0.2 seconds and one sentence is worked on at a time, so the
    whole story would take about five seconds. Here research may start for half a second.

    The bounds only assume that waiting takes at least as long as it says, so a busy
    machine cannot make this test fail. (A first version relied on a sentence being
    finished by a certain time, and failed under load on 2026-11-26. A second one
    expected the run to last until the time it finalises, 0.6 seconds, and failed in
    continuous integration the same day with 0.58: on a slow machine the half second
    for research is over before the second search, nothing may start any more, and the
    run rightly ends at once. What is certain is that it cannot end before research has
    to stop.) That the run also stops waiting for work in progress when it must finalise
    is shown without real time in test_stages.py.
    """
    started = time.monotonic()
    result, run_dir = run_story(
        env,
        "fx-en-1",
        REDFLAG_FAULTS="slow=0.2",
        REDFLAG_WORKERS="1",
        REDFLAG_RESEARCH_STOP_S="0.5",
        REDFLAG_FINALISE_S="0.6",
    )
    took = time.monotonic() - started
    assert result.returncode == 0
    found = judgements(run_dir)
    judged = {sentence for sentence, judgement in found.items() if judgement != "not_verifiable"}
    assert len(judged) < 4, "the run did not wait for the whole story"
    for sentence in judged:
        assert found[sentence] == expected("fx-en-1")[sentence]
    log = read_json(run_dir / "run_log.json")
    assert log["status"] == "completed"
    assert log["runtime_s"] >= 0.5
    assert took < 4.0, "an undisturbed run of this story would take about five seconds"


def test_the_watchdog_ends_a_pipeline_that_hangs(env: dict[str, str]) -> None:
    """Every answer takes five seconds here; the hard deadline is half a second."""
    started = time.monotonic()
    result, run_dir = run_story(
        env, "fx-en-1", REDFLAG_FAULTS="slow=5", REDFLAG_HARD_DEADLINE_S="0.5"
    )
    assert result.returncode == 0
    assert time.monotonic() - started < 10
    assert set(judgements(run_dir).values()) == {"not_verifiable"}
    assert read_json(run_dir / "run_log.json")["status"] == "deadline"


# --- A kill at any moment ----------------------------------------------------------------------


def judged_on_disk(out_dir: Path) -> int:
    """How many sentences the newest output below ``out_dir`` has judged; 0 while there is none."""
    runs = run_dirs(out_dir)
    if not runs:
        return 0
    try:
        entries = read_json(runs[-1] / "output.json")["entries"]
    except FileNotFoundError:
        return 0
    return sum(entry["judgement"] != "not_verifiable" for entry in entries)


@pytest.mark.parametrize("workers", ["1", "4"])
def test_a_kill_at_a_random_moment_of_a_pipeline_run_leaves_a_valid_answer(
    env: dict[str, str], tmp_path: Path, workers: str
) -> None:
    """SIGKILL cannot be caught. Whatever is on disk at that instant has to be right.

    Every answer takes 30 milliseconds. With one worker the run passes through every
    intermediate state sentence by sentence; with four, several sentences are published
    within a few milliseconds of each other, which is how a real run publishes (the
    review of 2026-11-26 found that only the first was tested).

    Ten runs are killed. Five at a moment drawn from the working time of an
    undisturbed run, counted from the instant the run has its directory: from then on a
    valid answer is promised. Five right after the first judged sentence appears on disk,
    which with four workers is while the others publish. (Moments drawn from the clock
    alone all fell before the first publication in one run of six: the sentences of a
    parallel run finish together, at the very end.) Each run must leave a valid output
    in which every judgement is the right one, and a log that holds the page of every
    quote.
    """
    env = {
        **env,
        **SLOW,
        "REDFLAG_WORKERS": workers,
        "REDFLAG_REPLAY_DIR": str(REPLAY / "fx-en-1"),
    }
    story = str(STORIES / "fx-en-1.json")

    subprocess.run([str(RUN), story], env=env, capture_output=True, timeout=60, check=True)
    (undisturbed,) = run_dirs(Path(env["REDFLAG_OUT_DIR"]))
    working_time = float(read_json(undisturbed / "run_log.json")["runtime_s"])
    shutil.rmtree(env["REDFLAG_OUT_DIR"])

    seen: list[int] = []
    for seed in range(10):
        out_dir = tmp_path / f"out-{seed}"
        env["REDFLAG_OUT_DIR"] = str(out_dir)
        dice = random.Random(seed)
        process = subprocess.Popen(
            [str(RUN), story],
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        try:
            patience = time.monotonic() + 20
            while not run_dirs(out_dir):
                assert time.monotonic() < patience, "the run never got its directory"
                time.sleep(0.002)
            if seed % 2:
                while judged_on_disk(out_dir) == 0 and process.poll() is None:
                    assert time.monotonic() < patience, "the run never judged a sentence"
                    time.sleep(0.0005)
                time.sleep(dice.uniform(0.0, 0.004))
            else:
                time.sleep(dice.uniform(0.0, working_time))
        finally:
            stop(process)
        assert process.returncode in (-signal.SIGKILL, 0)
        (run_dir,) = run_dirs(out_dir)
        document = assert_valid_output(run_dir / "output.json")
        pages = {}
        if any(entry["evidence"] for entry in document["entries"]):
            pages = {
                p["url"]: p["text"] for p in read_json(run_dir / "run_log.json")["cited_pages"]
            }
        judged = 0
        for entry in document["entries"]:
            if entry["judgement"] == "not_verifiable":
                continue
            judged += 1
            assert entry["judgement"] == expected("fx-en-1")[entry["sentence_id"]]
            assert entry["evidence"]["quote"] in pages[entry["evidence"]["url"]]
        seen.append(judged)
    assert len(seen) == 10, "every kill was checked"
    assert all(judged >= 1 for judged in seen[1::2]), f"killed after a judged sentence: {seen}"


# --- A figure in a fact box (feature F-178) --------------------------------------------------


def with_a_fact_box(tmp_path: Path, name: str, address: str, figure: str, query: str) -> Path:
    """The recordings of ``name``, changed to what the first live runs met for sentence S2:
    the query of that run leads to an encyclopaedia page, and the reader finds the number
    of employees in its fact box. The page is the one a live run fetched on 2026-11-26."""
    copy = tmp_path / "replay"
    shutil.copytree(REPLAY / name, copy)
    kept = next(
        path for path in (FIXTURES / "pages").glob("*.json") if read_json(path)["url"] == address
    )
    shutil.copyfile(kept, copy / "pages" / kept.name)
    page = Page.of(address, read_json(kept)["text"])
    box = next(
        s.number for s in page.segments if page.segment(s.number).startswith("Mitarbeiterzahl")
    )
    models = read_json(copy / "models.json")
    claims = models["claims"]["data"]["claims"]
    next(claim for claim in claims if claim["sentence_id"] == "S2")["queries"] = [query]
    search = read_json(copy / "search.json")
    search[query] = [{"url": address, "title": "Encyclopaedia", "snippet": "", "rank": 1}]
    (copy / "search.json").write_text(json.dumps(search), encoding="utf-8")
    for label in [label for label in models if label.startswith(("passage:S2:", "judge:S2:"))]:
        del models[label]
    models["passage:S2:1"] = {
        "data": {
            "found": True,
            "first_segment": box,
            "last_segment": box,
            "anchor": figure,
            "fact": f"The fact box gives {figure} employees.",
            "speaker": "source",
        }
    }
    models["judge:S2:1"] = {
        "data": {
            "same_entity": True,
            "same_metric": True,
            "same_period": True,
            "same_scope": True,
            "source_says": f"{figure} employees",
            "stance": "contradicts",
            "mechanism": "numeric",
            "reason": "The source value is below 80% of the claimed one.",
        }
    }
    (copy / "models.json").write_text(json.dumps(models), encoding="utf-8")
    return copy


FACT_BOXES = [
    (
        "fx-de-2",
        "https://de.wikipedia.org/wiki/Apollo-Optik",
        "5.000",
        "Apollo-Optik Mitarbeiter Anzahl",
    ),
    (
        "fx-de-1",
        "https://de.wikipedia.org/wiki/Fielmann",
        "23.807",
        "Fielmann Group Mitarbeiterzahl Gesch\N{LATIN SMALL LETTER A WITH DIAERESIS}ftsbericht",
    ),
]


def run_with_a_fact_box(env: dict[str, str], tmp_path: Path, case: int) -> tuple[Path, Any]:
    name, address, figure, query = FACT_BOXES[case]
    replay = with_a_fact_box(tmp_path, name, address, figure, query)
    _result, run_dir = run_story(env, name, replay)
    entries = assert_valid_output(run_dir / "output.json")["entries"]
    return run_dir, next(entry for entry in entries if entry["sentence_id"] == "S2")


def test_a_figure_in_a_fact_box_is_quoted_from_the_sentence_that_states_it(
    env: dict[str, str], tmp_path: Path
) -> None:
    """The first live runs missed this red flag: a line of four words cannot be quoted.
    The page states the figure again in a sentence, and that one is quoted now."""
    run_dir, entry = run_with_a_fact_box(env, tmp_path, 0)
    assert entry["judgement"] == "contradicted"
    assert entry["evidence"]["url"] == FACT_BOXES[0][1]
    quote = entry["evidence"]["quote"]
    assert "5.000 Mitarbeiter" in quote and "\n" not in quote and len(quote.split()) >= 12
    assert audit.main([str(run_dir)]) == 0


def test_a_figure_that_only_a_fact_box_states_stays_without_evidence_for_now(
    env: dict[str, str], tmp_path: Path
) -> None:
    """The other red flag of that day. The page states the figure nowhere else. Quoting
    the rows of the box is built and switched off until question Q-020 is answered, so the
    sentence stays open, and nothing is emitted that breaks the one-paragraph rule."""
    run_dir, entry = run_with_a_fact_box(env, tmp_path, 1)
    assert entry["judgement"] == "not_verifiable" and entry["evidence"] is None
    refusals = [
        str(event["reason"])
        for event in read_trace(run_dir / "trace.jsonl")
        if event["kind"] == "gate" and event["sentence"] == "S2"
    ]
    assert refusals == ["the deciding fact stands where the page is too short for a quote"]


# --- The cache for development ------------------------------------------------------------------


def run_from(
    env: dict[str, str], name: str, out: Path
) -> tuple[subprocess.CompletedProcess[str], Path]:
    """Run the story ``name`` with exactly the settings in ``env``, into ``out``."""
    result = subprocess.run(
        [str(RUN), str(STORIES / f"{name}.json")],
        env={**env, "REDFLAG_OUT_DIR": str(out)},
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    (run_dir,) = run_dirs(out)
    return result, run_dir


def test_a_run_fills_the_cache_and_the_next_one_is_answered_from_it_alone(
    env: dict[str, str], tmp_path: Path
) -> None:
    """Feature F-072 end to end, without a network. A run that is answered from
    recordings fills the cache. The next run gets the frozen cache and nothing else: it
    asks nobody, pays nothing and writes the same output, byte for byte."""
    cache = tmp_path / "cache"
    result, first = run_story(env, "fx-de-1", REDFLAG_CACHE_DIR=str(cache))
    assert result.returncode == 0
    assert judgements(first) == expected("fx-de-1")

    frozen = {**env, "REDFLAG_CACHE_DIR": str(cache), "REDFLAG_CACHE_FROZEN": "1"}
    result, second = run_from(frozen, "fx-de-1", tmp_path / "out-2")
    assert result.returncode == 0
    assert (second / "output.json").read_bytes() == (first / "output.json").read_bytes()
    log = read_json(second / "run_log.json")
    assert any(warning.startswith("CACHE REPLAY:") for warning in log["warnings"])
    assert log["cost"]["total_usd"] == 0
    answered = [call for call in log["calls"] if call["kind"] in ("model", "search")]
    assert answered and all(call.get("cached") for call in answered)
    assert CANARY not in "".join(
        path.read_text(encoding="utf-8") for path in cache.rglob("*") if path.is_file()
    )


def test_a_new_salt_for_one_stage_makes_only_that_stage_ask_again(
    env: dict[str, str], tmp_path: Path
) -> None:
    """Feature F-072: changing one stage re-pays only that stage."""
    cache = tmp_path / "cache"
    run_story(env, "fx-en-1", REDFLAG_CACHE_DIR=str(cache))
    again = {**env, "REDFLAG_OUT_DIR": str(tmp_path / "out-2")}
    _result, second = run_story(
        again, "fx-en-1", REDFLAG_CACHE_DIR=str(cache), REDFLAG_CACHE_SALTS="judge=2"
    )
    calls = [
        call for call in read_json(second / "run_log.json")["calls"] if call["kind"] == "model"
    ]
    asked = {str(call["label"]).split(":")[0] for call in calls if not call.get("cached")}
    kept = {str(call["label"]).split(":")[0] for call in calls if call.get("cached")}
    assert asked == {"judge"}
    assert kept == {"claims", "passage"}


def test_a_run_that_is_asked_for_two_rounds_asks_for_the_companys_profile(
    env: dict[str, str],
) -> None:
    """The setting reaches the pipeline. The recording has no answer for the step that
    describes the company, so a run with two rounds says that it could not, and goes on
    as a run with one. A run that is not asked for two rounds has no such warning: the
    first test of this file looks."""
    result, run_dir = run_story(env, "fx-en-1", REDFLAG_RESEARCH_ROUNDS="2")
    assert result.returncode == 0
    log = read_json(run_dir / "run_log.json")
    assert any("could not be described" in warning for warning in log["warnings"])
    document = assert_valid_output(run_dir / "output.json")
    assert any(entry["evidence"] for entry in document["entries"])


def test_a_research_only_run_reads_pages_and_judges_nothing(env: dict[str, str]) -> None:
    """For measuring retrieval (milestone D4): the research of every sentence runs as
    always, no judge is asked, and every entry stays not_verifiable."""
    result, run_dir = run_story(env, "fx-en-1", REDFLAG_RESEARCH_ONLY="1")
    assert result.returncode == 0
    document = assert_valid_output(run_dir / "output.json")
    assert {entry["judgement"] for entry in document["entries"]} == {"not_verifiable"}
    assert all(entry["evidence"] is None for entry in document["entries"])
    log = read_json(run_dir / "run_log.json")
    labels = [str(call["label"]).split(":")[0] for call in log["calls"] if call["kind"] == "model"]
    assert "passage" in labels and "claims" in labels and "judge" not in labels
    assert any(warning.startswith("RESEARCH ONLY:") for warning in log["warnings"])
    gates = [event for event in read_trace(run_dir / "trace.jsonl") if event["kind"] == "gate"]
    assert any(event["admitted"] for event in gates), "the candidates are in the trace"
    decisions = [
        event for event in read_trace(run_dir / "trace.jsonl") if event["kind"] == "decision"
    ]
    assert {
        event["reason"] for event in decisions if event.get("judgement") == "not_verifiable"
    } >= {"research only: no judge was asked"}
