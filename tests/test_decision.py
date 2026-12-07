"""The decision of stage S8: estimates of p and q, and the expected-value policy.

Brief 2.2: with p the probability that a sentence is a red flag given the evidence, and
q the probability that the chosen quote is accepted,

* EV(contradicted) = 3qp - 2(1 - p)
* EV(supported) = q(1 - p) - p
* EV(not_verifiable) = 0

The numbers 3, 2 and 1 are the scorer's, not the policy's (feature F-098). The estimates
come from what is known of each judged candidate (feature F-161), and a conflict between
sources is settled by tier, then period, then agreement (features F-097 and F-100).
"""

from __future__ import annotations

import ast
import math
from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from kit_shim.scorer import ShimScorer
from redflag import decision
from redflag.decision import (
    Signal,
    Stance,
    Weights,
    choose,
    estimate_p,
    estimate_q,
    expected,
    weight_of,
)
from redflag.interfaces import PointsTable
from redflag.output import Judgement

TABLE = ShimScorer().points
WEIGHTS = Weights.load()
CONTRA = Signal(Stance.CONTRADICTS, mechanism="numeric", ratio=0.6)
SUPPORT = Signal(Stance.SUPPORTS)
probability = st.floats(min_value=0.0, max_value=1.0, allow_nan=False)


# --- The expected values of brief 2.2 ---------------------------------------------------------


def test_the_table_is_the_scorers() -> None:
    assert (
        PointsTable(
            red_flag_contradicted=3,
            red_flag_supported=-1,
            true_claim_supported=1,
            true_claim_contradicted=-2,
            invalid_quote=-3,
        )
        == TABLE
    )


@given(p=probability, q=probability)
def test_the_expected_values_are_those_of_the_brief(p: float, q: float) -> None:
    values = expected(p, q, q, TABLE)
    assert values[Judgement.CONTRADICTED] == pytest.approx(3 * q * p - 2 * (1 - p))
    assert values[Judgement.SUPPORTED] == pytest.approx(q * (1 - p) - p)
    assert values[Judgement.NOT_VERIFIABLE] == 0


def test_another_table_gives_other_values() -> None:
    harsh = replace(TABLE, true_claim_contradicted=-10)
    assert expected(0.9, 1.0, 1.0, harsh)[Judgement.CONTRADICTED] == pytest.approx(2.7 - 1.0)
    assert expected(0.9, 1.0, 1.0, TABLE)[Judgement.CONTRADICTED] == pytest.approx(2.7 - 0.2)


def test_the_policy_holds_no_points_of_its_own() -> None:
    """The points table is read from the scorer, not written a second time."""
    tree = ast.parse(Path(decision.__file__).read_text(encoding="utf-8"))
    numbers = {
        constant.value
        for function in ast.walk(tree)
        if isinstance(function, ast.FunctionDef)
        for constant in ast.walk(function)
        if isinstance(constant, ast.Constant) and type(constant.value) in (int, float)
    }
    # No function computes with a number of its own but 0 and 1, the ends of a
    # probability: a 3 or a 2 there would be a point of the table.
    assert numbers <= {0, 1}, sorted(numbers)


@pytest.mark.parametrize(
    ("p", "q", "judgement"),
    [
        (0.95, 0.9, Judgement.CONTRADICTED),
        (0.50, 0.9, Judgement.CONTRADICTED),  # 1.35 - 1.0 > 0.45 - 0.5
        (0.40, 0.9, Judgement.SUPPORTED),  # 1.08 - 1.2 < 0 < 0.54 - 0.4
        (0.05, 0.9, Judgement.SUPPORTED),
        (0.45, 0.2, Judgement.NOT_VERIFIABLE),  # 0.27 - 1.1 < 0 and 0.11 - 0.45 < 0
        (0.50, 0.0, Judgement.NOT_VERIFIABLE),
    ],
)
def test_the_best_expected_value_is_taken(p: float, q: float, judgement: Judgement) -> None:
    values = expected(p, q, q, TABLE)
    assert max(values, key=lambda each: (values[each], each is Judgement.NOT_VERIFIABLE)) is (
        judgement
    )


@given(p=probability, q_contra=probability, q_support=probability)
def test_no_fixed_threshold_the_choice_follows_the_values(
    p: float, q_contra: float, q_support: float
) -> None:
    values = expected(p, q_contra, q_support, TABLE)
    best = decision.best_of(values)
    assert values[best] == max(values.values())
    if values[best] == 0:
        # Nothing to gain: no judgement is given.
        assert best is Judgement.NOT_VERIFIABLE


# --- The estimate of p ------------------------------------------------------------------------


def _log_odds(p: float) -> float:
    return math.log(p / (1 - p))


def p_of(*signals: Signal) -> float:
    return estimate_p(signals, WEIGHTS)


def test_without_evidence_p_is_the_prior() -> None:
    assert p_of() == pytest.approx(WEIGHTS.prior)
    assert 0 < WEIGHTS.prior < 1


def test_a_contradiction_raises_p_and_a_support_lowers_it() -> None:
    assert p_of(CONTRA) > 0.8
    assert p_of(SUPPORT) < 0.2


def test_a_higher_tier_moves_p_further() -> None:
    assert p_of(replace(CONTRA, tier=1)) > p_of(replace(CONTRA, tier=2)) > p_of(CONTRA)
    assert p_of(replace(SUPPORT, tier=1)) < p_of(replace(SUPPORT, tier=2)) < p_of(SUPPORT)


def test_a_wide_margin_says_more_than_a_narrow_one() -> None:
    wide, narrow = replace(CONTRA, ratio=0.5), replace(CONTRA, ratio=0.79)
    assert p_of(wide) > p_of(narrow)
    # Further below the claim than half says nothing more.
    assert p_of(replace(CONTRA, ratio=0.1)) == pytest.approx(p_of(replace(CONTRA, ratio=0.3)))
    # And a margin never counts against a contradiction that has another reason.
    assert p_of(replace(CONTRA, ratio=0.95)) == pytest.approx(p_of(replace(CONTRA, ratio=None)))


def test_a_contradiction_that_rests_on_a_limit_counts_less() -> None:
    assert p_of(replace(CONTRA, by_limit=True)) < p_of(CONTRA)


def test_each_doubt_of_the_judge_moves_p_towards_the_prior() -> None:
    assert p_of(CONTRA) > p_of(replace(CONTRA, doubts=1)) > p_of(replace(CONTRA, doubts=2))
    assert p_of(SUPPORT) < p_of(replace(SUPPORT, doubts=1)) < p_of(replace(SUPPORT, doubts=2))


def test_a_mechanism_that_code_cannot_check_counts_less_than_a_numeric_one() -> None:
    numeric = replace(CONTRA, ratio=None)
    assert p_of(replace(numeric, mechanism="definitional")) < p_of(numeric)
    assert p_of(replace(numeric, mechanism="superlative")) < p_of(numeric)


def test_the_targets_own_word_does_not_speak_for_its_claim() -> None:
    """Supporting evidence must be independent of the Target (brief 6.4)."""
    assert p_of(replace(SUPPORT, independent=False)) == pytest.approx(WEIGHTS.prior)
    # Its own lower figure does speak against it.
    assert p_of(replace(CONTRA, independent=False)) > 0.8


def test_a_source_that_shows_the_claim_understates_speaks_against_a_red_flag() -> None:
    """Direction is information: red flags only overstate (brief 2.2, feature F-100)."""
    assert p_of(replace(SUPPORT, understates=True)) < p_of(SUPPORT)
    # Beside a contradiction of the same tier it tips the sentence back.
    assert p_of(CONTRA, replace(SUPPORT, understates=True)) < p_of(CONTRA, SUPPORT)


def test_agreement_between_independent_sources_adds_less_each_time() -> None:
    one, two, three = p_of(CONTRA), p_of(CONTRA, CONTRA), p_of(CONTRA, CONTRA, CONTRA)
    assert one < two < three
    # In log-odds, where the estimate is a sum: the second adds a share of what the
    # first added, and the third the same share of that.
    prior = math.log(WEIGHTS.prior / (1 - WEIGHTS.prior))
    first, second, third = (
        math.log(p / (1 - p)) - before
        for p, before in zip((one, two, three), (prior, *map(_log_odds, (one, two))), strict=True)
    )
    assert second == pytest.approx(first * WEIGHTS.repeat)
    assert third == pytest.approx(second * WEIGHTS.repeat)
    assert 0 < WEIGHTS.repeat < 1


def test_an_estimate_aggregator_says_nothing() -> None:
    """Tier 4: modelled figures neither contradict nor support (brief 6.4, feature F-103)."""
    assert p_of(replace(CONTRA, tier=4)) == pytest.approx(WEIGHTS.prior)
    assert p_of(replace(SUPPORT, tier=4)) == pytest.approx(WEIGHTS.prior)


# --- Conflicts: tier, then period, then agreement ---------------------------------------------


def test_a_weaker_source_never_overrules_a_primary_one() -> None:
    primary_supports = p_of(replace(SUPPORT, tier=1), replace(CONTRA, tier=3))
    assert primary_supports < 0.3
    primary_contradicts = p_of(replace(CONTRA, tier=1), replace(SUPPORT, tier=3))
    assert primary_contradicts > 0.7
    # Not even several of them.
    crowd = [replace(CONTRA, tier=3)] * 3
    assert p_of(replace(SUPPORT, tier=1), *crowd) < 0.5


def test_within_a_tier_the_more_recent_period_wins() -> None:
    old, new = date(2023, 12, 31), date(2025, 12, 31)
    recent_contradicts = p_of(replace(CONTRA, period_end=new), replace(SUPPORT, period_end=old))
    recent_supports = p_of(replace(CONTRA, period_end=old), replace(SUPPORT, period_end=new))
    assert recent_contradicts > 0.7
    assert recent_supports < 0.3


def test_within_a_tier_and_a_period_agreement_decides() -> None:
    assert p_of(CONTRA, CONTRA, SUPPORT) > p_of(CONTRA, SUPPORT) > p_of(CONTRA, SUPPORT, SUPPORT)


# --- The estimate of q ------------------------------------------------------------------------


def test_a_quote_that_states_the_deciding_fact_in_prose_is_the_likeliest_to_count() -> None:
    best = estimate_q(CONTRA, WEIGHTS)
    assert best > 0.8
    assert estimate_q(replace(CONTRA, fact_in_quote=False), WEIGHTS) < 0.5
    assert estimate_q(replace(CONTRA, prose=False), WEIGHTS) < best
    assert estimate_q(replace(CONTRA, names_subject=False), WEIGHTS) < best


def test_a_quote_that_cannot_count_has_no_chance() -> None:
    assert estimate_q(replace(SUPPORT, independent=False), WEIGHTS) == 0
    assert estimate_q(replace(SUPPORT, tier=4), WEIGHTS) == 0
    assert estimate_q(replace(CONTRA, tier=4), WEIGHTS) == 0
    # The Target's own word can contradict it.
    assert estimate_q(replace(CONTRA, independent=False), WEIGHTS) > 0.8


# --- The choice for a sentence ----------------------------------------------------------------


def test_nothing_judged_is_not_verifiable() -> None:
    choice = choose([], TABLE, WEIGHTS)
    assert choice.judgement is Judgement.NOT_VERIFIABLE
    assert choice.index is None


def test_one_clean_contradiction_is_taken() -> None:
    choice = choose([CONTRA], TABLE, WEIGHTS)
    assert (choice.judgement, choice.index) == (Judgement.CONTRADICTED, 0)
    assert choice.value > 0
    assert "p=" in choice.reason and "q=" in choice.reason


def test_one_clean_support_is_taken() -> None:
    choice = choose([SUPPORT], TABLE, WEIGHTS)
    assert (choice.judgement, choice.index) == (Judgement.SUPPORTED, 0)


def test_the_quote_most_likely_to_count_is_cited() -> None:
    """Among the candidates that say the same, the one whose quote states the fact."""
    weak = replace(CONTRA, fact_in_quote=False)
    assert choose([weak, CONTRA, weak], TABLE, WEIGHTS).index == 1
    row = replace(SUPPORT, prose=False)
    assert choose([row, row, SUPPORT], TABLE, WEIGHTS).index == 2


def test_between_equal_quotes_the_higher_tier_then_the_later_period_is_cited() -> None:
    assert choose([CONTRA, replace(CONTRA, tier=1)], TABLE, WEIGHTS).index == 1
    earlier = replace(CONTRA, period_end=date(2024, 12, 31))
    later = replace(CONTRA, period_end=date(2025, 12, 31))
    assert choose([earlier, later], TABLE, WEIGHTS).index == 1
    # And of two that are alike, the first: the order of research stands.
    assert choose([CONTRA, CONTRA], TABLE, WEIGHTS).index == 0


def test_a_support_from_the_targets_own_word_is_never_chosen() -> None:
    own = replace(SUPPORT, independent=False)
    choice = choose([own], TABLE, WEIGHTS)
    assert choice.judgement is Judgement.NOT_VERIFIABLE
    assert choice.index is None
    assert choose([own, SUPPORT], TABLE, WEIGHTS).index == 1


def test_an_aggregator_is_never_cited() -> None:
    assert choose([replace(CONTRA, tier=4)], TABLE, WEIGHTS).judgement is Judgement.NOT_VERIFIABLE
    assert choose([replace(CONTRA, tier=4), CONTRA], TABLE, WEIGHTS).index == 1


def test_a_primary_support_beats_a_weak_contradiction() -> None:
    choice = choose([replace(CONTRA, tier=3), replace(SUPPORT, tier=1)], TABLE, WEIGHTS)
    assert (choice.judgement, choice.index) == (Judgement.SUPPORTED, 1)


def test_an_even_conflict_between_quotes_that_may_not_count_is_left_open() -> None:
    """With q near 1 one side always has something to gain; as q falls, both sides lose
    (brief 2.2)."""
    contra = replace(CONTRA, mechanism="definitional", ratio=None, fact_in_quote=False)
    support = replace(SUPPORT, fact_in_quote=False)
    choice = choose([contra, support], TABLE, WEIGHTS)
    assert choice.judgement is Judgement.NOT_VERIFIABLE
    assert choice.index is None
    assert choice.value == 0
    # The same two with quotes that state the fact: the stronger side is taken.
    clear = choose(
        [replace(contra, fact_in_quote=True), replace(support, fact_in_quote=True)],
        TABLE,
        WEIGHTS,
    )
    assert clear.judgement is not Judgement.NOT_VERIFIABLE


def test_a_contradiction_whose_quote_would_not_count_is_still_not_turned_into_support() -> None:
    weak = replace(CONTRA, fact_in_quote=False, prose=False, names_subject=False)
    choice = choose([weak], TABLE, WEIGHTS)
    assert choice.judgement is not Judgement.SUPPORTED


@given(
    signals=st.lists(
        st.builds(
            Signal,
            stance=st.sampled_from(Stance),
            mechanism=st.sampled_from(["numeric", "definitional", "superlative", "none"]),
            tier=st.integers(1, 4),
            independent=st.booleans(),
            fact_in_quote=st.booleans(),
            prose=st.booleans(),
            names_subject=st.booleans(),
            ratio=st.none() | st.floats(0.0, 3.0),
            by_limit=st.booleans(),
            doubts=st.integers(0, 4),
            period_end=st.none() | st.dates(date(2015, 1, 1), date(2026, 11, 30)),
            understates=st.booleans(),
        ),
        max_size=6,
    )
)
def test_a_judgement_always_cites_a_candidate_that_may_carry_it(signals: list[Signal]) -> None:
    choice = choose(signals, TABLE, WEIGHTS)
    assert 0 <= choice.p <= 1
    if choice.judgement is Judgement.NOT_VERIFIABLE:
        assert choice.index is None
        return
    assert choice.index is not None
    cited = signals[choice.index]
    assert cited.tier < 4
    assert choice.value > 0
    if choice.judgement is Judgement.SUPPORTED:
        assert cited.stance is Stance.SUPPORTS and cited.independent
    else:
        assert cited.stance is Stance.CONTRADICTS


# --- Borderline cases (experiment E-08) -------------------------------------------------------


def test_a_clean_judgement_is_not_borderline() -> None:
    assert not decision.borderline([CONTRA], 0, WEIGHTS)
    assert not decision.borderline([SUPPORT], 0, WEIGHTS)
    assert not decision.borderline([CONTRA, CONTRA], 1, WEIGHTS), "agreement is no doubt"
    # A source far above the claim supports it; the nearness to the limit is about
    # contradictions.
    assert not decision.borderline([replace(SUPPORT, ratio=1.3)], 0, WEIGHTS)


@pytest.mark.parametrize(
    "signal",
    [
        replace(CONTRA, doubts=1),
        replace(CONTRA, by_limit=True),
        replace(CONTRA, ratio=0.75),
        replace(CONTRA, fact_in_quote=False),
        replace(SUPPORT, doubts=1),
        replace(SUPPORT, fact_in_quote=False),
    ],
)
def test_what_makes_a_judgement_one_to_look_at_twice(signal: Signal) -> None:
    assert decision.borderline([signal], 0, WEIGHTS)


def test_a_judgement_that_another_candidate_opposes_is_borderline() -> None:
    assert decision.borderline([CONTRA, SUPPORT], 0, WEIGHTS)
    assert decision.borderline([CONTRA, SUPPORT], 1, WEIGHTS)
    # What says nothing opposes nothing: the Target's own word, an estimate aggregator.
    assert not decision.borderline([CONTRA, replace(SUPPORT, independent=False)], 0, WEIGHTS)
    assert not decision.borderline([CONTRA, replace(SUPPORT, tier=4)], 0, WEIGHTS)


def test_near_the_limit_starts_where_the_weights_say() -> None:
    at = replace(CONTRA, ratio=WEIGHTS.borderline_ratio)
    above = replace(CONTRA, ratio=WEIGHTS.borderline_ratio + 0.01)
    assert not decision.borderline([at], 0, WEIGHTS)
    assert decision.borderline([above], 0, WEIGHTS)
    assert 0.5 < WEIGHTS.borderline_ratio < 0.8


# --- The weights are data ---------------------------------------------------------------------


def test_the_weights_come_from_a_file_that_says_where_they_are_from() -> None:
    assert Weights.path().name == "decision.toml"
    assert WEIGHTS.source.strip()


def test_other_weights_give_other_estimates() -> None:
    bold = replace(WEIGHTS, contradicts=WEIGHTS.contradicts + 1)
    assert estimate_p([CONTRA], bold) > estimate_p([CONTRA], WEIGHTS)


def test_the_documentation_of_the_policy_lists_every_input_and_every_weight() -> None:
    """Feature F-161: the inputs of the estimator are listed in ``docs/POLICY.md``."""
    import dataclasses
    import tomllib

    from tests.conftest import REPO_ROOT

    page = (REPO_ROOT / "docs" / "POLICY.md").read_text(encoding="utf-8")
    for field in dataclasses.fields(Signal):
        assert f"`{field.name}`" in page, f"the input {field.name} is not described"
    numbers = tomllib.loads(Weights.path().read_text(encoding="utf-8"))
    for table in ("p", "q"):
        for name in numbers[table]:
            assert f"`{name}`" in page, f"the weight {name} is not described"
    assert "decision.toml" in page and "scripts/calibrate.py" in page


# --- Which of several candidates of one stance is cited (experiment E-13) ----------------------


def test_an_estimate_is_cited_only_when_nothing_else_says_the_same() -> None:
    """Error analysis 1, cause 1: a data broker's modelled figure was cited beside a
    page that reports the company's own count. While estimates may be cited at all
    (Q-026), one is the last choice among the candidates of its stance."""
    broker = replace(CONTRA, estimate=True, period_end=date(2026, 6, 30))
    row = replace(CONTRA, prose=False, period_end=date(2025, 6, 30))
    assert choose([broker, row], TABLE, WEIGHTS).index == 1
    assert choose([row, broker], TABLE, WEIGHTS).index == 0
    alone = choose([broker], TABLE, WEIGHTS)
    assert alone.judgement is Judgement.CONTRADICTED and alone.index == 0
    # It still counts for the judgement: what changes is the page that is cited.
    assert estimate_p([broker, row], WEIGHTS) == estimate_p(
        [replace(broker, estimate=False), row], WEIGHTS
    )
    supports = replace(SUPPORT, estimate=True)
    assert choose([supports, SUPPORT], TABLE, WEIGHTS).index == 1


def test_an_exact_figure_is_cited_before_a_bound_that_is_no_newer() -> None:
    """Error analysis 1, cause 1: "more than 70" of 2024 was cited beside a page with the
    count of 2026. A quote that states the figure settles the item; a bound only limits
    it. An old count does not outdo a current bound: sources often give the current
    state as "over 200" (seen on dev when the rule was tried without the dates)."""
    bound = replace(CONTRA, by_limit=True, period_end=date(2024, 6, 13))
    exact = replace(CONTRA, names_subject=False, tier=2, period_end=date(2026, 6, 30))
    assert estimate_q(bound, WEIGHTS) > estimate_q(exact, WEIGHTS), "by q alone, the bound"
    assert choose([bound, exact], TABLE, WEIGHTS).index == 1
    assert choose([exact, bound], TABLE, WEIGHTS).index == 0
    assert choose([bound], TABLE, WEIGHTS).index == 0
    same_year = replace(exact, period_end=date(2024, 1, 31))
    assert choose([bound, same_year], TABLE, WEIGHTS).index == 1
    old = replace(exact, period_end=date(2008, 1, 16))
    assert choose([bound, old], TABLE, WEIGHTS).index == 0, "an old count does not outdo it"
    undated = replace(exact, period_end=None)
    assert choose([bound, undated], TABLE, WEIGHTS).index == 0, "nor one without a date"
    assert choose([replace(bound, period_end=None), undated], TABLE, WEIGHTS).index == 1
    # An estimate does not outdo a bound, and a quote without the figure does not either.
    assert choose([bound, replace(exact, estimate=True)], TABLE, WEIGHTS).index == 0
    assert choose([bound, replace(exact, fact_in_quote=False)], TABLE, WEIGHTS).index == 0


def test_which_page_is_cited_does_not_turn_a_judgement_into_none() -> None:
    """Review of D6: the preferred candidate may have a much weaker quote than the
    likeliest one. Then citing it would make the judgement not worth giving, and the
    likeliest quote is cited as before."""
    broker = replace(CONTRA, estimate=True)
    weak = replace(CONTRA, fact_in_quote=False, prose=False, names_subject=False)
    assert estimate_q(weak, WEIGHTS) < 0.3
    # One contradiction of each kind and a support: p is in the middle, and only a quote
    # that is likely to count makes the contradiction worth giving.
    signals = [broker, weak, SUPPORT]
    choice = choose(signals, TABLE, WEIGHTS)
    alone = choose([replace(broker, estimate=False), weak, SUPPORT], TABLE, WEIGHTS)
    assert choice.judgement is alone.judgement
    if choice.judgement is Judgement.CONTRADICTED:
        assert choice.value > 0 and choice.index in (0, 1)
    # Where the preferred quote is good enough, it is the one cited.
    row = replace(CONTRA, prose=False)
    assert choose([broker, row], TABLE, WEIGHTS).index == 1


def test_a_weak_preferred_quote_gives_way_when_it_would_cost_the_judgement() -> None:
    table = TABLE
    broker = replace(CONTRA, estimate=True)
    weak = replace(CONTRA, fact_in_quote=False, prose=False, names_subject=False)
    for p in (0.5, 0.6, 0.7, 0.8, 0.9):
        q_weak, q_good = estimate_q(weak, WEIGHTS), estimate_q(broker, WEIGHTS)
        worth_weak = expected(p, q_weak, 0, table)[Judgement.CONTRADICTED]
        worth_good = expected(p, q_good, 0, table)[Judgement.CONTRADICTED]
        index, q = decision._cited([broker, weak], Stance.CONTRADICTS, p, table, WEIGHTS)
        if worth_weak > 0:
            assert (index, q) == (1, q_weak), p
        elif worth_good > 0:
            assert (index, q) == (0, q_good), p


def test_of_two_figures_of_one_year_the_one_nearer_the_claim_is_cited() -> None:
    """Fix round, experiment E-14: two pages give a headcount for the same year, one a
    sixteenth of the claim and one a quarter. The far smaller one is more often a part
    (the staff abroad, one subsidiary) than the whole. Between candidates that are
    alike in everything else, the contradiction with the smaller margin is cited; it
    is a contradiction all the same."""
    part = replace(CONTRA, ratio=0.06, period_end=date(2026, 12, 31))
    whole = replace(CONTRA, ratio=0.26, period_end=date(2026, 6, 30))
    assert choose([part, whole], TABLE, WEIGHTS).index == 1
    assert choose([whole, part], TABLE, WEIGHTS).index == 0
    # The year comes first: last year's figure does not outdo this year's by being nearer.
    older = replace(CONTRA, ratio=0.7, period_end=date(2025, 12, 31))
    assert choose([older, part], TABLE, WEIGHTS).index == 1
    # And the likelier quote and the higher tier come before both.
    row = replace(whole, prose=False)
    assert choose([part, row], TABLE, WEIGHTS).index == 0
    assert choose([whole, replace(part, tier=1)], TABLE, WEIGHTS).index == 1


# --- Two rules of a conflict (experiment E-28) ---------------------------------------------------


def test_a_support_by_a_figure_near_the_limit_of_the_rule_says_little() -> None:
    """A source value at 80% of the claimed one agrees by the letter of the 20% rule, and
    a rounded figure there may as well lie below it. It is worth nothing at the limit and
    its full worth from `support_full` on."""
    at_the_limit = replace(SUPPORT, ratio=WEIGHTS.margin_none)
    halfway = replace(SUPPORT, ratio=(WEIGHTS.margin_none + WEIGHTS.support_full) / 2)
    clear = replace(SUPPORT, ratio=WEIGHTS.support_full)
    assert weight_of(at_the_limit, WEIGHTS) == 0
    assert 0 < weight_of(halfway, WEIGHTS) < weight_of(clear, WEIGHTS)
    assert weight_of(clear, WEIGHTS) == weight_of(SUPPORT, WEIGHTS)
    assert weight_of(replace(SUPPORT, ratio=1.3), WEIGHTS) == weight_of(SUPPORT, WEIGHTS)
    # A contradiction is weighed by its margin as it was.
    assert weight_of(replace(CONTRA, ratio=0.79), WEIGHTS) > 0


def test_a_rounded_figure_at_the_limit_does_not_outweigh_an_exact_one_below_it() -> None:
    """Dev, 3 December: "2.4bn" of a claimed 3.0 billion was read as support (80%), and
    the exact figure of another page, 79%, as the contradiction it is. The support won."""
    rounded = replace(SUPPORT, ratio=0.8)
    exact = replace(CONTRA, doubts=1)
    signals = [rounded, exact]
    assert estimate_p(signals, WEIGHTS) > 0.7
    assert choose(signals, TABLE, WEIGHTS).judgement is Judgement.CONTRADICTED
    # Without this weight, and without the later rule that sets supports aside where a
    # contradiction can be cited (E-41), the support won.
    off = replace(WEIGHTS, support_full=WEIGHTS.margin_none, conflict_is_no_support=False)
    assert choose(signals, TABLE, off).judgement is Judgement.SUPPORTED


def test_a_counterexample_to_a_superlative_is_not_outweighed_by_affirmations() -> None:
    """A page that names an earlier or a larger one refutes "the first", "the largest".
    Pages that repeat the claim do not confirm it, however many, and the earlier period
    of a counterexample is what it says, not its weakness (dev, 3 December)."""
    earlier = replace(CONTRA, mechanism="superlative", tier=2, period_end=date(1969, 12, 31))
    affirming = [
        replace(SUPPORT, tier=2, period_end=date(1976, 12, 31)),
        replace(SUPPORT, period_end=date(1976, 12, 31)),
        replace(SUPPORT, period_end=date(1976, 12, 31)),
    ]
    assert p_of(earlier, *affirming) > 0.7
    off = replace(WEIGHTS, counterexample=False)
    assert estimate_p([earlier, *affirming], off) < 0.3


def test_a_counterexample_from_a_weaker_source_does_not_overrule_a_primary_one() -> None:
    """The order of the brief stands: the tier first."""
    weak = replace(CONTRA, mechanism="superlative", tier=3)
    assert p_of(weak, replace(SUPPORT, tier=1)) < 0.3


def test_a_numeric_contradiction_is_no_counterexample() -> None:
    old, new = date(2023, 12, 31), date(2025, 12, 31)
    assert p_of(replace(CONTRA, period_end=old), replace(SUPPORT, period_end=new)) < 0.3


# --- A support that reports the company's own figure (experiment E-29) ---------------------------

REPORTED = replace(SUPPORT, independent=False)


def test_a_reported_support_says_nothing_unless_the_weights_give_it_a_share() -> None:
    """The challenge: what repeats the Target's statement can contradict, not support.
    The share is 0 in the file; an experiment sets another."""
    assert WEIGHTS.reported == 0
    assert weight_of(REPORTED, WEIGHTS) == 0
    assert estimate_q(REPORTED, WEIGHTS) == 0
    assert choose([REPORTED], TABLE, WEIGHTS).judgement is Judgement.NOT_VERIFIABLE
    half = replace(WEIGHTS, reported=0.5)
    assert weight_of(REPORTED, half) == weight_of(SUPPORT, half) / 2
    assert estimate_p([REPORTED], half) < WEIGHTS.prior
    assert estimate_q(REPORTED, half) == estimate_q(SUPPORT, half)


def test_an_independent_support_is_cited_before_a_reported_one() -> None:
    half = replace(WEIGHTS, reported=0.5)
    choice = choose([REPORTED, replace(SUPPORT, tier=3)], TABLE, half)
    assert choice.judgement is Judgement.SUPPORTED and choice.index == 1
    # Even where the reported one stands on the better page.
    choice = choose([replace(REPORTED, tier=1), SUPPORT], TABLE, half)
    assert choice.index == 1


def test_a_reported_contradiction_speaks_as_it_always_did() -> None:
    contra = replace(CONTRA, independent=False)
    assert weight_of(contra, WEIGHTS) == weight_of(CONTRA, WEIGHTS)
    assert weight_of(contra, replace(WEIGHTS, reported=0.5)) == weight_of(CONTRA, WEIGHTS)


# --- A figure without a period against one with a period (experiment E-36) -----------------------


def test_supports_that_state_no_period_give_way_to_a_contradiction_that_states_one() -> None:
    """The challenge: figures refer to the latest data. A page that gives a figure and
    not when it was true says little about today; two such pages outweighed the one that
    dates its figure, in ten of twelve runs of one sentence of dev (4 December)."""
    undated = replace(SUPPORT, period_stated=False)
    dated = replace(CONTRA, period_end=date(2025, 12, 31))
    assert p_of(dated, undated, undated) > 0.7
    off = replace(WEIGHTS, dated_first=False)
    assert estimate_p([dated, undated, undated], off) < 0.5


def test_one_support_that_states_its_period_keeps_the_side_in_the_conflict() -> None:
    undated = replace(SUPPORT, period_stated=False)
    dated_support = replace(SUPPORT, period_end=date(2025, 12, 31))
    dated = replace(CONTRA, period_end=date(2025, 12, 31))
    with_one = p_of(dated, undated, dated_support)
    assert with_one == estimate_p(
        [dated, undated, dated_support], replace(WEIGHTS, dated_first=False)
    )


def test_a_contradiction_without_a_period_is_not_overruled_for_it() -> None:
    """One way only: a true claim that is wrongly contradicted costs the most, and in
    the same runs the rule the other way round turned two red flags into supports."""
    undated = replace(CONTRA, period_stated=False)
    dated_support = replace(SUPPORT, period_end=date(2025, 12, 31))
    assert p_of(undated, dated_support) == estimate_p(
        [undated, dated_support], replace(WEIGHTS, dated_first=False)
    )


def test_a_higher_tier_still_comes_before_a_stated_period() -> None:
    undated = replace(SUPPORT, period_stated=False, tier=1)
    dated = replace(CONTRA, period_end=date(2025, 12, 31), tier=3)
    assert p_of(dated, undated) < 0.3


def test_a_later_dated_contradiction_overrules_older_and_undated_supports_of_tier_2() -> None:
    """Experiment E-41: a listed source and two directories still name something as
    current; a report of a later year says that it ended."""
    listing = replace(SUPPORT, period_stated=False, tier=2)
    directory = replace(SUPPORT, period_stated=False)
    opened = replace(SUPPORT, period_end=date(2023, 12, 31))
    closed = replace(CONTRA, mechanism="definitional", ratio=None, period_end=date(2025, 12, 31))
    signals = [closed, listing, directory, opened]
    off = replace(WEIGHTS, later_first=False)
    assert estimate_p(signals, off) < 0.2, "before: the tier of the listing decided"
    assert p_of(*signals) > estimate_p(signals, off) + 0.2
    # A support that is as late as the contradiction keeps its side in the conflict.
    still = replace(SUPPORT, period_end=date(2025, 11, 30), tier=2)
    assert p_of(closed, still) == estimate_p([closed, still], off)
    # A contradiction without a date overrules nothing by this rule.
    undated = replace(closed, period_stated=False, period_end=None)
    assert p_of(undated, listing) == estimate_p([undated, listing], off)


def test_with_a_citable_contradiction_a_sentence_is_never_given_as_supported() -> None:
    """Experiment E-41. Counted on four runs with keys: eleven entries with sources on
    both sides, all eleven red flags; and twice in the organiser's practice story."""
    many = [SUPPORT, SUPPORT, SUPPORT, replace(SUPPORT, tier=2)]
    chosen = choose([CONTRA, *many], TABLE, WEIGHTS)
    assert chosen.judgement is Judgement.CONTRADICTED and chosen.index == 0
    before = choose([CONTRA, *many], TABLE, replace(WEIGHTS, conflict_is_no_support=False))
    assert before.judgement is Judgement.SUPPORTED
    # A contradiction the judge doubted is still no reason to call the sentence supported.
    doubted = replace(CONTRA, doubts=3, ratio=0.79)
    assert choose([doubted, *many], TABLE, WEIGHTS).judgement is not Judgement.SUPPORTED
    # One that reads a limit as a value is weighed as before.
    by_limit = replace(CONTRA, by_limit=True, ratio=0.79)
    assert choose([by_limit, *many], TABLE, WEIGHTS).judgement is Judgement.SUPPORTED
    # Without a contradiction nothing changes.
    assert choose(many, TABLE, WEIGHTS).judgement is Judgement.SUPPORTED
    # A primary source that supports is not set aside, nor newer data by older.
    primary = [*many, replace(SUPPORT, tier=1)]
    assert choose([CONTRA, *primary], TABLE, WEIGHTS).judgement is Judgement.SUPPORTED
    old, new = date(2023, 12, 31), date(2025, 12, 31)
    newer = [replace(SUPPORT, period_end=new)] * 3
    older = replace(CONTRA, period_end=old)
    assert choose([older, *newer], TABLE, WEIGHTS).judgement is Judgement.SUPPORTED


# --- The quote the judge had fewer doubts about (experiment E-38) --------------------------------


def test_of_several_quotes_of_one_stance_the_one_with_fewer_doubts_is_cited() -> None:
    """The judge says of each quote which of its questions it is not sure of. A quote that
    leaves a doubt (which period, which scope) more often lacks what the key asks for
    than one that leaves none; the order of the tiers put it first all the same
    (nine traced runs, 4 December: ten quotes more that count, two fewer)."""
    doubted = replace(CONTRA, tier=2, doubts=2)
    sure = replace(CONTRA, tier=3, doubts=0)
    choice = choose([doubted, sure], TABLE, WEIGHTS)
    assert choice.judgement is Judgement.CONTRADICTED and choice.index == 1
    # Between quotes of equal doubt the tier decides as it did.
    assert choose([replace(sure, tier=3), replace(sure, tier=2)], TABLE, WEIGHTS).index == 1


def test_a_quote_that_is_likelier_to_count_still_comes_before_one_with_fewer_doubts() -> None:
    without_the_fact = replace(CONTRA, fact_in_quote=False, doubts=0)
    with_it = replace(CONTRA, doubts=1)
    assert choose([without_the_fact, with_it], TABLE, WEIGHTS).index == 1
