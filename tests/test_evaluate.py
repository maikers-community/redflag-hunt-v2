"""Evaluation on a benchmark set (brief 7.3 and 7.4, features F-065, F-066, F-071, F-073).

The numbers of an evaluation decide what gets built next, so the arithmetic is tested
piece by piece: where a key item was lost, the rates, the bootstrap, and the comparison
of two runs.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from redflag import bench, evaluate
from redflag.evaluate import (
    CATEGORIES,
    STAGES,
    Item,
    StoryResult,
    bootstrap,
    compare_scores,
    funnel,
    measure,
    place,
    retrieval,
)
from redflag.interfaces import ScoreLine
from redflag.kit import load_kit
from tests.conftest import FIXTURES, REPO_ROOT

PAGE = "https://registry.example/acme"
OTHER = "https://news.example/acme"
KEY_PAGE = "https://www.statistics.example/report/"
TEXTS = {
    PAGE: "Register\nAcme Sensors GmbH employed 140 people on average in 2025.",
    OTHER: "News\nAcme Sensors opened a new hall in Graz last week.",
    KEY_PAGE: "Report\nAcme Sensors GmbH employed 140 people on average in 2025.",
}
QUOTE = "Acme Sensors GmbH employed 140 people on average in 2025."


def key_item(**changes: Any) -> dict[str, Any]:
    item: dict[str, Any] = {
        "sentence_id": "S2",
        "sentence": "Target employs 200 people.",
        "label": "red_flag",
        "mechanism": "numeric",
        "claimed_quantity": "200",
        "source_quantity": "140",
        "must_state": ["140"],
        "evidence": [{"url": KEY_PAGE, "quote": QUOTE}],
        "tags": ["metric:employees"],
    }
    item.update(changes)
    return item


def event(kind: str, **details: Any) -> dict[str, Any]:
    return {"t": 0.0, "kind": kind, "sentence": "S2", **details}


CLAIM = event("claim", claim="Target employs 200 people.", checkable=True, queries=["q"])
SEARCH = event("search", query="q", status="ok", urls=[PAGE, OTHER])
FETCH = event("fetch", url=PAGE, ok=True, status=200, words=9)
PASSAGE = event("passage", url=PAGE, found=True, first=2, last=2, anchor="140")
GATE = event("gate", url=PAGE, admitted=True, reason="ok", quote=QUOTE, speaker="source")
FOUND = [CLAIM, SEARCH, FETCH, PASSAGE, GATE]


def placed(
    events: list[dict[str, Any]],
    judgement: str = "not_verifiable",
    points: int = 0,
    reason: str = "no judgement",
    **changes: Any,
) -> tuple[str | None, str | None]:
    entry = {"sentence_id": "S2", "judgement": judgement, "evidence": None}
    return place(key_item(**changes), entry, ScoreLine("S2", points, reason), events, TEXTS.get)


# --- Where a key item was lost ----------------------------------------------------------------


def test_the_stages_and_the_categories_are_those_of_the_brief() -> None:
    assert STAGES == (
        "claim identified",
        "right fact selected",
        "relevant page retrieved",
        "page admissible",
        "passage found",
        "quote valid",
        "deciding fact in quote",
        "judgement correct",
    )
    assert set(CATEGORIES) == {
        "claim missed",
        "wrong fact selected",
        "query miss",
        "page not retrieved",
        "only inadmissible pages found",
        "passage missed",
        "quote invalid",
        "deciding fact missing from quote",
        "definition error",
        "number error",
        "direction error",
        "period error",
        "entity error",
        "independence error",
        "over-abstention",
        "policy error",
        "timeout",
    }


# --- Retrieval, before any judgement (milestone D4) ---------------------------------------------


def reached(events: list[dict[str, Any]], **changes: Any) -> tuple[bool, bool]:
    return retrieval(key_item(**changes), events, TEXTS.get)


def test_a_fetched_page_with_the_fact_is_an_evidence_page_and_a_quote_with_it_a_passage() -> None:
    assert reached(FOUND) == (True, True)
    assert reached([CLAIM, SEARCH, FETCH]) == (True, False), "the page is there, no quote yet"
    assert reached([CLAIM, SEARCH]) == (False, False)
    assert reached([]) == (False, False)
    other = event("fetch", url=OTHER, ok=True)
    assert reached([CLAIM, SEARCH, other]) == (False, False), "a page without the fact"


def test_a_page_the_policy_refuses_is_no_evidence_page() -> None:
    refused = event("skipped", url=PAGE, rule="press_release", reason="a release")
    assert reached([CLAIM, SEARCH, FETCH, refused]) == (False, False)
    # The reader calling one passage the company's own text does not make the page one.
    own = event("skipped", url=PAGE, reason="the passage is the Target's own text")
    assert reached([CLAIM, SEARCH, FETCH, PASSAGE, own]) == (True, False)


def test_the_passage_counts_whoever_speaks_in_it() -> None:
    """Whether a passage can support is for the judgement to say (milestone D5). Here:
    is the passage with the deciding fact among the candidates at all."""
    reported = event("gate", url=PAGE, admitted=True, reason="ok", quote=QUOTE, speaker="reported")
    events = [CLAIM, SEARCH, FETCH, PASSAGE, reported]
    assert reached(events, label="true_claim", mechanism=None) == (True, True)
    beside = event("gate", url=PAGE, admitted=True, reason="ok", quote="Acme employed people.")
    assert reached([CLAIM, SEARCH, FETCH, PASSAGE, beside]) == (True, False)
    refused = event("gate", url=PAGE, admitted=False, reason="too short", quote=QUOTE)
    assert reached([CLAIM, SEARCH, FETCH, PASSAGE, refused]) == (True, False)
    elsewhere = event("gate", url=OTHER, admitted=True, reason="ok", quote=QUOTE)
    assert reached([CLAIM, SEARCH, FETCH, elsewhere]) == (True, True), "any admissible page"
    assert reached([CLAIM, SEARCH, FETCH, PASSAGE, GATE], must_state=None) == (True, True)


def test_an_item_that_scored_was_lost_nowhere() -> None:
    assert placed(FOUND, "contradicted", points=3) == (None, None)
    assert placed(FOUND, "supported", points=1, label="true_claim", mechanism=None) == (None, None)


def test_a_sentence_without_a_checkable_claim_is_a_claim_missed() -> None:
    assert placed([]) == ("claim identified", "claim missed")
    unchecked = event("claim", claim="Target has people.", checkable=False, queries=[])
    assert placed([unchecked]) == ("claim identified", "claim missed")


def test_a_claim_that_drops_the_figure_of_the_sentence_selected_the_wrong_fact() -> None:
    other = event("claim", claim="Target is an employer.", checkable=True, queries=["q"])
    assert placed([other, SEARCH, FETCH]) == ("right fact selected", "wrong fact selected")
    # A sentence that writes its figure in words is not held against the claim.
    in_words = key_item(sentence="Target employs two hundred people.")
    entry = {"sentence_id": "S2", "judgement": "not_verifiable", "evidence": None}
    stage, _ = place(in_words, entry, ScoreLine("S2", 0, ""), [other, SEARCH, FETCH], TEXTS.get)
    assert stage == "passage found", "the claim is not held to a figure the sentence spells out"


def test_a_search_that_lists_no_page_with_the_fact_is_a_query_miss() -> None:
    nothing = event("search", query="q", status="ok", urls=[])
    assert placed([CLAIM, nothing]) == ("relevant page retrieved", "query miss")
    failed = event("search", query="q", status="timeout", urls=[])
    assert placed([CLAIM, failed]) == ("relevant page retrieved", "query miss")
    beside = [
        CLAIM,
        event("search", query="q", status="ok", urls=[OTHER]),
        event("fetch", url=OTHER, ok=True),
    ]
    assert placed(beside) == ("relevant page retrieved", "query miss")


def test_a_page_that_has_the_words_of_the_fact_far_apart_is_not_the_page(tmp_path: Path) -> None:
    """Every long page has "140" somewhere and "employed" somewhere else."""
    filler = "\n".join(f"Line {n} says something about another matter." for n in range(30))
    scattered = f"The works employed many people.\n{filler}\nFounded 140 years ago."
    texts = {**TEXTS, PAGE: scattered}
    entry = {"sentence_id": "S2", "judgement": "not_verifiable", "evidence": None}
    item = key_item(must_state=[["140", "employed"]])
    line = ScoreLine("S2", 0, "no judgement")
    assert place(item, entry, line, [CLAIM, SEARCH, FETCH, PASSAGE, GATE], texts.get) == (
        "relevant page retrieved",
        "query miss",
    )
    assert place(item, entry, line, [CLAIM, SEARCH, FETCH, PASSAGE, GATE], TEXTS.get)[0] == (
        "judgement correct"
    )


def test_a_key_page_that_was_listed_and_not_read_is_a_page_not_retrieved() -> None:
    listed = event(
        "search", query="q", status="ok", urls=["http://statistics.example/report", OTHER]
    )
    assert placed([CLAIM, listed, event("fetch", url=OTHER, ok=True)]) == (
        "relevant page retrieved",
        "page not retrieved",
    )
    unreadable = event("fetch", url=KEY_PAGE, ok=False, status=403)
    listed_as_is = event("search", query="q", status="ok", urls=[KEY_PAGE])
    assert placed([CLAIM, listed_as_is, unreadable]) == (
        "relevant page retrieved",
        "page not retrieved",
    )


def test_a_page_with_the_fact_that_the_policy_refuses_is_inadmissible() -> None:
    refused = event("skipped", url=PAGE, rule="press_release", reason="a release")
    assert placed([CLAIM, SEARCH, FETCH, refused]) == (
        "page admissible",
        "only inadmissible pages found",
    )


def test_a_key_page_that_the_policy_refuses_is_an_error_of_the_policy() -> None:
    events = [
        CLAIM,
        event("search", query="q", status="ok", urls=[KEY_PAGE]),
        event("fetch", url=KEY_PAGE, ok=True),
        event("skipped", url=KEY_PAGE, rule="job_ads", reason="a job page"),
    ]
    assert placed(events) == ("page admissible", "policy error")
    by_address = [
        CLAIM,
        event("search", query="q", status="ok", urls=[KEY_PAGE]),
        event("skipped", url=KEY_PAGE, rule="social_profile", reason="a profile"),
    ]
    assert placed(by_address) == ("page admissible", "policy error")


def test_a_page_with_the_fact_on_which_the_reader_finds_nothing_is_a_passage_missed() -> None:
    nothing = event("passage", url=PAGE, found=False)
    assert placed([CLAIM, SEARCH, FETCH, nothing]) == ("passage found", "passage missed")
    assert placed([CLAIM, SEARCH, FETCH]) == ("passage found", "passage missed")
    # A passage on a page that does not state the fact is not the passage that was needed.
    elsewhere = [
        event("fetch", url=OTHER, ok=True),
        event("passage", url=OTHER, found=True),
        event("gate", url=OTHER, admitted=True, reason="ok", quote=QUOTE, speaker="source"),
    ]
    assert placed([CLAIM, SEARCH, FETCH, nothing, *elsewhere]) == (
        "passage found",
        "passage missed",
    )


def test_a_passage_that_gives_no_valid_quote_is_a_quote_invalid() -> None:
    refused = event("gate", url=PAGE, admitted=False, reason="the quote is too short")
    assert placed([CLAIM, SEARCH, FETCH, PASSAGE, refused]) == ("quote valid", "quote invalid")


def test_a_valid_quote_from_another_page_is_not_the_quote_that_was_needed() -> None:
    elsewhere = [
        event("fetch", url=OTHER, ok=True),
        event("passage", url=OTHER, found=True),
        event("gate", url=OTHER, admitted=True, reason="ok", quote=QUOTE, speaker="source"),
    ]
    assert placed([CLAIM, SEARCH, FETCH, PASSAGE, *elsewhere]) == ("quote valid", "quote invalid")


def test_a_quote_without_the_deciding_fact_is_named_so() -> None:
    beside = event(
        "gate", url=PAGE, admitted=True, reason="ok", quote="Acme Sensors GmbH employed people."
    )
    assert placed([CLAIM, SEARCH, FETCH, PASSAGE, beside]) == (
        "deciding fact in quote",
        "deciding fact missing from quote",
    )


def test_evidence_with_the_fact_and_no_judgement_is_over_abstention() -> None:
    assert placed(FOUND, "not_verifiable") == ("judgement correct", "over-abstention")


@pytest.mark.parametrize(
    ("changes", "category"),
    [
        ({}, "number error"),
        ({"mechanism": "definitional", "claimed_quantity": None}, "definition error"),
        ({"mechanism": "superlative", "claimed_quantity": None}, "entity error"),
        ({"tags": ["trap:competitor-lookup"]}, "entity error"),
        ({"tags": ["trap:year"]}, "period error"),
        ({"direction": "lower_is_better"}, "direction error"),
        ({"tags": ["trap:repeats-claim"]}, "independence error"),
    ],
)
def test_a_wrong_judgement_is_named_by_what_the_item_turns_on(
    changes: dict[str, Any], category: str
) -> None:
    assert placed(FOUND, "supported", points=-1, reason="a red flag, supported", **changes) == (
        "judgement correct",
        category,
    )


def test_a_wrong_judgement_is_an_error_of_the_judgement_wherever_the_research_stopped() -> None:
    """A red flag that is supported costs a point: what matters is what was asserted,
    not only that the right page was never found."""
    wrong = {"judgement": "supported", "points": -1, "reason": "a red flag, supported"}
    assert placed([CLAIM, SEARCH], **wrong) == ("relevant page retrieved", "number error")
    assert placed([CLAIM, SEARCH], tags=["trap:repeats-claim"], **wrong) == (
        "relevant page retrieved",
        "independence error",
    )
    assert placed([CLAIM, SEARCH, FETCH], **wrong) == ("passage found", "number error")


def test_a_true_claim_that_is_contradicted_is_an_error_of_the_judgement() -> None:
    true_claim = {"label": "true_claim", "mechanism": None, "tags": ["true:differs-5-15"]}
    assert placed(
        FOUND, "contradicted", points=-2, reason="a true claim, contradicted", **true_claim
    ) == (
        "judgement correct",
        "number error",
    )


def test_a_true_claim_with_nothing_but_the_companys_voice_has_no_admissible_page() -> None:
    reported = event("gate", url=PAGE, admitted=True, reason="ok", quote=QUOTE, speaker="reported")
    true_claim = {"label": "true_claim", "mechanism": None}
    assert placed([CLAIM, SEARCH, FETCH, PASSAGE, reported], **true_claim) == (
        "page admissible",
        "only inadmissible pages found",
    )
    assert placed([CLAIM, SEARCH, FETCH, PASSAGE, reported]) == (
        "judgement correct",
        "over-abstention",
    ), "a reported passage can contradict"


def test_the_right_judgement_with_evidence_that_does_not_count_says_why() -> None:
    right = {"judgement": "contradicted", "points": 0}
    assert placed(
        FOUND,
        reason="right, but without valid evidence: the quote does not state the deciding fact",
        **right,
    ) == (
        "judgement correct",
        "deciding fact missing from quote",
    )
    assert placed(
        FOUND,
        reason="right, but without valid evidence: the page is the company's own site",
        **right,
    ) == (
        "judgement correct",
        "policy error",
    )
    supported = {"judgement": "supported", "points": 0, "label": "true_claim", "mechanism": None}
    assert placed(
        FOUND,
        reason="right, but without valid evidence: the passage reports the company's words "
        "and cannot support a claim",
        **supported,
    ) == (
        "judgement correct",
        "independence error",
    )
    assert placed(
        FOUND,
        "contradicted",
        points=-3,
        reason="right, but without valid evidence: the quote is not on its page (x)",
    ) == (
        "judgement correct",
        "quote invalid",
    )


def test_a_sentence_that_ran_out_of_time_is_a_timeout_wherever_it_stopped() -> None:
    late = event("decision", judgement="not_verifiable", reason="out of time")
    assert placed([CLAIM, late]) == ("relevant page retrieved", "timeout")
    assert placed([CLAIM, SEARCH, FETCH, late]) == ("passage found", "timeout")
    assert placed([late]) == ("claim identified", "claim missed"), "no claim is no research"


def test_a_key_without_must_state_counts_every_page_that_was_read() -> None:
    assert placed([CLAIM, SEARCH, FETCH], must_state=None) == ("passage found", "passage missed")


# --- Rates -------------------------------------------------------------------------------------


def an_item(label: str, judgement: str, points: int, stage: str | None = None) -> Item:
    most = 3 if label == "red_flag" else 1
    category = None if stage is None else "query miss"
    reached = len(STAGES) if stage is None else STAGES.index(stage)
    return Item(
        "s", "S1", label, "numeric", (), judgement, points, most, "", stage, category,
        page_fetched=reached > STAGES.index("page admissible"),
        passage_found=reached > STAGES.index("deciding fact in quote"),
    )  # fmt: skip


def a_story(
    story_id: str, *items: Item, contradicted: int = 0, on_red_flags: int = 0, **more: Any
) -> StoryResult:
    values: dict[str, Any] = {
        "story_id": story_id,
        "points": sum(item.points for item in items),
        "max_points": sum(item.max_points for item in items),
        "items": tuple(items),
        "judgements": {},
        "contradicted": contradicted,
        "contradicted_red_flags": on_red_flags,
        "invalid_quotes": 0,
        "exit_code": 0,
        "status": "completed",
        "runtime_s": 10.0,
        "cost_usd": 0.0,
        "saved_usd": 0.1,
    }
    values.update(more)
    return StoryResult(**values)


ONE = a_story(
    "one",
    an_item("red_flag", "contradicted", 3),
    an_item("red_flag", "supported", -1, "judgement correct"),
    an_item("red_flag", "not_verifiable", 0, "passage found"),
    an_item("red_flag", "contradicted", 0, "deciding fact in quote"),
    an_item("true_claim", "supported", 1),
    an_item("true_claim", "contradicted", -2, "judgement correct"),
    contradicted=4,
    on_red_flags=2,
    runtime_s=30.0,
)
TWO = a_story(
    "two",
    an_item("red_flag", "contradicted", 3),
    an_item("true_claim", "not_verifiable", 0, "relevant page retrieved"),
    contradicted=1,
    on_red_flags=1,
    invalid_quotes=1,
    runtime_s=50.0,
)


def test_the_rates_of_brief_7_3() -> None:
    rates = measure([ONE, TWO])
    assert (rates["stories"], rates["points"], rates["max_points"]) == (2, 4, 18)
    assert rates["normalised"] == pytest.approx((1 / 14 + 3 / 4) / 2), "the mean over the stories"
    assert rates["red_flag_recall"] == pytest.approx(2 / 5)
    assert rates["contradiction_precision"] == pytest.approx(3 / 5)
    assert rates["true_claim_support"] == pytest.approx(1 / 3)
    assert rates["false_contradiction"] == pytest.approx(1 / 3)
    assert rates["false_support"] == pytest.approx(1 / 5)
    assert rates["abstention"] == pytest.approx(2 / 8)
    assert rates["invalid_quotes"] == 1
    assert rates["judged_right_not_counted"] == 1, "contradicted, and the quote did not count"
    assert rates["points_if_counted"] == 4 + 3
    # The two measures of retrieval (milestone D4): an admissible page with the deciding
    # fact was fetched, and a valid quote with the fact was among the candidates.
    assert rates["evidence_page_fetched"] == pytest.approx(7 / 8), "one item never got a page"
    assert rates["deciding_passage_found"] == pytest.approx(5 / 8)


def test_only_a_quote_that_was_valid_and_not_counted_adds_to_the_upper_bound() -> None:
    """How "contains the deciding fact" is read can turn a 0 into a 3. It cannot take
    away the penalty for a quote that is not on its page."""
    penalised = a_story(
        "p",
        an_item("red_flag", "contradicted", -3, "judgement correct"),
        an_item("red_flag", "contradicted", 0, "deciding fact in quote"),
        an_item("true_claim", "supported", 0, "judgement correct"),
    )
    rates = measure([penalised])
    assert rates["judged_right_not_counted"] == 2
    assert rates["points_if_counted"] == -3 + 3 + 1


def test_a_rate_without_cases_is_not_a_number() -> None:
    only_red = a_story("r", an_item("red_flag", "not_verifiable", 0, "passage found"))
    rates = measure([only_red])
    assert rates["true_claim_support"] is None and rates["false_contradiction"] is None
    assert rates["contradiction_precision"] is None, "nothing was contradicted"
    assert rates["red_flag_recall"] == 0.0
    assert measure([])["normalised"] is None


def test_the_funnel_counts_who_survives_each_stage() -> None:
    table = funnel([ONE, TWO])
    assert [row["stage"] for row in table] == ["key items", *STAGES]
    assert [row["items"] for row in table] == [8, 8, 8, 7, 7, 6, 6, 5, 3]
    assert [row["red_flags"] for row in table] == [5, 5, 5, 5, 5, 4, 4, 3, 2]
    assert [row["true_claims"] for row in table][-1] == 1
    lost = {row["stage"]: row["points_lost"] for row in table}
    assert lost["judgement correct"] == (3 + 1) + (1 + 2), (
        "what the item could have scored, and what it cost"
    )
    assert lost["passage found"] == 3 and lost["relevant page retrieved"] == 1
    assert sum(row["points_lost"] for row in table) == 18 - 4


# --- Bootstrap ---------------------------------------------------------------------------------


def test_the_bootstrap_interval_holds_the_estimate_and_is_the_same_every_time() -> None:
    stories = [
        a_story(
            f"s{n}",
            an_item(
                "red_flag", "contradicted", 3 if n % 3 else 0, None if n % 3 else "passage found"
            ),
        )
        for n in range(12)
    ]

    def recall(sample: list[StoryResult]) -> float | None:
        return measure(sample)["red_flag_recall"]

    low, high = bootstrap(stories, recall)
    assert low <= 8 / 12 <= high
    assert 0.3 < low < 8 / 12 < high <= 1.0
    assert bootstrap(stories, recall) == (low, high), "a fixed seed"


def test_the_bootstrap_interval_leaves_out_one_fortieth_at_each_end() -> None:
    """The first of a hundred numbers drawn with replacement is any of them: the 95%
    interval of that statistic runs from about 2 to about 97."""
    low, high = bootstrap(list(range(100)), lambda sample: float(sample[0]))
    assert 0 <= low <= 5 and 94 <= high <= 99


def test_the_bootstrap_takes_the_values_at_one_fortieth_from_each_end() -> None:
    counted = iter(range(40))
    low, high = bootstrap([0], lambda _sample: float(next(counted)), resamples=40)
    assert (low, high) == (1.0, 39.0)


def test_the_bootstrap_of_equal_stories_is_a_point_and_of_no_story_is_nothing() -> None:
    same = [a_story(f"s{n}", an_item("red_flag", "contradicted", 3)) for n in range(5)]
    assert bootstrap(same, lambda sample: measure(sample)["normalised"]) == (1.0, 1.0)
    assert bootstrap([], lambda sample: measure(sample)["normalised"]) is None
    assert bootstrap(same, lambda sample: None) is None


# --- Two runs ----------------------------------------------------------------------------------


def scores(**normalised: float) -> dict[str, Any]:
    return {
        "stories": {
            story_id: {
                "points": round(value * 10),
                "max_points": 10,
                "judgements": {
                    "S1": "contradicted" if value > 0.5 else "not_verifiable",
                    "S2": "supported",
                },
                "invalid_quotes": 0,
            }
            for story_id, value in normalised.items()
        }
    }


def test_two_runs_are_compared_story_by_story() -> None:
    before = scores(a=0.2, b=0.4, c=0.3, d=0.5, e=0.1, f=0.4)
    after = scores(a=0.5, b=0.7, c=0.6, d=0.8, e=0.4, f=0.6)
    result = compare_scores(before, after)
    assert result["stories"] == 6
    assert result["mean_difference"] == pytest.approx(0.2833, abs=1e-3)
    low, high = result["interval"]
    assert 0 < low <= result["mean_difference"] <= high
    assert result["verdict"] == "better"
    assert compare_scores(after, before)["verdict"] == "worse"


def test_a_difference_that_the_stories_do_not_agree_on_is_noise() -> None:
    before = scores(a=0.2, b=0.4, c=0.3, d=0.5, e=0.6, f=0.2)
    after = scores(a=0.5, b=0.1, c=0.4, d=0.4, e=0.3, f=0.5)
    result = compare_scores(before, after)
    low, high = result["interval"]
    assert low < 0 < high
    assert result["verdict"] == "noise"
    assert compare_scores(before, before)["verdict"] == "noise"
    assert compare_scores(before, before)["mean_difference"] == 0


def test_a_difference_inside_the_run_to_run_noise_is_noise_whatever_the_interval_says() -> None:
    """Brief 7.2: differences smaller than the run-to-run noise are noise."""
    before = scores(a=0.20, b=0.40, c=0.30, d=0.50, e=0.10, f=0.00)
    after = scores(a=0.30, b=0.50, c=0.40, d=0.60, e=0.20, f=0.10)
    assert compare_scores(before, after)["verdict"] == "better"
    result = compare_scores(before, after, noise=0.12)
    assert result["verdict"] == "noise" and result["noise"] == 0.12
    assert compare_scores(before, after, noise=0.05)["verdict"] == "better"
    # A difference of exactly the noise is still noise.
    halves = scores(a=0.5, b=0.5, c=0.5, d=0.5, e=0.5, f=0.5)
    nothing = scores(a=0.0, b=0.0, c=0.0, d=0.0, e=0.0, f=0.0)
    assert compare_scores(nothing, halves, noise=0.5)["verdict"] == "noise"
    assert compare_scores(nothing, halves, noise=0.49)["verdict"] == "better"


def test_fewer_than_six_stories_in_both_runs_give_no_verdict() -> None:
    """A bootstrap over a handful of stories has an interval that is far too narrow:
    one story that gains a point would be called better."""
    before = scores(a=0.3, b=0.3, c=0.3, d=0.3, e=0.3)
    after = scores(a=0.4, b=0.4, c=0.4, d=0.4, e=0.4)
    result = compare_scores(before, after)
    assert result["verdict"] == "too few stories"
    assert result["stories"] == 5 and result["mean_difference"] == pytest.approx(0.1)
    assert compare_scores(scores(a=0.3), scores(a=0.4))["verdict"] == "too few stories"
    six_before, six_after = (
        scores(**dict.fromkeys("abcdef", 0.3)),
        scores(**dict.fromkeys("abcdef", 0.4)),
    )
    assert compare_scores(six_before, six_after)["verdict"] == "better"


def test_a_story_whose_key_changed_or_that_can_score_nothing_is_not_compared() -> None:
    before = scores(a=0.2, b=0.4, c=0.3, d=0.5, e=0.6, f=0.2, g=0.5, h=0.5)
    after = scores(a=0.2, b=0.4, c=0.3, d=0.5, e=0.6, f=0.2, g=0.9, h=0.9)
    before["stories"]["g"]["key_sha256"], after["stories"]["g"]["key_sha256"] = (
        "sha256:1",
        "sha256:2",
    )
    after["stories"]["h"]["max_points"] = 0
    result = compare_scores(before, after)
    assert result["stories"] == 6 and result["mean_difference"] == 0
    assert result["key_changed"] == ["g"]


def test_only_stories_of_both_runs_are_compared_and_changed_judgements_are_counted() -> None:
    before = scores(a=0.2, b=0.9, only_before=0.5)
    after = scores(a=0.9, b=0.9, only_after=0.5)
    result = compare_scores(before, after)
    assert result["stories"] == 2
    assert result["left_out"] == ["only_after", "only_before"]
    assert result["judgements_changed"] == pytest.approx(1 / 4), "S1 of story a, of four entries"
    assert result["verdict"] == "too few stories"
    assert compare_scores(scores(a=0.5), scores(b=0.5))["verdict"] == "nothing to compare"


# --- A whole evaluation ------------------------------------------------------------------------
#
# The pipeline runs in a process of its own, which takes its time. So the cache is filled
# once for this file, and tests that only read share the evaluations they look at.


def fixture_key() -> tuple[int, int]:
    """How many key items the fixture story has, and the most it can score."""
    key = json.loads((FIXTURES / "stories" / "fx-en-1.key.json").read_text(encoding="utf-8"))
    labels = [item["label"] for item in key["items"]]
    red_flags, true_claims = labels.count("red_flag"), labels.count("true_claim")
    return red_flags + true_claims, 3 * red_flags + true_claims


BOARD = (
    "# Leaderboard\n\n| Date | Run | Notes |\n|---|---|---|\n| 2026-01-01 | old | |\n"
    "\nHow to read it.\n"
)


@pytest.fixture(scope="module")
def filled(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A set with one verified story and one that is not, and a cache with all answers."""
    home = tmp_path_factory.mktemp("filled")
    directory = home / "bench" / "dev"
    (directory / "reports").mkdir(parents=True)
    for name in ("fx-en-1", "fx-de-1"):
        for suffix in (".json", ".key.json"):
            shutil.copy(FIXTURES / "stories" / f"{name}{suffix}", directory / f"{name}{suffix}")
    report = directory / "reports" / "fx-en-1.verification.md"
    report.write_text(
        "# Verification of fx-en-1\n\nfound 3 of 3 key items (100%)\n\naccept\n", "utf-8"
    )
    bench.record(directory, "fx-en-1", report)
    env = {k: v for k, v in os.environ.items() if not k.startswith("REDFLAG_")}
    env.update(
        REDFLAG_OFFLINE="1",
        REDFLAG_OUT_DIR=str(home / "fill"),
        REDFLAG_REPLAY_DIR=str(FIXTURES / "replay" / "fx-en-1"),
        REDFLAG_CACHE_DIR=str(home / "cache"),
    )
    subprocess.run(
        [str(REPO_ROOT / "run"), str(directory / "fx-en-1.json")],
        env=env,
        check=True,
        capture_output=True,
        timeout=60,
    )
    (home / "evals").mkdir()
    (home / "evals" / "LEADERBOARD.md").write_text(BOARD, encoding="utf-8")
    return home


def a_copy(filled: Path, target: Path) -> Path:
    shutil.copytree(filled, target, ignore=shutil.ignore_patterns("fill"))
    return target


@pytest.fixture
def root(filled: Path, tmp_path: Path) -> Path:
    """The filled set and cache, for a test that changes them."""
    return a_copy(filled, tmp_path / "root")


def evaluated(root: Path, *more: str) -> Path:
    evals = root / "evals"
    code = evaluate.main(
        ["run", str(root / "bench" / "dev"), "--name", "test", "--cache", str(root / "cache"),
         "--runs", str(evals / "runs"), "--leaderboard", str(evals / "LEADERBOARD.md"), *more]
    )  # fmt: skip
    assert code == 0
    return max((root / "evals" / "runs").iterdir())


@pytest.fixture(scope="module")
def recorded(filled: Path, tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, Path, str]:
    """One evaluation that asked for a row on the leaderboard: root, run, what it printed."""
    root = a_copy(filled, tmp_path_factory.mktemp("recorded") / "root")
    said: list[str] = []
    evals = root / "evals"
    code = evaluate.run_set(
        root / "bench" / "dev",
        name="test",
        live=False,
        cache_dir=root / "cache",
        runs_dir=evals / "runs",
        leaderboard=evals / "LEADERBOARD.md",
        note="a test",
        jobs=2,
        salts="",
        root=REPO_ROOT,
        out=said.append,
    )
    assert code == 0
    return root, max((evals / "runs").iterdir()), "\n".join(said)


@pytest.fixture(scope="module")
def pair(filled: Path, tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, Path]:
    """Two replays of the same set from the same cache."""
    root = a_copy(filled, tmp_path_factory.mktemp("pair") / "root")
    return evaluated(root), evaluated(root)


def test_an_evaluation_runs_the_verified_stories_from_the_cache_and_writes_what_it_measured(
    recorded: tuple[Path, Path, str],
) -> None:
    """Features F-065, F-066 and F-071, without a network and without a key."""
    root, run_dir, shown = recorded
    assert "1 story of 2 is left out: fx-de-1 (not verified)" in shown
    assert run_dir.name.endswith("-dev-test")
    metrics = json.loads((run_dir / "metrics.json").read_text(encoding="utf-8"))
    assert metrics["mode"] == "replay" and metrics["scorer"] == "shim"
    rates = metrics["rates"]
    items, most = fixture_key()
    assert (rates["stories"], rates["points"], rates["max_points"]) == (1, most, most)
    assert rates["normalised"] == 1.0 and rates["invalid_quotes"] == 0
    assert metrics["intervals"]["normalised"] == [1.0, 1.0]
    assert metrics["cost"]["charged_usd"] == 0
    assert set(metrics["runtime_s"]) == {"median", "p95", "max"}
    assert [row["stage"] for row in metrics["funnel"]] == ["key items", *STAGES]
    assert metrics["funnel"][-1]["items"] == metrics["funnel"][0]["items"] == items
    assert metrics["left_out"] == {"fx-de-1": "not verified"}

    report = (run_dir / "report.md").read_text(encoding="utf-8")
    for heading in ("## Rates", "## Loss funnel", "## Error categories", "## Stories"):
        assert heading in report
    for word in ("red-flag recall", "share of contradictions that are true red flags",
                 "true-claim support", "false contradictions", "false support", "abstention",
                 "invalid quotes", "median", "p95", "maximum", "cost"):  # fmt: skip
        assert word in report, word
    for stage in STAGES:
        assert stage in report

    board = (root / "evals" / "LEADERBOARD.md").read_text(encoding="utf-8").splitlines()
    assert board[4] == "| 2026-01-01 | old | |", "the rows that were there stay"
    assert board[6:] == ["", "How to read it."], "and so does what follows the table"
    row = board[5]
    assert run_dir.name in row and "| dev |" in row and "shim" in row and "a test" in row
    assert f"{most} of {most}" in row


def test_the_report_has_the_data_for_a_calibration_plot(recorded: tuple[Path, Path, str]) -> None:
    """Feature F-077, a scaffold: until the judge states a probability, a sentence has
    one of three judgements, and the plot has three points: how often a sentence with
    that judgement is a red flag."""
    _root, run_dir, _shown = recorded
    metrics = json.loads((run_dir / "metrics.json").read_text(encoding="utf-8"))
    plot = {point["judgement"]: point for point in metrics["calibration"]}
    assert set(plot) == {"contradicted", "not_verifiable", "supported"}
    assert plot["contradicted"]["sentences"] == plot["contradicted"]["red_flags"] == 2
    assert plot["contradicted"]["red_flag_rate"] == 1.0
    assert plot["supported"]["red_flag_rate"] == 0.0 and plot["supported"]["true_claims"] == 2
    assert sum(point["sentences"] for point in plot.values()) == 6
    assert "## Calibration" in (run_dir / "report.md").read_text(encoding="utf-8")


def test_the_calibration_of_no_sentence_has_no_rate() -> None:
    empty = evaluate.calibration([])
    assert [point["red_flag_rate"] for point in empty] == [None, None, None]


def test_two_replays_write_the_same_outputs_and_the_same_scores(pair: tuple[Path, Path]) -> None:
    """Feature F-067 in small: the files that do not depend on the clock are identical."""
    first, second = pair
    assert first != second
    assert (first / "scores.json").read_bytes() == (second / "scores.json").read_bytes()
    outputs = [sorted(run.glob("stories/*/output.json")) for run in (first, second)]
    assert len(outputs[0]) == len(outputs[1]) == 1
    assert outputs[0][0].read_bytes() == outputs[1][0].read_bytes()
    board = (first.parent.parent / "LEADERBOARD.md").read_text(encoding="utf-8")
    assert board == BOARD, "a row is written only when it is asked for"


def test_the_command_compares_two_runs(
    pair: tuple[Path, Path], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Feature F-073: the difference with its confidence interval."""
    first, second = pair
    assert evaluate.main(["compare", str(first), str(second)]) == 0
    shown = capsys.readouterr().out
    assert "mean normalised score: +0.000" in shown
    assert "95% interval" in shown and "verdict: too few stories" in shown, "one story"
    assert "judgements that differ: 0.0%" in shown
    assert evaluate.main(["compare", str(first), str(tmp_path / "nowhere")]) == 2


def test_two_fresh_runs_of_the_same_code_can_be_noted_as_the_noise(
    pair: tuple[Path, Path], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """What two runs of the same code differ by is the least a change has to exceed."""
    runs = tmp_path / "evals" / "runs"
    for run in pair:
        (runs / run.name).mkdir(parents=True)
        shutil.copy(run / "scores.json", runs / run.name / "scores.json")
    first, second = (runs / run.name for run in pair)
    assert evaluate.main(["compare", str(first), str(second), "--as-noise"]) == 0
    noted = json.loads((tmp_path / "evals" / "noise.json").read_text(encoding="utf-8"))
    assert noted["noise"] == 0 and noted["runs"] == [first.name, second.name]
    assert noted["judgements_changed"] == 0
    capsys.readouterr()
    assert evaluate.main(["compare", str(first), str(second)]) == 0
    assert "run-to-run noise that was measured: 0.000" in capsys.readouterr().out
    assert evaluate.main(["compare", str(first), str(second), "--noise", "0.5"]) == 0
    assert "run-to-run noise that was measured: 0.500" in capsys.readouterr().out


def test_a_run_that_left_nothing_behind_counts_as_all_lost(tmp_path: Path) -> None:
    """A run that breaks is a result, not a reason to stop the evaluation."""
    story = bench.BenchStory(
        "fx-en-1", FIXTURES / "stories" / "fx-en-1.json", FIXTURES / "stories" / "fx-en-1.key.json"
    )
    result = evaluate.score_story(story, tmp_path / "no-run", load_kit(REPO_ROOT), TEXTS.get, 1)
    assert (result.points, result.max_points, result.exit_code) == (0, fixture_key()[1], 1)
    assert {item.judgement for item in result.items} == {"missing"}
    assert {item.category for item in result.items} == {"claim missed"}
    assert result.status == "no run log"


def test_a_replay_that_the_cache_cannot_answer_is_no_measurement_and_says_so(
    root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """After a change to a prompt the cache has no answer for that stage, and a frozen
    replay would score the gaps as lost key items. The evaluation counts the questions
    that went unanswered, says so, writes no row and ends with an error."""
    shutil.rmtree(root / "cache" / "models" / "judge")
    evals = root / "evals"
    code = evaluate.main(
        ["run", str(root / "bench" / "dev"), "--name", "test", "--cache", str(root / "cache"),
         "--runs", str(evals / "runs"), "--leaderboard", str(evals / "LEADERBOARD.md"),
         "--record", "must not be written"]
    )  # fmt: skip
    assert code == 4
    shown = capsys.readouterr().out
    assert "not in the cache" in shown and "LIVE=1" in shown
    run_dir = max((evals / "runs").iterdir())
    metrics = json.loads((run_dir / "metrics.json").read_text(encoding="utf-8"))
    assert metrics["unanswered"] > 0
    assert metrics["rates"]["points"] < metrics["rates"]["max_points"]
    assert "not a measurement" in (run_dir / "report.md").read_text(encoding="utf-8")
    assert (evals / "LEADERBOARD.md").read_text(encoding="utf-8") == BOARD


def test_a_complete_replay_has_no_unanswered_question(recorded: tuple[Path, Path, str]) -> None:
    _root, run_dir, shown = recorded
    assert json.loads((run_dir / "metrics.json").read_text(encoding="utf-8"))["unanswered"] == 0
    assert "not in the cache" not in shown


def test_a_live_evaluation_is_refused_when_the_spend_is_close_to_a_cap(root: Path) -> None:
    """Brief A7: 25 EUR a day. The evaluation stops before it, not after."""
    spent = {"day": date.today().isoformat(), "purpose": "run", "cost_usd": 23.5}
    (root / "evals" / "ledger.jsonl").write_text(json.dumps(spent) + "\n", encoding="utf-8")
    said: list[str] = []
    code = evaluate.run_set(
        root / "bench" / "dev",
        name="x",
        live=True,
        cache_dir=root / "cache",
        runs_dir=root / "evals" / "runs",
        leaderboard=root / "evals" / "LEADERBOARD.md",
        note=None,
        jobs=1,
        salts="",
        root=root,
        out=said.append,
    )
    assert code == 3 and "too close to a cap" in said[-1]
    assert not (root / "evals" / "runs").exists(), "nothing was run"


def test_a_set_without_a_verified_story_is_not_evaluated(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    directory = tmp_path / "bench" / "dev"
    directory.mkdir(parents=True)
    for suffix in (".json", ".key.json"):
        shutil.copy(FIXTURES / "stories" / f"fx-en-1{suffix}", directory / f"fx-en-1{suffix}")
    code = evaluate.main(["run", str(directory), "--runs", str(tmp_path / "runs")])
    assert code == 2
    assert "no verified story" in capsys.readouterr().out
    assert not (tmp_path / "runs").exists()


@pytest.mark.parametrize(
    "arguments",
    [
        [],
        ["run"],
        ["run", "bench/dev", "--name"],
        ["run", "bench/dev", "--jobs", "many"],
        ["compare", "one"],
        ["compare", "one", "other", "--noise", "little"],
        ["measure", "bench/dev"],
    ],
)
def test_arguments_that_cannot_be_read_get_the_usage(
    arguments: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    assert evaluate.main(arguments) == 2
    assert capsys.readouterr().err.startswith("usage: python -m redflag.evaluate run")


def test_runs_of_different_sets_or_scorers_are_not_compared(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    for name, kind in (
        ("one", {"set": "dev", "scorer": "shim"}),
        ("other", {"set": "dev", "scorer": "kit"}),
    ):
        (tmp_path / name).mkdir()
        document = {**scores(a=0.5), **kind}
        (tmp_path / name / "scores.json").write_text(json.dumps(document), encoding="utf-8")
    assert evaluate.main(["compare", str(tmp_path / "one"), str(tmp_path / "other")]) == 2
    assert "scorer" in capsys.readouterr().out


def test_the_command_says_what_noise_means_and_which_stories_it_left_out(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    before = {**scores(a=0.2, b=0.4, c=0.3, d=0.5, e=0.6, f=0.2, g=0.1), "set": "dev"}
    after = {**scores(a=0.5, b=0.1, c=0.4, d=0.4, e=0.3, f=0.5, g=0.9), "set": "dev"}
    before["stories"]["g"]["key_sha256"], after["stories"]["g"]["key_sha256"] = (
        "sha256:1",
        "sha256:2",
    )
    for name, document in (("one", before), ("other", after)):
        (tmp_path / name).mkdir()
        (tmp_path / name / "scores.json").write_text(json.dumps(document), encoding="utf-8")
    assert evaluate.main(["compare", str(tmp_path / "one"), str(tmp_path / "other")]) == 0
    shown = capsys.readouterr().out
    assert "6 stories in both" in shown
    assert "not compared, their key changed: g" in shown
    assert (
        "verdict: noise\n(noise: no difference that this comparison can tell from chance)" in shown
    )


def test_an_evaluation_can_ask_for_the_second_research_round(
    root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Experiment E-06. The run of a story takes no setting from the shell of the
    evaluation, so the evaluation says it. The cache of the fixtures has no answer for
    the step that describes the company: a replay with two rounds asks for it, gets
    none, and is therefore no measurement."""
    evals = root / "evals"
    common = ["--cache", str(root / "cache"), "--runs", str(evals / "runs"),
              "--leaderboard", str(evals / "LEADERBOARD.md")]  # fmt: skip
    code = evaluate.main(["run", str(root / "bench" / "dev"), "--rounds", "2", *common])
    assert code == 4
    run_dir = max((evals / "runs").iterdir())
    metrics = json.loads((run_dir / "metrics.json").read_text(encoding="utf-8"))
    assert metrics["mode"] == "replay, two rounds" and metrics["unanswered"] > 0
    assert "two rounds" in (run_dir / "report.md").read_text(encoding="utf-8")
    capsys.readouterr()
    assert evaluate.main(["run", str(root / "bench" / "dev"), "--rounds", "3", *common]) == 2
    assert "usage" in capsys.readouterr().err


def test_an_evaluation_hands_the_settings_of_an_experiment_to_its_runs(
    root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Experiments E-07, E-08 and E-12. A run takes no setting from the shell of the
    evaluation, so a switch that is only exported never reaches it: the evaluation has
    an option for each, and every run says in its log what it was told."""
    run_dir = evaluated(root, "--no-estimates", "--second-judgement", "--judged", "3")
    metrics = json.loads((run_dir / "metrics.json").read_text(encoding="utf-8"))
    assert metrics["mode"] == (
        "replay, 3 candidates judged, no estimate aggregators, second judgement"
    )
    assert "3 candidates judged" in (run_dir / "report.md").read_text(encoding="utf-8")
    logs = sorted((run_dir / "stories").glob("*/run_log.json"))
    assert logs
    for log in logs:
        text = log.read_text(encoding="utf-8")
        for said in ("(E-07)", "(E-08)", "up to 3 candidates"):
            assert said in text, f"{log.parent.name}: {said}"
    # Without the options a run is told nothing, whatever the shell exports.
    usual = evaluated(root)
    assert json.loads((usual / "metrics.json").read_text(encoding="utf-8"))["mode"] == "replay"
    for log in (usual / "stories").glob("*/run_log.json"):
        assert "EXPERIMENT" not in log.read_text(encoding="utf-8")
    capsys.readouterr()
    evals = root / "evals"
    common = ["--cache", str(root / "cache"), "--runs", str(evals / "runs"),
              "--leaderboard", str(evals / "LEADERBOARD.md")]  # fmt: skip
    for unusable in ("0", "7", "many"):
        code = evaluate.main(["run", str(root / "bench" / "dev"), "--judged", unusable, *common])
        assert code == 2
    assert "--judged N" in capsys.readouterr().err


def test_a_research_only_evaluation_measures_retrieval_and_records_no_score(
    root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Milestone D4 is judged by two rates that need no judge: is an acceptable page
    fetched, is the deciding passage among the candidates."""
    run_dir = evaluated(root, "--research-only")
    shown = capsys.readouterr().out
    metrics = json.loads((run_dir / "metrics.json").read_text(encoding="utf-8"))
    assert metrics["mode"] == "replay, research only" and metrics["unanswered"] == 0
    rates = metrics["rates"]
    assert rates["points"] == 0 and rates["abstention"] == 1.0
    assert rates["evidence_page_fetched"] == rates["deciding_passage_found"] == 1.0
    assert metrics["intervals"]["deciding_passage_found"] == [1.0, 1.0]
    assert "acceptable evidence page fetched 100%" in shown
    assert "deciding passage among the candidates 100%" in shown
    report = (run_dir / "report.md").read_text(encoding="utf-8")
    assert "acceptable evidence page fetched" in report and "research only" in report
    evals = root / "evals"
    refused = evaluate.main(
        ["run", str(root / "bench" / "dev"), "--research-only", "--record", "no",
         "--cache", str(root / "cache"), "--runs", str(evals / "runs"),
         "--leaderboard", str(evals / "LEADERBOARD.md")]
    )  # fmt: skip
    assert refused == 2 and "no score" in capsys.readouterr().out
    assert (evals / "LEADERBOARD.md").read_text(encoding="utf-8") == BOARD


# --- A provider that refuses (found on 2026-11-27) --------------------------------------------


def test_calls_that_a_provider_refused_are_counted_by_their_kind() -> None:
    """A refusal is an answer that another try would get again: the key is not accepted,
    the account is at its limit, the request is not one the service takes."""
    log = {
        "calls": [
            {"kind": "model", "label": "claims", "status": "bad_request"},
            {"kind": "model", "label": "judge:S1:1", "status": "billing"},
            {"kind": "search", "query": "x", "status": "auth"},
            {"kind": "model", "label": "judge:S1:2", "status": "auth"},
            {"kind": "model", "label": "passage:S1:1", "status": "ok"},
            {"kind": "model", "label": "passage:S1:2", "status": "rate_limit"},
            {"kind": "model", "label": "passage:S1:3", "status": "timeout"},
            {"kind": "model", "label": "passage:S1:4", "status": "not_cached"},
            {"kind": "model", "label": "passage:S1:5", "status": "not_found"},
            "not a call",
        ]
    }
    assert evaluate.refusals(log) == {"auth": 2, "bad_request": 1, "billing": 1, "not_found": 1}
    assert evaluate.refusals({"calls": None}) == {}
    assert evaluate.refusals({}) == {}


def test_the_refusals_of_a_run_are_read_from_its_log(tmp_path: Path) -> None:
    story = bench.BenchStory(
        "fx-en-1", FIXTURES / "stories" / "fx-en-1.json", FIXTURES / "stories" / "fx-en-1.key.json"
    )
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    calls = [
        {"kind": "model", "label": "claims", "status": "bad_request"},
        {"kind": "search", "query": "x", "status": "auth"},
    ]
    (run_dir / "run_log.json").write_text(json.dumps({"status": "completed", "calls": calls}))
    result = evaluate.score_story(story, run_dir, load_kit(REPO_ROOT), TEXTS.get, 0)
    assert result.refused == {"auth": 1, "bad_request": 1}
    clean = evaluate.score_story(story, tmp_path / "no-run", load_kit(REPO_ROOT), TEXTS.get, 1)
    assert clean.refused == {}


def test_an_evaluation_whose_runs_a_provider_refused_is_no_measurement(
    root: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """On 2026-11-27 the account of the model provider was at its usage limit. Seven of
    eight stories were refused at their first call, and the evaluation printed "11 of
    131 points" and ended with 0 as after any run. Here two calls of one story are
    refused: the evaluation says so first, writes it into its report, records no row
    and ends with a code of its own."""
    import dataclasses

    scored = evaluate.score_story

    def with_refusals(story: Any, *rest: Any, **more: Any) -> Any:
        result = scored(story, *rest, **more)
        if story.story_id == sorted(s.story_id for s in bench.verified(root / "bench" / "dev"))[0]:
            return dataclasses.replace(result, refused={"bad_request": 2})
        return result

    monkeypatch.setattr(evaluate, "score_story", with_refusals)
    evals = root / "evals"
    before = (evals / "LEADERBOARD.md").read_text(encoding="utf-8")
    code = evaluate.main(
        ["run", str(root / "bench" / "dev"), "--name", "refused", "--cache", str(root / "cache"),
         "--runs", str(evals / "runs"), "--leaderboard", str(evals / "LEADERBOARD.md"),
         "--record", "must not be written"]
    )  # fmt: skip
    assert code == 5
    said = capsys.readouterr().out
    (verdict,) = [line for line in said.splitlines() if line.startswith("NOT A MEASUREMENT")]
    assert verdict.startswith(
        "NOT A MEASUREMENT: a provider refused 2 calls (bad_request: 2) in 1 of "
    )
    assert "Nothing is recorded." in verdict
    assert "points, normalised" not in said, "no score is printed for such a run"
    assert (evals / "LEADERBOARD.md").read_text(encoding="utf-8") == before
    run_dir = max((evals / "runs").iterdir())
    metrics = json.loads((run_dir / "metrics.json").read_text(encoding="utf-8"))
    assert metrics["refused"] == {"calls": {"bad_request": 2}, "stories": 1}
    report = (run_dir / "report.md").read_text(encoding="utf-8")
    assert "**A provider refused 2 calls (bad_request: 2) in 1 of " in report
    assert report.index("A provider refused") < report.index("## Rates")
    # A run nobody refused says nothing of the kind and ends as before.
    monkeypatch.setattr(evaluate, "score_story", scored)
    usual = evaluated(root)
    assert json.loads((usual / "metrics.json").read_text(encoding="utf-8"))["refused"] == {
        "calls": {},
        "stories": 0,
    }
    assert "refused" not in (usual / "report.md").read_text(encoding="utf-8")
    assert "NOT A MEASUREMENT" not in capsys.readouterr().out


def test_a_story_whose_search_provider_was_replaced_says_so(tmp_path: Path) -> None:
    """Review of D6: a number measured partly with another provider has to say it where
    the number is read, not only in the run log."""
    story = bench.BenchStory(
        "fx-en-1", FIXTURES / "stories" / "fx-en-1.json", FIXTURES / "stories" / "fx-en-1.key.json"
    )
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    calls = [
        {"kind": "search", "provider": "one", "status": "billing", "replaced_by": "two"},
        {"kind": "search", "provider": "two", "status": "ok"},
    ]
    (run_dir / "run_log.json").write_text(json.dumps({"calls": calls}), encoding="utf-8")
    result = evaluate.score_story(story, run_dir, load_kit(REPO_ROOT), TEXTS.get)
    assert result.replaced_search == 1 and result.refused == {}
    source = Path(evaluate.__file__).read_text(encoding="utf-8")
    assert "search provider replaced in" in source and "result.replaced_search" in source


def test_the_cap_of_a_day_is_an_option_of_the_command_and_nothing_else(root: Path) -> None:
    """Decision D-080: Johannes may lift the cap of a day. The evaluation takes it as an
    option of its command; without the option the brief's cap holds."""
    from redflag import ledger

    spent = ledger.summary(REPO_ROOT / ledger.LEDGER, date.today())
    said: list[str] = []
    code = evaluate.run_set(
        root / "bench" / "dev",
        name="cap",
        live=True,
        cache_dir=root / "cache",
        runs_dir=root / "evals" / "runs",
        leaderboard=root / "evals" / "LEADERBOARD.md",
        note=None,
        jobs=1,
        salts="",
        root=REPO_ROOT,
        out=said.append,
        day_cap_eur=spent.today_eur + 1.0,  # inside the reserve below such a cap
    )
    assert code == 3 and "too close to a cap" in said[-1]
    assert evaluate.main(["run", str(root / "bench" / "dev"), "--day-cap", "many"]) == 2


def test_the_report_says_what_a_story_costs_on_average_and_at_most(
    recorded: tuple[Path, Path, str],
) -> None:
    """Feature F-122. At full price: what the cache answered counts as if it had been paid."""
    _root, run_dir, _shown = recorded
    cost = json.loads((run_dir / "metrics.json").read_text(encoding="utf-8"))["cost"]
    assert cost["max_per_story_usd"] >= cost["per_story_usd"] >= 0
    report = (run_dir / "report.md").read_text(encoding="utf-8")
    line = next(line for line in report.splitlines() if line.startswith("| cost |"))
    assert f"{cost['per_story_usd']:.3f} USD per story at full price on average" in line
    assert f"{cost['max_per_story_usd']:.3f} USD at most" in line
    assert evaluate._most({"per_story_usd": 0.5}) == "", "an older run has no such number"


def test_a_switch_that_turns_a_default_off_tells_the_runs_so(root: Path) -> None:
    """Found on 4 December: `--no-pitch-context` and `--no-latest-query` handed the runs a
    "1", which for a setting that is on by default means on. Two comparisons of that day
    compared a run with itself."""
    run_dir = evaluated(root, "--no-pitch-context", "--no-latest-query")
    logs = sorted((run_dir / "stories").glob("*/run_log.json"))
    assert logs
    for log in logs:
        text = log.read_text(encoding="utf-8")
        for said in ("(E-32)", "(E-34)"):
            assert said in text, f"{log.parent.name}: the run was not told {said}"
    usual = evaluated(root)
    for log in (usual / "stories").glob("*/run_log.json"):
        assert "(E-32)" not in log.read_text(encoding="utf-8")


def test_an_evaluation_can_tell_its_runs_to_read_claimed_limits_loosely(root: Path) -> None:
    """Experiment E-39. On by default: the option turns it off, with a "0"."""
    run_dir = evaluated(root, "--no-strict-limits")
    logs = sorted((run_dir / "stories").glob("*/run_log.json"))
    assert logs
    for log in logs:
        assert "(E-39)" in log.read_text(encoding="utf-8"), log.parent.name
