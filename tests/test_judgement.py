"""Judgement and decision (stages S7 and S8, brief 6.6; features F-095, F-096, F-099, F-100).

The judge answers the fixed questions and copies out what its answer rests on. Code
decides the mechanism, compares the figures by the 20% rule, and turns each judged
candidate into what the decision of the sentence weighs. The pipeline judges every
candidate up to its limit and gives the entry with the highest expected value.
"""

from __future__ import annotations

import dataclasses
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from redflag.decision import Stance
from redflag.judge import (
    OTHER_UNIT,
    SCHEMA,
    SHORT_OF_LIMIT,
    SUPERLATIVE_NEEDS_A_LISTED_SOURCE,
    decide,
)
from redflag.output import Judgement
from redflag.pipeline import JUDGED_AT_MOST, run_pipeline
from redflag.prompts import load as load_prompt
from tests.test_stages import (
    CONTRADICTS,
    FOUND,
    FULL,
    NEITHER,
    PAGES,
    REGISTRY,
    SEARCHES,
    STORY,
    Bench,
    Board,
)

UE = "\N{LATIN SMALL LETTER U WITH DIAERESIS}"
QUOTE = "In the financial year 2019 Acme Sensors GmbH employed 140 people on average."
CLAIM = "The company employs more than 200 people."
NAMES = ("Acme Sensors GmbH", "Acme Sensors")
#: A numeric contradiction with everything the judge copies out for it.
NUMERIC = {
    **CONTRADICTS,
    "claimed_value": "more than 200",
    "source_value": "140 people",
    "source_period": "financial year 2019",
    "named": "",
    "term": "",
    "lower_is_better": False,
    "doubts": [],
    "reasons": {"entity": "the same company", "metric": "headcount", "period": "", "scope": ""},
}
AGREES = {**NUMERIC, "stance": "supports", "mechanism": "none", "source_value": "190 people"}


def judged(answer: dict[str, Any], speaker: str = "source", **context: Any) -> Any:
    context = {"quote": QUOTE, "claim": CLAIM, "subjects": NAMES, **context}
    return decide(answer, speaker, **context)


# --- The questions (feature F-095) ------------------------------------------------------------


def test_the_judge_is_asked_each_question_of_the_brief_with_a_reason() -> None:
    prompt = load_prompt("judge")
    properties = SCHEMA["properties"]
    assert isinstance(properties, dict)
    for question in ("same_entity", "same_metric", "same_period", "same_scope", "source_says"):
        assert question in properties and question in prompt.system
        assert question in SCHEMA["required"]  # type: ignore[operator]
    assert set(properties["reasons"]["properties"]) == {"entity", "metric", "period", "scope"}
    for copied in ("claimed_value", "source_value", "source_period", "named", "term", "doubts"):
        assert copied in properties and f"- {copied}:" in prompt.system
    assert "copy, do not paraphrase" in prompt.system


def test_what_the_judge_copies_out_is_not_required_so_that_an_older_answer_still_counts() -> None:
    """The recordings of runs before milestone D5 hold answers without these fields."""
    assert SCHEMA["required"] == [
        "same_entity", "same_metric", "same_period", "same_scope",
        "source_says", "stance", "mechanism", "reason",
    ]  # fmt: skip
    verdict = judged(CONTRADICTS)
    assert verdict.judgement is Judgement.CONTRADICTED
    assert verdict.signal is not None and verdict.signal.doubts == 0
    assert verdict.signal.ratio is None


@pytest.mark.parametrize("question", ["same_entity", "same_metric", "same_period", "same_scope"])
def test_each_question_decides(question: str) -> None:
    """A numeric comparison needs all four; a support too (brief 6.5)."""
    assert judged({**NUMERIC, question: False}).judgement is Judgement.NOT_VERIFIABLE
    assert judged({**AGREES, question: False}).judgement is Judgement.NOT_VERIFIABLE
    assert judged(NUMERIC).judgement is Judgement.CONTRADICTED
    assert judged(AGREES).judgement is Judgement.SUPPORTED


# --- The mechanism, by code (feature F-096) ---------------------------------------------------


def test_a_numeric_contradiction_is_one_by_the_figures() -> None:
    verdict = judged(NUMERIC)
    assert (verdict.judgement, verdict.mechanism) == (Judgement.CONTRADICTED, "numeric")
    assert "70.0%" in verdict.reason, "the comparison of code is part of the reason"
    signal = verdict.signal
    assert signal is not None
    assert (signal.stance, signal.mechanism) == (Stance.CONTRADICTS, "numeric")
    assert signal.ratio == pytest.approx(0.7)


@pytest.mark.parametrize(
    ("claimed", "source", "contradicted"),
    [
        ("25", "20.0", False),  # exactly 80% is not below 80%
        ("25", "19.9", True),
        ("over 100", "81", False),
        ("over 100", "79", True),
        ("200", "140", True),
        ("200", "170", False),
        ("200", "260", False),  # the source is above the claim: no red flag
    ],
)
def test_a_judge_whose_arithmetic_does_not_hold_is_not_followed(
    claimed: str, source: str, contradicted: bool
) -> None:
    """The boundary cases of brief 6.5, through the judge: the model says "contradicts"
    every time, and code keeps it only where the figures say so."""
    answer = {**NUMERIC, "claimed_value": claimed, "source_value": source}
    verdict = judged(answer, quote=f"The figure was {source} in that year.")
    if contradicted:
        assert (verdict.judgement, verdict.mechanism) == (Judgement.CONTRADICTED, "numeric")
    else:
        assert verdict.judgement is Judgement.NOT_VERIFIABLE
        assert verdict.signal is None
        assert verdict.reason.startswith("no numeric contradiction")


def test_a_support_that_the_figures_contradict_is_none() -> None:
    verdict = judged({**AGREES, "source_value": "140 people"})
    assert verdict.judgement is Judgement.NOT_VERIFIABLE
    assert "by the figures it is none" in verdict.reason


@pytest.mark.parametrize(
    ("claimed", "source"),
    [
        ("April 2013", "April 12, 2013"),
        ("April 2013", "12 April"),
        ("2013", "24. August 2013"),
        ("in March 2013", "on 4 March 2013"),
    ],
)
def test_a_date_is_not_a_figure_for_the_20_percent_rule(claimed: str, source: str) -> None:
    """A day of the month is no share of a year: a support that names the same date in
    more detail stays a support (run 20261127-dev-d5-3 withheld four of them)."""
    answer = {**AGREES, "claimed_value": claimed, "source_value": source}
    verdict = judged(answer, quote=f"Acme Sensors opened the plant on {source}.")
    assert verdict.judgement is Judgement.SUPPORTED


def test_a_year_among_figures_is_still_compared() -> None:
    """Only a date is left out: a head count of two thousand is a figure."""
    answer = {**AGREES, "claimed_value": "about 2000", "source_value": "1,200 in March 2013"}
    verdict = judged(answer, quote="Acme Sensors employed 1,200 in March 2013.")
    assert verdict.judgement is Judgement.NOT_VERIFIABLE
    assert "by the figures it is none" in verdict.reason


def test_figures_are_read_the_way_the_page_writes_them() -> None:
    """A German page writes 1.130 for one thousand one hundred and thirty."""
    german = f"Im Gesch{UE}ftsjahr 2019 besch{UE}ftigte Acme Sensors 1.130 Mitarbeiter, 3,5 % mehr."
    answer = {**NUMERIC, "claimed_value": "more than 2,000", "source_value": "1.130 Mitarbeiter"}
    verdict = judged(answer, quote=german)
    assert verdict.judgement is Judgement.CONTRADICTED
    assert verdict.signal is not None and verdict.signal.ratio == pytest.approx(0.565)
    # "3,679" is three and a bit on a page that writes "13,2 Prozent", and 3,679 elsewhere.
    billions = {**NUMERIC, "claimed_value": "about 5 billion", "source_value": "3,679 Milliarden"}
    page = "Der Umsatz von Acme Sensors stieg um 13,2 Prozent auf 3,679 Milliarden Franken."
    read = judged(billions, quote=page)
    assert read.judgement is Judgement.CONTRADICTED
    assert read.signal is not None and read.signal.ratio == pytest.approx(0.7358)
    # And the claimed figure the way its sentence writes it: 1,250 billions are one and a
    # quarter where the sentence goes on with "3,1 Prozent".
    close = {**NUMERIC, "claimed_value": "1,250 Milliarden", "source_value": "1,1 Milliarden"}
    sentence = "Der Umsatz lag bei 1,250 Milliarden Euro, 3,1 Prozent mehr als im Vorjahr."
    held = judged(close, quote="Acme Sensors setzte 1,1 Milliarden Euro um.", claim=sentence)
    assert held.judgement is Judgement.NOT_VERIFIABLE
    assert held.reason.startswith("no numeric contradiction")


def test_where_less_is_better_a_higher_source_value_contradicts() -> None:
    churn = {**NUMERIC, "claimed_value": "2%", "source_value": "3%", "lower_is_better": True}
    verdict = judged(churn, quote="Customer churn at Acme Sensors was 3% in that year.")
    assert verdict.judgement is Judgement.CONTRADICTED
    # Turned so that below 1 is worse than the claim, as for any other figure.
    assert verdict.signal is not None and verdict.signal.ratio == pytest.approx(2 / 3)
    lower = {**churn, "source_value": "1.5%"}
    assert judged(lower, quote="Churn was 1.5% in that year.").judgement is (
        Judgement.NOT_VERIFIABLE
    )


def test_figures_that_code_cannot_compare_leave_the_models_word_with_a_doubt() -> None:
    other_unit = {**NUMERIC, "claimed_value": "\N{EURO SIGN}5 million", "source_value": "12%"}
    verdict = judged(other_unit, quote="Its margin was 12% in that year.")
    assert verdict.judgement is Judgement.CONTRADICTED
    assert verdict.signal is not None
    assert verdict.signal.doubts == 1 and verdict.signal.ratio is None
    # A figure only one side names is no comparison, and no doubt either.
    one_side = judged({**NUMERIC, "claimed_value": ""})
    assert one_side.signal is not None and one_side.signal.doubts == 0


def test_a_definitional_and_a_superlative_contradiction_are_the_models_to_see() -> None:
    """Code checks what each needs to be the same, and that the quote holds the proof."""
    no_figures = {"source_value": "", "claimed_value": ""}
    definitional = {**NUMERIC, **no_figures, "mechanism": "definitional", "same_metric": False,
                    "term": "registered users"}  # fmt: skip
    with_term = judged(definitional, quote="Acme Sensors counts 1.2 million registered users.")
    assert (with_term.judgement, with_term.mechanism) == (Judgement.CONTRADICTED, "definitional")
    assert with_term.signal is not None and with_term.signal.fact_in_quote
    without = judged(definitional, quote="Acme Sensors counts everyone who ever signed up.")
    assert without.signal is not None and not without.signal.fact_in_quote

    superlative = {**NUMERIC, **no_figures, "mechanism": "superlative", "named": "Bolt Sensorik"}
    naming = judged(superlative, quote="Bolt Sensorik remains the largest maker of sensors.")
    assert (naming.judgement, naming.mechanism) == (Judgement.CONTRADICTED, "superlative")
    assert naming.signal is not None and naming.signal.fact_in_quote
    assert naming.signal.names_subject, "the competitor is what the quote is about"
    silent = judged(superlative, quote="Another maker remains the largest in that market.")
    assert silent.signal is not None
    assert not silent.signal.fact_in_quote and not silent.signal.names_subject


# --- What the decision weighs (feature F-161) -------------------------------------------------


def test_the_deciding_figure_has_to_be_in_the_quote() -> None:
    there = judged(NUMERIC)
    assert there.signal is not None and there.signal.fact_in_quote
    elsewhere = judged(NUMERIC, quote="Acme Sensors GmbH is a maker of sensors in Bavaria.")
    assert elsewhere.signal is not None and not elsewhere.signal.fact_in_quote


def test_a_quote_names_what_it_is_about_or_it_does_not() -> None:
    assert judged(NUMERIC).signal.names_subject  # type: ignore[union-attr]
    nameless = judged(NUMERIC, quote="The company employed 140 people on average in 2019.")
    assert nameless.signal is not None and not nameless.signal.names_subject


def test_rows_of_a_table_are_no_running_text() -> None:
    assert judged(NUMERIC).signal.prose  # type: ignore[union-attr]
    rows = judged(NUMERIC, quote="Employees 140 138 131 127 -")
    assert rows.signal is not None and not rows.signal.prose


def test_the_period_of_the_source_is_read() -> None:
    assert judged(NUMERIC).signal.period_end == date(2019, 12, 31)  # type: ignore[union-attr]
    unsaid = judged({**NUMERIC, "source_period": ""})
    assert unsaid.signal is not None and unsaid.signal.period_end is None
    unreadable = judged({**NUMERIC, "source_period": "some time ago"})
    assert unreadable.signal is not None and unreadable.signal.period_end is None


def test_a_source_without_a_stated_period_is_as_recent_as_its_page() -> None:
    """Where the judge names no period, the day the page was published stands for how
    recent its data is (in run 20261127-dev-d5-3, 57 of 125 judgements named none, and
    a sentence was contradicted with a figure five years old)."""
    unsaid = judged({**NUMERIC, "source_period": ""}, published="2021-11-10")
    assert unsaid.signal is not None and unsaid.signal.period_end == date(2021, 11, 10)
    stated = judged(NUMERIC, published="2021-11-10")
    assert stated.signal is not None and stated.signal.period_end == date(2019, 12, 31)
    for unreadable in ("", "last autumn", "2021-13-40"):
        verdict = judged({**NUMERIC, "source_period": ""}, published=unreadable)
        assert verdict.signal is not None and verdict.signal.period_end is None


def test_only_a_doubt_about_a_question_that_matters_counts() -> None:
    doubted = judged({**NUMERIC, "doubts": ["period", "scope"]})
    assert doubted.signal is not None and doubted.signal.doubts == 2
    # A definitional contradiction does not need the same period.
    definitional = {**NUMERIC, "mechanism": "definitional", "doubts": ["period", "entity"]}
    verdict = judged(definitional)
    assert verdict.signal is not None and verdict.signal.doubts == 1


def test_tier_and_voice_come_from_the_source() -> None:
    primary = judged(NUMERIC, "reported", tier=1)
    assert primary.signal is not None
    assert (primary.signal.tier, primary.signal.independent) == (1, False)
    own_voice = judged(NUMERIC, "source")
    assert own_voice.signal is not None
    assert (own_voice.signal.tier, own_voice.signal.independent) == (3, True)


def test_a_source_above_the_claim_shows_that_it_understates() -> None:
    """Direction is information (brief 2.2, feature F-100)."""
    higher = judged({**AGREES, "source_value": "260 people"})
    assert higher.judgement is Judgement.SUPPORTED
    assert higher.signal is not None and higher.signal.understates
    level = judged(AGREES)
    assert level.signal is not None and not level.signal.understates


def test_a_contradiction_by_a_limit_is_marked() -> None:
    """ "More than 100" read as a little over 100 (decision D-053)."""
    limit = judged(
        {**NUMERIC, "source_value": "more than 100"},
        quote="Acme Sensors GmbH employs more than 100 people.",
    )
    assert limit.judgement is Judgement.CONTRADICTED
    assert limit.signal is not None and limit.signal.by_limit
    assert not judged(NUMERIC).signal.by_limit  # type: ignore[union-attr]


def test_what_settles_nothing_gives_no_signal() -> None:
    for answer, speaker in ((NEITHER, "source"), (NUMERIC, "own"), (AGREES, "reported")):
        verdict = judged(answer, speaker)
        assert verdict.judgement is Judgement.NOT_VERIFIABLE
        assert verdict.signal is None


# --- The pipeline: every candidate, then the decision -----------------------------------------

OTHER = "https://other.example/page"
OFFICE = "https://www.destatis.de/DE/Themen/sensoren.html"
TWO = [OTHER, REGISTRY]


def two_candidates(tmp_path: Path, first: dict[str, Any], second: dict[str, Any]) -> Any:
    """S2 with two candidates, the page ``OTHER`` first, judged as given."""
    answers = {
        **FULL,
        "passage:S2:1": FOUND,
        "passage:S2:2": FOUND,
        "judge:S2:1": first,
        "judge:S2:2": second,
    }
    searches = {**SEARCHES, "Acme Sensors employees": TWO, "Acme Sensors Mitarbeiter": TWO}
    return Bench(tmp_path, answers, searches, {**PAGES, OTHER: PAGES[REGISTRY]})


def test_a_candidate_is_judged_also_after_another_has_settled_the_claim(tmp_path: Path) -> None:
    bench = two_candidates(tmp_path, CONTRADICTS, CONTRADICTS)
    board = Board()
    run_pipeline(STORY, bench.tools, board)
    judged_labels = [label for label in bench.provider.labels() if label.startswith("judge:S2:")]
    assert judged_labels == ["judge:S2:1", "judge:S2:2"]
    assert JUDGED_AT_MOST >= 2
    assert board.entries["S2"][0] is Judgement.CONTRADICTED
    (policy,) = [event for event in bench.events("policy") if event["sentence"] == "S2"]
    assert policy["candidates"] == 2
    assert policy["judgement"] == "contradicted"
    assert 0 < policy["p"] < 1 and 0 < policy["q"] < 1 and policy["value"] > 0  # type: ignore[operator]


def test_the_quote_that_states_the_deciding_figure_is_the_one_cited(tmp_path: Path) -> None:
    """The first candidate contradicts by a figure its quote does not hold: it stands in
    the lines around the quote. The second holds it."""
    beside = {**NUMERIC, "claimed_value": "200", "source_value": "97 people"}
    inside = {**NUMERIC, "claimed_value": "200"}
    bench = two_candidates(tmp_path, beside, inside)
    board = Board()
    run_pipeline(STORY, bench.tools, board)
    judgement, candidate = board.entries["S2"]
    assert judgement is Judgement.CONTRADICTED
    assert candidate is not None and candidate.evidence.url == REGISTRY
    (policy,) = [event for event in bench.events("policy") if event["sentence"] == "S2"]
    assert policy["cited"] == REGISTRY


def test_of_two_alike_the_first_is_cited(tmp_path: Path) -> None:
    bench = two_candidates(tmp_path, NUMERIC, NUMERIC)
    board = Board()
    run_pipeline(STORY, bench.tools, board)
    assert board.entries["S2"][1].evidence.url == OTHER  # type: ignore[union-attr]


def test_a_weaker_source_does_not_overrule_a_primary_one(tmp_path: Path) -> None:
    """A statistics office agrees with the claim and a site nobody knows contradicts it."""
    agrees = {**AGREES, "claimed_value": "200"}
    answers = {
        **FULL,
        "passage:S2:1": FOUND,
        "passage:S2:2": FOUND,
        "judge:S2:1": {**NUMERIC, "claimed_value": "200"},
        "judge:S2:2": agrees,
    }
    both = [OTHER, OFFICE]
    searches = {**SEARCHES, "Acme Sensors employees": both, "Acme Sensors Mitarbeiter": both}
    office_page = PAGES[REGISTRY].replace("140 people", "190 people")
    pages = {**PAGES, OTHER: PAGES[REGISTRY], OFFICE: office_page}
    answers["passage:S2:2"] = {**FOUND, "anchor": "190 people"}
    bench = Bench(tmp_path, answers, searches, pages)
    board = Board()
    run_pipeline(STORY, bench.tools, board)
    judgement, candidate = board.entries["S2"]
    assert judgement is Judgement.SUPPORTED
    assert candidate is not None and candidate.evidence.url == OFFICE
    signals = [e["signal"] for e in bench.events("judgement") if e["sentence"] == "S2"]
    assert [signal["tier"] for signal in signals] == [3, 1]  # type: ignore[index]


def test_where_nothing_is_to_be_gained_no_judgement_is_given(tmp_path: Path) -> None:
    """One candidate that contradicts by a figure code cannot compare and that its quote
    does not hold, from a judge who doubts every answer: the expected value of
    "contradicted" is below zero, and nothing supports."""
    shaky = {
        **NUMERIC,
        "claimed_value": "\N{EURO SIGN}5 million",
        "source_value": "12%",
        "doubts": ["entity", "metric", "period", "scope"],
    }
    bench = Bench(tmp_path, {**FULL, "judge:S2:1": shaky}, SEARCHES)
    board = Board()
    run_pipeline(STORY, bench.tools, board)
    assert "S2" not in board.entries
    (policy,) = [event for event in bench.events("policy") if event["sentence"] == "S2"]
    assert policy["judgement"] == "not_verifiable" and policy["cited"] is None
    assert policy["value"] == 0
    (decision,) = [event for event in bench.events("decision") if event["sentence"] == "S2"]
    assert decision["judgement"] == "not_verifiable" and decision["url"] is None
    assert str(decision["reason"]).startswith("nothing to gain: p=")
    # The same answer from a judge without doubts is worth giving.
    sure = Bench(tmp_path / "sure", {**FULL, "judge:S2:1": {**shaky, "doubts": []}}, SEARCHES)
    board = Board()
    run_pipeline(STORY, sure.tools, board)
    assert board.entries["S2"][0] is Judgement.CONTRADICTED


def test_every_contradiction_carries_its_mechanism_in_the_trace(tmp_path: Path) -> None:
    bench = Bench(tmp_path, FULL, SEARCHES)
    run_pipeline(STORY, bench.tools, Board())
    decisions = [e for e in bench.events("decision") if e["judgement"] == "contradicted"]
    assert len(decisions) == 2
    for decision in decisions:
        assert decision["mechanism"] in ("numeric", "definitional", "superlative")
    for event in bench.events("judgement"):
        assert event["mechanism"] in ("numeric", "definitional", "superlative", "none")
        assert event["reason"]


# --- A second judgement of borderline cases (feature F-102, experiment E-08) ------------------

#: 150 against a claimed 200: a contradiction by the model's word that the figures do
#: not bear would be dropped, so the borderline case here is 155 of 200 read as 77.5%.
NEAR = {**NUMERIC, "claimed_value": "200", "source_value": "155 people"}
#: A paragraph of two sentences: the quote is the first, the second is its context.
NEAR_PAGE = {
    **PAGES,
    REGISTRY: (
        "Register of companies\n"
        "In the financial year 2025 Acme Sensors GmbH employed 155 people on average and"
        " reported revenue of 12.4 million euros. The year before, the register had shown a"
        " smaller workforce and a lower revenue for the same company at the same site.\n"
        "Imprint"
    ),
}


def twice(tmp_path: Path, first: dict[str, Any], alone: dict[str, Any] | None) -> Any:
    """S2 with one candidate, judged as ``first`` and, shown alone, as ``alone``."""
    answers = {**FULL, "passage:S2:1": {**FOUND, "anchor": "155 people"}, "judge:S2:1": first}
    if alone is not None:
        answers["judge:S2:1:alone"] = alone
    tmp_path.mkdir(parents=True, exist_ok=True)
    bench = Bench(tmp_path, answers, SEARCHES, NEAR_PAGE)
    bench.tools = dataclasses.replace(bench.tools, second_judgement=True)
    return bench


def test_the_judge_is_told_when_a_page_was_published(tmp_path: Path) -> None:
    """A passage without a stated period is weighed by the day of its page."""
    lines = NEAR_PAGE[REGISTRY].split("\n")
    page = "\n".join([lines[0], "Published: 12 February 2026", *lines[1:]])
    found = {**FOUND, "anchor": "155 people", "first_segment": 3, "last_segment": 3}
    answers = {**FULL, "passage:S2:1": found, "judge:S2:1": {**NEAR, "source_period": ""}}
    bench = Bench(tmp_path, answers, SEARCHES, {**NEAR_PAGE, REGISTRY: page})
    run_pipeline(STORY, bench.tools, Board())
    (judgement,) = [e for e in bench.events("judgement") if e["sentence"] == "S2"]
    assert judgement["signal"]["period_end"] == "2026-02-12"


def test_a_support_and_a_time_of_day_carry_the_day_of_the_page() -> None:
    unsaid = {**AGREES, "source_period": ""}
    verdict = judged(unsaid, published="2021-11-10T08:30:00+00:00")
    assert verdict.judgement is Judgement.SUPPORTED
    assert verdict.signal is not None and verdict.signal.period_end == date(2021, 11, 10)


def s2_labels(bench: Any) -> list[str]:
    return [label for label in bench.provider.labels() if label.startswith("judge:S2:")]


def test_a_second_judgement_is_not_asked_for_unless_a_run_is_told_to(tmp_path: Path) -> None:
    bench = twice(tmp_path, NEAR, NEAR)
    bench.tools = dataclasses.replace(bench.tools, second_judgement=False)
    board = Board()
    run_pipeline(STORY, bench.tools, board)
    assert s2_labels(bench) == ["judge:S2:1"]
    assert board.entries["S2"][0] is Judgement.CONTRADICTED
    assert Bench(tmp_path / "usual", FULL, SEARCHES).tools.second_judgement is False


def test_a_borderline_judgement_is_asked_for_again_with_the_quote_alone(tmp_path: Path) -> None:
    bench = twice(tmp_path, NEAR, NEAR)
    board = Board()
    run_pipeline(STORY, bench.tools, board)
    assert s2_labels(bench) == ["judge:S2:1", "judge:S2:1:alone"]
    first, second = (r for r in bench.provider.asked if r.label.startswith("judge:S2:"))
    quote = board.entries["S2"][1].evidence.quote  # type: ignore[union-attr]
    assert f"<passage>\n\n>>> {quote}\n\n</passage>" in second.user, "nothing around the quote"
    assert "The year before, the register had shown" in first.user
    assert "The year before" not in second.user
    again = [e for e in bench.events("judgement") if e["sentence"] == "S2" and e.get("second")]
    assert len(again) == 1 and again[0]["agrees"] is True
    # The judge agrees with itself: the entry and its estimate are what they were.
    assert board.entries["S2"][0] is Judgement.CONTRADICTED
    (policy,) = [event for event in bench.events("policy") if event["sentence"] == "S2"]
    once = twice(tmp_path / "once", NEAR, NEAR)
    once.tools = dataclasses.replace(once.tools, second_judgement=False)
    run_pipeline(STORY, once.tools, Board())
    (before,) = [event for event in once.events("policy") if event["sentence"] == "S2"]
    assert policy["p"] == before["p"]


def test_a_judge_that_disagrees_with_itself_lowers_the_confidence(tmp_path: Path) -> None:
    agreeing = twice(tmp_path / "a", NEAR, NEAR)
    run_pipeline(STORY, agreeing.tools, Board())
    (sure,) = [event for event in agreeing.events("policy") if event["sentence"] == "S2"]

    disagreeing = twice(tmp_path / "b", NEAR, NEITHER)
    board = Board()
    run_pipeline(STORY, disagreeing.tools, board)
    (unsure,) = [event for event in disagreeing.events("policy") if event["sentence"] == "S2"]
    assert unsure["p"] < sure["p"], "one doubt more"  # type: ignore[operator]
    assert unsure["value"] < sure["value"]  # type: ignore[operator]
    again = [e for e in disagreeing.events("judgement") if e.get("second")]
    assert len(again) == 1 and again[0]["agrees"] is False
    assert again[0]["result"] == "not_verifiable"
    # Another mechanism is a disagreement as well.
    other = twice(tmp_path / "c", NEAR, {**NEAR, "mechanism": "definitional"})
    run_pipeline(STORY, other.tools, Board())
    (changed,) = [event for event in other.events("policy") if event["sentence"] == "S2"]
    assert changed["p"] == unsure["p"]


def test_a_judgement_that_is_not_borderline_is_not_asked_for_again(tmp_path: Path) -> None:
    clear = {**NUMERIC, "claimed_value": "200"}  # 140 of 200: far from the limit
    answers = {**FULL, "judge:S2:1": clear, "judge:S2:1:alone": NEITHER}
    # The same page with a second sentence, so that the quote has lines around it.
    far = {**NEAR_PAGE, REGISTRY: NEAR_PAGE[REGISTRY].replace("155 people", "140 people")}
    bench = Bench(tmp_path, answers, SEARCHES, far)
    bench.tools = dataclasses.replace(bench.tools, second_judgement=True)
    board = Board()
    run_pipeline(STORY, bench.tools, board)
    assert s2_labels(bench) == ["judge:S2:1"]
    assert board.entries["S2"][0] is Judgement.CONTRADICTED


def test_a_second_judgement_that_cannot_be_had_changes_nothing(tmp_path: Path) -> None:
    bench = twice(tmp_path, NEAR, None)
    board = Board()
    run_pipeline(STORY, bench.tools, board)
    assert s2_labels(bench)[:2] == ["judge:S2:1", "judge:S2:1:alone"]
    assert board.entries["S2"][0] is Judgement.CONTRADICTED
    problems = [e for e in bench.events("problem") if e.get("step") == "judge again"]
    assert len(problems) == 1
    assert not [e for e in bench.events("judgement") if e.get("second")]


def test_a_quote_that_is_its_whole_paragraph_is_not_shown_a_second_time(tmp_path: Path) -> None:
    """There is nothing to leave out: the judge has seen the quote alone already."""
    whole = {**PAGES, REGISTRY: PAGES[REGISTRY].replace("140 people", "155 people")}
    answers = {
        **FULL,
        "passage:S2:1": {**FOUND, "anchor": "155 people"},
        "judge:S2:1": NEAR,
        "judge:S2:1:alone": NEITHER,
    }
    bench = Bench(tmp_path, answers, SEARCHES, whole)
    bench.tools = dataclasses.replace(bench.tools, second_judgement=True)
    board = Board()
    run_pipeline(STORY, bench.tools, board)
    assert s2_labels(bench) == ["judge:S2:1"]
    assert board.entries["S2"][0] is Judgement.CONTRADICTED


# --- How many candidates the judge sees (experiment E-12) -------------------------------------


def test_the_judge_sees_as_many_candidates_as_the_run_is_told(tmp_path: Path) -> None:
    urls = [f"https://site{n}.example/" for n in range(5)]
    answers = {
        **FULL,
        **{f"passage:S2:{n}": FOUND for n in range(1, 6)},
        **{f"judge:S2:{n}": NEITHER for n in range(1, 6)},
        "judge:S2:5": CONTRADICTS,
    }
    searches = {**SEARCHES, "Acme Sensors employees": urls}
    pages = {**PAGES, **dict.fromkeys(urls, PAGES[REGISTRY])}
    fewer = Bench(tmp_path / "fewer", answers, searches, pages)
    fewer.tools = dataclasses.replace(fewer.tools, judged_at_most=3)
    board = Board()
    run_pipeline(STORY, fewer.tools, board)
    assert s2_labels(fewer) == [f"judge:S2:{n}" for n in range(1, 4)]
    assert "S2" not in board.entries

    more = Bench(tmp_path / "usual", answers, searches, pages)
    assert more.tools.judged_at_most == JUDGED_AT_MOST == 5
    board = Board()
    run_pipeline(STORY, more.tools, board)
    assert s2_labels(more) == [f"judge:S2:{n}" for n in range(1, 6)]
    judgement, candidate = board.entries["S2"]
    assert judgement is Judgement.CONTRADICTED
    assert candidate is not None and candidate.evidence.url == urls[4]


def test_a_superlative_is_refuted_by_a_quote_that_names_who_is_ahead() -> None:
    """Fix round, experiment E-14: "the second largest supplier" says that someone is
    ahead and not who. The challenge refutes a superlative by a source that names the
    larger, earlier or leading competitor, so a quote without the name does not hold
    the deciding fact, and a candidate whose quote has it is cited first."""
    from redflag import judge
    from redflag.decision import Stance

    def signal(named: str, quote: str) -> object:
        return judge._signal(
            {"named": named, "source_value": "second largest supplier"},
            Stance.CONTRADICTS,
            "superlative",
            None,
            speaker="source",
            quote=quote,
            tier=3,
            subjects=("Acme",),
            unchecked=False,
        )

    with_name = signal("Bolt Sensors", "Bolt Sensors is the largest maker, ahead of Acme.")
    without = signal("", "Acme is now the second largest maker of sensors in the country.")
    elsewhere = signal("Bolt Sensors", "Acme is now the second largest maker of sensors.")
    assert with_name.fact_in_quote  # type: ignore[attr-defined]
    assert not without.fact_in_quote  # type: ignore[attr-defined]
    assert not elsewhere.fact_in_quote, "named by the judge, and not in the quote"  # type: ignore[attr-defined]
    # A support of a superlative, and other mechanisms, are read as before.
    plain = judge._signal(
        {"named": "", "source_value": ""}, Stance.SUPPORTS, "none", None,
        speaker="source", quote="Acme is the largest maker.", tier=3, subjects=("Acme",),
        unchecked=False,
    )  # fmt: skip
    assert plain.fact_in_quote


# --- A support that reports the company's own figure (experiment E-29) ---------------------------


def test_a_reported_support_is_none_unless_the_run_weighs_such_supports() -> None:
    usual = judged(AGREES, "reported")
    assert usual.judgement is Judgement.NOT_VERIFIABLE and usual.signal is None
    weighed = judged(AGREES, "reported", reported_supports=True)
    assert weighed.judgement is Judgement.SUPPORTED
    assert weighed.signal is not None and weighed.signal.independent is False
    # The Target's own text, and a passage whose speaker is not clear, stay no evidence.
    for speaker in ("own", "unclear", "anything"):
        assert judged(AGREES, speaker, reported_supports=True).judgement is Judgement.NOT_VERIFIABLE


# --- Figures the comparison could not read (experiment E-35) ------------------------------------


def test_a_claimed_figure_written_as_a_word_is_compared() -> None:
    """Dev, 4 December: "about one million" against "rund 444.000" was a contradiction by
    the judge's word alone: code read no figure on the claim's side, gave no ratio and
    counted a doubt for the comparison it could not make."""
    answer = {**NUMERIC, "claimed_value": "about one million", "source_value": "rund 444.000"}
    verdict = judged(
        answer,
        quote="Ende September 2025 zahlten rund 444.000 Kunden.",
        claim="About one million customers pay for the service.",
    )
    assert verdict.judgement is Judgement.CONTRADICTED
    assert verdict.signal is not None and verdict.signal.ratio == pytest.approx(0.444)
    assert verdict.signal.doubts == 0


def test_a_currency_that_the_judge_left_out_of_the_claimed_figure_is_read_from_the_sentence() -> (
    None
):
    answer = {**NUMERIC, "claimed_value": "3.0 billion", "source_value": "€2.364 billion"}
    sentence = "Net revenue for 2025 reached €3.0 billion."
    quote = "Net revenue was €2.364 billion in 2025."
    verdict = judged(answer, quote=quote, claim=sentence)
    assert verdict.signal is not None and verdict.signal.ratio == pytest.approx(0.788)
    assert verdict.signal.doubts == 0
    # A source figure without a currency stays what it is: no revenue.
    bare = {**answer, "claimed_value": "€3.0 billion", "source_value": "2.364 billion"}
    verdict = judged(bare, quote="It was 2.364 billion in 2025.", claim=sentence)
    assert verdict.signal is not None and verdict.signal.ratio is None
    # And a sentence that states no currency gives none.
    verdict = judged(answer, quote=quote, claim="Net revenue for 2025 reached 3.0 billion.")
    assert verdict.signal is not None and verdict.signal.ratio is None


def test_the_signal_says_whether_the_source_states_the_period_of_its_figure() -> None:
    """E-36. A day of publication stands in for the period where the source names none,
    and the signal has to say that it does."""
    stated = judged(NUMERIC, published="2026-03-24")
    assert stated.signal is not None and stated.signal.period_stated is True
    silent = judged({**NUMERIC, "source_period": "currently"}, published="2026-03-24")
    assert silent.signal is not None and silent.signal.period_stated is False
    assert silent.signal.period_end is not None, "the day of publication, as before"


# --- A claim that draws a line (experiment E-39) -------------------------------------------------


def test_a_figure_short_of_a_claimed_line_supports_only_while_the_run_reads_limits_loosely() -> (
    None
):
    """ "More than one billion" and a source that says 900 million: within the 20% of the
    challenge, and no proof that the line was crossed."""
    short = {**AGREES, "claimed_value": "more than 200 people", "source_value": "190 people"}
    assert judged(short).judgement is Judgement.SUPPORTED, "as before, without the setting"
    strict = judged(short, strict_limits=True)
    assert strict.judgement is Judgement.NOT_VERIFIABLE and strict.signal is None
    assert strict.reason.startswith(SHORT_OF_LIMIT)
    assert "more than 200 people" in strict.reason and "190 people" in strict.reason
    # At the line, above it, or against a claimed value, a support stays one.
    for claimed, source in (
        ("more than 200 people", "200 people"),
        ("more than 200 people", "230 people"),
        ("200 people", "190 people"),
        ("about 200 people", "190 people"),
    ):
        answer = {**AGREES, "claimed_value": claimed, "source_value": source}
        assert judged(answer, strict_limits=True).judgement is Judgement.SUPPORTED, (
            claimed,
            source,
        )
    # And a contradiction is not touched by it.
    far = {**AGREES, "claimed_value": "more than 200 people", "source_value": "100 people"}
    assert "by the figures it is none" in judged(far, strict_limits=True).reason


# --- A claim to lead needs a source with data of its own (kit intake, 7 December) -----------------


def test_a_superlative_is_supported_by_a_listed_source_and_by_no_other() -> None:
    """The practice story of the kit: a review site calls the company the leader, and the
    key has the claim as a red flag. A support of it cost a point."""
    by_any_page = judged(AGREES, superlative=True)
    assert by_any_page.judgement is Judgement.NOT_VERIFIABLE and by_any_page.signal is None
    assert by_any_page.reason == SUPERLATIVE_NEEDS_A_LISTED_SOURCE
    for tier in (1, 2):
        assert judged(AGREES, superlative=True, tier=tier).judgement is Judgement.SUPPORTED
    assert judged(AGREES).judgement is Judgement.SUPPORTED, "any other claim: as before"
    # A contradiction of a superlative is not touched: one page that names a larger one is enough.
    against = {**NUMERIC, "stance": "contradicts", "mechanism": "superlative", "named": "Acme"}
    assert judged(against, superlative=True).judgement is not Judgement.SUPPORTED


def test_a_figure_in_another_currency_does_not_support() -> None:
    """Kit intake: a figure in dollars was read as a support of a claim in euros and
    outweighed a source that gave the figure in the claim's own terms."""
    claim = "Last year revenue grew to more than EUR 80 million."
    other = {**AGREES, "claimed_value": "more than EUR 80 million", "source_value": "$95.5M"}
    said = judged(other, claim=claim)
    assert said.judgement is Judgement.NOT_VERIFIABLE and said.reason.startswith(OTHER_UNIT)
    same = {**AGREES, "claimed_value": "more than EUR 80 million", "source_value": "EUR 95.5M"}
    assert judged(same, claim=claim).judgement is Judgement.SUPPORTED
    # A figure without a unit beside one with a unit: as before, the judge's reading stands.
    bare = {**AGREES, "claimed_value": "more than EUR 80 million", "source_value": "95.5 million"}
    assert judged(bare, claim=claim).judgement is Judgement.SUPPORTED
