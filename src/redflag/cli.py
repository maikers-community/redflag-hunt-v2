"""The one command: ``python -m redflag <story_path>``, started by the ``./run`` wrapper.

Invariant I2, "always an answer", is built in layers:

1. Before anything else a run directory is created and a valid placeholder output is
   written. The story is read next, so that every sentence has its entry
   (``not_verifiable``, which scores 0) within milliseconds. From then on the file is
   only ever replaced atomically.
2. A watchdog thread ends the process at the hard deadline or on a termination signal.
   It is started before anything is printed, because a write to a terminal or pipe
   can block.
3. Whatever the work raises degrades the answer to the best output so far. It never
   fails the run.
4. ``main`` returns 0 when the output is where the caller asked for it. The other
   exit codes tell the ``./run`` wrapper what to do; the wrapper itself always exits 0.

There is no argument that produces no output: ``--help`` is a story path like any other,
it just names no file.

The work: read the story, write the placeholder for its sentences, then run the
pipeline (``redflag.pipeline``) if a model provider is available. Every sentence the
pipeline finishes replaces the output file at once.
"""

from __future__ import annotations

import contextlib
import os
import signal
import sys
import tempfile
import threading
from collections.abc import Iterator, Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from types import FrameType
from typing import Any, TextIO

from redflag import ledger, report
from redflag.assemble import assemble
from redflag.config import Settings, load_settings
from redflag.deadline import RunClock, Watchdog
from redflag.evidence import EvidenceGate
from redflag.faults import apply_faults
from redflag.interfaces import Kit
from redflag.kit import load_kit
from redflag.output import (
    Decision,
    Entry,
    Evidence,
    Judgement,
    Output,
    OutputWriter,
    Verdict,
    placeholder_output,
    without_keys,
)
from redflag.pipeline import run_pipeline
from redflag.research import Candidate
from redflag.runlog import RunLog
from redflag.story import Story, clean_text, load_story, story_id_from_name
from redflag.trace import Trace
from redflag.verdict import Basis, conclude

#: No output file could be written anywhere. The wrapper writes the emergency output.
EXIT_NO_OUTPUT = 3
#: The directory the wrapper chose could not be used. A valid output exists elsewhere,
#: and its path was printed. The wrapper must not add an emergency output.
EXIT_OUTPUT_ELSEWHERE = 4
#: Warnings are printed as they come, but only this many. A harness that captures the
#: output of a run without reading it must not be able to block the run with a full pipe.
MAX_PRINTED_WARNINGS = 12

USAGE = """usage: ./run <story_path>

Reads a pitch-style company story and writes, for every sentence ID, a judgement with
evidence, plus a verdict. Outputs go to out/<story>/<run>/ (output.json, run_log.json);
out/<story>/latest points at the newest run. The command always exits 0 and always
leaves a schema-valid output.json.
"""


def main(argv: Sequence[str] | None = None) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)
    opened: list[RunSession] = []
    try:
        _run(arguments, opened)
    except BaseException as exc:  # noqa: BLE001 - nothing may escape the one command (I2)
        _say(f"redflag: fatal: {type(exc).__name__}: {exc}", sys.stderr)
    return opened[0].exit_code() if opened else EXIT_NO_OUTPUT


class RunSession:
    """One run: its directory, its output file and its log."""

    def __init__(self, run_dir: Path, run_id: str, story_path: str | None) -> None:
        self.run_dir = run_dir
        self.output_path = run_dir / "output.json"
        self.log = RunLog(path=run_dir / "run_log.json", run_id=run_id, story_path=story_path)
        self.trace = Trace(run_dir / "trace.jsonl", self.log.runtime_s)
        #: True when the caller named a run directory that could not be used.
        self.elsewhere = False
        #: Where a finished run adds its cost. ``None``: nowhere.
        self.ledger_path: Path | None = None
        self._writer = OutputWriter(self.output_path, None, self.warn)
        self._gate: EvidenceGate | None = None
        self._finalise_lock = threading.Lock()
        self._finalised = False
        self._announced = False
        self._printed_warnings = 0
        # The answer as it stands: the story, the claim of each sentence, and the
        # entries that have been judged. Guarded by ``_board``.
        self._board = threading.RLock()
        self._story = Story(story_id_from_name(story_path or "story"), (), (), None)
        self._claims: dict[str, str] = {}
        self._judged: dict[str, Entry] = {}
        #: What each judgement rests on, for the findings of the verdict.
        self._basis: dict[str, Basis] = {}

    @classmethod
    def open(cls, settings: Settings, story_path: str | None) -> RunSession:
        """Create the run directory and write a valid, empty placeholder at once.

        Falls back to a temporary directory when the wanted one cannot be used. Raises
        ``OSError`` only when that fails too. Prints nothing: see ``announce``.
        """
        stem = story_id_from_name(story_path or "story")
        run_id = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ") + f"-{os.getpid()}"
        wanted = settings.run_dir or settings.out_dir / stem / run_id
        try:
            session = cls._create(wanted, run_id, story_path, stem)
        except OSError as exc:
            fallback = Path(tempfile.mkdtemp(prefix="redflag-"))
            session = cls._create(fallback, run_id, story_path, stem)
            session.elsewhere = settings.run_dir is not None
            session.warn(f"could not use {wanted} ({exc}); fell back to {fallback}")
        else:
            if settings.out_dir in wanted.parents:
                _point_latest_at(wanted)
        return session

    @classmethod
    def _create(cls, run_dir: Path, run_id: str, story_path: str | None, stem: str) -> RunSession:
        run_dir.mkdir(parents=True, exist_ok=True)
        session = cls(run_dir, run_id, story_path)
        # Not validated: the schema package is not imported yet, so that this first file
        # exists as early as possible. The model types make it valid against the
        # stand-in schema by construction (tests/test_output.py proves that for every
        # output the types can build); kit intake repeats the proof for the kit's schema.
        session._writer.write(placeholder_output(Story(stem, (), (), None)))
        session.log.write()
        return session

    def exit_code(self) -> int:
        return EXIT_OUTPUT_ELSEWHERE if self.elsewhere else 0

    def warn(self, message: str) -> None:
        """Record a warning. It is printed at once, or by ``announce`` if that is still due."""
        self.log.warn(message)
        if self._announced:
            self._print_warning(message)

    def _print_warning(self, message: str) -> None:
        self._printed_warnings += 1
        if self._printed_warnings <= MAX_PRINTED_WARNINGS:
            _say(f"redflag: warning: {message}", sys.stderr)
        elif self._printed_warnings == MAX_PRINTED_WARNINGS + 1:
            _say("redflag: further warnings are in the run log", sys.stderr)

    def announce(self) -> None:
        """Say where the run writes and print the warnings so far. Only the first call counts.

        Called once the story has its entries on disk. Until then nothing is printed,
        because a write to a terminal or a pipe can block.
        """
        if self._announced:
            return
        self._announced = True
        _say(f"redflag: run directory {self.run_dir}", sys.stderr)
        for message in self.log.warnings():
            self._print_warning(message)

    def use_kit(self, kit: Kit) -> None:
        """From now on, validate every output against the kit's schema, and let no quote
        into the output that the kit's matcher does not find on the logged text of its
        page (invariant I1)."""
        self._gate = EvidenceGate(kit.matcher)
        self._writer = OutputWriter(self.output_path, kit.schema, self.warn, self._confirm)

    def _confirm(self, evidence: Evidence) -> bool:
        text = self.log.page_text(evidence.url)
        if text is None or self._gate is None:
            return False
        return self._gate.admit(evidence.url, evidence.quote, text).evidence is not None

    def adopt(self, story: Story) -> None:
        """Replace the placeholder with one entry per sentence, then record the story."""
        with self._board:
            self._story = story
            self._claims = {sentence.id: sentence.text for sentence in story.sentences}
            self._judged = {}
            self._basis = {}
            self.rewrite()
        self.log.story_id = story.story_id
        self.log.sentences = len(story.sentences)
        for warning in story.warnings:
            self.warn(warning)
        self._write_log()

    def answer(self) -> Output:
        """The answer as it stands: judged entries where there are any, placeholders else."""
        with self._board:
            entries = tuple(
                self._judged.get(sentence.id)
                or Entry(sentence.id, self._claims[sentence.id], Judgement.NOT_VERIFIABLE, None)
                for sentence in self._story.sentences
            )
            # Stage S9: a rule over these entries and nothing else (brief 6.7).
            texts = {sentence.id: sentence.text for sentence in self._story.sentences}
            return Output(
                story_id=self._story.story_id,
                entries=entries,
                verdict=self._verdict(texts, entries),
            )

    def _verdict(self, texts: Mapping[str, str], entries: Sequence[Entry]) -> Verdict:
        """The verdict for ``entries``. Whatever goes wrong here costs the findings,
        never an entry: every later write of the output passes through this."""
        try:
            return conclude(texts, entries, self._basis)
        except Exception as error:  # noqa: BLE001 - invariant I2
            self.warn(f"no verdict could be given: {type(error).__name__}: {error}")
            return Verdict(decision=Decision.NO, findings=())

    def rewrite(self) -> bool:
        """Write the answer as it stands."""
        with self._board:
            return self.write(self.answer())

    def set_claims(self, claims: Mapping[str, str]) -> None:
        """Replace the claim text of the sentences named in ``claims``."""
        with self._board:
            if self._finalised:
                return
            for sentence_id, claim in claims.items():
                if sentence_id in self._claims and sentence_id not in self._judged:
                    # Cleaned here as well, whoever wrote it: one character that cannot
                    # be encoded would make every later write of the output fail.
                    self._claims[sentence_id] = clean_text(claim) or self._claims[sentence_id]
            self.rewrite()

    def publish(
        self,
        sentence_id: str,
        judgement: Judgement,
        candidate: Candidate | None,
        basis: Basis | None = None,
    ) -> None:
        """Publish the entry for one sentence. Ignored once the run has ended.

        The text of the cited page goes into the log, and the log onto the disk, before
        the output names the page: a run that is killed between the two steps leaves a
        page too many in its log, never a quote without its page.
        """
        with self._board:
            if self._finalised or sentence_id not in self._claims:
                return
            evidence = candidate.evidence if candidate is not None else None
            if judgement is Judgement.NOT_VERIFIABLE or candidate is None or evidence is None:
                self._judged.pop(sentence_id, None)
                self._basis.pop(sentence_id, None)
            else:
                page = candidate.page
                self.log.cite(
                    evidence.url, candidate.final_url, page.sha256, page.text, candidate.published
                )
                if self._write_log():
                    self._judged[sentence_id] = Entry(
                        sentence_id, self._claims[sentence_id], judgement, evidence
                    )
                    self._basis[sentence_id] = basis or Basis()
                else:
                    # No log on disk holds the page, so the output must not name it.
                    self.warn(f"{sentence_id} stays not_verifiable: its page could not be logged")
            self.rewrite()

    def write(self, output: Output) -> bool:
        """Replace the output file if ``output`` is valid. Never raises."""
        try:
            return self._writer.write(output)
        except OSError as exc:
            self.warn(f"could not replace the output file: {exc}")
            return False

    def finalise(self, status: str) -> None:
        """Record how the run ended and say where its files are. Only the first call counts.

        Called from the main thread on a normal finish and from the watchdog thread at
        the deadline or on a signal. The log is written before anything is printed.
        """
        with self._finalise_lock:
            if self._finalised:
                return
            self._finalised = True
        self.trace.close()
        self.log.status = status
        self._write_log()
        if self.ledger_path is not None:
            # What the run cost goes into the ledger. Failing to note it changes nothing.
            with contextlib.suppress(Exception):
                ledger.add_run(self.ledger_path, self.log.to_dict())
        self.announce()
        _say(f"output: {self.output_path}")
        _say(f"run_log: {self.log.path}")
        # Stage S10: the analyst report, from the files just written. It is for a reader,
        # not for the score: failing to build it changes nothing about the run.
        with contextlib.suppress(Exception):
            texts = {sentence.id: sentence.text for sentence in self._story.sentences}
            _say(f"report: {report.build(self.output_path.parent, sentences=texts)}")

    def _write_log(self) -> bool:
        """Write the log. Returns whether it is on disk now."""
        try:
            self.log.write()
        except OSError as exc:
            _say(f"redflag: warning: could not write the run log: {exc}", sys.stderr)
            return False
        return True


def _run(arguments: list[str], opened: list[RunSession]) -> None:
    story_path = arguments[0] if arguments else None
    settings = load_settings()
    session = RunSession.open(settings, story_path)
    opened.append(session)
    for warning in settings.warnings:
        session.warn(warning)
    if len(arguments) > 1:
        session.warn(f"ignored extra arguments: {' '.join(arguments[1:])}")

    session.ledger_path = settings.root / ledger.LEDGER
    clock = RunClock(settings.research_stop_s, settings.finalise_s)
    watchdog = Watchdog(settings.hard_deadline_s, session.finalise, exit_code=session.exit_code)
    with _signals_routed_to(watchdog):
        watchdog.start()
        try:
            _work(session, settings, story_path, clock)
            status = "completed"
        except BaseException as exc:  # noqa: BLE001 - see below
            # Also SystemExit and the like: code that leaves instead of failing must not
            # leave the run unfinished. A failing stage degrades the answer, never the run.
            session.warn(f"the run failed with {type(exc).__name__}: {exc}")
            status = "error"
        # Finalise while the watchdog is still armed: the last lines are printed here,
        # and a terminal or pipe that nobody drains would block them for good.
        session.finalise(status)
        if not watchdog.cancel():
            # The deadline or a signal got there first: the watchdog thread has recorded
            # that and ends the process. Nothing more may happen on this thread.
            watchdog.wait_for_exit()


def _work(session: RunSession, settings: Settings, story_path: str | None, clock: RunClock) -> None:
    # The story first. Reading it needs only the standard library and takes
    # milliseconds, so every sentence has its entry on disk before anything slow or
    # fragile starts, and before the first line is printed. A signal or the deadline
    # that arrives during the rest of the start-up then still finds one entry per
    # sentence.
    story = load_story(story_path)
    session.adopt(story)
    session.announce()
    if not _is_file(story_path):
        _say(USAGE.rstrip("\n"), sys.stderr)

    kit: Kit | None = None
    try:
        kit = load_kit(settings.root)
    except Exception as exc:  # noqa: BLE001 - for example a missing package; see the message
        session.warn(
            f"could not load the kit interfaces ({type(exc).__name__}: {exc}); "
            "the output is written without schema validation"
        )
    else:
        session.use_kit(kit)
        session.log.kit = kit.source
        for warning in kit.warnings:
            session.warn(warning)
        # The same answer once more, this time checked against the schema.
        session.rewrite()

    if settings.faults.active:
        session.log.faults = repr(settings.faults)
        session.warn(f"FAULT INJECTION ACTIVE ({settings.faults!r}); this is not a real run")

    if kit is not None and story.sentences:
        assembly = assemble(settings, kit, log=session.log, trace=session.trace, clock=clock)
        session.log.providers.update(assembly.providers)
        for note in assembly.notes:
            session.warn(note)
    # On disk before the work begins: what the run was told and what it chose. A run
    # that is ended from outside while it works, or while it writes its last log, then
    # still leaves a log that says so (found in CI on 4 December).
    session._write_log()
    if kit is not None and story.sentences and assembly.tools is not None:
        run_pipeline(story, assembly.tools, session)

    if settings.faults.active:
        apply_faults(settings.faults, tick=session.rewrite)


def _is_file(path: str | None) -> bool:
    if not path:
        return False
    try:
        return Path(path).is_file()
    except (OSError, ValueError):
        return False


@contextlib.contextmanager
def _signals_routed_to(watchdog: Watchdog) -> Iterator[None]:
    """While active, SIGTERM, SIGINT, SIGHUP and SIGQUIT ask the watchdog for an orderly exit."""

    def handler(signum: int, _frame: FrameType | None) -> None:
        watchdog.request_shutdown(f"signal:{signal.Signals(signum).name}")

    previous: dict[int, Any] = {}
    for name in ("SIGTERM", "SIGINT", "SIGHUP", "SIGQUIT"):
        signum = getattr(signal, name, None)
        if signum is None:
            continue
        # ValueError: not the main thread. OSError: the platform refuses this signal.
        with contextlib.suppress(ValueError, OSError):
            previous[signum] = signal.signal(signum, handler)
    try:
        yield
    finally:
        for signum, old in previous.items():
            with contextlib.suppress(ValueError, OSError, TypeError):
                signal.signal(signum, old)


def _point_latest_at(run_dir: Path) -> None:
    """Make ``<story>/latest`` a symlink to this run. A convenience: failure is harmless."""
    link = run_dir.parent / "latest"
    temporary = run_dir.parent / f".latest.{os.getpid()}"
    try:
        temporary.symlink_to(run_dir.name)
        temporary.replace(link)
    except OSError:
        with contextlib.suppress(OSError):
            temporary.unlink()


def _say(text: str, stream: TextIO | None = None) -> None:
    """Write one line. A closed or broken stream must not disturb the run."""
    target = sys.stdout if stream is None else stream
    try:
        target.write(without_keys(text) + "\n")
        target.flush()
    except Exception:  # noqa: BLE001 - nobody is listening; that is not a reason to fail
        _silence(target)


def _silence(stream: TextIO) -> None:
    """Point a stream that nobody reads at the null device.

    Without this, the text that could not be written stays in the stream's buffer, the
    interpreter fails to flush it at exit, and the process ends with exit code 120.
    """
    with contextlib.suppress(Exception):
        null = os.open(os.devnull, os.O_WRONLY)
        try:
            os.dup2(null, stream.fileno())
        finally:
            os.close(null)
