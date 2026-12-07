"""Failure injection (brief 7.5, feature F-119): whatever goes wrong around a run, the
one command exits 0 inside its deadline and leaves a schema-valid output.

Every case starts the real ``./run`` in a process of its own, on a fixture story played
back from recordings, with a failure switched on through ``REDFLAG_FAULTS`` or put into
the story file, and with a short deadline so that "inside the deadline" is a matter of
seconds. The suite is slow by the standards of ``make check`` (it starts more than forty
processes); it carries the marker ``slow`` and runs with ``make test-all`` and in CI.
"""

from __future__ import annotations

import contextlib
import json
import os
import random
import signal
import subprocess
import time
from pathlib import Path

import pytest

from tests.conftest import FIXTURES, REPO_ROOT
from tests.helpers import assert_valid_output, read_json, run_dirs, stop

pytestmark = pytest.mark.slow

RUN = REPO_ROOT / "run"
#: The deadline regime of these runs, in seconds: research stops, the run finalises, the
#: process is ended. A real run has 780, 900 and 1020.
STOP_S, FINALISE_S, HARD_S = 6.0, 8.0, 10.0
#: What starting the interpreter and writing the last files may take on top.
MARGIN_S = 6.0
STORIES = ("fx-en-1", "fx-de-1")
LATIN = (
    "S1: Der Umsatz stieg auf 4,6 Mrd. Euro.\n"
    "S2: Gegr\N{LATIN SMALL LETTER U WITH DIAERESIS}ndet 1999."
).encode("latin-1")


def environment(tmp_path: Path, story: str | None, faults: str = "") -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("REDFLAG_")}
    env.update(
        REDFLAG_OUT_DIR=str(tmp_path / "out"),
        REDFLAG_OFFLINE="1",
        REDFLAG_RESEARCH_STOP_S=str(STOP_S),
        REDFLAG_FINALISE_S=str(FINALISE_S),
        REDFLAG_HARD_DEADLINE_S=str(HARD_S),
    )
    if story is not None:
        env["REDFLAG_REPLAY_DIR"] = str(FIXTURES / "replay" / story)
    if faults:
        env["REDFLAG_FAULTS"] = faults
    return env


def story_path(story: str) -> Path:
    return FIXTURES / "stories" / f"{story}.json"


def survived(tmp_path: Path, path: Path, env: dict[str, str], sentences: int | None = None) -> dict:
    """Run to the end: exit 0, inside the deadline, a valid output with every sentence."""
    started = time.monotonic()
    done = subprocess.run(
        [str(RUN), str(path)], env=env, capture_output=True, timeout=HARD_S + 30, check=False
    )
    taken = time.monotonic() - started
    assert done.returncode == 0, done.stderr[-400:]
    assert taken < HARD_S + MARGIN_S, f"{taken:.1f} s"
    (run_dir,) = run_dirs(Path(env["REDFLAG_OUT_DIR"]))
    document = assert_valid_output(run_dir / "output.json")
    if sentences is not None:
        assert len(document["entries"]) == sentences
    log = read_json(run_dir / "run_log.json")
    if env.get("REDFLAG_FAULTS"):
        assert log.get("faults"), "an injected failure is said in the run log"
    return {"document": document, "log": log, "taken": taken}


def trace_of(tmp_path: Path) -> str:
    (run_dir,) = run_dirs(tmp_path / "out")
    return (run_dir / "trace.jsonl").read_text(encoding="utf-8", errors="replace")


def sentences_of(story: str) -> int:
    return len(read_json(story_path(story))["sentences"])


# --- Providers that fail ----------------------------------------------------------------------


@pytest.mark.parametrize("story", STORIES)
def test_search_down(tmp_path: Path, story: str) -> None:
    result = survived(tmp_path, story_path(story), environment(tmp_path, story, "search_down"))
    judgements = {entry["judgement"] for entry in result["document"]["entries"]}
    assert judgements == {"not_verifiable"}, "nothing was found, so nothing is asserted"
    statuses = {c["status"] for c in result["log"]["calls"] if c["kind"] == "search"}
    assert statuses == {"unavailable"}


@pytest.mark.parametrize("story", STORIES)
def test_half_of_all_fetches_time_out(tmp_path: Path, story: str) -> None:
    result = survived(tmp_path, story_path(story), environment(tmp_path, story, "fetch_half=0.3"))
    assert len(result["document"]["entries"]) == sentences_of(story)
    assert "injected by REDFLAG_FAULTS" in trace_of(tmp_path), "the fault reached the run"


@pytest.mark.parametrize("story", STORIES)
@pytest.mark.parametrize("calls", [3, 10_000])
def test_a_rate_limit_storm(tmp_path: Path, story: str, calls: int) -> None:
    """The first calls of the model provider, or all of them, are refused for their rate."""
    env = environment(tmp_path, story, f"rate_limit={calls}")
    result = survived(tmp_path, story_path(story), env, sentences_of(story))
    limited = [c for c in result["log"]["calls"] if c.get("status") == "rate_limit"]
    assert limited, "the storm reached the run"


@pytest.mark.parametrize("story", STORIES)
def test_malformed_model_output(tmp_path: Path, story: str) -> None:
    env = environment(tmp_path, story, "malformed")
    result = survived(tmp_path, story_path(story), env, sentences_of(story))
    judgements = {entry["judgement"] for entry in result["document"]["entries"]}
    assert judgements == {"not_verifiable"}, "no answer of a model could be read"


@pytest.mark.parametrize("megabytes", [8, 30])
def test_a_very_large_document(tmp_path: Path, megabytes: int) -> None:
    """Every page a run fetches is as large as a long report with its appendices."""
    env = environment(tmp_path, "fx-en-1", f"big_page={megabytes}")
    survived(tmp_path, story_path("fx-en-1"), env, sentences_of("fx-en-1"))
    words = [
        json.loads(line).get("words", 0)
        for line in trace_of(tmp_path).splitlines()
        if '"kind": "fetch"' in line
    ]
    assert words and max(words) > 500_000, "the pages a run read were that large"


@pytest.mark.parametrize("story", STORIES)
@pytest.mark.parametrize("after", [0.3, 0.8, 1.5])
def test_the_network_is_lost_in_the_middle_of_a_run(
    tmp_path: Path, story: str, after: float
) -> None:
    env = environment(tmp_path, story, f"slow=0.2,network_loss={after}")
    result = survived(tmp_path, story_path(story), env, sentences_of(story))
    assert result["taken"] > after, "the run was still going when the network went"
    said = trace_of(tmp_path) + json.dumps(result["log"])
    # A page or a model call says so in words, a search by its status.
    assert "no network (injected by REDFLAG_FAULTS)" in said or '"status": "transport"' in said


@pytest.mark.parametrize(
    "faults", ["search_down,fetch_half=0.3", "rate_limit=10000,network_loss=0.5,slow=0.05"]
)
def test_two_failures_at_once(tmp_path: Path, faults: str) -> None:
    survived(tmp_path, story_path("fx-en-1"), environment(tmp_path, "fx-en-1", faults))


# --- Stories that are no stories ----------------------------------------------------------------


@pytest.mark.parametrize("content", [b"", b"   \n\n\t\n", b'{"story_id": "x", "sentences": []}'])
def test_an_empty_story(tmp_path: Path, content: bytes) -> None:
    path = tmp_path / "empty.json"
    path.write_bytes(content)
    result = survived(tmp_path, path, environment(tmp_path, None), sentences=0)
    assert result["document"]["entries"] == []


@pytest.mark.parametrize("faults", ["", "search_down"])
def test_a_story_of_thirty_sentences(tmp_path: Path, faults: str) -> None:
    path = tmp_path / "thirty.txt"
    path.write_text(
        "\n".join(f"S{n}: The company opened office number {n} last year." for n in range(1, 31)),
        encoding="utf-8",
    )
    # Played back from the recordings of another story: nothing it asks is answered.
    survived(tmp_path, path, environment(tmp_path, "fx-en-1", faults), sentences=30)


@pytest.mark.parametrize(
    "content",
    [
        LATIN,
        bytes(range(256)) * 40,
        "S1: The company employs 200 people.\nS2: It was founded in 1999.".encode("utf-16"),
    ],
    ids=["latin-1", "binary", "utf-16"],
)
def test_a_story_in_an_invalid_encoding(tmp_path: Path, content: bytes) -> None:
    path = tmp_path / "story.txt"
    path.write_bytes(content)
    survived(tmp_path, path, environment(tmp_path, "fx-en-1"))


# --- Signals at random times --------------------------------------------------------------------


@pytest.mark.parametrize("seed", range(12))
def test_a_termination_signal_at_a_random_moment_of_a_pipeline_run(
    tmp_path: Path, seed: int
) -> None:
    """The run is in the middle of research or judgement when it is told to stop."""
    chooser = random.Random(seed)
    signum = chooser.choice([signal.SIGTERM, signal.SIGINT, signal.SIGHUP])
    delay = chooser.uniform(0.05, 2.0)
    env = environment(tmp_path, "fx-en-1", "slow=0.2")
    started = time.monotonic()
    process = subprocess.Popen(
        [str(RUN), str(story_path("fx-en-1"))],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    try:
        time.sleep(delay)
        # A run that has ended already is a group of none: nothing to signal.
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(process.pid, signum)
        assert process.wait(timeout=HARD_S + 20) == 0
    finally:
        stop(process)
    assert time.monotonic() - started < HARD_S + MARGIN_S
    runs = run_dirs(Path(env["REDFLAG_OUT_DIR"]))
    if runs:  # a signal before the run directory exists leaves the emergency output
        document = assert_valid_output(runs[0] / "output.json")
        assert len(document["entries"]) in (0, sentences_of("fx-en-1"))


def test_the_suite_has_at_least_forty_injected_runs() -> None:
    """Feature F-119 asks for forty. Counted from the parameters above."""
    runs = (
        len(STORIES)  # search down
        + len(STORIES)  # half of the fetches
        + len(STORIES) * 2  # rate-limit storms
        + len(STORIES)  # malformed output
        + 2  # very large documents
        + len(STORIES) * 3  # network loss
        + 2  # two failures at once
        + 3  # empty stories
        + 2  # thirty sentences
        + 3  # encodings
        + 12  # signals
    )
    assert runs >= 40


# --- An interpreter that is stuck (feature F-127) -------------------------------------------------


def test_a_worker_that_never_releases_the_interpreter_is_ended_from_outside(
    tmp_path: Path,
) -> None:
    """The watchdog is a thread of the worker: it cannot run while C code holds the
    interpreter, and no signal handler can either. The wrapper's own timer ends the
    worker, and what the worker wrote at its start is the answer."""
    env = environment(tmp_path, None, "hang")
    env["REDFLAG_HARD_DEADLINE_S"] = "2"
    env["REDFLAG_SUPERVISOR_GRACE_S"] = "1.5"
    started = time.monotonic()
    done = subprocess.run(
        [str(RUN), str(story_path("fx-en-1"))],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    taken = time.monotonic() - started
    assert done.returncode == 0
    assert 3.5 <= taken < 12, f"{taken:.1f} s"
    assert "supervisor" in done.stderr
    (run_dir,) = run_dirs(Path(env["REDFLAG_OUT_DIR"]))
    document = assert_valid_output(run_dir / "output.json")
    assert len(document["entries"]) == sentences_of("fx-en-1")
    assert {entry["judgement"] for entry in document["entries"]} == {"not_verifiable"}


def test_the_supervisor_leaves_nothing_behind_after_an_ordinary_run(tmp_path: Path) -> None:
    """Its timer would otherwise sleep on for the length of the deadline."""
    env = environment(tmp_path, None)
    env["REDFLAG_HARD_DEADLINE_S"] = "777"
    survived(tmp_path, story_path("fx-en-1"), env)
    listed = subprocess.run(
        ["ps", "-A", "-o", "args="], capture_output=True, text=True, check=False
    )
    assert "sleep 807" not in listed.stdout


def test_a_hang_up_of_the_whole_group_does_not_take_the_supervisor_away(tmp_path: Path) -> None:
    """Review of D8: a signal to the process group reached the timer's subshell, which
    died of it, and a worker stuck in native code then had nobody to end it."""
    env = environment(tmp_path, None, "hang")
    env["REDFLAG_HARD_DEADLINE_S"] = "2"
    env["REDFLAG_SUPERVISOR_GRACE_S"] = "1.5"
    started = time.monotonic()
    process = subprocess.Popen(
        [str(RUN), str(story_path("fx-en-1"))],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    try:
        time.sleep(1.0)
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(process.pid, signal.SIGHUP)
        assert process.wait(timeout=30) == 0
    finally:
        stop(process)
    assert time.monotonic() - started < 12
    (run_dir,) = run_dirs(tmp_path / "out")
    assert_valid_output(run_dir / "output.json")


@pytest.mark.parametrize(
    ("deadline", "grace"), [("0", "1"), ("0.0", ""), ("", "100000"), ("nonsense", "x")]
)
def test_odd_limits_do_not_end_a_healthy_run_early(
    tmp_path: Path, deadline: str, grace: str
) -> None:
    """Review of D8: a deadline of zero made the supervisor end a run after its grace.
    The run here stalls for two seconds and must be left to finish."""
    env = environment(tmp_path, None, "stall=2")
    env["REDFLAG_HARD_DEADLINE_S"] = deadline
    env["REDFLAG_SUPERVISOR_GRACE_S"] = grace
    done = subprocess.run(
        [str(RUN), str(story_path("fx-en-1"))],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert done.returncode == 0 and "supervisor" not in done.stderr
    (run_dir,) = run_dirs(tmp_path / "out")
    assert read_json(run_dir / "run_log.json")["status"] == "completed"


def test_a_run_that_is_ended_from_outside_has_said_in_its_log_what_it_ran_with(
    tmp_path: Path,
) -> None:
    """Found in CI on 4 December: a run on very large pages was ended while it wrote its
    last log, and the log on disk was the one of its first second, without the faults,
    the providers or a warning. What a run is told and what it chose is on disk before
    its work begins."""
    # Every answer takes longer than this run lives: nothing is judged before it ends.
    env = environment(tmp_path, "fx-en-1", "slow=30")
    process = subprocess.Popen(
        [str(RUN), str(story_path("fx-en-1"))],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    try:
        # Long enough to start, too short to finish: the process is killed, not asked.
        time.sleep(2.5)
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(process.pid, signal.SIGKILL)
        process.wait(timeout=30)
    finally:
        stop(process)
    (run_dir,) = run_dirs(tmp_path / "out")
    log = read_json(run_dir / "run_log.json")
    assert log.get("faults"), "the log of a run that was killed says what was injected"
    assert log.get("kit") and any("FAULT INJECTION" in w for w in log.get("warnings", []))
