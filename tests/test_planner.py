"""The query planner (stage S4, feature F-082): what is asked in which round."""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st

from redflag.claims import Claim
from redflag.planner import (
    MAX_PER_ROUND,
    Lead,
    fixed_query,
    plan,
    register_query,
    without_values,
)
from redflag.target import Description, TargetProfile

UE = "\N{LATIN SMALL LETTER U WITH DIAERESIS}"


def a_target(
    country: str = "DE",
    languages: tuple[str, ...] = ("de", "en"),
    legal_entity: str = "Acme Sensors GmbH",
    competitors: tuple[str, ...] = ("Beta Sensorik", "Gamma Sense"),
) -> TargetProfile:
    target = TargetProfile("Acme Sensors", ["Acme"])
    target.describe(
        Description(
            legal_entity=legal_entity,
            country=country,
            languages=languages,
            sector="industrial sensors",
            competitors=competitors,
        )
    )
    return target


REVENUE = Claim(
    "S2",
    "Our revenue reached EUR 12.4 million in 2025.",
    "Target's revenue was 12.4 million euros in 2025.",
    True,
    ("Acme Sensors Umsatz 2025", "Acme Sensors revenue 2025", "Acme Sensors Jahresabschluss"),
)
REVENUE_LEAD = Lead("quantity", metric="revenue 2025", metric_local="Umsatz 2025")
LARGEST = Claim(
    "S4",
    "We are Europe's largest maker of industrial sensors.",
    "Target is the largest maker of industrial sensors in Europe.",
    True,
    ("largest industrial sensor makers Europe ranking",),
)
LARGEST_LEAD = Lead(
    "superlative",
    metric="industrial sensors revenue Europe",
    metric_local="Industriesensoren Umsatz Europa",
    rivals=("Delta Sensors", "Epsilon AG", "Zeta Ltd"),
)


# --- Not anchored on the claimed value -------------------------------------------------------


def test_the_claimed_value_is_in_no_planned_query() -> None:
    """Brief 6.2: a stretched figure does not appear in independent sources, so a query
    that holds it finds nothing, or the company's own words. The prompt says so, and
    this makes sure of it: what a model wrote is cleaned before it is asked."""
    claim = Claim(
        REVENUE.sentence_id,
        REVENUE.sentence,
        REVENUE.text,
        True,
        (
            "Acme Sensors revenue 12.4 million 2025",
            "Acme Sensors Umsatz 2025 12,4 Mio. Euro",
            "Acme Sensors \N{EURO SIGN}12.4m revenue",
        ),
    )
    lead = Lead("quantity", metric="revenue of 12.4 million in 2025", metric_local="Umsatz 2025")
    planned = plan(claim, lead, a_target())
    assert planned.first == (
        "Acme Sensors revenue 2025",
        "Acme Sensors Umsatz 2025 Euro",
        "Acme Sensors revenue",
    )
    for query in (*planned.first, *planned.second):
        assert "12" not in query, query
    assert any("2025" in query for query in planned.second), "the period is no claimed value"


def test_a_value_is_taken_out_with_its_magnitude_and_a_year_stays() -> None:
    claimed = "Target has 1,200 employees and grew by 25 % in 2025."
    assert without_values("Acme 1.200 Mitarbeiter 2025", claimed) == "Acme Mitarbeiter 2025"
    assert without_values("Acme growth 25% 2025", claimed) == "Acme growth 2025"
    assert without_values("Acme growth 25 percent 2025", claimed) == "Acme growth 2025"
    assert without_values("Acme 1200 staff", claimed) == "Acme staff"
    # A number that the claim does not state is part of what is searched for.
    assert without_values("top 10 sensor makers 2024", claimed) == "top 10 sensor makers 2024"
    assert without_values("Acme 10-K filing", claimed) == "Acme 10-K filing"
    # A word that starts with a claimed figure goes, whatever is glued to it: the review
    # of D4 showed units and magnitudes that way ("500MW", "12.4-million").
    assert without_values("Acme 25th anniversary", claimed) == "Acme anniversary"
    # A value that reads like a year is a value: better one word less than an anchor.
    assert without_values("Acme 1950 staff 2025", "Target has 1,950 employees in 2025.") == (
        "Acme staff 2025"
    )
    assert without_values("", claimed) == ""


@pytest.mark.parametrize(
    ("query", "cleaned"),
    [
        ("Acme US$12.4 million revenue", "Acme revenue"),
        ("Acme USD12.4m revenue", "Acme revenue"),
        ("Acme \N{EURO SIGN}12.4m revenue", "Acme revenue"),
        ("Acme 12.4-million revenue", "Acme revenue"),
        ("Acme EUR 12.4 Mio. Umsatz", "Acme EUR Umsatz"),
        ("Acme 12,400,000 revenue", "Acme revenue"),
        ("Acme 12.400.000 Umsatz", "Acme Umsatz"),
        ("Acme 500MW capacity", "Acme capacity"),
        ("Acme 10-15 sites", "Acme sites"),
        ("Acme growth (25%) 2025", "Acme growth 2025"),
    ],
)
def test_a_value_is_found_however_it_is_glued_to_its_currency_unit_or_magnitude(
    query: str, cleaned: str
) -> None:
    """Found by the review of D4: each of these went through as it was."""
    claimed = "Target made US$12.4 million in revenue in 2025, up 25% to 500MW and 10-15 sites."
    assert without_values(query, claimed) == cleaned


def test_an_amount_is_the_same_written_out_or_with_its_magnitude() -> None:
    written_out = "Target's revenue was 12,400,000 euros and it has 1.2 Mrd. users."
    assert without_values("Acme 12.4 million revenue", written_out) == "Acme revenue"
    assert without_values("Acme 12.4m revenue", written_out) == "Acme revenue"
    assert without_values("Acme 12,4 Mio. Umsatz", written_out) == "Acme Umsatz"
    assert without_values("Acme 1,200,000,000 users", written_out) == "Acme users"
    assert without_values("Acme 1.2bn users", written_out) == "Acme users"
    # Another amount is another amount.
    assert without_values("Acme 12.4 billion market", written_out) == "Acme 12.4 billion market"


def test_a_figure_inside_a_name_is_no_value() -> None:
    """A letter before a figure makes it part of a name, unless the letters are a currency."""
    claimed = "Target has 3 plants, 500 customers and 320 staff, and grew 11 percent."
    for query in ("Acme Q3 results", "Web3 sensors", "A320 parts supplier", "S&P500 listing"):
        assert without_values(query, claimed) == query
    assert without_values("Acme CHF500 order", claimed) == "Acme order"
    assert without_values("Acme FY2025 results", "Target grew in 2025.") == "Acme FY2025 results"


@given(
    value=st.integers(min_value=3, max_value=999_999).filter(lambda n: not 1900 <= n <= 2099),
    words=st.lists(st.sampled_from(["Acme", "revenue", "Umsatz", "2025", "staff"]), max_size=5),
)
def test_no_query_holds_a_value_of_its_claim(value: int, words: list[str]) -> None:
    plain = (str(value), f"{value:,}", f"{value:,}".replace(",", "."))
    spellings = (
        *plain,
        f"US${value:,}",
        f"EUR{value}",
        f"{value}MW",
        f"({value}%)",
        f"{value}-fold",
    )
    claim = Claim("S2", f"We reached {value} units.", f"Target reached {value:,} units.", True, ())
    for spelling in spellings:
        query = without_values(" ".join([*words, spelling, "units"]), claim.text, claim.sentence)
        assert query.split() == [*words, "units"]


# --- Typed templates for the second round ------------------------------------------------------


def test_a_revenue_claim_is_looked_up_in_the_register_by_the_companys_legal_name() -> None:
    """Brief 6.2: seek primary sources by name (registry, filed accounts)."""
    planned = plan(REVENUE, REVENUE_LEAD, a_target())
    assert planned.first == REVENUE.queries
    assert planned.second == ("Acme Sensors GmbH Jahresabschluss Bundesanzeiger",), (
        "the two plain queries for the metric were asked in the first round"
    )
    british = plan(REVENUE, REVENUE_LEAD, a_target("GB", ("en",), "Acme Sensors Ltd"))
    assert "Acme Sensors Ltd annual accounts Companies House" in british.second
    unknown = plan(REVENUE, REVENUE_LEAD, a_target("", (), ""))
    assert "Acme Sensors annual report filed accounts" in unknown.second


def test_a_company_with_german_sources_is_searched_for_in_german_and_in_english() -> None:
    claim = Claim(
        REVENUE.sentence_id, REVENUE.sentence, REVENUE.text, True, ("Acme Sensors sales",)
    )
    planned = plan(claim, REVENUE_LEAD, a_target())
    assert planned.second[:2] == ("Acme Sensors Umsatz 2025", "Acme Sensors revenue 2025")
    english = plan(claim, Lead("quantity", metric="revenue 2025"), a_target("GB", ("en",)))
    assert english.second[0] == "Acme Sensors revenue 2025"
    assert not any("Umsatz" in query for query in english.second)


def test_a_superlative_is_looked_up_by_its_rivals_and_in_rankings() -> None:
    """Brief 6.2: for superlatives, search for rankings and market shares. Who is the
    largest is settled by what is known of the one that is larger."""
    planned = plan(LARGEST, LARGEST_LEAD, a_target())
    assert planned.second == (
        "Delta Sensors industrial sensors revenue Europe",
        "Epsilon AG industrial sensors revenue Europe",
        "Industriesensoren Umsatz Europa Marktanteile Ranking",
    )
    # Without rivals for the claim, the competitors of the profile stand in.
    no_rivals = Lead("superlative", metric=LARGEST_LEAD.metric)
    planned = plan(LARGEST, no_rivals, a_target("GB", ("en",)))
    assert planned.second == (
        "Beta Sensorik industrial sensors revenue Europe",
        "Gamma Sense industrial sensors revenue Europe",
        "industrial sensors revenue Europe market share ranking",
    )
    alone = plan(LARGEST, no_rivals, a_target("FR", ("fr",), competitors=()))
    french = "parts de march\N{LATIN SMALL LETTER E WITH ACUTE} classement"
    assert alone.second == (f"industrial sensors revenue Europe {french}",)


def test_any_other_claim_is_looked_up_by_what_it_is_about() -> None:
    claim = Claim("S6", "We won the award.", "Target won the Factory of the Year award.", True, ())
    lead = Lead("other", metric="Factory of the Year award", metric_local="Fabrik des Jahres")
    assert plan(claim, lead, a_target()).second == (
        "Acme Sensors Fabrik des Jahres",
        "Acme Sensors Factory of the Year award",
    )


def test_a_figure_of_the_market_is_looked_up_without_the_company_and_not_in_its_register() -> None:
    claim = Claim("S3", "Our market grows by 25% a year.", "Target's market grows by 25% a year.",
                  True, ("industrial sensors market growth Europe",))  # fmt: skip
    lead = Lead(
        "quantity",
        metric="industrial sensors market growth",
        metric_local="Marktwachstum Industriesensoren",
        own=False,
    )
    assert plan(claim, lead, a_target()).second == (
        "Marktwachstum Industriesensoren",
        "industrial sensors market growth",
    )
    assert plan(claim, lead, TargetProfile("")).second == (
        "Marktwachstum Industriesensoren",
        "industrial sensors market growth",
    ), "such a query needs no name"


def test_a_template_does_not_repeat_a_query_of_the_first_round() -> None:
    claim = Claim(
        REVENUE.sentence_id,
        REVENUE.sentence,
        REVENUE.text,
        True,
        ("acme sensors  UMSATZ 2025", "Acme Sensors GmbH Jahresabschluss Bundesanzeiger"),
    )
    assert plan(claim, REVENUE_LEAD, a_target()).second == ("Acme Sensors revenue 2025",)


def test_without_a_lead_only_the_models_queries_are_planned() -> None:
    planned = plan(REVENUE, None, a_target())
    assert planned.first == REVENUE.queries and planned.second == ()
    assert plan(REVENUE, Lead("quantity"), a_target()).second == (
        "Acme Sensors GmbH Jahresabschluss Bundesanzeiger",
    ), "nothing is known of the metric: the register is still asked"


def test_no_round_asks_more_than_its_share() -> None:
    many = Claim("S2", REVENUE.sentence, REVENUE.text, True, tuple(f"query {n}" for n in range(9)))
    planned = plan(many, LARGEST_LEAD, a_target())
    assert len(planned.first) == MAX_PER_ROUND == 3
    assert len(planned.second) == MAX_PER_ROUND
    # A query of which nothing is left after cleaning is not asked.
    empty = Claim("S2", "We have 140 staff.", "Target has 140 employees.", True, ("140", " "))
    assert plan(empty, None, a_target()).first == ()


def test_a_claim_about_an_unnamed_company_gets_no_template_that_needs_its_name() -> None:
    nobody = TargetProfile("")
    assert plan(REVENUE, REVENUE_LEAD, nobody).second == ()
    assert plan(LARGEST, LARGEST_LEAD, nobody).second == (
        "Delta Sensors industrial sensors revenue Europe",
        "Epsilon AG industrial sensors revenue Europe",
        "industrial sensors revenue Europe market share ranking",
    )
    assert f"gr{UE}" not in "".join(plan(LARGEST, LARGEST_LEAD, nobody).second)


def test_the_register_of_a_companys_country_is_asked_for_its_number() -> None:
    """Feature F-081: the profile holds the number a register knows the company by. A
    search for the legal name and the words of the register shows it in a result."""
    assert register_query(a_target()) == "Acme Sensors GmbH Handelsregister HRB"
    assert register_query(a_target("AT")) == "Acme Sensors GmbH Firmenbuch FN"
    assert register_query(a_target("gb", ("en",), "Acme Sensors Ltd")) == (
        "Acme Sensors Ltd Companies House company number"
    )
    assert register_query(a_target("US", ("en",), "")) == "Acme Sensors SEC EDGAR CIK"
    assert register_query(a_target("CH")) == "Acme Sensors GmbH Handelsregister UID CHE"
    # Where the country is not known, or has no register here, nothing is asked.
    assert register_query(a_target("")) is None
    assert register_query(a_target("JP")) is None
    assert register_query(TargetProfile("")) is None


# --- A query that code builds (experiment E-19) ---------------------------------------------------


def _claim(sentence: str, queries: tuple[str, ...] = ("q one", "q two", "q three")) -> Claim:
    return Claim("S2", sentence, "Target states it.", True, queries)


def test_the_fixed_query_is_the_name_and_the_matter_of_the_sentence() -> None:
    target = TargetProfile("Acme Sensors GmbH", ["Acme"])
    claim = _claim("Target's revenue rose to 4.6 billion euros in 2025, more than ever before.")
    assert fixed_query(claim, target) == "Acme Sensors GmbH revenue rose euros 2025 ever before"


def test_the_fixed_query_holds_no_claimed_value_and_no_name_twice() -> None:
    target = TargetProfile("Acme Sensors GmbH", ["Acme"])
    claim = _claim("Acme serves 40,000 customers in 12 countries and leads the sensor market.")
    built = fixed_query(claim, target)
    assert built is not None and "40,000" not in built and " 12 " not in f" {built} "
    assert built.count("Acme") == 1 and "customers" in built and "market" in built


def test_the_fixed_query_depends_on_the_story_alone() -> None:
    """Whatever the model wrote this time: the claim's text and its queries play no part."""
    target = TargetProfile("Acme Sensors GmbH")
    sentence = "Der Umsatz des Unternehmens stieg 2025 auf einen Rekordwert."
    one = Claim("S2", sentence, "Target's revenue hit a record.", True, ("a", "b"))
    other = Claim("S2", sentence, "Record sales at Target in 2025.", True, ("c",))
    assert fixed_query(one, target) == fixed_query(other, target)
    assert fixed_query(one, target) == "Acme Sensors GmbH Umsatz stieg 2025 Rekordwert"


def test_without_a_name_or_with_too_little_matter_there_is_no_fixed_query() -> None:
    assert fixed_query(_claim("Revenue rose sharply in Europe."), TargetProfile("")) is None
    assert fixed_query(_claim("We are very proud."), TargetProfile("Acme Sensors GmbH")) is None


def test_the_fixed_query_comes_first_and_the_models_three_follow() -> None:
    target = TargetProfile("Acme Sensors GmbH")
    claim = _claim(
        "Target's revenue rose strongly across Europe.", ("q one", "q two", "q three", "q four")
    )
    usual = plan(claim, None, target)
    assert usual.first == ("q one", "q two", "q three"), "three of a model's queries, as before"
    with_fixed = plan(claim, None, target, fixed=True)
    assert with_fixed.first == (
        "Acme Sensors GmbH revenue rose strongly across Europe",
        *usual.first,
    )


# --- A query for the latest figure (experiment E-34) ---------------------------------------------


def _sentence_claim(sentence: str, *queries: str) -> Claim:
    return Claim("S2", sentence, sentence, True, queries)


def test_a_sentence_without_a_year_gets_one_query_with_the_year_of_the_cutoff() -> None:
    """The challenge: figures refer to the latest data on the cutoff day. A sentence that
    names no period was searched without one, and the pages found gave last year's
    figure where the key has this year's (dev, 4 December)."""
    target = TargetProfile("Acme Sensors GmbH")
    claim = _sentence_claim(
        "Target employs 200 people.", "Acme Sensors employees", "Acme Mitarbeiter"
    )
    usual = plan(claim, None, target).first
    dated = plan(claim, None, target, latest=2026).first
    assert dated == (*usual, "Acme Sensors employees 2026"), "after the others, which stay"


def test_a_sentence_or_a_query_that_names_a_year_gets_none() -> None:
    target = TargetProfile("Acme Sensors GmbH")
    in_sentence = _sentence_claim("In 2024 Target employed 200 people.", "Acme Sensors employees")
    assert plan(in_sentence, None, target, latest=2026) == plan(in_sentence, None, target)
    in_query = _sentence_claim("Target employs 200 people.", "Acme Sensors employees 2025")
    assert plan(in_query, None, target, latest=2026) == plan(in_query, None, target)
    nothing = _sentence_claim("Target employs 200 people.")
    assert plan(nothing, None, target, latest=2026).first == ()
