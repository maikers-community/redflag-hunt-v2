"""The number library (brief 6.5): parsing and comparing are code, never a model's sums.

The unit tests state the rules one by one. The property tests at the end write a number
in English, German and French ways and read it back.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from redflag.numbers import (
    Bound,
    Direction,
    Growth,
    Outcome,
    Period,
    Quantity,
    canonical_number,
    compare,
    decimal_comma_of,
    find_quantities,
    parse_number,
    parse_period,
    parse_quantity,
    same_period,
    with_digits,
)

D = Decimal
UE = "\N{LATIN SMALL LETTER U WITH DIAERESIS}"
AE = "\N{LATIN SMALL LETTER A WITH DIAERESIS}"
NBSP, THIN = "\N{NO-BREAK SPACE}", "\N{NARROW NO-BREAK SPACE}"


def q(text: str, *, decimal_comma: bool | None = None) -> Quantity:
    found = parse_quantity(text, decimal_comma=decimal_comma)
    assert found is not None, text
    return found


# --- Plain numbers ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("1,234.5", "1234.5"),  # English
        ("1.234,5", "1234.5"),  # German
        ("1 234,5", "1234.5"),  # French
        (f"1{NBSP}234,5", "1234.5"),
        (f"1{THIN}234,5", "1234.5"),
        ("1'234.5", "1234.5"),  # Swiss
        ("1,234,567", "1234567"),
        ("1.234.567", "1234567"),
        ("1 234 567", "1234567"),
        ("1,234,567.89", "1234567.89"),
        ("1.234.567,89", "1234567.89"),
        ("12.5", "12.5"),
        ("12,5", "12.5"),
        ("0,25", "0.25"),
        ("0.25", "0.25"),
        ("0,123", "0.123"),  # a group of thousands cannot follow a lone zero
        ("0.123", "0.123"),
        ("1,2345", "1.2345"),
        ("3.14159", "3.14159"),
        ("140", "140"),
        ("2025", "2025"),
        ("007", "7"),
    ],
)
def test_a_number_is_read_in_the_english_german_and_french_way(text: str, value: str) -> None:
    assert parse_number(text) == D(value)


@pytest.mark.parametrize(
    ("text", "hint", "value"),
    [
        ("1,234", None, "1234"),  # without a hint: thousands, the usual case in a text
        ("1.234", None, "1234"),
        ("34,000", None, "34000"),
        ("5.000", None, "5000"),
        ("1,234", True, "1.234"),  # a German text: the comma is the decimal mark
        ("1.234", True, "1234"),
        ("1,234", False, "1234"),  # an English text: the point is the decimal mark
        ("1.234", False, "1.234"),
        ("2.151", False, "2.151"),
        ("5.000", True, "5000"),
    ],
)
def test_one_separator_and_three_digits_is_read_by_the_convention_of_the_text(
    text: str, hint: bool | None, value: str
) -> None:
    assert parse_number(text, decimal_comma=hint) == D(value)


def test_a_number_that_can_be_read_in_two_ways_says_so() -> None:
    assert q("1.234").ambiguous and q("1,234").ambiguous
    assert not q("1.234", decimal_comma=True).ambiguous
    assert not q("1,234.5").ambiguous and not q("12,5").ambiguous and not q("5000").ambiguous


@pytest.mark.parametrize("text", ["", "abc", "1,23,4", "1.2.3", "..", "1,,2", "12abc", "1 23"])
def test_what_is_not_a_number_is_not_read_as_one(text: str) -> None:
    assert parse_number(text) is None


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Umsatz 1.430,0 Mio. Euro, Vorjahr 1.344,0", True),
        ("revenue of 1,430.0 million, up from 1,344.0", False),
        ("ein Anteil von 12,5 Prozent", True),
        ("a share of 12.5 percent", False),
        ("Das Unternehmen hat rund 5.000 Mitarbeiter und 900 Filialen in der Region", True),
        ("The company has about 5,000 employees and 900 branches across the country", False),
        ("le chiffre d'affaires est de 1 234,5 millions d'euros", True),
        ("140", None),
        ("", None),
    ],
)
def test_the_convention_of_a_text_is_read_off_its_numbers_and_its_words(
    text: str, expected: bool | None
) -> None:
    assert decimal_comma_of(text) is expected


@pytest.mark.parametrize(
    ("spellings", "canonical"),
    [
        (["1,234.5", "1.234,5", "1234.5", "1234,5", "1'234.5", "1,234.50"], "1234.5"),
        (["1,234,567", "1.234.567", "1234567", "1'234'567"], "1234567"),
        (["12,4", "12.4", "12.40", "12,40"], "12.4"),
        (["2,151", "2.151", "2151"], "2151"),  # read as thousands either way
        (["0,25", "0.25", "0.250"], "0.25"),
        (["140", "140.0", "140,00"], "140"),
    ],
)
def test_the_same_number_in_any_format_has_one_canonical_spelling(
    spellings: list[str], canonical: str
) -> None:
    """What the matcher compares: "matching normalises ... number formats"."""
    assert {canonical_number(spelling) for spelling in spellings} == {canonical}


@pytest.mark.parametrize("text", ["31.12.2025", "1.2.3", "abc", "", "12abc", "1,23,4"])
def test_what_is_no_number_has_no_canonical_spelling(text: str) -> None:
    assert canonical_number(text) is None


# --- Magnitudes ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("50k", "50000"),
        ("50K", "50000"),
        ("50 thousand", "50000"),
        ("50 Tsd.", "50000"),
        ("50 Tausend", "50000"),
        ("12.5m", "12500000"),
        ("12.5M", "12500000"),
        ("12.5 mn", "12500000"),
        ("12.5 million", "12500000"),
        ("12,5 Mio.", "12500000"),
        ("12,5 Mio", "12500000"),
        ("12,5 Millionen", "12500000"),
        ("12,5 millions", "12500000"),
        ("1.2bn", "1200000000"),
        ("1.2 bn", "1200000000"),
        ("1.2 billion", "1200000000"),
        ("1,2 Mrd.", "1200000000"),
        ("1,2 Milliarden", "1200000000"),
        ("1,2 milliard", "1200000000"),
        ("2 trillion", "2000000000000"),
        ("2 Billionen", "2000000000000"),  # the German word: a million millions
    ],
)
def test_magnitudes(text: str, value: str) -> None:
    assert q(text).value == D(value)


def test_the_boundary_table_equalities() -> None:
    """Brief 6.5: "1,2 Mio." equals 1,200,000; "EUR 1.2bn" versus "1,2 Mrd. Euro"."""
    assert q("1,2 Mio.").value == q("1,200,000").value == D(1_200_000)
    english, german = q("\N{EURO SIGN}1.2bn"), q("1,2 Mrd. Euro")
    assert english.value == german.value == D(1_200_000_000)
    assert english.unit == german.unit == "EUR"


def test_a_letter_after_a_number_is_a_magnitude_only_where_it_cannot_be_a_unit() -> None:
    assert q("5 m").value == D(5), "five metres"
    assert q("\N{EURO SIGN}5 m").value == D(5_000_000), "with a currency it is millions"
    assert q("5m").value == D(5_000_000)
    assert q("3 b").value == D(3)


# --- Units -----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "unit"),
    [
        ("25%", "%"),
        ("25 %", "%"),
        ("25 percent", "%"),
        ("25 per cent", "%"),
        ("25 Prozent", "%"),
        ("25 pour cent", "%"),
        ("2.5 percentage points", "pp"),
        ("2,5 Prozentpunkte", "pp"),
        ("2,5 points de pourcentage", "pp"),
        ("2.5pp", "pp"),
        ("\N{EURO SIGN}5", "EUR"),
        ("5 \N{EURO SIGN}", "EUR"),
        ("5 Euro", "EUR"),
        ("5 euros", "EUR"),
        ("EUR 5", "EUR"),
        ("$5", "USD"),
        ("US$5", "USD"),
        ("5 dollars", "USD"),
        ("USD 5", "USD"),
        ("\N{POUND SIGN}5", "GBP"),
        ("5 pounds", "GBP"),
        ("GBP 5", "GBP"),
        ("CHF 5", "CHF"),
        ("5 Franken", "CHF"),
        ("140", ""),
        ("140 people", ""),
    ],
)
def test_units(text: str, unit: str) -> None:
    assert q(text).unit == unit


def test_percent_and_percentage_points_are_not_the_same_thing() -> None:
    assert q("5%").unit != q("5 percentage points").unit
    assert compare(q("5%"), q("3 percentage points")).outcome is Outcome.NO_BASIS


def test_currency_and_magnitude_go_together_in_any_order() -> None:
    for text in (
        "\N{POUND SIGN}2.9 billion",
        "\N{POUND SIGN}2.9bn",
        "2.9 billion pounds",
        "GBP 2.9bn",
    ):
        found = q(text)
        assert (found.value, found.unit) == (D("2900000000"), "GBP"), text
    assert (q("1.430,0 Mio. Euro").value, q("1.430,0 Mio. Euro").unit) == (D("1430000000"), "EUR")


# --- Approximators ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "bound"),
    [
        ("around 5,000", Bound.ABOUT),
        ("about 5,000", Bound.ABOUT),
        ("approximately 5,000", Bound.ABOUT),
        ("roughly 5,000", Bound.ABOUT),
        ("rund 5.000", Bound.ABOUT),
        ("etwa 5.000", Bound.ABOUT),
        ("circa 5.000", Bound.ABOUT),
        ("ca. 5.000", Bound.ABOUT),
        ("environ 5 000", Bound.ABOUT),
        ("over 100", Bound.AT_LEAST),
        ("more than 100", Bound.AT_LEAST),
        ("at least 100", Bound.AT_LEAST),
        ("above 100", Bound.AT_LEAST),
        ("100+", Bound.AT_LEAST),
        ("\N{LATIN SMALL LETTER U WITH DIAERESIS}ber 100", Bound.AT_LEAST),
        ("mehr als 100", Bound.AT_LEAST),
        ("mindestens 100", Bound.AT_LEAST),
        ("plus de 100", Bound.AT_LEAST),
        ("nearly 100", Bound.NEARLY),
        ("almost 100", Bound.NEARLY),
        ("close to 100", Bound.NEARLY),
        ("knapp 100", Bound.NEARLY),
        ("fast 100", Bound.NEARLY),
        ("presque 100", Bound.NEARLY),
        ("under 100", Bound.AT_MOST),
        ("less than 100", Bound.AT_MOST),
        ("up to 100", Bound.AT_MOST),
        ("unter 100", Bound.AT_MOST),
        ("weniger als 100", Bound.AT_MOST),
        ("bis zu 100", Bound.AT_MOST),
        ("moins de 100", Bound.AT_MOST),
        ("100", Bound.EXACT),
        ("exactly 100", Bound.EXACT),
    ],
)
def test_approximators(text: str, bound: Bound) -> None:
    found = q(text)
    assert found.bound is bound
    assert found.value in (D(100), D(5000))


def test_an_approximator_reaches_across_a_currency_sign() -> None:
    found = q("more than \N{POUND SIGN}2.9 billion")
    assert (found.bound, found.value, found.unit) == (Bound.AT_LEAST, D("2900000000"), "GBP")


def test_a_word_that_only_looks_like_an_approximator_is_none() -> None:
    assert q("breakfast 100").bound is Bound.EXACT, "'fast' inside another word"
    assert q("The cover 100").bound is Bound.EXACT, "'over' inside another word"


# --- Ranges ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "10 to 12 million",
        "10\N{EN DASH}12 million",
        "10-12 million",
        "between 10 and 12 million",
        "10 bis 12 Millionen",
        "zwischen 10 und 12 Millionen",
        "entre 10 et 12 millions",
        "de 10 \N{LATIN SMALL LETTER A WITH GRAVE} 12 millions",
    ],
)
def test_a_range_has_a_lower_and_an_upper_end(text: str) -> None:
    found = q(text)
    assert (found.value, found.upper) == (D(10_000_000), D(12_000_000)), text


def test_a_year_span_is_not_a_range_of_values() -> None:
    found = find_quantities("from 2019 to 2024 revenue grew by 12%")
    assert [(quantity.value, quantity.upper) for quantity in found] == [
        (D(2019), None),
        (D(2024), None),
        (D(12), None),
    ]


def test_a_range_needs_a_second_number_that_is_larger() -> None:
    """030-123 is a telephone prefix and 12-10 a score, not ten to twelve."""
    assert [quantity.upper for quantity in find_quantities("call 300-123 now")] == [None, None]


# --- Finding quantities in running text ------------------------------------------------------


def test_every_quantity_of_a_sentence_is_found_with_its_place() -> None:
    text = "Total sales grew 6.8% to \N{POUND SIGN}2.15 billion from \N{POUND SIGN}2.01 billion."
    found = find_quantities(text)
    assert [(f.value, f.unit) for f in found] == [
        (D("6.8"), "%"),
        (D("2150000000"), "GBP"),
        (D("2010000000"), "GBP"),
    ]
    for quantity in found:
        assert text[quantity.start : quantity.end] == quantity.text
    assert found[1].text == "\N{POUND SIGN}2.15 billion"


def test_a_german_sentence() -> None:
    text = (
        "Fielmann erzielte 2025 einen Absatzmarktanteil von 57 Prozent und einen"
        " Umsatzmarktanteil von 25 Prozent bei rund 1,48 Milliarden Euro Umsatz."
    )
    found = find_quantities(text)
    assert [(f.value, f.unit, f.bound) for f in found] == [
        (D(2025), "", Bound.EXACT),
        (D(57), "%", Bound.EXACT),
        (D(25), "%", Bound.EXACT),
        (D("1480000000"), "EUR", Bound.ABOUT),
    ]


def test_a_table_row_is_read_cell_by_cell() -> None:
    """Cells of a table stand next to each other with a space between them. Read as one
    French number, 626 and 1.430,0 would be 6261430."""
    row = "Fielmann Hamburg 626 1.430,0 619 1.344,0 Apollo Optik 901 818,8 905 835,0"
    assert [f.value for f in find_quantities(row)] == [
        D(626), D("1430.0"), D(619), D("1344.0"), D(901), D("818.8"), D(905), D("835.0"),
    ]  # fmt: skip


def test_cells_of_three_digits_are_not_one_french_number() -> None:
    """A German table without any grouped number in it: nothing says that a space groups."""
    row = "Filialen 901 905 Umsatz 818,8 835,0"
    assert [f.value for f in find_quantities(row)] == [D(901), D(905), D("818.8"), D("835.0")]


def test_a_french_text_that_groups_with_points_does_not_group_with_spaces_too() -> None:
    text = "Chiffre d'affaires 1.430,0 puis 901 818,8 pour la suite"
    assert [f.value for f in find_quantities(text)] == [D("1430.0"), D(901), D("818.8")]


def test_a_french_number_grouped_with_spaces_is_one_number() -> None:
    text = "le groupe emploie environ 23 807 personnes dans 1 250 magasins"
    assert [f.value for f in find_quantities(text)] == [D(23807), D(1250)]


def test_a_label_with_a_digit_in_it_is_no_quantity() -> None:
    assert find_quantities("B2B revenue in Q3 across the EU27, FY2025, H1 and the 1st 5G 10x") == []


def test_the_german_billion_is_a_million_millions() -> None:
    german = q("rund 1 Billion Euro Umsatz der Branche")
    english = q("about 1 billion euros of sales")
    assert (german.value, english.value) == (D(10) ** 12, D(10) ** 9)
    assert q("1 Billion", decimal_comma=False).value == D(10) ** 9


def test_a_footnote_mark_is_not_part_of_the_number() -> None:
    row = "inkl. Franchisepartner 901\N{SUPERSCRIPT TWO} 818,8\N{SUPERSCRIPT ONE}"
    assert [f.value for f in find_quantities(row)] == [D(901), D("818.8")]
    assert [f.value for f in find_quantities("rund 5.000 Mitarbeiter.[3]")] == [D(5000)]


def test_nothing_is_found_where_there_is_no_number() -> None:
    assert find_quantities("The company leads with heart.") == []
    assert parse_quantity("no figure here") is None


# --- Growth ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "growth"),
    [
        ("grew 12% year-on-year", Growth.YEAR_ON_YEAR),
        ("grew 12% yoy", Growth.YEAR_ON_YEAR),
        ("up 12% year over year", Growth.YEAR_ON_YEAR),
        (f"12 Prozent gegen{UE}ber dem Vorjahr", Growth.YEAR_ON_YEAR),
        ("12 % im Vorjahresvergleich", Growth.YEAR_ON_YEAR),
        ("a CAGR of 12%", Growth.COMPOUND),
        ("compound annual growth of 12%", Growth.COMPOUND),
        ("12% per year on average", Growth.COMPOUND),
        ("durchschnittlich 12 Prozent pro Jahr", Growth.COMPOUND),
        ("grows by 12% a year", Growth.NONE),
        ("12%", Growth.NONE),
    ],
)  # fmt: skip
def test_year_on_year_and_compound_annual_growth_are_told_apart(text: str, growth: Growth) -> None:
    found = [quantity for quantity in find_quantities(text) if quantity.unit == "%"]
    assert found and found[0].growth is growth


def test_two_kinds_of_growth_are_no_basis_for_a_numeric_comparison() -> None:
    claimed = next(f for f in find_quantities("a CAGR of 25%") if f.unit == "%")
    source = next(f for f in find_quantities("grew 11% year-on-year") if f.unit == "%")
    assert compare(claimed, source).outcome is Outcome.NO_BASIS


# --- Periods ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "period"),
    [
        ("in 2025", Period("calendar_year", 2025)),
        ("im Jahr 2024", Period("calendar_year", 2024)),
        ("en 2024", Period("calendar_year", 2024)),
        ("FY2025", Period("fiscal_year", 2025)),
        ("FY 2024/25", Period("fiscal_year", 2025)),
        ("fiscal year 2025", Period("fiscal_year", 2025)),
        ("financial year 2024-25", Period("fiscal_year", 2025)),
        (f"Gesch{AE}ftsjahr 2024/2025", Period("fiscal_year", 2025)),
        ("exercice 2025", Period("fiscal_year", 2025)),
        ("as of 27 June 2026", Period("as_of", 2026, 6, 27)),
        ("as at 30 June 2026", Period("as_of", 2026, 6, 30)),
        ("Stand: M\N{LATIN SMALL LETTER A WITH DIAERESIS}rz 2023", Period("as_of", 2023, 3)),
        ("zum 31. Dezember 2025", Period("as_of", 2025, 12, 31)),
        ("Stand 31.12.2025", Period("as_of", 2025, 12, 31)),
        ("au 31 d\N{LATIN SMALL LETTER E WITH ACUTE}cembre 2025", Period("as_of", 2025, 12, 31)),
        ("Q3 2025", Period("quarter", 2025, part=3)),
        ("third quarter of 2025", Period("quarter", 2025, part=3)),
        ("3. Quartal 2025", Period("quarter", 2025, part=3)),
        ("H1 2025", Period("half_year", 2025, part=1)),
        ("first half of 2025", Period("half_year", 2025, part=1)),
        ("erstes Halbjahr 2025", Period("half_year", 2025, part=1)),
    ],
)  # fmt: skip
def test_periods(text: str, period: Period) -> None:
    assert parse_period(text) == period


def test_no_period_where_there_is_none() -> None:
    assert parse_period("the company employs 140 people") is None
    assert parse_period("") is None
    assert parse_period("in 1066 and all that") is None, "not a year a pitch talks about"


def test_an_as_of_date_knows_its_day() -> None:
    assert Period("as_of", 2026, 6, 27).as_date() == date(2026, 6, 27)
    assert Period("as_of", 2023, 3).as_date() == date(2023, 3, 1)
    assert Period("calendar_year", 2025).as_date() == date(2025, 12, 31)


def test_which_periods_are_the_same() -> None:
    year = Period("calendar_year", 2025)
    assert same_period(year, Period("calendar_year", 2025))
    assert not same_period(year, Period("calendar_year", 2024))
    # A fiscal year can end in March: it is not the calendar year of the same number.
    assert not same_period(year, Period("fiscal_year", 2025))
    assert same_period(Period("fiscal_year", 2025), Period("fiscal_year", 2025))
    assert not same_period(Period("quarter", 2025, part=3), Period("quarter", 2025, part=2))
    assert not same_period(year, Period("quarter", 2025, part=3))
    # A day inside the year is the year's own data.
    assert same_period(year, Period("as_of", 2025, 12, 31))
    assert not same_period(year, Period("as_of", 2026, 1, 15))
    assert not same_period(None, year) and not same_period(year, None)


# --- Deviation -------------------------------------------------------------------------------


def outcome(claimed: str, source: str, **options: object) -> Outcome:
    return compare(q(claimed), q(source), **options).outcome  # type: ignore[arg-type]


def test_the_boundary_table_of_the_brief() -> None:
    """Brief 6.5. Contradicted when the source is below 80% of the claim; at 80% it is not."""
    assert outcome("25", "20.0") is Outcome.AGREES
    assert outcome("25", "19.9") is Outcome.CONTRADICTS
    assert outcome("over 100", "81") is Outcome.AGREES
    assert outcome("over 100", "79") is Outcome.CONTRADICTS
    assert outcome("over 100", "80") is Outcome.AGREES
    assert outcome("25%", "20%") is Outcome.AGREES
    assert outcome("25%", "19.99%") is Outcome.CONTRADICTS


def test_a_source_above_the_claim_is_no_red_flag() -> None:
    assert outcome("100", "140") is Outcome.CLAIM_UNDERSTATES
    assert outcome("100", "100") is Outcome.AGREES
    assert outcome("100", "121") is Outcome.CLAIM_UNDERSTATES
    assert outcome("100", "119") is Outcome.AGREES


def test_the_ratio_is_the_source_over_the_claim() -> None:
    result = compare(q("more than \N{POUND SIGN}2.9 billion"), q("\N{POUND SIGN}2.15 billion"))
    assert result.outcome is Outcome.CONTRADICTS
    assert result.ratio is not None and round(result.ratio, 3) == D("0.741")
    assert "74" in result.reason


def test_lower_is_better_turns_the_comparison_round() -> None:
    """Churn, costs, delivery times: the pitch flatters itself with a low figure."""
    lower = Direction.LOWER
    assert compare(q("2%"), q("2.4%"), direction=lower).outcome is Outcome.AGREES
    assert compare(q("2%"), q("2.41%"), direction=lower).outcome is Outcome.CONTRADICTS
    assert compare(q("2%"), q("1%"), direction=lower).outcome is Outcome.CLAIM_UNDERSTATES
    assert compare(q("under 3 days"), q("4 days"), direction=lower).outcome is Outcome.CONTRADICTS
    assert compare(q("under 3 days"), q("3.5 days"), direction=lower).outcome is Outcome.AGREES


@pytest.mark.parametrize(
    ("claimed", "source"),
    [
        ("\N{EURO SIGN}100 million", "$70 million"),  # no conversion of currencies
        ("25%", "19 percentage points"),
        ("25%", "\N{EURO SIGN}19"),
        ("\N{EURO SIGN}100 million", "70 million"),  # a figure without a currency is no revenue
    ],
)
def test_different_units_are_no_basis_for_a_comparison(claimed: str, source: str) -> None:
    assert outcome(claimed, source) is Outcome.NO_BASIS


def test_a_plain_count_compares_with_a_plain_count() -> None:
    assert outcome("more than 34,000", "more than 24,000") is Outcome.CONTRADICTS
    assert outcome("3,500", "2,739") is Outcome.CONTRADICTS
    assert outcome("3,500", "2,800") is Outcome.AGREES


def test_without_the_same_definition_there_is_no_numeric_contradiction() -> None:
    """Brief 6.5: another period, geography, entity or metric means the rule does not apply."""
    result = compare(q("34,000"), q("24,000"), same_definition=False)
    assert result.outcome is Outcome.NO_BASIS
    assert "definition" in result.reason


def test_a_range_in_the_source_contradicts_only_if_even_its_upper_end_is_too_low() -> None:
    assert outcome("100", "between 70 and 85") is Outcome.AGREES
    assert outcome("100", "between 60 and 79") is Outcome.CONTRADICTS


def test_a_claimed_range_is_measured_by_its_lower_end() -> None:
    assert outcome("between 100 and 120", "81") is Outcome.AGREES
    assert outcome("between 100 and 120", "79") is Outcome.CONTRADICTS


def test_an_upper_limit_in_the_source_can_contradict_but_a_lower_limit_is_read_as_about() -> None:
    assert outcome("100", "under 70") is Outcome.CONTRADICTS
    assert outcome("100", "more than 70") is Outcome.CONTRADICTS, "idiom: a little above 70"
    assert compare(q("100"), q("more than 70")).by_limit is True
    assert compare(q("100"), q("70")).by_limit is False
    assert compare(q("100"), q("under 70")).by_limit is False, "certain: it is below 70"


def test_a_limit_is_read_as_a_value_a_little_beyond_it_and_the_comparison_says_so() -> None:
    """A source writes "more than 24,000 employees" and means a few more. Read strictly, a
    lower limit could never contradict a higher claim. The comparison is made, and it is
    marked for whoever decides (review of D2, decision D-053)."""
    lower = Direction.LOWER
    churn = compare(q("3%"), q("under 5%"), direction=lower)
    assert churn.outcome is Outcome.CONTRADICTS and churn.by_limit is True
    certain = compare(q("3%"), q("more than 5%"), direction=lower)
    assert certain.outcome is Outcome.CONTRADICTS and certain.by_limit is False


@pytest.mark.parametrize(
    ("claimed", "source", "direction"),
    [
        ("100", "up to 130", Direction.HIGHER),
        ("100", "up to 95", Direction.HIGHER),
        ("100", "less than 500", Direction.HIGHER),
        ("3%", "more than 2%", Direction.LOWER),
        ("3%", "at least 3%", Direction.LOWER),
        ("3 days", "over 1 day", Direction.LOWER),
    ],
)
def test_a_limit_on_the_wrong_side_says_nothing_in_favour_of_a_claim(
    claimed: str, source: str, direction: Direction
) -> None:
    """ "Up to 130" does not say that there are at least 80. It cannot agree with 100."""
    result = compare(q(claimed), q(source), direction=direction)
    assert result.outcome is Outcome.NO_BASIS
    assert "limit" in result.reason


def test_a_limit_on_the_right_side_agrees_for_certain() -> None:
    assert outcome("100", "more than 90") is Outcome.AGREES
    assert outcome("100", "more than 130") is Outcome.CLAIM_UNDERSTATES
    assert compare(q("100"), q("more than 90")).by_limit is False
    assert outcome("3%", "under 3.5%", direction=Direction.LOWER) is Outcome.AGREES
    assert outcome("3%", "under 2%", direction=Direction.LOWER) is Outcome.CLAIM_UNDERSTATES


def test_a_claim_that_names_only_a_ceiling_claims_nothing_that_could_be_contradicted() -> None:
    """ "Up to 100 customers" is not a claim of 100. "Over 100" is: brief 6.5."""
    assert outcome("up to 100", "50") is Outcome.NO_BASIS
    assert outcome("over 100", "50") is Outcome.CONTRADICTS
    lower = Direction.LOWER
    assert outcome("more than 3 days", "9 days", direction=lower) is Outcome.NO_BASIS
    assert outcome("under 3 days", "9 days", direction=lower) is Outcome.CONTRADICTS


def test_where_lower_is_better_a_claimed_range_is_measured_by_its_upper_end() -> None:
    """The end that is easier to meet, as with "over X"."""
    lower = Direction.LOWER
    assert outcome("2 to 3 days", "3.6 days", direction=lower) is Outcome.AGREES
    assert outcome("2 to 3 days", "3.7 days", direction=lower) is Outcome.CONTRADICTS


def test_the_reason_does_not_round_a_contradiction_up_to_the_threshold() -> None:
    result = compare(q("25"), q("19.9"))
    assert result.outcome is Outcome.CONTRADICTS
    assert "79.6%" in result.reason and "80%" not in result.reason


# --- A minus sign (review of D2) -------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "value", "unit"),
    [
        ("-5%", "-5", "%"),
        ("\N{MINUS SIGN}5 %", "-5", "%"),
        ("a change of -5.2% in sales", "-5.2", "%"),
        ("Umsatz \N{EN DASH}5 % zum Vorjahr", "-5", "%"),
        ("(-3.1 million)", "-3100000", ""),
        ("-\N{EURO SIGN}5m", "-5000000", "EUR"),
        ("EBIT: -12,4 Mio. Euro", "-12400000", "EUR"),
    ],
)
def test_a_minus_sign_makes_a_number_negative(text: str, value: str, unit: str) -> None:
    found = q(text)
    assert (found.value, found.unit) == (D(value), unit)
    assert found.text.startswith(("-", "\N{MINUS SIGN}", "\N{EN DASH}"))


@pytest.mark.parametrize(
    "text",
    ["10-12%", "pages 5-7", "a 5-year plan", "2024-25", "COVID-19", "Q4-2025", "5 - 3", "A-5"],
)
def test_a_hyphen_between_two_things_is_no_minus_sign(text: str) -> None:
    assert all(found.value >= 0 for found in find_quantities(text)), text


def test_a_decline_does_not_agree_with_a_claimed_growth() -> None:
    assert outcome("5%", "-5%") is Outcome.CONTRADICTS
    assert outcome("5%", "5%") is Outcome.AGREES
    assert outcome("-5%", "5%") is Outcome.NO_BASIS, "a claim that is not positive"


def test_zero_and_negative_claims_are_no_basis() -> None:
    zero = Quantity(D(0))
    assert compare(zero, q("5")).outcome is Outcome.NO_BASIS
    assert compare(Quantity(D(-5)), q("5")).outcome is Outcome.NO_BASIS


# --- Properties ------------------------------------------------------------------------------

WHOLE = st.integers(min_value=0, max_value=999_999_999_999)
FRACTION = st.integers(min_value=0, max_value=99)


def grouped(whole: int, separator: str) -> str:
    digits = str(whole)
    groups = []
    while len(digits) > 3:
        groups.insert(0, digits[-3:])
        digits = digits[:-3]
    return separator.join([digits, *groups])


STYLES = {
    "en": (",", "."),
    "de": (".", ","),
    "fr": (" ", ","),
    "fr-nbsp": (NBSP, ","),
    "ch": ("'", "."),
}


@settings(max_examples=400)
@given(WHOLE, FRACTION, st.sampled_from(sorted(STYLES)), st.booleans())
def test_a_number_written_in_any_of_the_three_ways_reads_back_as_itself(
    whole: int, fraction: int, style: str, with_fraction: bool
) -> None:
    group, decimal_mark = STYLES[style]
    text = grouped(whole, group)
    expected = D(whole)
    if with_fraction:
        text += f"{decimal_mark}{fraction:02d}"
        expected += D(fraction) / 100
    # Two digits after the decimal mark, or groups written out: never ambiguous, except a
    # single group of three, which needs to know the convention.
    assert parse_number(text, decimal_comma=decimal_mark == ",") == expected


MAGNITUDES = {
    "en": [("k", 3), (" thousand", 3), ("m", 6), (" mn", 6), (" million", 6), ("bn", 9),
           (" billion", 9)],
    "de": [(" Tsd.", 3), (" Mio.", 6), (" Millionen", 6), (" Mrd.", 9), (" Milliarden", 9)],
    "fr": [(" millions", 6), (" milliards", 9)],
}  # fmt: skip
CURRENCY = {
    "en": [("\N{POUND SIGN}", "", "GBP"), ("$", "", "USD"), ("", " euros", "EUR")],
    "de": [("", " Euro", "EUR"), ("", " \N{EURO SIGN}", "EUR"), ("", " Franken", "CHF")],
    "fr": [("", " euros", "EUR"), ("", " \N{EURO SIGN}", "EUR")],
}
APPROXIMATORS = {
    "en": [("", Bound.EXACT), ("around ", Bound.ABOUT), ("over ", Bound.AT_LEAST),
           ("more than ", Bound.AT_LEAST), ("nearly ", Bound.NEARLY)],
    "de": [("", Bound.EXACT), ("rund ", Bound.ABOUT), ("mehr als ", Bound.AT_LEAST),
           ("knapp ", Bound.NEARLY), ("fast ", Bound.NEARLY)],
    "fr": [("", Bound.EXACT), ("environ ", Bound.ABOUT), ("plus de ", Bound.AT_LEAST)],
}  # fmt: skip


@settings(max_examples=400)
@given(st.data())
def test_a_quantity_written_out_in_a_sentence_reads_back_as_itself(data: st.DataObject) -> None:
    """Feature F-049: English, German and French formats, with magnitude, currency and
    approximator, inside a sentence."""
    language = data.draw(st.sampled_from(["en", "de", "fr"]))
    whole = data.draw(st.integers(min_value=1, max_value=999))
    tenths = data.draw(st.integers(min_value=0, max_value=9))
    word, power = data.draw(st.sampled_from(MAGNITUDES[language]))
    before, after, code = data.draw(st.sampled_from(CURRENCY[language]))
    approximator, bound = data.draw(st.sampled_from(APPROXIMATORS[language]))
    decimal_mark = "." if language == "en" else ","
    number = f"{whole}{decimal_mark}{tenths}"
    written = f"{approximator}{before}{number}{word}{after}"
    lead = {
        "en": "It reported ",
        "de": "Es meldete ",
        "fr": "Il a d\N{LATIN SMALL LETTER E WITH ACUTE}clar\N{LATIN SMALL LETTER E WITH ACUTE} ",
    }[language]
    tail = {
        "en": " for the year.",
        "de": " f\N{LATIN SMALL LETTER U WITH DIAERESIS}r das Jahr.",
        "fr": " pour l'ann\N{LATIN SMALL LETTER E WITH ACUTE}e.",
    }[language]
    found = find_quantities(lead + written + tail)
    assert len(found) == 1, (written, found)
    quantity = found[0]
    assert quantity.value == (D(whole) + D(tenths) / 10) * D(10) ** power, written
    assert quantity.unit == code, written
    assert quantity.bound is bound, written
    assert not quantity.ambiguous


@settings(max_examples=300)
@given(st.text(max_size=200))
def test_any_text_can_be_searched_for_quantities(text: str) -> None:
    for quantity in find_quantities(text):
        assert text[quantity.start : quantity.end] == quantity.text
        assert quantity.value == quantity.value  # a number, not NaN
    parse_period(text)
    decimal_comma_of(text)


@settings(max_examples=300)
@given(
    st.decimals(min_value=D("0.01"), max_value=D("1e12"), places=2),
    st.decimals(min_value=D("0.01"), max_value=D("1e12"), places=2),
)
def test_the_twenty_percent_rule_holds_for_any_two_values(claimed: D, source: D) -> None:
    result = compare(Quantity(claimed), Quantity(source))
    if source * 5 < claimed * 4:
        assert result.outcome is Outcome.CONTRADICTS
    elif source * 5 > claimed * 6:
        assert result.outcome is Outcome.CLAIM_UNDERSTATES
    else:
        assert result.outcome is Outcome.AGREES
    assert result.ratio == source / claimed


# --- A figure with three decimals before "billion" (found while authoring, 2026-11-30) ---------


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("3.517 billion", "3517000000"),
        ("$3.517 billion", "3517000000"),
        ("3,517 Milliarden Euro", "3517000000"),
        ("1,194 Mrd. Euro", "1194000000"),
        ("2,5 Milliarden", "2500000000"),
        ("\N{POUND SIGN}2.151bn", "2151000000"),
        ("1.392 trillion", "1392000000000"),
        ("3.517 billion to 3.608 billion", "3517000000"),
    ],
)
def test_one_separator_and_three_digits_before_billions_is_a_decimal(text: str, value: str) -> None:
    """Nobody writes thousands of billions with a separator: "3.517 billion" is three and
    a half billion in every convention. Read as thousands it is a thousand times the
    figure, and a key had to be written in millions to get its ratio right."""
    quantity = q(text)
    assert quantity.value == D(value)
    assert not quantity.ambiguous


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("2,151 million", "2151000000"),  # thousands of millions are written
        ("3.608 Millionen", "3608000000"),
        ("3.517", "3517"),
        ("34,000 people", "34000"),
    ],
)
def test_before_millions_and_without_a_scale_the_reading_stays(text: str, value: str) -> None:
    quantity = q(text)
    assert quantity.value == D(value) and quantity.ambiguous


def test_a_hint_still_decides_before_billions() -> None:
    assert q("3.517 Milliarden", decimal_comma=True).value == D("3517000000000")
    assert q("3,517 Milliarden", decimal_comma=True).value == D("3517000000")


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("4.305 Milliarden Euro", "4305000000000"),  # German: thousands of billions
        ("3,517 billion", "3517000000000"),  # English: a comma groups thousands
        ("1.194 Mrd. Euro", "1194000000000"),
    ],
)
def test_the_other_separator_before_billions_groups_thousands(text: str, value: str) -> None:
    """Review of D6: a country's output is "4.305 Milliarden Euro" in German. The word
    for billions says which language writes the figure, and so which mark is which."""
    assert q(text).value == D(value)


# --- A number written as a word before its magnitude (experiment E-35) --------------------------


@pytest.mark.parametrize(
    ("text", "digits"),
    [
        ("about one million customers", "about 1 million customers"),
        ("Two billion euros", "2 billion euros"),
        ("rund eine Million Kunden", "rund 1 Million Kunden"),
        ("zwei Milliarden Euro", "2 Milliarden Euro"),
        ("a million users", "1 million users"),
        ("half a million users", "0.5 million users"),
        ("trois millions de patients", "3 millions de patients"),
        ("twelve thousand", "12 thousand"),
    ],
)
def test_a_number_word_before_a_magnitude_is_read_as_its_digits(text: str, digits: str) -> None:
    assert with_digits(text) == digits
    assert parse_quantity(with_digits(text)) is not None


@pytest.mark.parametrize(
    "text",
    [
        "one of the largest makers",
        "a billionaire founded it",
        "millions of users",
        "the one million mark",  # still read: the word stands before the magnitude
        "1.2 million users",
        "",
    ],
)
def test_other_words_stay(text: str) -> None:
    expected = "the 1 million mark" if text == "the one million mark" else text
    assert with_digits(text) == expected


# --- A claim that draws a line (experiment E-39) -------------------------------------------------


@pytest.mark.parametrize(
    ("claimed", "source", "direction", "short"),
    [
        # "More than 100": a source at or above the line shows it, one a little below does not.
        ("more than 100", "100", Direction.HIGHER, False),
        ("more than 100", "130", Direction.HIGHER, False),
        ("more than 100", "90", Direction.HIGHER, True),
        ("over 100", "more than 90", Direction.HIGHER, True),
        ("at least 100", "81", Direction.HIGHER, True),
        # Below the tolerance it is a contradiction, which is another matter.
        ("more than 100", "70", Direction.HIGHER, False),
        # "About 100" and "100" claim a value: the 20% rule as it is.
        ("about 100", "90", Direction.HIGHER, False),
        ("100", "90", Direction.HIGHER, False),
        # Where less is better the line is an upper one.
        ("under 3%", "3.4%", Direction.LOWER, True),
        ("under 3%", "2.5%", Direction.LOWER, False),
        ("3%", "3.4%", Direction.LOWER, False),
    ],
)
def test_a_source_within_the_tolerance_and_short_of_a_claimed_line_is_marked(
    claimed: str, source: str, direction: Direction, short: bool
) -> None:
    result = compare(q(claimed), q(source), direction=direction)
    assert result.short_of_limit is short
    if short:
        assert result.outcome is Outcome.AGREES, "by the 20% rule the two agree, as before"


def test_two_units_that_differ_are_marked_and_a_missing_unit_is_not() -> None:
    assert compare(q("EUR 80 million"), q("$95.5M")).other_unit is True
    assert compare(q("EUR 80 million"), q("95.5 million")).other_unit is False
    assert compare(q("EUR 80 million"), q("EUR 95.5 million")).other_unit is False
