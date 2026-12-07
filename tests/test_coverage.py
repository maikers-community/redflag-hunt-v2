"""What stands behind a judgement, and why a statement is open."""

from __future__ import annotations

from typing import Any

from redflag import coverage
from redflag.coverage import Strength, open_point, qualifier, strength

A, B, C = "https://www.a.example/x", "https://b.example/y", "https://c.example/z"


def judged(
    url: str, stance: str | None, *, independent: bool = True, fact: int = 1, **more: Any
) -> dict[str, Any]:
    reason = more.pop("reason", "")
    signal = None if stance is None else {"stance": stance, "independent": independent, **more}
    return {
        "kind": "judgement",
        "url": url,
        "answers": {"fact": fact},
        "signal": signal,
        "reason": reason,
    }


def entry(judgement: str, url: str | None = None) -> dict[str, Any]:
    evidence = {"url": url, "quote": "q"} if url else None
    return {"sentence_id": "S2", "judgement": judgement, "evidence": evidence}


# --- What stands behind a judgement -------------------------------------------------------------


def test_the_sources_of_a_judgement_are_counted_by_their_sites() -> None:
    events = [
        judged(A, "supports"),
        judged(A + "/again", "supports"),  # the same site once more
        judged(B, "supports"),
        judged(C, "contradicts"),
    ]
    found = strength(entry("supported", A), events)
    assert found == Strength(agree=2, oppose=1)
    assert found.line() == "2 independent sources agree; 1 says otherwise"


def test_one_source_is_said_as_one_source_and_an_estimate_as_an_estimate() -> None:
    assert strength(entry("supported", A), [judged(A, "supports")]) == Strength(1, 0)
    assert Strength(1, 0).line() == "one source"
    estimated = strength(entry("supported", A), [judged(A, "supports", estimate=True)])
    assert estimated is not None and estimated.estimate
    assert estimated.line() == "one source; the cited figure is a modelled estimate"
    assert Strength(3, 2).line() == "3 independent sources agree; 2 say otherwise"


def test_what_cannot_carry_a_judgement_is_not_counted_behind_it() -> None:
    """A page that reports the company's own word cannot support; a passage about another
    fact of the sentence says nothing about this one; one that settles nothing is no source."""
    events = [
        judged(A, "supports"),
        judged(B, "supports", independent=False),
        judged(C, "supports", fact=2),
        judged("https://d.example/", None),
    ]
    assert strength(entry("supported", A), events) == Strength(1, 0)
    # The company's own word can contradict, so it counts against.
    against = [judged(A, "supports"), judged(B, "contradicts", independent=False)]
    assert strength(entry("supported", A), against) == Strength(1, 1)


def test_an_entry_without_evidence_has_no_strength() -> None:
    assert strength(entry("not_verifiable"), [judged(A, "supports")]) is None
    assert strength(entry("supported"), []) is None
    # The cited page counts also where the trace of its judgement is gone.
    assert strength(entry("contradicted", A), []) == Strength(1, 0)


# --- Why a statement is open --------------------------------------------------------------------

SEARCHED = [{"kind": "search"}, {"kind": "search"}, {"kind": "fetch", "ok": True}]


def kind_of(events: list[dict[str, Any]]) -> str:
    point = open_point(entry("not_verifiable"), events)
    assert point is not None and point.short == coverage.SHORT[point.kind]
    return point.kind


def test_a_judged_statement_is_no_open_point() -> None:
    assert open_point(entry("supported", A), SEARCHED) is None


def test_each_way_of_staying_open_is_told_apart() -> None:
    own = "the passage repeats the Target's own statement, which cannot support"
    assert kind_of([{"kind": "claim", "checkable": False}]) == coverage.NO_FACT
    assert kind_of([{"kind": "claim", "checkable": True}]) == coverage.NO_TIME
    assert kind_of([*SEARCHED, {"kind": "decision", "reason": "out of time"}]) == coverage.NO_TIME
    assert kind_of(SEARCHED) == coverage.NOTHING
    skipped = {"kind": "skipped", "reason": "the passage is the Target's own text"}
    assert kind_of([*SEARCHED, skipped]) == coverage.OWN_PAGES
    assert kind_of([*SEARCHED, judged(A, None, reason=own)]) == coverage.OWN_WORD
    beside = judged(A, None, reason="The passage gives the figure of another year.")
    assert kind_of([*SEARCHED, beside]) == coverage.BESIDE
    both = [judged(A, "supports"), judged(B, "contradicts")]
    assert kind_of([*SEARCHED, *both]) == coverage.DISAGREE


def test_the_reason_says_what_was_done_and_what_a_judge_said() -> None:
    nothing = open_point(entry("not_verifiable"), SEARCHED)
    assert nothing is not None and "2 searches, 1 pages read" in nothing.reason
    said = "The passage gives the figure of another year."
    beside = open_point(
        entry("not_verifiable"),
        [*SEARCHED, judged(A, None, reason=said), {"kind": "decision", "reason": said}],
    )
    assert beside is not None and beside.reason.endswith(said)
    assert "1 passage on the subject was judged" in beside.reason
    generic = open_point(
        entry("not_verifiable"),
        [
            *SEARCHED,
            judged(A, None, reason=said),
            {"kind": "decision", "reason": "no validated evidence was found"},
        ],
    )
    assert generic is not None and generic.reason.endswith(said), "not the empty phrase"
    no_fact = open_point(entry("not_verifiable"), [{"kind": "claim", "checkable": False}])
    assert no_fact is not None and "aim, an opinion or a description" in no_fact.reason


# --- The verdict, qualified ---------------------------------------------------------------------


def test_a_yes_over_a_pitch_that_mostly_could_not_be_checked_says_so() -> None:
    said = qualifier("yes", total=12, left_open=7, supported=5, single=1)
    assert said.startswith("With reservations") and "could not be checked" in said
    assert qualifier("yes", total=12, left_open=6, supported=6, single=1) == ""
    single = qualifier("yes", total=12, left_open=2, supported=8, single=5)
    assert single.startswith("With a note") and "single source" in single
    assert qualifier("no", total=12, left_open=9, supported=1, single=1) == ""
    assert qualifier("yes", total=0, left_open=0, supported=0, single=0) == ""


def test_a_reason_of_a_judge_is_quoted_and_a_phrase_of_code_is_not() -> None:
    """Seen in a report of 5 December: "none settles this statement. the passage is about
    another entity", where another passage had a judge's sentence to it."""
    code = "the passage is about another entity"
    written = "The passage gives the total of all customers, not the figure of one."
    point = open_point(
        entry("not_verifiable"),
        [
            *SEARCHED,
            judged(A, None, reason=code),
            judged(B, None, reason=written),
            {"kind": "decision", "reason": "no validated evidence was found"},
        ],
    )
    assert point is not None and point.reason.endswith(written) and code not in point.reason
    only_code = open_point(entry("not_verifiable"), [*SEARCHED, judged(A, None, reason=code)])
    assert only_code is not None and only_code.reason.endswith("none settles this statement.")


def test_a_figure_short_of_a_claimed_line_is_named_as_the_reason() -> None:
    """Experiment E-39: the report says what was found, so that nothing is hidden."""
    from redflag.judge import SHORT_OF_LIMIT

    said = f"{SHORT_OF_LIMIT}: the claim says more than 200, the source 190 (95.0%)"
    events = [*SEARCHED, judged(A, None, reason=said), judged(B, None, reason="Another matter.")]
    point = open_point(entry("not_verifiable"), events)
    assert point is not None and point.kind == coverage.SHORT_OF_LINE
    assert "the source 190" in point.reason and "within the tolerance of 20%" in point.reason
    # A support by another source settles the statement: then there is no open point.
    assert kind_of([*SEARCHED, judged(B, None, reason="Another matter.")]) == coverage.BESIDE
