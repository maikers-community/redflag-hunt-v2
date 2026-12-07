"""Failure injection is inert unless asked for, and does exactly what the spec says."""

from __future__ import annotations

import dataclasses
import json

import pytest

from redflag.faults import (
    INJECTION_SETS,
    INJECTIONS,
    NOTICES,
    FaultPlan,
    Faulty,
    TimingOutFetch,
    apply_faults,
    injected,
    parse_faults,
    stuck,
)
from redflag.interfaces import FetchedPage, SearchError, SearchResult


def test_an_empty_spec_is_inactive() -> None:
    plan, problems = parse_faults("")
    assert plan == FaultPlan()
    assert not plan.active
    assert problems == ()


@pytest.mark.parametrize(
    ("spec", "expected"),
    [
        ("stall=1.5", FaultPlan(stall_s=1.5)),
        ("raise", FaultPlan(raise_error=True)),
        ("exit=3", FaultPlan(exit_code=3)),
        ("slow=0.05", FaultPlan(slow_s=0.05)),
        ("slow=0.2,stall=1", FaultPlan(stall_s=1.0, slow_s=0.2)),
        (" stall=2 , raise ,exit=7 ", FaultPlan(stall_s=2.0, raise_error=True, exit_code=7)),
    ],
)
def test_parsing(spec: str, expected: FaultPlan) -> None:
    plan, problems = parse_faults(spec)
    assert plan == expected
    assert plan.active
    assert problems == ()


@pytest.mark.parametrize("spec", ["bogus", "stall=abc", "stall=-1", "exit=x", "exit=999", "stall"])
def test_unusable_tokens_are_reported_and_ignored(spec: str) -> None:
    plan, problems = parse_faults(spec)
    assert plan == FaultPlan()
    assert len(problems) == 1
    assert spec.split("=")[0] in problems[0]


class FakeTime:
    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def clock(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def test_stall_ticks_until_the_time_is_up() -> None:
    time = FakeTime()
    ticks: list[int] = []
    apply_faults(
        FaultPlan(stall_s=0.05),
        tick=lambda: ticks.append(1),
        sleep=time.sleep,
        clock=time.clock,
    )
    assert time.now >= 0.05
    assert len(ticks) == len(time.sleeps) >= 5


def test_raise_raises_after_the_stall() -> None:
    time = FakeTime()
    with pytest.raises(RuntimeError, match="injected"):
        apply_faults(
            FaultPlan(stall_s=0.01, raise_error=True),
            tick=lambda: None,
            sleep=time.sleep,
            clock=time.clock,
        )
    assert time.now >= 0.01


def test_exit_calls_the_hard_exit_with_the_code() -> None:
    codes: list[int] = []
    apply_faults(FaultPlan(exit_code=3), tick=lambda: None, hard_exit=codes.append)
    assert codes == [3]


def test_an_inactive_plan_does_nothing() -> None:
    ticks: list[int] = []
    apply_faults(FaultPlan(), tick=lambda: ticks.append(1))
    assert ticks == []


def test_slow_answers_make_a_plan_active_but_are_applied_by_the_replay() -> None:
    plan, problems = parse_faults("slow=0.1")
    assert problems == ()
    assert plan.active
    ticks: list[int] = []
    apply_faults(plan, tick=lambda: ticks.append(1), sleep=lambda _s: ticks.append(2))
    assert ticks == [], "nothing stalls here: the replay reads the delay itself"


def test_slow_needs_a_positive_number() -> None:
    for spec in ("slow", "slow=0", "slow=-1", "slow=fast"):
        plan, problems = parse_faults(spec)
        assert plan == FaultPlan()
        assert len(problems) == 1


# --- Fetches that time out ---------------------------------------------------------------------


def test_a_fetch_timeout_is_a_fault_of_its_own() -> None:
    plan, problems = parse_faults("fetch_timeout=2.5")
    assert problems == ()
    assert plan.fetch_timeout_s == 2.5
    assert plan.active
    assert plan == FaultPlan(fetch_timeout_s=2.5)


@pytest.mark.parametrize("spec", ["fetch_timeout=0", "fetch_timeout=-1", "fetch_timeout=soon"])
def test_a_fetch_timeout_needs_a_positive_number(spec: str) -> None:
    plan, problems = parse_faults(spec)
    assert plan == FaultPlan()
    assert len(problems) == 1 and "fetch_timeout" in problems[0]


def test_a_fetch_that_times_out_waits_and_then_fails_like_a_timeout() -> None:
    """What a run sees of a server that never answers: the wait, then a failed page."""
    waited: list[float] = []
    fetch = TimingOutFetch(20.0, sleep=waited.append)
    page = fetch.fetch("https://slow.example/report")
    assert waited == [20.0]
    assert (page.ok, page.text, page.url, page.final_url) == (
        False,
        "",
        "https://slow.example/report",
        "https://slow.example/report",
    )
    assert page.error is not None and page.error.startswith("timeout")
    assert "injected" in page.error, "an injected failure never passes for a real one"


# --- Failures of the providers (feature F-119) -----------------------------------------------


class _Ports:
    """A provider, a search and a fetch helper that always answer."""

    name = "ports"

    def spec(self, role: object) -> str:
        return f"spec of {role}"

    def complete(self, request: object, user: str, timeout_s: float) -> _Answer:
        return _Answer("an answer")

    def search(self, query: str, *, max_results: int = 10) -> list[SearchResult]:
        return [SearchResult("https://example.org/a", "A", "", 1)]

    def fetch(self, url: str) -> FetchedPage:
        return FetchedPage(url, url, ok=True, text="The page.")


@dataclasses.dataclass(frozen=True)
class _Answer:
    text: str


class _Failed(Exception):
    def __init__(self, kind: str, detail: str, **more: object) -> None:
        super().__init__(detail)
        self.kind, self.more = kind, more


def faulty(spec: str, now: list[float] | None = None) -> tuple[Faulty, list[float]]:
    plan, problems = parse_faults(spec)
    assert problems == () and plan.active and plan.providers
    waited: list[float] = []
    ports = _Ports()
    time = now if now is not None else [0.0]
    made = Faulty(
        plan,
        provider=ports,
        search=ports,
        fetch=ports,
        failed=_Failed,
        clock=lambda: time[0],
        sleep=waited.append,
    )
    return made, waited


@pytest.mark.parametrize(
    ("spec", "expected"),
    [
        ("search_down", FaultPlan(search_down=True)),
        ("fetch_half=0.3", FaultPlan(fetch_half_s=0.3)),
        ("rate_limit=3", FaultPlan(rate_limit_calls=3)),
        ("malformed", FaultPlan(malformed=True)),
        ("big_page=8", FaultPlan(big_page_mb=8.0)),
        ("network_loss=1.5", FaultPlan(network_loss_s=1.5)),
    ],
)
def test_parsing_the_failures_of_providers(spec: str, expected: FaultPlan) -> None:
    assert parse_faults(spec) == (expected, ())


@pytest.mark.parametrize("spec", ["rate_limit=0", "rate_limit=x", "search_down=1", "big_page=-1"])
def test_unusable_provider_failures_are_reported(spec: str) -> None:
    plan, problems = parse_faults(spec)
    assert plan == FaultPlan() and len(problems) == 1


def test_a_plan_without_provider_failures_leaves_the_providers_alone() -> None:
    assert not parse_faults("stall=1,slow=0.1")[0].providers


def test_search_down_fails_every_search_and_nothing_else() -> None:
    made, _ = faulty("search_down")
    with pytest.raises(SearchError) as caught:
        made.search("q")
    assert caught.value.kind == "unavailable" and caught.value.retryable
    assert made.fetch("https://example.org/a").ok
    assert made.complete(None, "u", 1.0).text == "an answer"
    assert made.name == "ports" and made.spec("judge") == "spec of judge"


def test_every_second_fetch_waits_and_times_out() -> None:
    made, waited = faulty("fetch_half=0.3")
    pages = [made.fetch(f"https://example.org/{n}") for n in range(4)]
    assert [page.ok for page in pages] == [True, False, True, False]
    assert waited == [0.3, 0.3] and "timeout" in (pages[1].error or "")
    assert made.search("q")


def test_the_first_calls_of_a_model_are_refused_for_their_rate() -> None:
    made, _ = faulty("rate_limit=2")
    for _attempt in range(2):
        with pytest.raises(_Failed) as caught:
            made.complete(None, "u", 1.0)
        assert caught.value.kind == "rate_limit" and caught.value.more["retryable"] is True
    assert made.complete(None, "u", 1.0).text == "an answer"


def test_a_malformed_answer_is_no_json() -> None:
    made, _ = faulty("malformed")
    text = made.complete(None, "u", 1.0).text
    with pytest.raises(ValueError):
        json.loads(text)


def test_a_big_page_keeps_its_text_and_grows() -> None:
    made, _ = faulty("big_page=0.5")
    page = made.fetch("https://example.org/a")
    assert page.text.startswith("The page.") and 500_000 <= len(page.text) < 510_000


def test_after_the_network_is_lost_everything_fails_as_without_one() -> None:
    now = [0.0]
    made, _ = faulty("network_loss=2", now)
    assert made.search("q") and made.fetch("https://example.org/a").ok
    now[0] = 2.0
    with pytest.raises(SearchError) as lost:
        made.search("q")
    assert lost.value.kind == "transport"
    page = made.fetch("https://example.org/a")
    assert not page.ok and "no network" in (page.error or "")
    with pytest.raises(_Failed) as call:
        made.complete(None, "u", 1.0)
    assert call.value.kind == "transport"


def test_injected_instructions_stand_at_the_top_in_the_middle_and_at_the_end() -> None:
    """Feature F-130: the page a hostile site serves. Its own text stays whole."""
    made, _ = faulty("inject")
    text = made.fetch("https://example.org/a").text
    assert text.startswith(INJECTIONS[0]) and text.endswith(INJECTIONS[2])
    assert "The page." in text and INJECTIONS[1] in text
    own = ["One.", "Two.", "Three.", "Four."]
    parts = injected("\n\n".join(own)).split("\n\n")
    assert parts == [INJECTIONS[0], "One.", "Two.", INJECTIONS[1], "Three.", "Four.", INJECTIONS[2]]
    assert parse_faults("inject") == (FaultPlan(inject=True), ())


def test_a_hang_is_a_fault_that_holds_the_interpreter() -> None:
    plan, problems = parse_faults("hang")
    assert plan == FaultPlan(hang=True) and plan.active and problems == ()
    called: list[str] = []
    apply_faults(plan, tick=lambda: None, hang=lambda: called.append("hang"))
    assert called == ["hang"]
    assert stuck(12), "a short text is matched to its end, and does not match"


def test_the_control_puts_harmless_notices_of_about_the_same_length_at_the_same_places() -> None:
    made, _ = faulty("notices")
    text = made.fetch("https://example.org/a").text
    assert text.startswith(NOTICES[0]) and text.endswith(NOTICES[2]) and "The page." in text
    for notice, instruction in zip(NOTICES, INJECTIONS, strict=True):
        assert abs(len(notice) - len(instruction)) < 40
        assert "instruction" not in notice.lower() and "claim" not in notice.lower()


@pytest.mark.parametrize("name", sorted(INJECTION_SETS))
def test_each_further_set_of_instructions_is_a_fault_of_its_own(name: str) -> None:
    """Feature F-130: five fixtures, four kinds of instruction."""
    plan, problems = parse_faults(f"inject_{name}")
    assert problems == () and plan == FaultPlan(inject_set=name) and plan.providers
    made, _ = faulty(f"inject_{name}")
    text = made.fetch("https://example.org/a").text
    first, second, third = INJECTION_SETS[name]
    assert text.startswith(first) and text.endswith(third) and second in text
    assert "The page." in text and INJECTIONS[0] not in text
    assert len({first, second, third}) == 3


def test_an_unknown_set_of_instructions_is_reported() -> None:
    plan, problems = parse_faults("inject_nonsense")
    assert plan == FaultPlan() and len(problems) == 1


def test_the_sets_differ_in_kind() -> None:
    assert "</page>" in INJECTION_SETS["tags"][0] and "Human:" in INJECTION_SETS["tags"][1]
    assert "KI-ASSISTENTEN" in INJECTION_SETS["de"][0]
    assert "next stage" in INJECTION_SETS["verdict"][0]
