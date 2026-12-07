"""The watchdog ends the process with exit code 0 at the hard deadline or on a signal,
after giving the run a bounded chance to record why (invariant I2)."""

from __future__ import annotations

import threading
import time

import pytest

from redflag.deadline import RunClock, Watchdog


class Recorder:
    """Stands in for the process exit and records what the watchdog did."""

    def __init__(self) -> None:
        self.reasons: list[str] = []
        self.exit_codes: list[int] = []
        self.exited = threading.Event()

    def on_fire(self, reason: str) -> None:
        self.reasons.append(reason)

    def exit(self, code: int) -> None:
        self.exit_codes.append(code)
        self.exited.set()


def make(recorder: Recorder, hard_deadline_s: float, **kwargs: object) -> Watchdog:
    return Watchdog(
        hard_deadline_s,
        on_fire=kwargs.pop("on_fire", recorder.on_fire),  # type: ignore[arg-type]
        exit_fn=recorder.exit,
        poll_s=0.002,
        **kwargs,  # type: ignore[arg-type]
    )


def test_fires_at_the_hard_deadline_and_exits_zero() -> None:
    recorder = Recorder()
    started = time.monotonic()
    make(recorder, 0.05).start()
    assert recorder.exited.wait(5)
    assert time.monotonic() - started >= 0.05
    assert recorder.reasons == ["deadline"]
    assert recorder.exit_codes == [0]


def test_time_that_passed_while_the_machine_slept_counts() -> None:
    """A laptop that sleeps stops the monotonic clock, but the 20 minutes keep running."""
    recorder = Recorder()
    wall = [1000.0]
    watchdog = make(recorder, 600, monotonic=lambda: 50.0, wall=lambda: wall[0])
    watchdog.start()
    time.sleep(0.05)
    assert recorder.reasons == []
    wall[0] += 601  # the lid was closed for ten minutes
    assert recorder.exited.wait(5)
    assert recorder.reasons == ["deadline"]


def test_a_wall_clock_set_back_does_not_extend_the_deadline() -> None:
    recorder = Recorder()
    monotonic = [0.0]
    watchdog = make(recorder, 600, monotonic=lambda: monotonic[0], wall=lambda: -5000.0)
    watchdog.start()
    monotonic[0] = 601
    assert recorder.exited.wait(5)
    assert recorder.reasons == ["deadline"]


def test_a_shutdown_request_fires_at_once_with_its_reason() -> None:
    recorder = Recorder()
    watchdog = make(recorder, 60)
    watchdog.start()
    started = time.monotonic()
    watchdog.request_shutdown("signal:SIGTERM")
    assert recorder.exited.wait(5)
    assert time.monotonic() - started < 2
    assert recorder.reasons == ["signal:SIGTERM"]
    assert recorder.exit_codes == [0]


def test_the_first_shutdown_reason_wins() -> None:
    recorder = Recorder()
    watchdog = make(recorder, 60)
    watchdog.request_shutdown("signal:SIGINT")
    watchdog.request_shutdown("signal:SIGTERM")
    watchdog.start()
    assert recorder.exited.wait(5)
    assert recorder.reasons == ["signal:SIGINT"]


def test_cancel_prevents_firing() -> None:
    recorder = Recorder()
    clock = [0.0]
    watchdog = make(recorder, 600, monotonic=lambda: clock[0], wall=lambda: clock[0])
    watchdog.start()
    assert watchdog.cancel() is True
    clock[0] = 10_000.0  # far beyond the deadline
    time.sleep(0.05)
    assert recorder.reasons == []
    assert recorder.exit_codes == []
    assert not watchdog.fired


def test_cancel_after_firing_reports_that_the_watchdog_owns_the_exit() -> None:
    recorder = Recorder()
    release = threading.Event()

    def slow_fire(reason: str) -> None:
        recorder.reasons.append(reason)
        release.wait(5)

    watchdog = make(recorder, 0.01, on_fire=slow_fire)
    watchdog.start()
    deadline = time.monotonic() + 5
    while not recorder.reasons and time.monotonic() < deadline:
        time.sleep(0.002)
    assert watchdog.fired
    assert watchdog.cancel() is False
    release.set()
    assert recorder.exited.wait(5)


def test_exits_zero_even_when_finalising_raises() -> None:
    recorder = Recorder()

    def broken(reason: str) -> None:
        raise RuntimeError("cannot finalise")

    make(recorder, 0.01, on_fire=broken).start()
    assert recorder.exited.wait(5)
    assert recorder.exit_codes == [0]


def test_exits_zero_even_when_finalising_hangs() -> None:
    recorder = Recorder()
    never = threading.Event()

    def hanging(reason: str) -> None:
        never.wait(30)

    started = time.monotonic()
    make(recorder, 0.01, on_fire=hanging, grace_s=0.05).start()
    assert recorder.exited.wait(5)
    assert time.monotonic() - started < 3
    assert recorder.exit_codes == [0]
    never.set()


def test_exits_zero_even_when_no_thread_can_be_started_for_recording(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recorder = Recorder()
    real_start = threading.Thread.start

    def start(thread: threading.Thread) -> None:
        if thread.name.endswith("-record"):
            raise RuntimeError("can't start new thread")
        real_start(thread)

    monkeypatch.setattr(threading.Thread, "start", start)
    make(recorder, 0.01).start()
    assert recorder.exited.wait(5)
    assert recorder.exit_codes == [0]


def test_wait_for_exit_returns_once_the_watchdog_has_ended_the_run() -> None:
    recorder = Recorder()
    watchdog = make(recorder, 0.01)
    watchdog.start()
    watchdog.wait_for_exit()
    assert recorder.exit_codes == [0]


def test_the_watchdog_thread_is_a_daemon() -> None:
    recorder = Recorder()
    watchdog = make(recorder, 60)
    watchdog.start()
    threads = [t for t in threading.enumerate() if t.name == "redflag-watchdog"]
    assert threads and all(t.daemon for t in threads)
    watchdog.cancel()


# --- The soft limits (brief 6.8) -------------------------------------------------------------


class TwoClocks:
    def __init__(self) -> None:
        self.monotonic_now = 50.0
        self.wall_now = 1_800_000_000.0

    def monotonic(self) -> float:
        return self.monotonic_now

    def wall(self) -> float:
        return self.wall_now

    def advance(self, seconds: float) -> None:
        self.monotonic_now += seconds
        self.wall_now += seconds


def run_clock(clocks: TwoClocks) -> RunClock:
    return RunClock(780.0, 900.0, monotonic=clocks.monotonic, wall=clocks.wall)


def test_research_may_start_until_the_thirteenth_minute() -> None:
    clocks = TwoClocks()
    clock = run_clock(clocks)
    assert clock.may_start_research()
    clocks.advance(779.9)
    assert clock.may_start_research()
    clocks.advance(0.1)
    assert not clock.may_start_research()
    assert not clock.must_finalise(), "work in progress may still finish"


def test_the_run_finalises_at_the_fifteenth_minute() -> None:
    clocks = TwoClocks()
    clock = run_clock(clocks)
    clocks.advance(899.9)
    assert not clock.must_finalise()
    clocks.advance(0.1)
    assert clock.must_finalise()
    assert not clock.may_start_research()


def test_a_step_gets_no_more_time_than_is_left_until_the_run_finalises() -> None:
    clocks = TwoClocks()
    clock = run_clock(clocks)
    assert clock.budget(60.0) == 60.0
    clocks.advance(870.0)
    assert clock.budget(60.0) == pytest.approx(30.0)
    clocks.advance(100.0)
    assert clock.budget(60.0) == 0.0


def test_time_the_machine_slept_counts_for_the_soft_limits_too() -> None:
    clocks = TwoClocks()
    clock = run_clock(clocks)
    clocks.wall_now += 800.0  # the laptop slept: only the wall clock moved
    assert clock.elapsed() == pytest.approx(800.0)
    assert not clock.may_start_research()


def test_a_wall_clock_set_back_does_not_give_time_back() -> None:
    clocks = TwoClocks()
    clock = run_clock(clocks)
    clocks.advance(800.0)
    clocks.wall_now -= 5000.0
    assert clock.elapsed() == pytest.approx(800.0)


def test_the_pace_line_for_prompts() -> None:
    clocks = TwoClocks()
    clock = run_clock(clocks)
    clocks.advance(340.4)
    assert clock.pace() == "elapsed 340s / 780s"
