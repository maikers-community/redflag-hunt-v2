"""The hard deadline (brief 6.8) and the response to termination signals.

A watchdog thread ends the process with exit code 0 when the hard deadline passes or a
termination signal arrives. The output file is valid at every instant already
(``redflag.output``), so the watchdog only has to record why the run ended and leave.

Design notes:

* A signal handler runs in the main thread between two bytecodes, possibly while that
  thread holds a lock. ``request_shutdown`` therefore takes no lock: it stores a string,
  and the watchdog thread notices it at its next poll.
* Recording the reason gets a bounded amount of time. If it raises or hangs, the
  process still exits 0.

``RunClock`` holds the soft limits that come before it: no new research after 13
minutes, finalise at 15. Standard library only.
"""

from __future__ import annotations

import contextlib
import os
import threading
import time
from collections.abc import Callable

_THREAD_NAME = "redflag-watchdog"


def _exit_now(code: int) -> None:
    """End the process at once.

    Nothing is flushed here on purpose. Every line the run prints is flushed when it is
    written; flushing again could block for good on a pipe that nobody drains, or on
    the buffer lock of a thread that is stuck in such a write.
    """
    os._exit(code)


class Watchdog:
    def __init__(
        self,
        hard_deadline_s: float,
        on_fire: Callable[[str], object],
        *,
        exit_fn: Callable[[int], object] = _exit_now,
        exit_code: Callable[[], int] = lambda: 0,
        poll_s: float = 0.05,
        grace_s: float = 5.0,
        monotonic: Callable[[], float] = time.monotonic,
        wall: Callable[[], float] = time.time,
    ) -> None:
        """``on_fire(reason)`` records why the run ends; then ``exit_fn`` ends it.

        ``reason`` is ``"deadline"`` or whatever was passed to ``request_shutdown``.
        ``exit_code`` is asked at that moment; it is 0 unless the caller has to tell
        its parent process something (see ``redflag.cli``).
        """
        self._hard_deadline_s = hard_deadline_s
        self._on_fire = on_fire
        self._exit_fn = exit_fn
        self._exit_code = exit_code
        self._poll_s = poll_s
        self._grace_s = grace_s
        self._monotonic = monotonic
        self._wall = wall
        self._lock = threading.Lock()
        self._cancelled = False
        self._fired = False
        self._shutdown_reason: str | None = None
        self._thread = threading.Thread(target=self._watch, name=_THREAD_NAME, daemon=True)

    @property
    def fired(self) -> bool:
        return self._fired

    def start(self) -> None:
        self._thread.start()

    def request_shutdown(self, reason: str) -> None:
        """Ask for an orderly exit. Safe to call from a signal handler: takes no lock."""
        if self._shutdown_reason is None:
            self._shutdown_reason = reason

    def cancel(self) -> bool:
        """Stand the watchdog down after a normal finish.

        Returns ``False`` when it has already fired. The watchdog thread then owns the
        exit, and the caller must not finish the run a second time.
        """
        with self._lock:
            if self._fired:
                return False
            self._cancelled = True
            return True

    def wait_for_exit(self) -> None:
        """Block while the watchdog thread finishes and ends the process."""
        self._thread.join()

    def _watch(self) -> None:
        # Two clocks. The monotonic clock cannot be set back, but on a laptop it stands
        # still while the machine sleeps; the organiser's 20 minutes do not. Whichever
        # clock has seen more time pass counts.
        started_monotonic = self._monotonic()
        started_wall = self._wall()
        while True:
            with self._lock:
                if self._cancelled:
                    return
                elapsed = max(self._monotonic() - started_monotonic, self._wall() - started_wall)
                reason = self._shutdown_reason
                if reason is None and elapsed >= self._hard_deadline_s:
                    reason = "deadline"
                if reason is not None:
                    self._fired = True
                    break
            time.sleep(self._poll_s)
        # Recording why the run ends gets a bounded amount of time. Whatever happens to
        # it (it raises, it hangs, its thread cannot even be started), the exit follows.
        with contextlib.suppress(Exception):
            recorder = threading.Thread(
                target=self._record, args=(reason,), name=f"{_THREAD_NAME}-record", daemon=True
            )
            recorder.start()
            recorder.join(self._grace_s)
        code = 0
        with contextlib.suppress(Exception):
            code = self._exit_code()
        self._exit_fn(code)

    def _record(self, reason: str) -> None:
        # Whatever goes wrong while recording, the exit that follows must still happen.
        with contextlib.suppress(Exception):
            self._on_fire(reason)


class RunClock:
    """Where a run stands in its time (brief 6.8).

    Two soft limits come before the watchdog. After ``research_stop_s`` no new search,
    fetch or reading starts. After ``finalise_s`` the run stops waiting for work in
    progress and writes what it has. Like the watchdog, it counts on two clocks and
    believes the one that has seen more time pass.
    """

    def __init__(
        self,
        research_stop_s: float,
        finalise_s: float,
        *,
        monotonic: Callable[[], float] = time.monotonic,
        wall: Callable[[], float] = time.time,
    ) -> None:
        self.research_stop_s = research_stop_s
        self.finalise_s = finalise_s
        self._monotonic = monotonic
        self._wall = wall
        self._started_monotonic = monotonic()
        self._started_wall = wall()

    def elapsed(self) -> float:
        return max(self._monotonic() - self._started_monotonic, self._wall() - self._started_wall)

    def may_start_research(self) -> bool:
        return self.elapsed() < self.research_stop_s

    def must_finalise(self) -> bool:
        return self.elapsed() >= self.finalise_s

    def budget(self, at_most: float) -> float:
        """Seconds a step that starts now may take: ``at_most``, or what is left until the
        run finalises if that is less. Zero when the time is up."""
        return max(0.0, min(at_most, self.finalise_s - self.elapsed()))

    def pace(self) -> str:
        """The time used and the time for research, for a prompt that paces a model."""
        return f"elapsed {self.elapsed():.0f}s / {self.research_stop_s:.0f}s"
