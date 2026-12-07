"""`python -m redflag <story>` in-process: always an answer, whatever the input (I2)."""

from __future__ import annotations

import json
import os
import random
import shutil
import signal
import threading
import time
from pathlib import Path

import pytest

from redflag import cli
from redflag.config import load_settings
from redflag.evidence import Page
from redflag.kit import load_kit
from redflag.output import (
    Decision,
    Entry,
    Evidence,
    Judgement,
    Output,
    Verdict,
    placeholder_output,
)
from redflag.research import Candidate
from redflag.story import Sentence, Story
from tests.helpers import assert_all_not_verifiable, assert_valid_output, read_json, run_dirs

CANARY = "canary-secret-value-7f3a9c"


@pytest.fixture
def out_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, repo_root: Path) -> Path:
    """An isolated output directory and an environment free of run settings."""
    for name in ("REDFLAG_RUN_DIR", "REDFLAG_FAULTS", "REDFLAG_HARD_DEADLINE_S"):
        monkeypatch.delenv(name, raising=False)
    out = tmp_path / "out"
    monkeypatch.setenv("REDFLAG_ROOT", str(repo_root))
    monkeypatch.setenv("REDFLAG_OUT_DIR", str(out))
    return out


def only_run(out_dir: Path) -> Path:
    runs = run_dirs(out_dir)
    assert len(runs) == 1, runs
    return runs[0]


def test_fixture_story_gives_a_placeholder_for_every_sentence(
    out_dir: Path, fixtures: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main([str(fixtures / "stories" / "minimal.json")]) == 0
    run = only_run(out_dir)
    document = assert_valid_output(run / "output.json")
    assert_all_not_verifiable(document, ["S1", "S2", "S3"])
    assert document["story_id"] == "fixture-minimal"
    assert document["entries"][1]["claim"] == "The company serves more than 50,000 customers."

    log = read_json(run / "run_log.json")
    assert log["status"] == "completed"
    assert log["sentences"] == 3
    assert log["story_id"] == "fixture-minimal"
    assert log["runtime_s"] >= 0
    assert log["cost"]["total_eur"] == 0.0
    assert log["cited_pages"] == []
    assert log["kit"] == "shim"
    # The one warning there has to be: the suite runs every test with the offline switch,
    # and since 2026-11-26 a run says so instead of staying empty without a word.
    (warning,) = log["warnings"]
    assert warning.startswith("OFFLINE: REDFLAG_OFFLINE is set")

    stdout = capsys.readouterr().out
    assert f"output: {run / 'output.json'}" in stdout
    assert f"run_log: {run / 'run_log.json'}" in stdout


def test_every_sentence_has_its_entry_before_anything_slow_starts(
    out_dir: Path, fixtures: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Loading the kit imports third-party code. A signal or the deadline may arrive while
    that is still going on, so the story's placeholder has to be on disk before it."""
    seen: dict[str, list[str]] = {}
    real_load_kit = cli.load_kit

    def spying_load_kit(root: Path) -> object:
        document = read_json(only_run(out_dir) / "output.json")
        seen["entries"] = [entry["sentence_id"] for entry in document["entries"]]
        seen["sentences"] = [str(read_json(only_run(out_dir) / "run_log.json")["sentences"])]
        return real_load_kit(root)

    monkeypatch.setattr("redflag.cli.load_kit", spying_load_kit)
    assert cli.main([str(fixtures / "stories" / "minimal.json")]) == 0
    assert seen["entries"] == ["S1", "S2", "S3"]
    assert seen["sentences"] == ["3"]


def test_latest_points_at_the_newest_run(out_dir: Path, fixtures: Path) -> None:
    assert cli.main([str(fixtures / "stories" / "minimal.txt")]) == 0
    run = only_run(out_dir)
    latest = out_dir / "minimal" / "latest"
    assert latest.is_symlink()
    assert latest.resolve() == run.resolve()
    assert_valid_output(latest / "output.json")


def test_the_run_directory_can_be_fixed_from_outside(
    out_dir: Path, fixtures: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_dir = out_dir / "minimal" / "chosen-run"
    monkeypatch.setenv("REDFLAG_RUN_DIR", str(run_dir))
    assert cli.main([str(fixtures / "stories" / "minimal.json")]) == 0
    assert_all_not_verifiable(assert_valid_output(run_dir / "output.json"), ["S1", "S2", "S3"])


def test_no_argument_still_gives_a_valid_empty_answer(out_dir: Path) -> None:
    assert cli.main([]) == 0
    run = only_run(out_dir)
    assert_all_not_verifiable(assert_valid_output(run / "output.json"), [])
    log = read_json(run / "run_log.json")
    assert log["status"] == "completed"
    assert any("no story path" in w for w in log["warnings"])


def test_a_missing_file_still_gives_a_valid_empty_answer(out_dir: Path) -> None:
    assert cli.main(["/nonexistent/story.json"]) == 0
    run = only_run(out_dir)
    assert_all_not_verifiable(assert_valid_output(run / "output.json"), [])
    assert any("not a readable file" in w for w in read_json(run / "run_log.json")["warnings"])


@pytest.mark.parametrize(
    "content",
    [
        b"",
        b"\x00\xff\xfe\x80garbage\x9d",
        b'{"sentences": [',
        b"\xff" * 5000,
        b"[[[[[[[[[[1]]]]]]]]]]",
    ],
)
def test_malformed_files_still_give_a_valid_answer(
    out_dir: Path, tmp_path: Path, content: bytes
) -> None:
    story = tmp_path / "broken.json"
    story.write_bytes(content)
    assert cli.main([str(story)]) == 0
    assert_valid_output(only_run(out_dir) / "output.json")


def test_a_thirty_sentence_story_gets_thirty_entries(out_dir: Path, tmp_path: Path) -> None:
    story = tmp_path / "long.txt"
    story.write_text("\n".join(f"S{n}: Sentence {n}." for n in range(1, 31)), encoding="utf-8")
    assert cli.main([str(story)]) == 0
    document = assert_valid_output(only_run(out_dir) / "output.json")
    assert_all_not_verifiable(document, [f"S{n}" for n in range(1, 31)])


def test_extra_arguments_are_ignored_with_a_warning(out_dir: Path, fixtures: Path) -> None:
    assert cli.main([str(fixtures / "stories" / "minimal.json"), "extra", "--flag"]) == 0
    run = only_run(out_dir)
    assert_all_not_verifiable(assert_valid_output(run / "output.json"), ["S1", "S2", "S3"])
    assert any("extra" in w for w in read_json(run / "run_log.json")["warnings"])


@pytest.mark.parametrize("argument", ["--help", "-h", "--version", "-x"])
def test_an_option_like_argument_is_an_input_like_any_other(
    out_dir: Path, capsys: pytest.CaptureFixture[str], argument: str
) -> None:
    """Invariant I2 holds for any input: there is no argument that produces no output."""
    assert cli.main([argument]) == 0
    assert_all_not_verifiable(assert_valid_output(only_run(out_dir) / "output.json"), [])
    assert "usage: ./run <story_path>" in capsys.readouterr().err


def test_usage_is_shown_when_no_story_could_be_read(
    out_dir: Path, capsys: pytest.CaptureFixture[str], fixtures: Path
) -> None:
    assert cli.main([]) == 0
    assert "usage: ./run <story_path>" in capsys.readouterr().err
    assert cli.main([str(fixtures / "stories" / "minimal.json")]) == 0
    assert "usage: ./run" not in capsys.readouterr().err


@pytest.mark.parametrize("escaping", [SystemExit(3), KeyboardInterrupt(), GeneratorExit()])
def test_an_exception_that_is_not_an_error_still_ends_the_run_properly(
    out_dir: Path,
    fixtures: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    escaping: BaseException,
) -> None:
    """Code that calls sys.exit() inside the work must not leave the run log unfinished."""

    def leaving(*args: object, **kwargs: object) -> None:
        raise escaping

    monkeypatch.setattr("redflag.cli._work", leaving)
    assert cli.main([str(fixtures / "stories" / "minimal.json")]) == 0
    run = only_run(out_dir)
    assert_valid_output(run / "output.json")
    log = read_json(run / "run_log.json")
    assert log["status"] == "error"
    assert any(type(escaping).__name__ in w for w in log["warnings"])
    assert "output: " in capsys.readouterr().out


def test_a_run_directory_that_cannot_be_used_is_reported_by_the_exit_code(
    tmp_path: Path,
    fixtures: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The wrapper chose the run directory. If the output went elsewhere, it must know."""
    blocker = tmp_path / "blocker"
    blocker.write_text("x", encoding="utf-8")
    monkeypatch.setenv("REDFLAG_RUN_DIR", str(blocker / "run-1"))
    assert cli.main([str(fixtures / "stories" / "minimal.json")]) == cli.EXIT_OUTPUT_ELSEWHERE
    line = next(ln for ln in capsys.readouterr().out.splitlines() if ln.startswith("output: "))
    output = Path(line.removeprefix("output: "))
    try:
        assert_all_not_verifiable(assert_valid_output(output), ["S1", "S2", "S3"])
    finally:
        shutil.rmtree(output.parent, ignore_errors=True)


def test_nothing_is_printed_before_the_story_has_its_entries(
    out_dir: Path, fixtures: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A terminal or pipe that blocks must not keep the story from being read."""
    seen: list[int] = []
    real_say = cli._say

    def spying_say(text: str, stream: object = None) -> None:
        runs = run_dirs(out_dir)
        entries = read_json(runs[0] / "output.json")["entries"] if runs else []
        seen.append(len(entries))
        real_say(text, stream)  # type: ignore[arg-type]

    monkeypatch.setattr("redflag.cli._say", spying_say)
    monkeypatch.setenv("REDFLAG_HARD_DEADLINE_S", "not a number")  # a warning to print
    assert cli.main([str(fixtures / "stories" / "minimal.json")]) == 0
    assert seen
    assert all(count == 3 for count in seen)


def test_an_error_inside_the_run_degrades_to_the_placeholder(
    out_dir: Path, fixtures: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("REDFLAG_FAULTS", "raise")
    assert cli.main([str(fixtures / "stories" / "minimal.json")]) == 0
    run = only_run(out_dir)
    assert_all_not_verifiable(assert_valid_output(run / "output.json"), ["S1", "S2", "S3"])
    log = read_json(run / "run_log.json")
    assert log["status"] == "error"
    assert any("injected" in w for w in log["warnings"])
    assert any("FAULT INJECTION" in w for w in log["warnings"])


def test_an_unwritable_output_directory_falls_back_to_a_temporary_one(
    tmp_path: Path,
    fixtures: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    blocker = tmp_path / "not-a-directory"
    blocker.write_text("x", encoding="utf-8")
    monkeypatch.setenv("REDFLAG_OUT_DIR", str(blocker / "out"))
    monkeypatch.delenv("REDFLAG_RUN_DIR", raising=False)
    assert cli.main([str(fixtures / "stories" / "minimal.json")]) == 0
    line = next(ln for ln in capsys.readouterr().out.splitlines() if ln.startswith("output: "))
    output = Path(line.removeprefix("output: "))
    try:
        assert blocker not in output.parents
        assert_all_not_verifiable(assert_valid_output(output), ["S1", "S2", "S3"])
        log = read_json(output.parent / "run_log.json")
        assert any("fell back" in w for w in log["warnings"])
    finally:
        shutil.rmtree(output.parent, ignore_errors=True)  # the fallback directory


def test_a_missing_validator_does_not_cost_the_output(
    out_dir: Path, fixtures: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken_kit(root: Path) -> object:
        raise ImportError("No module named 'jsonschema'")

    monkeypatch.setattr("redflag.cli.load_kit", broken_kit)
    assert cli.main([str(fixtures / "stories" / "minimal.json")]) == 0
    run = only_run(out_dir)
    assert_all_not_verifiable(assert_valid_output(run / "output.json"), ["S1", "S2", "S3"])
    log = read_json(run / "run_log.json")
    assert log["status"] == "completed"
    assert any("without schema validation" in w for w in log["warnings"])


def test_with_the_kit_present_run_uses_the_stand_ins(
    tmp_path: Path, fixtures: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "root"
    (root / "vendor" / "kit").mkdir(parents=True)
    (root / "vendor" / "kit" / "README.md").write_text("kit", encoding="utf-8")
    monkeypatch.setenv("REDFLAG_ROOT", str(root))
    monkeypatch.delenv("REDFLAG_OUT_DIR", raising=False)
    monkeypatch.delenv("REDFLAG_RUN_DIR", raising=False)
    assert cli.main([str(fixtures / "stories" / "minimal.json")]) == 0
    run = only_run(root / "out")
    assert_valid_output(run / "output.json")
    log = read_json(run / "run_log.json")
    assert log["kit"] == "shim"
    # Since the kit arrived (D-110) its own pipeline is the entry point for it; `./run`
    # stays on the stand-ins and no longer sends anyone to an intake that has happened.
    assert not any("kit intake" in w for w in log["warnings"])


def test_signal_handlers_are_restored_after_the_run(out_dir: Path, fixtures: Path) -> None:
    before = {sig: signal.getsignal(sig) for sig in (signal.SIGTERM, signal.SIGINT)}
    assert cli.main([str(fixtures / "stories" / "minimal.json")]) == 0
    assert {sig: signal.getsignal(sig) for sig in before} == before


def test_no_environment_value_leaks_into_what_the_run_writes(
    out_dir: Path,
    fixtures: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    for name in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "BRAVE_API_KEY"):
        monkeypatch.setenv(name, CANARY)
    assert cli.main([str(fixtures / "stories" / "minimal.json")]) == 0
    captured = capsys.readouterr()
    assert CANARY not in captured.out + captured.err
    for path in only_run(out_dir).iterdir():
        assert CANARY not in path.read_text(encoding="utf-8"), path


def test_main_reports_failure_only_when_no_output_could_be_written(
    tmp_path: Path, fixtures: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The wrapper turns this into an emergency output; see tests/test_run_command.py."""
    blocker = tmp_path / "blocker"
    blocker.write_text("x", encoding="utf-8")
    monkeypatch.setenv("REDFLAG_OUT_DIR", str(blocker / "out"))
    monkeypatch.delenv("REDFLAG_RUN_DIR", raising=False)

    def no_temp_dir(*args: object, **kwargs: object) -> str:
        raise OSError("no space left on device")

    monkeypatch.setattr("redflag.cli.tempfile.mkdtemp", no_temp_dir)
    assert cli.main([str(fixtures / "stories" / "minimal.json")]) == cli.EXIT_NO_OUTPUT != 0


def test_a_run_directory_outside_the_output_directory_gets_no_latest_link(
    out_dir: Path, tmp_path: Path, fixtures: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    elsewhere = tmp_path / "elsewhere" / "run-1"
    monkeypatch.setenv("REDFLAG_RUN_DIR", str(elsewhere))
    assert cli.main([str(fixtures / "stories" / "minimal.json")]) == 0
    assert_valid_output(elsewhere / "output.json")
    assert not (elsewhere.parent / "latest").exists()


def test_an_existing_latest_directory_does_not_disturb_the_run(
    out_dir: Path, fixtures: Path
) -> None:
    in_the_way = out_dir / "minimal" / "latest"
    in_the_way.mkdir(parents=True)
    (in_the_way / "keep.txt").write_text("x", encoding="utf-8")
    assert cli.main([str(fixtures / "stories" / "minimal.txt")]) == 0
    assert_valid_output(only_run(out_dir) / "output.json")
    assert (in_the_way / "keep.txt").exists()
    assert not [p for p in (out_dir / "minimal").iterdir() if p.name.startswith(".latest")]


def test_settings_warnings_reach_the_run_log(
    out_dir: Path, fixtures: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("REDFLAG_HARD_DEADLINE_S", "soon")
    assert cli.main([str(fixtures / "stories" / "minimal.json")]) == 0
    warnings = read_json(only_run(out_dir) / "run_log.json")["warnings"]
    assert any("REDFLAG_HARD_DEADLINE_S" in w for w in warnings)


# --- RunSession ----------------------------------------------------------------------------


def session_in(tmp_path: Path) -> cli.RunSession:
    return cli.RunSession.open(load_settings({"REDFLAG_ROOT": str(tmp_path)}), "story.json")


def test_a_new_session_already_has_a_valid_output_and_a_log(tmp_path: Path) -> None:
    session = session_in(tmp_path)
    assert session.run_dir.parent == tmp_path / "out" / "story"
    assert_all_not_verifiable(assert_valid_output(session.output_path), [])
    assert read_json(session.log.path)["status"] == "running"


def test_a_refused_output_write_is_reported_not_raised(tmp_path: Path) -> None:
    session = session_in(tmp_path)
    session.output_path.unlink()
    session.output_path.mkdir()  # a file cannot be moved over a directory
    assert session.write(placeholder_output(Story("t", (), (), None))) is False
    assert any("could not replace" in w for w in session.log.to_dict()["warnings"])  # type: ignore[union-attr]


def test_only_the_first_finalise_counts(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    session = session_in(tmp_path)
    session.finalise("deadline")
    session.finalise("completed")
    assert read_json(session.log.path)["status"] == "deadline"
    assert capsys.readouterr().out.count("output: ") == 1


def test_a_refused_log_write_is_reported_not_raised(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    session = session_in(tmp_path)
    session.log.path.unlink()
    session.log.path.mkdir()
    session.finalise("completed")
    assert "could not write the run log" in capsys.readouterr().err


# --- Signals -------------------------------------------------------------------------------


class FakeWatchdog:
    def __init__(self) -> None:
        self.reasons: list[str] = []

    def request_shutdown(self, reason: str) -> None:
        self.reasons.append(reason)


def test_termination_signals_reach_the_watchdog_and_handlers_are_restored() -> None:
    watchdog = FakeWatchdog()
    before = signal.getsignal(signal.SIGTERM)
    with cli._signals_routed_to(watchdog):  # type: ignore[arg-type]
        os.kill(os.getpid(), signal.SIGTERM)
        for _ in range(200):  # the handler runs between two bytecodes of this thread
            if watchdog.reasons:
                break
            time.sleep(0.01)
    assert watchdog.reasons == ["signal:SIGTERM"]
    assert signal.getsignal(signal.SIGTERM) == before


def test_a_platform_without_sighup_is_fine(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delattr(signal, "SIGHUP")
    with cli._signals_routed_to(FakeWatchdog()):  # type: ignore[arg-type]
        pass


# --- Nobody listens ------------------------------------------------------------------------


def test_say_survives_a_stream_whose_reader_went_away() -> None:
    read_end, write_end = os.pipe()
    os.close(read_end)
    with os.fdopen(write_end, "w") as stream:
        cli._say("first line", stream)  # the pipe is broken: this must not raise
        cli._say("second line", stream)
        # The stream now leads to the null device, so that closing it cannot fail either.


def test_say_survives_a_closed_stream() -> None:
    read_end, write_end = os.pipe()
    os.close(read_end)
    stream = os.fdopen(write_end, "w")
    stream.close()
    cli._say("into the void", stream)


# --- The answer board: what a run has decided so far ------------------------------------------

PAGE_URL = "https://registry.example/acme"
PAGE_TEXT = (
    "Register of companies\n"
    "In the financial year 2025 the company employed 140 people on average and reported"
    " revenue of 12.4 million euros.\n"
    "Imprint"
)
BOARD_STORY = Story(
    "board",
    (
        Sentence("S1", "Acme employs 200 people."),
        Sentence("S2", "Acme sells in eleven countries."),
        Sentence("S3", "The team is proud."),
    ),
    (),
    None,
)


def candidate(url: str = PAGE_URL, text: str = PAGE_TEXT) -> Candidate:
    page = Page.of(url, text)
    quote = page.quote(2, 2)
    assert quote is not None
    return Candidate(Evidence(url, quote), page, url, "140", "140 people", "source", None)


def board_session(tmp_path: Path) -> cli.RunSession:
    session = session_in(tmp_path)
    session.use_kit(load_kit(tmp_path))
    session.adopt(BOARD_STORY)
    return session


def entries_on_disk(session: cli.RunSession) -> list[tuple[str, str]]:
    document = assert_valid_output(session.output_path)
    return [(entry["sentence_id"], entry["judgement"]) for entry in document["entries"]]


def test_the_output_gains_entries_while_the_run_works(tmp_path: Path) -> None:
    """Brief 6.8: each finished sentence replaces the file. A kill finds the best so far."""
    session = board_session(tmp_path)
    nothing = [("S1", "not_verifiable"), ("S2", "not_verifiable"), ("S3", "not_verifiable")]
    assert entries_on_disk(session) == nothing
    session.set_claims({"S1": "Target employs 200 people.", "S9": "not in the story"})
    assert entries_on_disk(session) == nothing
    assert read_json(session.output_path)["entries"][0]["claim"] == "Target employs 200 people."

    session.publish("S1", Judgement.CONTRADICTED, candidate())
    assert entries_on_disk(session) == [("S1", "contradicted"), *nothing[1:]]
    other = candidate("https://other.example/page")
    session.publish("S2", Judgement.SUPPORTED, other)
    assert entries_on_disk(session) == [("S1", "contradicted"), ("S2", "supported"), nothing[2]]

    document = read_json(session.output_path)
    assert document["entries"][0]["evidence"] == {
        "url": PAGE_URL,
        "quote": candidate().evidence.quote,
    }
    assert document["entries"][0]["claim"] == "Target employs 200 people."
    pages = read_json(session.log.path)["cited_pages"]
    assert [page["url"] for page in pages] == ["https://other.example/page", PAGE_URL]
    assert all(page["text"] == PAGE_TEXT for page in pages)


def test_nothing_is_published_after_the_run_has_ended(tmp_path: Path) -> None:
    """Work that finishes late must not change an answer that has been handed over."""
    session = board_session(tmp_path)
    session.publish("S1", Judgement.CONTRADICTED, candidate())
    session.finalise("completed")
    before = session.output_path.read_bytes()
    session.publish("S2", Judgement.SUPPORTED, candidate("https://other.example/page"))
    session.set_claims({"S3": "a late claim"})
    assert session.output_path.read_bytes() == before
    assert read_json(session.log.path)["status"] == "completed"
    assert len(read_json(session.log.path)["cited_pages"]) == 1


def test_a_sentence_that_is_not_in_the_story_cannot_be_published(tmp_path: Path) -> None:
    session = board_session(tmp_path)
    session.publish("S9", Judgement.CONTRADICTED, candidate())
    assert [judgement for _sid, judgement in entries_on_disk(session)] == ["not_verifiable"] * 3
    assert read_json(session.log.path)["cited_pages"] == []


def test_a_judgement_without_a_candidate_is_not_a_judgement(tmp_path: Path) -> None:
    session = board_session(tmp_path)
    session.publish("S1", Judgement.CONTRADICTED, None)
    assert entries_on_disk(session)[0] == ("S1", "not_verifiable")
    session.publish("S1", Judgement.CONTRADICTED, candidate())
    session.publish("S1", Judgement.NOT_VERIFIABLE, None)
    assert entries_on_disk(session)[0] == ("S1", "not_verifiable"), "a judgement can be taken back"


def test_the_session_lets_no_quote_out_whose_page_is_not_in_its_log(tmp_path: Path) -> None:
    """The last line of invariant I1, at the session: the log is what a quote is checked against."""
    session = board_session(tmp_path)
    unlogged = Output(
        "board",
        (Entry("S1", "c", Judgement.CONTRADICTED, candidate().evidence),),
        Verdict(Decision.NO, ()),
    )
    assert session.write(unlogged) is True
    assert entries_on_disk(session) == [("S1", "not_verifiable")]
    assert any("could not be confirmed" in w for w in session.log.warnings())

    session.log.cite(PAGE_URL, PAGE_URL, "sha256:x", "a page that does not contain the quote")
    assert session.write(unlogged) is True
    assert entries_on_disk(session) == [("S1", "not_verifiable")]

    session.log.cite(PAGE_URL, PAGE_URL, Page.of(PAGE_URL, PAGE_TEXT).sha256, PAGE_TEXT)
    assert session.write(unlogged) is True
    assert entries_on_disk(session) == [("S1", "contradicted")]


def test_without_a_matcher_no_quote_gets_out(tmp_path: Path) -> None:
    """Before the kit is loaded (or when it cannot be), the session has no check at all."""
    session = session_in(tmp_path)
    session.adopt(BOARD_STORY)
    session.publish("S1", Judgement.CONTRADICTED, candidate())
    assert entries_on_disk(session)[0] == ("S1", "not_verifiable")


def test_only_the_first_warnings_are_printed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A harness that captures the output without reading it must not fill up and block."""
    session = board_session(tmp_path)
    session.announce()
    for number in range(60):
        session.warn(f"warning number {number} " + "x" * 200)
    lines = capsys.readouterr().err.splitlines()
    printed = [line for line in lines if line.startswith("redflag: warning: ")]
    assert len(printed) == cli.MAX_PRINTED_WARNINGS
    assert lines[-1] == "redflag: further warnings are in the run log"
    assert lines.count(lines[-1]) == 1
    assert len(session.log.warnings()) == 60


def test_a_run_that_cost_something_is_added_to_the_ledger(tmp_path: Path) -> None:
    session = board_session(tmp_path)
    session.ledger_path = tmp_path / "evals" / "ledger.jsonl"
    session.log.call("model", "anthropic", 0.25, label="judge:S1:1", status="ok")
    session.finalise("completed")
    (line,) = session.ledger_path.read_text(encoding="utf-8").splitlines()
    entry = json.loads(line)
    assert entry["cost_usd"] == 0.25 and entry["by_provider"] == {"anthropic": 0.25}
    assert entry["story_id"] == "board" and entry["purpose"] == "run"


def test_a_run_that_cost_nothing_leaves_the_ledger_alone(tmp_path: Path) -> None:
    session = board_session(tmp_path)
    session.ledger_path = tmp_path / "evals" / "ledger.jsonl"
    session.finalise("completed")
    assert not session.ledger_path.exists()
    unwritable = board_session(tmp_path / "second")
    unwritable.ledger_path = tmp_path / "evals"  # a directory: the entry cannot be written
    (tmp_path / "evals").mkdir()
    unwritable.log.call("model", "anthropic", 0.25, status="ok")
    unwritable.finalise("completed")  # must not raise
    assert read_json(unwritable.log.path)["status"] == "completed"


def test_a_quote_is_not_published_when_its_page_cannot_be_logged(tmp_path: Path) -> None:
    """Found by review on 2026-11-26. If the log cannot be written (a full disk), the
    output must not name a page that no log on disk contains."""
    session = board_session(tmp_path)
    session.publish("S1", Judgement.CONTRADICTED, candidate())
    assert entries_on_disk(session)[0] == ("S1", "contradicted")
    session.log.path = tmp_path / "gone" / "run_log.json"  # from now on the log cannot be written
    session.publish("S2", Judgement.SUPPORTED, candidate("https://other.example/page"))
    assert entries_on_disk(session) == [
        ("S1", "contradicted"),
        ("S2", "not_verifiable"),
        ("S3", "not_verifiable"),
    ]
    assert any("S2" in w and "could not be logged" in w for w in session.log.warnings())


def test_a_claim_that_cannot_be_written_does_not_stop_the_answer_from_growing(
    tmp_path: Path,
) -> None:
    """Found by review on 2026-11-26. Half a surrogate pair in one claim made every later
    write fail: the file on disk stayed valid, but no judged entry ever reached it."""
    session = board_session(tmp_path)
    session.set_claims({"S1": "Target employs 200" + chr(0xD800) + " people.", "S2": "A claim."})
    session.publish("S2", Judgement.SUPPORTED, candidate())
    document = assert_valid_output(session.output_path)
    assert [entry["judgement"] for entry in document["entries"]] == [
        "not_verifiable",
        "supported",
        "not_verifiable",
    ]
    assert document["entries"][0]["claim"].startswith("Target employs 200")
    assert document["entries"][0]["claim"].endswith(" people.")


def test_at_no_instant_does_the_output_name_a_page_that_the_log_on_disk_lacks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Found by review on 2026-11-26. Four threads publish, as the workers of a run do,
    while two more keep writing the log, as the watchdog does when it finalises. Whoever
    reads the output and then the log must find the page of every quote: a run can be
    killed between any two instructions, and what is on disk then is what is handed in.

    Whoever writes the log dawdles for a random moment after taking its snapshot of it,
    so that the threads really overlap there. With a log write that takes its snapshot
    before its turn has come, this test failed in 10 of 10 runs (2026-11-26); the one
    interleaving that loses a page is shown without chance in test_runlog.py.
    """
    sentences = tuple(Sentence(f"S{n}", f"Sentence number {n}.") for n in range(1, 41))
    session = session_in(tmp_path)
    session.use_kit(load_kit(tmp_path))
    session.adopt(Story("many", sentences, (), None))
    dice = random.Random(20261126)
    snapshot = session.log.to_dict

    def dawdling_snapshot() -> dict[str, object]:
        document = snapshot()
        time.sleep(dice.uniform(0.0, 0.002))
        return document

    monkeypatch.setattr(session.log, "to_dict", dawdling_snapshot)
    done = threading.Event()

    def publish(numbers: range) -> None:
        for number in numbers:
            page = candidate(f"https://site{number}.example/page")
            session.publish(f"S{number}", Judgement.CONTRADICTED, page)

    def keep_writing_the_log() -> None:
        while not done.is_set():
            session._write_log()
            time.sleep(0.0005)  # without a pause the publishers would hardly get a turn

    publishers = [threading.Thread(target=publish, args=(range(n, 41, 4),)) for n in range(1, 5)]
    writers = [threading.Thread(target=keep_writing_the_log) for _ in range(2)]
    missing: list[list[str]] = []
    for thread in (*writers, *publishers):
        thread.start()
    try:
        while any(thread.is_alive() for thread in publishers):
            entries = read_json(session.output_path)["entries"]
            cited = {entry["evidence"]["url"] for entry in entries if entry["evidence"]}
            logged = {page["url"] for page in read_json(session.log.path)["cited_pages"]}
            if not cited <= logged:
                missing.append(sorted(cited - logged))
            time.sleep(0.0002)
    finally:
        done.set()
        for thread in (*writers, *publishers):
            thread.join()
    assert missing == []
    assert [judgement for _id, judgement in entries_on_disk(session)] == ["contradicted"] * 40
    assert len(read_json(session.log.path)["cited_pages"]) == 40
