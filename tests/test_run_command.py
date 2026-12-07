"""The one command, `./run <story_path>`, as the organisers will invoke it (invariant I2).

Every test starts the real wrapper in a subprocess. Whatever happens to the Python
process behind it, the command must exit 0 and leave a schema-valid output file.
"""

from __future__ import annotations

import contextlib
import os
import random
import shutil
import signal
import subprocess
import time
from pathlib import Path

import pytest

from redflag.output import placeholder_output
from redflag.story import Story
from tests.conftest import REPO_ROOT
from tests.helpers import (
    assert_all_not_verifiable,
    assert_valid_output,
    read_json,
    run_dirs,
    stop,
)

RUN = REPO_ROOT / "run"
STORY = REPO_ROOT / "tests" / "fixtures" / "stories" / "minimal.json"
IDS = ["S1", "S2", "S3"]


@pytest.fixture
def env(tmp_path: Path) -> dict[str, str]:
    """The caller's environment without run settings, writing below ``tmp_path/out``."""
    clean = {k: v for k, v in os.environ.items() if not k.startswith("REDFLAG_")}
    clean["REDFLAG_OUT_DIR"] = str(tmp_path / "out")
    # No provider, whatever keys the developer's .env holds: tests send nothing.
    clean["REDFLAG_OFFLINE"] = "1"
    return clean


def run(
    args: list[str], env: dict[str, str], *, cwd: Path | None = None
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(RUN), *args], env=env, cwd=cwd, capture_output=True, text=True, timeout=60, check=False
    )


def output_from_stdout(stdout: str) -> Path:
    lines = [ln for ln in stdout.splitlines() if ln.startswith("output: ")]
    assert len(lines) == 1, stdout
    return Path(lines[0].removeprefix("output: "))


def start(env: dict[str, str], story: Path = STORY) -> subprocess.Popen[bytes]:
    """Start the wrapper in its own process group, as a terminal or a harness would."""
    return subprocess.Popen(
        [str(RUN), str(story)],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )


def wait_for_first_output(env: dict[str, str], timeout: float = 20.0) -> Path:
    out_dir = Path(env["REDFLAG_OUT_DIR"])
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        runs = run_dirs(out_dir)
        if runs:
            return runs[0] / "output.json"
        time.sleep(0.005)
    raise AssertionError("the run produced no output file in time")


def wait_for_status(run_dir: Path, wanted: str, timeout: float = 20.0) -> dict[str, object]:
    deadline = time.monotonic() + timeout
    log: dict[str, object] = {}
    while time.monotonic() < deadline:
        # The log is written a moment after the output file, so it may not exist yet.
        with contextlib.suppress(FileNotFoundError):
            log = read_json(run_dir / "run_log.json")
            if log["status"] == wanted:
                return log
        time.sleep(0.01)
    raise AssertionError(f"run log status never became {wanted!r}: {log.get('status')!r}")


def wait_for_story(run_dir: Path, sentences: int = len(IDS), timeout: float = 20.0) -> None:
    """Wait until the run has read the story, so that a test does not race its start-up."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        with contextlib.suppress(FileNotFoundError):
            if read_json(run_dir / "run_log.json")["sentences"] == sentences:
                return
        time.sleep(0.01)
    raise AssertionError("the run never reported that it had read the story")


# --- Ordinary and degenerate input ---------------------------------------------------------


def test_fixture_story(env: dict[str, str]) -> None:
    result = run([str(STORY)], env)
    assert result.returncode == 0, result.stderr
    output = output_from_stdout(result.stdout)
    assert_all_not_verifiable(assert_valid_output(output), IDS)
    assert read_json(output.parent / "run_log.json")["status"] == "completed"
    assert Path(env["REDFLAG_OUT_DIR"]) in output.parents


def test_no_argument(env: dict[str, str]) -> None:
    result = run([], env)
    assert result.returncode == 0
    assert_all_not_verifiable(assert_valid_output(output_from_stdout(result.stdout)), [])


def test_missing_story_file(env: dict[str, str]) -> None:
    result = run(["/nonexistent/story.json"], env)
    assert result.returncode == 0
    assert_all_not_verifiable(assert_valid_output(output_from_stdout(result.stdout)), [])


def test_malformed_story_file(env: dict[str, str], tmp_path: Path) -> None:
    story = tmp_path / "broken.json"
    story.write_bytes(b'{"sentences": [\x00\xff')
    result = run([str(story)], env)
    assert result.returncode == 0
    assert_valid_output(output_from_stdout(result.stdout))


def test_relative_story_path_from_another_directory(env: dict[str, str]) -> None:
    result = run(["minimal.json"], env, cwd=STORY.parent)
    assert result.returncode == 0
    assert_all_not_verifiable(assert_valid_output(output_from_stdout(result.stdout)), IDS)


def test_story_path_with_spaces_and_non_ascii_characters(
    env: dict[str, str], tmp_path: Path
) -> None:
    story = tmp_path / "Mü story (1).json"
    shutil.copyfile(STORY, story)
    result = run([str(story)], env)
    assert result.returncode == 0
    output = output_from_stdout(result.stdout)
    assert_all_not_verifiable(assert_valid_output(output), IDS)
    assert output.parent.parent.name.isascii()


def test_a_story_whose_name_starts_with_a_dash(env: dict[str, str], tmp_path: Path) -> None:
    shutil.copyfile(STORY, tmp_path / "-story.json")
    result = run(["-story.json"], env, cwd=tmp_path)
    assert result.returncode == 0
    assert_all_not_verifiable(assert_valid_output(output_from_stdout(result.stdout)), IDS)


def test_a_story_whose_name_contains_a_line_break_and_quotes(
    env: dict[str, str], tmp_path: Path
) -> None:
    story = tmp_path / 'my "odd"\nstory\'s.json'
    shutil.copyfile(STORY, story)
    result = run([str(story)], env)
    assert result.returncode == 0
    output = output_from_stdout(result.stdout)
    assert_all_not_verifiable(assert_valid_output(output), IDS)
    assert "\n" not in output.parent.parent.name


@pytest.mark.parametrize("argument", ["--help", "-h"])
def test_an_option_like_argument_still_gets_an_answer(env: dict[str, str], argument: str) -> None:
    result = run([argument], env)
    assert result.returncode == 0
    assert_all_not_verifiable(assert_valid_output(output_from_stdout(result.stdout)), [])
    assert "usage: ./run <story_path>" in result.stderr


def test_modules_in_the_callers_directory_cannot_shadow_the_standard_library(
    env: dict[str, str], tmp_path: Path
) -> None:
    """`python -m` would put the caller's directory first on the import path."""
    for name in ("json.py", "signal.py", "tempfile.py"):
        (tmp_path / name).write_text("raise RuntimeError('shadowed')\n", encoding="utf-8")
    env["PYTHONPATH"] = "."  # an inherited import path must not let them in either
    result = run([str(STORY)], env, cwd=tmp_path)
    assert result.returncode == 0
    assert_all_not_verifiable(assert_valid_output(output_from_stdout(result.stdout)), IDS)


def test_a_run_prints_little(env: dict[str, str]) -> None:
    """Output is bounded so that a harness that captures it without reading cannot block
    the run: a pipe holds at least 16 kilobytes."""
    result = run([str(STORY)], env)
    assert len(result.stdout.encode()) + len(result.stderr.encode()) < 4096


def test_the_default_output_location_is_out_in_the_repository(env: dict[str, str]) -> None:
    del env["REDFLAG_OUT_DIR"]
    result = run([str(STORY)], env)
    assert result.returncode == 0
    output = output_from_stdout(result.stdout)
    try:
        assert output.parent.parent == REPO_ROOT / "out" / "minimal"
        assert_valid_output(output)
    finally:
        # Leave the repository as it was: the run, its `latest` link, empty directories.
        shutil.rmtree(output.parent)
        latest = output.parent.parent / "latest"
        if latest.is_symlink() and not latest.exists():
            latest.unlink()
        for directory in (output.parent.parent, REPO_ROOT / "out"):
            if directory.is_dir() and not any(directory.iterdir()):
                directory.rmdir()


# --- The Python process fails --------------------------------------------------------------


def test_a_crash_after_the_placeholder_keeps_the_placeholder(env: dict[str, str]) -> None:
    env["REDFLAG_FAULTS"] = "exit=3"
    result = run([str(STORY)], env)
    assert result.returncode == 0
    runs = run_dirs(Path(env["REDFLAG_OUT_DIR"]))
    assert len(runs) == 1
    assert_all_not_verifiable(assert_valid_output(runs[0] / "output.json"), IDS)


def emergency_document() -> dict[str, object]:
    return placeholder_output(Story("minimal", (), (), None)).to_dict()


def test_no_usable_interpreter_gives_the_emergency_output(env: dict[str, str]) -> None:
    env["REDFLAG_PYTHON"] = "/nonexistent/python"
    result = run([str(STORY)], env)
    assert result.returncode == 0
    output = output_from_stdout(result.stdout)
    assert assert_valid_output(output) == emergency_document()
    assert "emergency" in result.stderr


def test_an_interpreter_that_dies_at_once_gives_the_emergency_output(
    env: dict[str, str], tmp_path: Path
) -> None:
    broken = tmp_path / "broken-python"
    broken.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
    broken.chmod(0o755)
    env["REDFLAG_PYTHON"] = str(broken)
    result = run([str(STORY)], env)
    assert result.returncode == 0
    assert assert_valid_output(output_from_stdout(result.stdout)) == emergency_document()


def test_an_interpreter_that_reports_success_without_writing_gives_the_emergency_output(
    env: dict[str, str], tmp_path: Path
) -> None:
    quiet = tmp_path / "quiet-python"
    quiet.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    quiet.chmod(0o755)
    env["REDFLAG_PYTHON"] = str(quiet)
    result = run([str(STORY)], env)
    assert result.returncode == 0
    assert assert_valid_output(output_from_stdout(result.stdout)) == emergency_document()


def test_an_unwritable_output_directory_still_gives_an_answer(
    env: dict[str, str], tmp_path: Path
) -> None:
    blocker = tmp_path / "blocker"
    blocker.write_text("x", encoding="utf-8")
    env["REDFLAG_OUT_DIR"] = str(blocker / "out")
    result = run([str(STORY)], env)
    assert result.returncode == 0
    output = output_from_stdout(result.stdout)
    try:
        assert_all_not_verifiable(assert_valid_output(output), IDS)
    finally:
        shutil.rmtree(output.parent, ignore_errors=True)  # the fallback directory


def test_nothing_writable_and_no_interpreter_still_exits_zero(
    env: dict[str, str], tmp_path: Path
) -> None:
    blocker = tmp_path / "blocker"
    blocker.write_text("x", encoding="utf-8")
    env["REDFLAG_OUT_DIR"] = str(blocker / "out")
    env["REDFLAG_PYTHON"] = "/nonexistent/python"
    env["TMPDIR"] = str(tmp_path)
    result = run([str(STORY)], env)
    assert result.returncode == 0
    output = output_from_stdout(result.stdout)
    assert tmp_path in output.parents
    assert assert_valid_output(output) == emergency_document()


# --- Signals and the deadline --------------------------------------------------------------


@pytest.mark.parametrize(
    ("signum", "whole_group"),
    [
        (signal.SIGTERM, False),
        (signal.SIGTERM, True),
        (signal.SIGINT, True),  # what Ctrl-C does
        (signal.SIGINT, False),
        (signal.SIGHUP, False),
        (signal.SIGQUIT, False),
        (signal.SIGQUIT, True),  # what Ctrl-\ does
    ],
)
def test_a_termination_signal_ends_the_run_cleanly(
    env: dict[str, str], signum: signal.Signals, whole_group: bool
) -> None:
    env["REDFLAG_FAULTS"] = "stall=60"
    process = start(env)
    try:
        output = wait_for_first_output(env)
        wait_for_story(output.parent)
        started = time.monotonic()
        if whole_group:
            os.killpg(process.pid, signum)
        else:
            os.kill(process.pid, signum)
        assert process.wait(timeout=20) == 0
        assert time.monotonic() - started < 10
    finally:
        stop(process)
    assert_all_not_verifiable(assert_valid_output(output), IDS)
    assert read_json(output.parent / "run_log.json")["status"].startswith("signal:")


def test_the_hard_deadline_ends_a_run_that_would_not_finish_in_time(env: dict[str, str]) -> None:
    env["REDFLAG_FAULTS"] = "stall=120"
    env["REDFLAG_HARD_DEADLINE_S"] = "1.0"
    started = time.monotonic()
    result = run([str(STORY)], env)
    assert result.returncode == 0
    assert time.monotonic() - started < 15
    runs = run_dirs(Path(env["REDFLAG_OUT_DIR"]))
    assert_all_not_verifiable(assert_valid_output(runs[0] / "output.json"), IDS)
    log = read_json(runs[0] / "run_log.json")
    assert log["status"] == "deadline"
    assert 1.0 <= log["runtime_s"] < 10


@pytest.fixture(scope="module")
def big_story(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A story whose output is about a megabyte, so that writing it takes real time."""
    path = tmp_path_factory.mktemp("stories") / "big.txt"
    path.write_text(
        "\n".join(f"S{n}: " + f"word{n} " * 700 for n in range(1, 201)), encoding="utf-8"
    )
    return path


@pytest.mark.parametrize("seed", range(20))
def test_a_kill_at_a_random_moment_leaves_a_valid_output(
    env: dict[str, str], big_story: Path, seed: int
) -> None:
    """SIGKILL cannot be caught, so the file itself has to be valid at every instant.

    The run keeps rewriting a large output file until it is killed. Checked by mutation
    on 2026-11-25: a writer that overwrites the file in chunks fails one or two of the
    twenty kills in every run of this test. A writer that overwrites it in a single
    system call cannot be caught by a kill; test_output.py's torn-file test catches that.
    """
    env["REDFLAG_FAULTS"] = "stall=60"
    delay = random.Random(seed).uniform(0.0, 0.25)
    process = start(env, big_story)
    try:
        output = wait_for_first_output(env)
        time.sleep(delay)
        os.killpg(process.pid, signal.SIGKILL)
        assert process.wait(timeout=20) == -signal.SIGKILL
    finally:
        stop(process)
    document = assert_valid_output(output)
    ids = [entry["sentence_id"] for entry in document["entries"]]
    assert ids in ([], [f"S{n}" for n in range(1, 201)])
    assert all(entry["judgement"] == "not_verifiable" for entry in document["entries"])


def test_killing_only_the_wrapper_lets_the_run_finish(env: dict[str, str]) -> None:
    env["REDFLAG_FAULTS"] = "stall=1"
    process = start(env)
    try:
        output = wait_for_first_output(env)
        os.kill(process.pid, signal.SIGKILL)
        process.wait(timeout=20)
        wait_for_status(output.parent, "completed")
    finally:
        stop(process)
    assert_all_not_verifiable(assert_valid_output(output), IDS)


# --- Nobody listens -----------------------------------------------------------------------


def broken_pipe() -> int:
    """The write end of a pipe whose read end is already closed."""
    read_end, write_end = os.pipe()
    os.close(read_end)
    return write_end


PYTHON_ENTRY = [str(REPO_ROOT / ".venv" / "bin" / "python"), "-m", "redflag"]


@pytest.mark.parametrize("command", [[str(RUN)], PYTHON_ENTRY], ids=["wrapper", "python"])
@pytest.mark.parametrize("stream", ["stdout", "stderr", "both"])
def test_a_reader_that_went_away_does_not_change_the_exit_code(
    env: dict[str, str], command: list[str], stream: str
) -> None:
    """`./run story | head -1` closes the pipe early. The run must still exit 0."""
    env["PYTHONPATH"] = f"{REPO_ROOT / 'src'}:{REPO_ROOT}"
    env["REDFLAG_ROOT"] = str(REPO_ROOT)
    pipes = {name: broken_pipe() for name in ("stdout", "stderr")}
    try:
        result = subprocess.run(
            [*command, str(STORY)],
            env=env,
            stdout=pipes["stdout"] if stream in ("stdout", "both") else subprocess.DEVNULL,
            stderr=pipes["stderr"] if stream in ("stderr", "both") else subprocess.DEVNULL,
            timeout=60,
            check=False,
        )
    finally:
        for descriptor in pipes.values():
            os.close(descriptor)
    assert result.returncode == 0
    runs = run_dirs(Path(env["REDFLAG_OUT_DIR"]))
    assert len(runs) == 1
    assert_all_not_verifiable(assert_valid_output(runs[0] / "output.json"), IDS)
    assert read_json(runs[0] / "run_log.json")["status"] == "completed"


@pytest.mark.parametrize("command", [[str(RUN)], PYTHON_ENTRY], ids=["wrapper", "python"])
def test_closed_standard_streams_do_not_change_the_exit_code(
    env: dict[str, str], command: list[str]
) -> None:
    env["PYTHONPATH"] = f"{REPO_ROOT / 'src'}:{REPO_ROOT}"
    env["REDFLAG_ROOT"] = str(REPO_ROOT)

    def close_streams() -> None:
        os.close(1)
        os.close(2)

    result = subprocess.run(
        [*command, str(STORY)], env=env, preexec_fn=close_streams, timeout=60, check=False
    )
    assert result.returncode == 0
    runs = run_dirs(Path(env["REDFLAG_OUT_DIR"]))
    assert_all_not_verifiable(assert_valid_output(runs[0] / "output.json"), IDS)


def test_the_emergency_path_survives_a_reader_that_went_away(env: dict[str, str]) -> None:
    env["REDFLAG_PYTHON"] = "/nonexistent/python"
    pipes = [broken_pipe(), broken_pipe()]
    try:
        result = subprocess.run(
            [str(RUN), str(STORY)],
            env=env,
            stdout=pipes[0],
            stderr=pipes[1],
            timeout=60,
            check=False,
        )
    finally:
        for descriptor in pipes:
            os.close(descriptor)
    assert result.returncode == 0
    runs = run_dirs(Path(env["REDFLAG_OUT_DIR"]))
    assert len(runs) == 1
    assert assert_valid_output(runs[0] / "output.json") == emergency_document()


def full_pipe() -> tuple[int, int]:
    """A pipe that is filled to the brim and that nobody reads."""
    read_end, write_end = os.pipe()
    os.set_blocking(write_end, False)
    with contextlib.suppress(BlockingIOError):
        while True:
            os.write(write_end, b"x" * 65536)
    with contextlib.suppress(BlockingIOError):
        while True:
            os.write(write_end, b"x")
    os.set_blocking(write_end, True)
    return read_end, write_end


@pytest.mark.parametrize("command", [[str(RUN)], PYTHON_ENTRY], ids=["wrapper", "python"])
def test_a_pipe_that_nobody_drains_cannot_keep_the_run_past_its_deadline(
    env: dict[str, str], command: list[str]
) -> None:
    """A harness that captures the output but never reads it: every write blocks for good."""
    env["PYTHONPATH"] = f"{REPO_ROOT / 'src'}:{REPO_ROOT}"
    env["REDFLAG_ROOT"] = str(REPO_ROOT)
    env["REDFLAG_FAULTS"] = "stall=120"
    env["REDFLAG_HARD_DEADLINE_S"] = "1.0"
    read_end, write_end = full_pipe()
    started = time.monotonic()
    try:
        result = subprocess.run(
            [*command, str(STORY)],
            env=env,
            stdout=write_end,
            stderr=write_end,
            timeout=60,
            check=False,
        )
    finally:
        os.close(read_end)
        os.close(write_end)
    assert result.returncode == 0
    assert time.monotonic() - started < 30
    runs = run_dirs(Path(env["REDFLAG_OUT_DIR"]))
    assert_all_not_verifiable(assert_valid_output(runs[0] / "output.json"), IDS)
    assert read_json(runs[0] / "run_log.json")["status"] == "deadline"


# --- The wrapper itself --------------------------------------------------------------------


def test_the_wrapper_is_executable_and_parses_as_posix_sh() -> None:
    assert os.access(RUN, os.X_OK)
    assert RUN.read_text(encoding="utf-8").startswith("#!/bin/sh\n")
    subprocess.run(["sh", "-n", str(RUN)], check=True)


@pytest.mark.skipif(shutil.which("dash") is None, reason="dash is not installed")
def test_the_wrapper_runs_under_dash(env: dict[str, str]) -> None:
    result = subprocess.run(
        ["dash", str(RUN), str(STORY)],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert_all_not_verifiable(assert_valid_output(output_from_stdout(result.stdout)), IDS)


def test_the_first_valid_output_appears_quickly(env: dict[str, str]) -> None:
    env["REDFLAG_FAULTS"] = "stall=60"
    started = time.monotonic()
    process = start(env)
    try:
        output = wait_for_first_output(env)
        elapsed = time.monotonic() - started
        assert_valid_output(output)
    finally:
        stop(process)
    assert elapsed < 5, f"first output after {elapsed:.2f}s"
