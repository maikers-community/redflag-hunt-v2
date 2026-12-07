"""Typed claim analysis and the fact an entry reports (features F-094 and F-099).

A sentence of a pitch can hold several facts. The claim analysis lists them, typed:
metric, value, unit, period, scope, definition, which direction flatters, how bold. The
judge says which fact a passage speaks to, each fact is decided on its own, and the one
entry of the sentence reports the contradicted fact, or else the boldest one that is
supported (brief 2.2, item 8).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from kit_shim.scorer import ShimScorer
from redflag.claims import MAX_FACTS, SCHEMA, Claim, Fact, extract_claims
from redflag.decision import Choice, Signal, Stance, Weights, choose, choose_among_facts
from redflag.models import Models
from redflag.output import Judgement
from redflag.pipeline import run_pipeline
from redflag.prompts import load as load_prompt
from redflag.story import Sentence, Story
from tests.doubles import LabelProvider
from tests.test_stages import CONTRADICTS, FOUND, PAGES, REGISTRY, Bench, Board

TABLE = ShimScorer().points
WEIGHTS = Weights.load()

STORY = Story(
    "s",
    (
        Sentence("S1", "Founded in 1988, Acme Sensors GmbH employs 200 people today."),
        Sentence("S2", "Customer churn is below 2% a year, and everyone loves the product."),
        Sentence("S3", "The company has 5,000 customers."),
    ),
    (),
    None,
)
HEADCOUNT = {
    "fact": "Acme Sensors GmbH employs 200 people.",
    "kind": "quantity",
    "verifiable": True,
    "metric": "employees",
    "value": "200",
    "unit": "people",
    "period": "today",
    "scope": "",
    "definition": "",
    "direction": "higher",
    "boldness": 2,
    "ambiguity": "",
}
FOUNDING = {
    "fact": "Target was founded in 1988.",
    "kind": "event",
    "verifiable": True,
    "metric": "founding year",
    "value": "1988",
    "direction": "none",
    "boldness": 1,
}
CHURN = {
    "fact": "Target's customer churn is below 2% a year.",
    "kind": "quantity",
    "verifiable": True,
    "metric": "customer churn",
    "value": "below 2%",
    "unit": "%",
    "period": "a year",
    "direction": "lower",
    "boldness": 3,
}
LOVE = {"fact": "Everyone loves Target's product.", "kind": "other", "verifiable": False}
CUSTOMERS = {
    "fact": "Target has 5,000 customers.",
    "kind": "quantity",
    "verifiable": True,
    "metric": "customers",
    "value": "5,000",
    "direction": "higher",
    "boldness": 2,
    "ambiguity": "paying customers or registered users",
}
ANSWER: dict[str, Any] = {
    "target": {"name": "Acme Sensors GmbH", "aliases": ["Acme"]},
    "claims": [
        {
            "sentence_id": "S1",
            "checkable": True,
            "claim": "Target employs 200 people.",
            "queries": ["Acme Sensors employees"],
            "facts": [HEADCOUNT, FOUNDING],
        },
        {
            "sentence_id": "S2",
            "checkable": True,
            "claim": "Target's customer churn is below 2% a year.",
            "queries": ["Acme Sensors churn"],
            "facts": [CHURN, LOVE],
        },
        {
            "sentence_id": "S3",
            "checkable": True,
            "claim": "Target has 5,000 customers.",
            "queries": ["Acme Sensors customers"],
            "facts": [CUSTOMERS],
        },
    ],
}


def claims_of(answer: dict[str, Any] = ANSWER) -> tuple[Claim, ...]:
    models = Models(LabelProvider({"claims": answer}))
    return extract_claims(STORY, models, timeout_s=30).claims


# --- Typed facts (feature F-094) --------------------------------------------------------------


def test_a_sentence_with_two_facts_is_split_into_both() -> None:
    s1, _s2, _s3 = claims_of()
    assert [fact.text for fact in s1.facts] == [
        "Target employs 200 people.",  # the company's name is replaced here as well
        "Target was founded in 1988.",
    ]
    headcount, founding = s1.facts
    assert (headcount.kind, headcount.metric, headcount.value) == ("quantity", "employees", "200")
    assert (headcount.unit, headcount.period, headcount.direction) == ("people", "today", "higher")
    assert headcount.boldness == 2 and founding.boldness == 1
    assert (founding.kind, founding.direction, founding.unit) == ("event", "none", "")


def test_a_metric_where_less_is_better_says_so() -> None:
    _s1, s2, _s3 = claims_of()
    (churn,) = s2.facts
    assert (churn.direction, churn.value, churn.boldness) == ("lower", "below 2%", 3)
    assert "a lower value flatters: yes" in churn.described()


def test_what_cannot_be_verified_is_dropped() -> None:
    _s1, s2, _s3 = claims_of()
    assert [fact.text for fact in s2.facts] == ["Target's customer churn is below 2% a year."]


def test_an_ambiguous_fact_is_flagged_and_no_reading_is_picked() -> None:
    _s1, _s2, s3 = claims_of()
    (customers,) = s3.facts
    assert customers.ambiguity == "paying customers or registered users"
    assert customers.definition == ""
    assert "can be read in two ways: paying customers or registered users" in customers.described()
    assert "Do not pick a reading" in load_prompt("claims").system


def test_what_a_model_writes_about_a_fact_is_brought_into_shape() -> None:
    untidy = {
        "fact": "  Acme Sensors GmbH   has\n200 people. ",
        "kind": "a kind nobody knows",
        "verifiable": True,
        "metric": "x" * 500,
        "direction": "sideways",
        "boldness": 11,
    }
    answer = {**ANSWER, "claims": [{**ANSWER["claims"][0], "facts": [
        untidy,
        {**HEADCOUNT, "boldness": -4},
        {"fact": "", "kind": "other", "verifiable": True},
        *([HEADCOUNT] * 6),
    ]}]}  # fmt: skip
    (s1, _s2, _s3) = claims_of(answer)
    assert len(s1.facts) == MAX_FACTS
    first, second = s1.facts[:2]
    assert first.text == "Target has 200 people."
    assert (first.kind, first.direction, first.boldness) == ("other", "none", 3)
    assert len(first.metric) == 160 and first.value == ""
    # What is of another type than the schema names is refused before it gets here.
    properties = SCHEMA["properties"]["claims"]["items"]["properties"]  # type: ignore[index]
    assert properties["facts"]["items"]["properties"]["value"] == {"type": "string"}
    assert second.boldness == 1
    assert all(fact.text for fact in s1.facts)


def test_an_answer_without_facts_has_the_claim_as_its_one_fact() -> None:
    """The recordings of runs before milestone D5 hold such answers."""
    assert "facts" not in SCHEMA["properties"]["claims"]["items"]["required"]  # type: ignore[index]
    without = [{k: v for k, v in claim.items() if k != "facts"} for claim in ANSWER["claims"]]
    old = {**ANSWER, "claims": without}
    s1, _s2, _s3 = claims_of(old)
    assert s1.facts == ()
    assert s1.fact(1) == Fact("Target employs 200 people.")
    assert s1.fact(7) == s1.fact(None) == s1.fact(1)
    assert s1.numbered_facts() == "1. Target employs 200 people."


def test_a_sentence_that_is_not_researched_has_no_facts() -> None:
    unchecked = {**ANSWER["claims"][0], "checkable": False}
    s1, _s2, _s3 = claims_of({**ANSWER, "claims": [unchecked]})
    assert not s1.checkable and s1.facts == ()


def test_the_judge_reads_the_facts_numbered_and_names_one() -> None:
    s1, _s2, _s3 = claims_of()
    assert s1.numbered_facts().splitlines() == [
        "1. Target employs 200 people. (claimed value: 200; period: today)",
        "2. Target was founded in 1988. (claimed value: 1988)",
    ]
    assert s1.fact(2).text == "Target was founded in 1988."
    assert (s1.fact_number(2), s1.fact_number(3), s1.fact_number("2")) == (2, 1, 1)
    assert type(s1.fact_number(True)) is int, "a truth value is no number"
    prompt = load_prompt("judge")
    assert "{{facts}}" in prompt.template and "0. fact:" in prompt.system


# --- Which fact the entry reports (feature F-099) ---------------------------------------------

CONTRA = Signal(Stance.CONTRADICTS, mechanism="numeric", ratio=0.6)
SUPPORT = Signal(Stance.SUPPORTS)


def chosen(*signals: Signal) -> Choice:
    return choose(list(signals), TABLE, WEIGHTS)


def test_of_a_contradicted_and_a_supported_fact_the_contradicted_one_is_reported() -> None:
    choices = {1: chosen(SUPPORT), 2: chosen(CONTRA)}
    assert choose_among_facts(choices, {1: 3, 2: 1}) == 2, "however bold the supported one is"


def test_of_supported_facts_the_boldest_is_reported() -> None:
    choices = {1: chosen(SUPPORT), 2: chosen(SUPPORT), 3: chosen(SUPPORT)}
    assert choose_among_facts(choices, {1: 1, 2: 3, 3: 2}) == 2
    # Equally bold: the one whose support is worth more, then the first.
    primary = chosen(Signal(Stance.SUPPORTS, tier=1))
    assert choose_among_facts({1: chosen(SUPPORT), 2: primary}, {1: 2, 2: 2}) == 2
    assert choose_among_facts({1: chosen(SUPPORT), 2: chosen(SUPPORT)}, {1: 2, 2: 2}) == 1


def test_of_two_contradicted_facts_the_one_with_more_to_gain_is_reported() -> None:
    weak = chosen(Signal(Stance.CONTRADICTS, mechanism="definitional", fact_in_quote=False))
    assert choose_among_facts({1: weak, 2: chosen(CONTRA)}, {1: 3, 2: 1}) == 2
    assert choose_among_facts({1: chosen(CONTRA), 2: chosen(CONTRA)}, {}) == 1


def test_a_fact_without_a_judgement_is_never_reported() -> None:
    nothing = chosen()
    assert nothing.judgement is Judgement.NOT_VERIFIABLE
    assert choose_among_facts({1: nothing}, {1: 3}) is None
    assert choose_among_facts({}, {}) is None
    assert choose_among_facts({1: nothing, 2: chosen(SUPPORT)}, {1: 3, 2: 1}) == 2


# --- Through the pipeline ---------------------------------------------------------------------

FOUNDED = "https://chronicle.example/acme"
PAGES_WITH_HISTORY = {
    **PAGES,
    FOUNDED: "Chronicle\nAcme Sensors GmbH was founded in 1994 by two engineers in Augsburg.\nEnd",
}
ONE_SENTENCE = Story("s", STORY.sentences[:1], (), None)
SUPPORTS_HEADCOUNT = {
    **CONTRADICTS,
    "stance": "supports",
    "mechanism": "none",
    "fact": 1,
    "claimed_value": "200",
    "source_value": "190 people",
    "reason": "190 is close to 200.",
}
CONTRADICTS_FOUNDING = {
    **CONTRADICTS,
    "mechanism": "definitional",
    "same_period": False,
    "fact": 2,
    "term": "founded in 1994",
    "reason": "The source dates the founding to 1994, not 1988.",
}


def run_one_sentence(tmp_path: Path, **judge: dict[str, Any]) -> tuple[Bench, Board]:
    answers = {
        "claims": {**ANSWER, "claims": ANSWER["claims"][:1]},
        "passage:S1:1": {**FOUND, "anchor": "190 people"},
        "passage:S1:2": {**FOUND, "anchor": "1994", "fact": "founded in 1994"},
        **{f"judge:S1:{n}": answer for n, answer in enumerate(judge.values(), start=1)},
    }
    pages = {**PAGES_WITH_HISTORY, REGISTRY: PAGES[REGISTRY].replace("140 people", "190 people")}
    bench = Bench(tmp_path, answers, {"Acme Sensors employees": [REGISTRY, FOUNDED]}, pages)
    board = Board()
    run_pipeline(ONE_SENTENCE, bench.tools, board)
    return bench, board


def test_the_entry_reports_the_contradicted_fact_and_states_it(tmp_path: Path) -> None:
    bench, board = run_one_sentence(tmp_path, first=SUPPORTS_HEADCOUNT, second=CONTRADICTS_FOUNDING)
    judgement, candidate = board.entries["S1"]
    assert judgement is Judgement.CONTRADICTED
    assert candidate is not None and candidate.evidence.url == FOUNDED
    assert "founded in 1994" in candidate.evidence.quote
    assert board.claims["S1"] == "Target was founded in 1988.", "the entry states the judged fact"
    policies = {event["fact"]: event for event in bench.events("policy")}
    assert policies[1]["judgement"] == "supported" and policies[1]["cited"] == REGISTRY
    assert policies[2]["judgement"] == "contradicted" and policies[2]["cited"] == FOUNDED
    asked = next(r for r in bench.provider.asked if r.label == "judge:S1:1")
    assert "1. Target employs 200 people. (claimed value: 200; period: today)" in asked.user
    assert "2. Target was founded in 1988. (claimed value: 1988)" in asked.user


def test_with_supported_facts_only_the_boldest_is_reported(tmp_path: Path) -> None:
    supports_founding = {**SUPPORTS_HEADCOUNT, "fact": 2, "claimed_value": "", "source_value": ""}
    _bench, board = run_one_sentence(tmp_path, first=SUPPORTS_HEADCOUNT, second=supports_founding)
    judgement, candidate = board.entries["S1"]
    assert judgement is Judgement.SUPPORTED
    assert candidate is not None and candidate.evidence.url == REGISTRY
    assert board.claims["S1"] == "Target employs 200 people.", "the claim it was researched for"


def test_which_direction_flatters_is_the_claims_to_say(tmp_path: Path) -> None:
    """The judge calls a churn of 3% against a claimed 2% a support and marks nothing:
    the typed fact knows that less is better, and code compares."""
    story = Story("s", STORY.sentences[1:2], (), None)
    page = "Analyst note\nCustomer churn at Acme Sensors GmbH was 3% a year, the note says.\nEnd"
    judge = {
        **SUPPORTS_HEADCOUNT,
        "claimed_value": "",
        "source_value": "3%",
        "lower_is_better": False,
        "reason": "Close enough.",
    }
    answers = {
        "claims": {**ANSWER, "claims": ANSWER["claims"][1:2]},
        "passage:S2:1": {**FOUND, "anchor": "3%"},
        "judge:S2:1": judge,
    }
    bench = Bench(tmp_path, answers, {"Acme Sensors churn": [REGISTRY]}, {REGISTRY: page})
    board = Board()
    run_pipeline(story, bench.tools, board)
    assert "S2" not in board.entries, "a support that the figures contradict is none"
    (judgement,) = bench.events("judgement")
    assert "by the figures it is none" in str(judgement["reason"])
    assert "150.0%" in str(judgement["reason"])
