"""The deciding fact has to be in the quote (brief 6.3, feature F-054).

A reader names the fact that settles a claim: a figure, a name or a defining term, as
the page writes it. Code finds where it stands, cuts a quote around it and checks that
the quote states it. The first live runs lost two red flags and one true claim without
this: a figure in a fact box cannot be quoted, and a quote cut blindly lost its figure.
"""

from __future__ import annotations

import json

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from kit_shim.matcher import ShimMatcher, word_count
from redflag import evidence
from redflag.evidence import (
    Page,
    locate,
    quote_around,
    reanchor,
    rows_around,
    states,
    word_spans,
)
from tests.conftest import FIXTURES

UE = "\N{LATIN SMALL LETTER U WITH DIAERESIS}"
POUND = "\N{POUND SIGN}"
EURO = "\N{EURO SIGN}"
S1 = "\N{SUPERSCRIPT ONE}"
S2 = "\N{SUPERSCRIPT TWO}"
C1 = "\N{DINGBAT NEGATIVE CIRCLED DIGIT ONE}"
C2 = "\N{DINGBAT NEGATIVE CIRCLED DIGIT TWO}"
C3 = "\N{DINGBAT NEGATIVE CIRCLED DIGIT THREE}"
C4 = "\N{DINGBAT NEGATIVE CIRCLED DIGIT FOUR}"
C5 = "\N{DINGBAT NEGATIVE CIRCLED DIGIT FIVE}"
NBSP = "\N{NO-BREAK SPACE}"
E_ACUTE = "\N{LATIN SMALL LETTER E WITH ACUTE}"
AE = "\N{LATIN SMALL LETTER A WITH DIAERESIS}"
URL = "https://registry.example/acme"


@pytest.fixture(autouse=True)
def quotes_over_rows(monkeypatch: pytest.MonkeyPatch) -> None:
    """The tests of this file see the rows of a fact box quoted. That is switched off by
    default until question Q-020 is answered; ``tests/test_evidence.py`` holds the default."""
    monkeypatch.setattr(evidence, "QUOTE_OVER_ROWS", True)


# --- Words and where they stand (feature F-053) ----------------------------------------------


def test_every_word_has_its_place_in_the_text() -> None:
    text = f"  Umsatz:\t1.430,0{NBSP}Mio. {EURO}\n\n caf{E_ACUTE}  {C1} "
    spans = word_spans(text)
    assert [text[start:end] for start, end in spans] == [
        "Umsatz:",
        "1.430,0",
        "Mio.",
        EURO,
        f"caf{E_ACUTE}",
        C1,
    ]
    assert len(spans) == len(text.split())


def test_a_page_maps_places_to_words_and_back() -> None:
    page = Page.of(URL, "Register\nAcme employed 140 people in 2025.\nImprint")
    assert [page.text[start:end] for start, end in page.words] == page.text.split()
    at = page.text.index("140")
    assert page.word_at(at) == 3 and page.word_at(at + 2) == 3
    assert page.word_at(page.text.index("\n")) is None, "between two words"
    assert page.word_at(10_000) is None and page.word_at(-1) is None


@settings(max_examples=200)
@given(st.text(alphabet=f" \t\n{NBSP}ab1,.{E_ACUTE}", max_size=120))
def test_words_and_places_agree_for_any_text(text: str) -> None:
    spans = word_spans(text)
    assert [text[start:end] for start, end in spans] == text.split()
    page = Page.of(URL, text)
    for index, (start, end) in enumerate(page.words):
        assert page.word_at(start) == index and page.word_at(end - 1) == index


def test_the_hash_of_a_page_is_the_hash_of_the_text_quotes_are_cut_from() -> None:
    import hashlib

    text = "Register\nAcme employed 140 people on average in the financial year 2025.\nImprint"
    page = Page.of(URL, text)
    quote = page.quote(2, 2)
    assert quote is not None and quote in page.text
    assert page.sha256 == "sha256:" + hashlib.sha256(page.text.encode("utf-8")).hexdigest()


# --- Finding a fact on a page ----------------------------------------------------------------

TABLE = (
    f"Tabelle 5 Umsatzst{AE}rkste Unternehmen 2025 2024 Filialen Umsatz in Mio. Euro (netto)"
    f" {C1} Fielmann Hamburg, Niederlassungen Deutschland 633"
    f" 1.483,0 626 1.430,0 {C2} Apollo Optik Schwabach, inkl."
    f" Franchisepartner 901{S2} 820,0{S1} 901{S2}"
    f" 818,8{S1} {C3} Pro Optik Wendlingen,"
)


SALES = f"Total sales hit a record {POUND}2,151 million, up 6.8%."
STAFF = "arbeiten rund 5.000 Mitarbeiter.[3]"
USERS = "counts paying customers, not registered users"


def found(text: str, fact: str) -> list[str]:
    return [text[start:end] for start, end in locate(text, fact)]


@pytest.mark.parametrize(
    ("text", "fact", "expected"),
    [
        # A number is found however the reader or the page formats it.
        (SALES, "2,151", [f"{POUND}2,151"]),
        (SALES, "2.151", [f"{POUND}2,151"]),
        (SALES, f"{POUND}2151 million", [f"{POUND}2,151 million,"]),
        (STAFF, "5,000", ["5.000"]),
        (STAFF, "rund 5.000 Mitarbeiter", ["rund 5.000 Mitarbeiter.[3]"]),
        (TABLE, "818.8", [f"818,8{S1}"]),
        (TABLE, "818,8", [f"818,8{S1}"]),
        (TABLE, "1.430,0", ["1.430,0"]),
        ("ein Absatzmarktanteil von 57 Prozent und", "57 Prozent", ["57 Prozent"]),
        ("ein Absatzmarktanteil von 57 Prozent und", "57%", ["57"]),
        # A name and a term, whatever the case and the accents.
        ("Das Ranking wird von Fielmann angef" + UE + "hrt.", "fielmann", ["Fielmann"]),
        ("einen Umsatzmarktanteil von 25 Prozent", "UMSATZMARKTANTEIL", ["Umsatzmarktanteil"]),
        ("im Gesch" + AE + "ftsjahr 2025", "Geschaftsjahr 2025", ["Gesch" + AE + "ftsjahr 2025"]),
        (USERS, "paying customers", ["paying customers,"]),
        # A name inside a compound, with a possessive, with a footnote mark.
        ("Die Fielmann-Gruppe w" + AE + "chst.", "Fielmann", ["Fielmann-Gruppe"]),
        ("Die Apollo-Optik Holding", "Apollo Optik", ["Apollo-Optik"]),
        ("ahead of Costa's 2,671 outlets", "Costa", ["Costa's"]),
        (f"inkl. Franchisepartner{S2} 901", "franchisepartner", [f"Franchisepartner{S2}"]),
        ("liegt auf Rang 2.[4]", "Rang 2", ["Rang 2.[4]"]),
        ("Umsatz: 2,44 Mrd. Euro (2025)[1]", "2025", ["(2025)[1]"]),
        # Thousands set apart by spaces, where the reader wrote them together.
        ("Die Firma hat 5 000 Besch" + AE + "ftigte.", "5.000", ["5 000"]),
        (f"un effectif de 12{NBSP}345,5 personnes", "12345.5", [f"12{NBSP}345,5"]),
        ("Die Firma hat 5 000 Besch" + AE + "ftigte.", "5 000", ["5 000"]),
        # Twice on the page: both places, in order. Twice in one word: one place.
        ("140 people in 2024 and 140 people in 2025", "140 people", ["140 people", "140 people"]),
        ("the season 2025/2025 was long", "2025", ["2025/2025"]),
    ],
)  # fmt: skip
def test_a_fact_is_found_where_it_stands(text: str, fact: str, expected: list[str]) -> None:
    assert found(text, fact) == expected


@pytest.mark.parametrize(
    ("text", "fact"),
    [
        (f"Total sales hit a record {POUND}2,151 million", "2,152"),
        (f"Total sales hit a record {POUND}2,151 million", "21,51"),
        ("arbeiten rund 5.000 Mitarbeiter", "50.000"),
        ("published in 2025 by the registry", "25"),
        ("Das Ranking wird von Fielmann angef" + UE + "hrt.", "Apollo"),
        ("counts paying customers, not registered users", "customers paying"),
        ("Tabelle: 633 1.483,0 626 1.430,0", "6331483"),
        ("in den Jahren 2024 633 Filialen", "2024633"),
        ("two cells 901\n818 in two lines", "901818"),
        ("the footnote [140] says so", "140"),
        ("anything at all", ""),
        ("anything at all", "   "),
        ("anything at all", ".,;"),
        ("", "140"),
    ],
)
def test_a_fact_that_is_not_there_is_not_found(text: str, fact: str) -> None:
    assert locate(text, fact) == []


def test_when_the_words_around_a_figure_differ_the_figure_alone_is_looked_for() -> None:
    """A reader writes "2.15bn pounds" where the page says "2.15 billion". The figure is
    what has to be there."""
    text = f"Total sales grew 6.8% to {POUND}2.15 billion from {POUND}2.01 billion."
    assert found(text, "2.15bn pounds") == [f"{POUND}2.15"]
    assert found(text, "revenue of 2.01 billion pounds") == [f"{POUND}2.01"]
    assert locate(text, "revenue of three billion pounds") == [], "no figure, and no such words"


def test_a_quote_states_a_fact_or_it_does_not() -> None:
    quote = "Fielmann Hamburg, Niederlassungen Deutschland 633 1.483,0 626 1.430,0"
    assert states(quote, "1430") and states(quote, "Fielmann") and states(quote, "1.483,0")
    assert not states(quote, "818,8"), "the figure of the next row"
    assert not states(quote, ""), "a quote cannot state nothing"


# --- A quote around the fact -----------------------------------------------------------------

REPORT = "\n".join(
    [
        "Annual report",
        "The company was founded in Munich in 2015. It builds sensors for industry and"
        " employed 140 people on average in the financial year 2025. It sells to customers"
        " in eleven countries.",
        "Staff 140",
        "Key figures at a glance for readers who are in a hurry today",
    ]
)


def around(text: str, fact: str, which: int = 0) -> str | None:
    page = Page.of(URL, text)
    return quote_around(page, locate(text, fact)[which])


def test_the_quote_is_the_sentence_of_the_fact() -> None:
    quote = around(REPORT, "140")
    assert quote == (
        "It builds sensors for industry and employed 140 people on average in the financial"
        " year 2025."
    )
    assert word_count(quote) == 16


def test_a_sentence_of_twelve_words_stands_alone() -> None:
    text = (
        "The report of the registry gives the staff of the company. In 2025 the company"
        " employed 140 people at its two production sites. More follows after that sentence."
    )
    quote = around(text, "140")
    assert quote == "In 2025 the company employed 140 people at its two production sites."
    assert word_count(quote) == 12


def test_a_sentence_of_eleven_words_takes_the_one_before_it() -> None:
    """What a fact is about tends to stand before it."""
    text = (
        "The report of the registry gives the staff of the company. In 2025 the company"
        " employed 140 people at its two sites. More follows after that sentence."
    )
    quote = around(text, "140")
    assert quote == (
        "The report of the registry gives the staff of the company. In 2025 the company"
        " employed 140 people at its two sites."
    )
    assert word_count(quote) == 22


def test_the_first_sentence_of_a_paragraph_takes_the_one_after_it() -> None:
    text = "Acme employed 140 people in 2025. It sells sensors to customers in eleven countries."
    assert around(text, "140") == text


def test_a_quote_never_leaves_the_paragraph_of_its_fact() -> None:
    quote = around(REPORT, "eleven countries")
    assert quote is not None and "\n" not in quote
    assert "eleven countries" in quote and "Staff" not in quote


def test_a_fact_in_a_paragraph_of_fewer_than_six_words_cannot_be_quoted_there() -> None:
    """The fact box of an encyclopaedia page: "Staff 140"."""
    assert around(REPORT, "140", which=1) is None


def test_a_short_paragraph_of_six_words_or_more_is_quoted_whole() -> None:
    text = "Heading\nAcme employs 140 people in Munich today\nFooter"
    assert around(text, "140") == "Acme employs 140 people in Munich today"


LONG_TABLE = (
    "Allerdings ist zu ber"
    + UE
    + "cksichtigen, dass gleichzeitig die Anzahl der "
    + TABLE
    + " inkl."
    f" Franchisepartner 195{S2} 176,0{S1} 195{S2}"
    f" 175,2{S1} {C4} Eyes + more Hamburg, inkl."
    f" Franchisepartner 240 157,1 226 133,8 {C5} Mister Spex"
)


def test_a_table_of_up_to_45_words_is_quoted_whole() -> None:
    assert word_count(TABLE) == 35
    assert around(TABLE, "818,8") == TABLE


def test_in_a_long_sentence_the_window_starts_at_its_start_if_the_fact_is_within_reach() -> None:
    """The heading of a table says what its figures are."""
    assert word_count(LONG_TABLE) > 45
    quote = around(LONG_TABLE, "818,8")
    assert quote is not None and word_count(quote) == 45
    assert quote.startswith("Allerdings ist zu")
    assert "818,8" in quote and "Apollo Optik Schwabach" in quote
    assert quote in LONG_TABLE


def test_in_a_long_sentence_a_fact_far_from_the_start_keeps_what_stands_before_it() -> None:
    quote = around(LONG_TABLE, "157,1")
    assert quote is not None and word_count(quote) == 45
    assert "157,1" in quote, "the figure"
    assert "Eyes + more Hamburg" in quote, "what the figure belongs to stands before it"
    assert not quote.startswith("Allerdings")
    assert quote in LONG_TABLE


def test_far_from_both_ends_of_a_long_sentence_eight_words_follow_the_fact() -> None:
    """Its unit and its period tend to stand right after a figure."""
    words = [f"w{n}" for n in range(100)]
    words[70] = "12,5"
    assert around(" ".join(words), "12,5") == " ".join(words[34:79])


def test_a_place_that_is_no_word_gives_no_quote() -> None:
    page = Page.of(URL, REPORT)
    gap = REPORT.index("\n")
    assert quote_around(page, (gap, gap + 1)) is None
    assert rows_around(page, (gap, gap + 1)) is None


def test_a_fact_at_the_start_of_a_long_sentence_keeps_the_start() -> None:
    text = "Revenue of 12.4 million euros was reported for the year, " + " ".join(
        f"and then word{n}" for n in range(16)
    )
    quote = around(text, "12.4")
    assert quote is not None and quote.startswith("Revenue of 12.4 million euros")
    assert word_count(quote) == 45


@settings(max_examples=300)
@given(
    st.lists(
        st.lists(st.text(alphabet="abcdeAB.,", min_size=1, max_size=5), min_size=1, max_size=70),
        min_size=1,
        max_size=5,
    ),
    st.data(),
)
def test_any_quote_around_any_word_holds_that_word_and_passes_the_matcher(
    paragraphs: list[list[str]], data: st.DataObject
) -> None:
    text = "\n".join(" ".join(words) for words in paragraphs)
    page = Page.of(URL, text)
    index = data.draw(st.integers(0, len(page.words) - 1))
    place = page.words[index]
    quote = quote_around(page, place)
    line = text.count("\n", 0, place[0])
    if len(paragraphs[line]) < 6:
        assert quote is None
        return
    assert quote is not None
    assert "\n" not in quote and quote in text
    assert 6 <= word_count(quote) <= 45
    start = text.index(quote, max(0, place[1] - len(quote)))
    assert start <= place[0] and place[1] <= start + len(quote), "the word is inside"
    assert ShimMatcher().match(quote, text).valid


def test_a_neighbour_that_does_not_fit_whole_gives_single_words() -> None:
    long = " ".join(f"word{n}" for n in range(40))
    text = f"{long} ends here. In 2025 it employed 140 people. Then {long} follows."
    quote = around(text, "140")
    assert quote == "word36 word37 word38 word39 ends here. In 2025 it employed 140 people."
    assert word_count(quote) == 12


# --- A fact box: lines too short to quote ----------------------------------------------------

BOX = "\n".join(
    [
        "Acme Sensors is a maker of industrial sensors with its seat in Munich.",
        "Acme Sensors GmbH",
        "Legal form GmbH",
        "Founded 2015",
        "Seat Munich, Germany",
        "Staff 23,807 (2025)[1]",
        "Revenue 2.44 bn euros (2025)[1]",
        "Industry Sensors",
        "",
        "Website acme.example",
        "Acme Sensors was founded in 2015 and has grown in every year since then.",
    ]
)


def rows(text: str, fact: str) -> str | None:
    page = Page.of(URL, text)
    return rows_around(page, locate(text, fact)[0])


def test_a_fact_in_a_fact_box_is_quoted_with_the_rows_around_it() -> None:
    """The label of a value can stand in the line before it, so that one comes first."""
    quote = rows(BOX, "23,807")
    assert quote == (
        "Founded 2015\nSeat Munich, Germany\nStaff 23,807 (2025)[1]\n"
        "Revenue 2.44 bn euros (2025)[1]"
    )
    assert word_count(quote) == 13
    assert quote in BOX, "letter for letter, with its line breaks"
    assert ShimMatcher().match(quote, BOX).valid


def test_an_empty_line_and_a_line_of_six_words_end_the_box() -> None:
    quote = rows(BOX, "Industry Sensors")
    assert quote == (
        "Seat Munich, Germany\nStaff 23,807 (2025)[1]\nRevenue 2.44 bn euros (2025)[1]\n"
        "Industry Sensors"
    )
    assert "Website" not in quote, "after the empty line"
    top = rows(BOX, "Acme Sensors GmbH")
    assert top is not None and top.startswith("Acme Sensors GmbH\n"), "the long line stays out"


def test_a_short_line_without_enough_rows_around_it_gives_no_quote() -> None:
    assert rows(BOX, "acme.example") is None, "two words, an empty line before, a long line after"
    assert rows("Staff 140", "140") is None
    assert rows("Imprint\n\nStaff 140\n\nContact", "140") is None


def test_a_line_that_can_be_quoted_by_itself_is_not_a_row() -> None:
    assert rows(BOX, "industrial sensors") is None


@settings(max_examples=300)
@given(
    st.lists(
        st.one_of(
            st.just([]),
            st.lists(st.text(alphabet="abc1.,", min_size=1, max_size=4), min_size=1, max_size=9),
        ),
        min_size=1,
        max_size=12,
    ),
    st.data(),
)
def test_any_quote_over_rows_holds_its_word_and_passes_the_matcher(
    lines: list[list[str]], data: st.DataObject
) -> None:
    text = "\n".join(" ".join(words) for words in lines)
    page = Page.of(URL, text)
    if not page.words:
        return
    place = page.words[data.draw(st.integers(0, len(page.words) - 1))]
    quote = rows_around(page, place)
    own = lines[text.count("\n", 0, place[0])]
    if len(own) >= 6:
        assert quote is None, "a line that can be quoted by itself"
        return
    if quote is None:
        return
    assert quote in text
    assert 6 <= word_count(quote) <= 45
    assert all(0 < len(line.split()) < 6 for line in quote.split("\n")), "short rows only"
    start = text.index(quote, max(0, place[1] - len(quote)))
    assert start <= place[0] and place[1] <= start + len(quote), "the word is inside"
    assert ShimMatcher().match(quote, text).valid


# --- Which place to quote, when the fact stands in several -----------------------------------


def kept_page(address: str) -> Page:
    """A page as a live run fetched it on 2026-11-26 (``tests/fixtures/pages``)."""
    kept = (
        json.loads(path.read_text(encoding="utf-8")) for path in (FIXTURES / "pages").glob("*.json")
    )
    recorded = next(page for page in kept if page["url"].startswith(address))
    return Page.of(recorded["url"], recorded["text"])


def box_of(page: Page, label: str) -> int:
    return next(s.number for s in page.segments if page.segment(s.number).startswith(label))


def test_the_running_text_is_quoted_when_the_reader_pointed_at_a_fact_box() -> None:
    """Feature F-178, on a page that a live run fetched on 2026-11-26. The reader found the
    number of employees in the fact box, a line of four words. The same figure stands in
    a sentence further down. Nothing but the page says so: the claim is in English."""
    page = kept_page("https://de.wikipedia.org/wiki/Apollo-Optik")
    box = box_of(page, "Mitarbeiterzahl")
    quote = page.quote_stating(
        "5.000", pointed=(box, box), about=["Target employs more than 7,000 people."]
    )
    assert quote is not None
    assert states(quote, "5.000") and "Mitarbeiter" in quote
    assert 12 <= word_count(quote) <= 45
    assert "Mitarbeiterzahl" not in quote and "\n" not in quote, "the sentence, not the fact box"
    assert ShimMatcher().match(quote, page.text).valid


def test_a_figure_that_stands_only_in_a_fact_box_is_quoted_with_its_rows() -> None:
    """Feature F-178, the other page of that day: the figure is in the fact box and
    nowhere else on the page."""
    page = kept_page("https://de.wikipedia.org/wiki/Fielmann")
    box = box_of(page, "Mitarbeiterzahl")
    quote = page.quote_stating(
        "23.807", pointed=(box, box), about=["Target employs more than 34,000 people worldwide."]
    )
    assert quote is not None
    assert "Mitarbeiterzahl 23.807 (2025)[1]" in quote.split("\n")
    assert 12 <= word_count(quote) <= 45
    assert quote in page.text and ShimMatcher().match(quote, page.text).valid


def test_without_quotes_over_rows_a_figure_in_a_fact_box_gives_no_quote(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The switch for assumption U22: a matcher that does not take a line break for spacing."""
    monkeypatch.setattr(evidence, "QUOTE_OVER_ROWS", False)
    page = kept_page("https://de.wikipedia.org/wiki/Fielmann")
    box = box_of(page, "Mitarbeiterzahl")
    assert page.quote_stating("23.807", pointed=(box, box)) is None


SITES = (
    "Heading\n"
    "In 2024 the group employed 140 people in its plants and offices in Germany.\n"
    "In 2025 the group employed 140 people in its plants and offices in Austria.\n"
)


def test_the_paragraph_the_reader_pointed_at_is_quoted_first() -> None:
    page = Page.of(URL, SITES)
    first = page.quote_stating("140 people", pointed=(2, 2))
    second = page.quote_stating("140 people", pointed=(3, 3))
    assert first is not None and "Germany" in first
    assert second is not None and "Austria" in second
    assert page.quote_stating("140 people", pointed=(3, 2)) == first, "in either order"


def test_a_table_the_reader_pointed_at_is_quoted_around_its_figure() -> None:
    """The reader was told to prefer running text. Where it pointed at a table, the table
    is what it meant, also when the figure stands in a sentence elsewhere."""
    text = (
        "Kennzahlen 2025 2024 Umsatz 818,8 835,0 Filialen 901 905 Mitarbeiter 5.000 4.900\n"
        f"Im Jahr 2025 erzielte das Unternehmen nach eigener Sch{AE}tzung einen Umsatz von"
        " 818,8 Millionen Euro.\n"
    )
    page = Page.of(URL, text)
    quote = page.quote_stating("818,8", pointed=(1, 1))
    assert quote is not None and quote.startswith("Kennzahlen 2025 2024")


CANTEEN = (
    "Staff 140\n"
    "The canteen serves 140 meals a day to visitors and guests of the house.\n"
    "On average the company employed 140 people in the financial year 2025.\n"
)


def test_elsewhere_the_running_text_that_is_about_the_claim_is_quoted() -> None:
    page = Page.of(URL, CANTEEN)
    quote = page.quote_stating("140", pointed=(1, 1), about=["Target employs 250 people."])
    assert quote is not None and "employed 140 people" in quote, "people, and employs: employed"


def test_what_the_reader_pointed_at_says_what_the_fact_is_about() -> None:
    """The label of a fact box: staff. No word of the claim is needed."""
    text = CANTEEN.replace("employed 140 people", "had a staff of 140")
    page = Page.of(URL, text)
    quote = page.quote_stating("140", pointed=(1, 1))
    assert quote is not None and "had a staff of 140" in quote


def test_without_anything_in_common_the_first_place_is_quoted() -> None:
    page = Page.of(URL, CANTEEN)
    quote = page.quote_stating("140", pointed=(1, 1))
    assert quote is not None and quote.startswith("The canteen serves")


def test_running_text_about_the_claim_is_preferred_to_the_rows_of_the_fact_box() -> None:
    text = BOX + "\nIn 2025 the company had a staff of 23,807 at its sites in four countries."
    page = Page.of(URL, text)
    box = box_of(page, "Staff")
    quote = page.quote_stating("23,807", pointed=(box, box))
    assert quote == "In 2025 the company had a staff of 23,807 at its sites in four countries."


def test_running_text_about_something_else_is_not_preferred_to_the_rows() -> None:
    text = BOX + "\nThe lottery number drawn on that evening was 23,807 and nobody had it."
    page = Page.of(URL, text)
    box = box_of(page, "Staff")
    quote = page.quote_stating("23,807", pointed=(box, box))
    assert quote is not None and "Staff 23,807 (2025)[1]" in quote.split("\n")


def test_the_rows_pointed_at_are_preferred_to_an_earlier_place_about_something_else() -> None:
    text = "The lottery number drawn on that evening was 23,807 and nobody had it.\n" + BOX
    page = Page.of(URL, text)
    box = box_of(page, "Staff")
    quote = page.quote_stating("23,807", pointed=(box, box))
    assert quote is not None and "Staff 23,807 (2025)[1]" in quote.split("\n")


def test_of_two_places_about_the_claim_the_one_that_shares_more_is_quoted() -> None:
    text = (
        "Staff 140\n"
        "The company has 140 machines in its plant, and each of them runs all day.\n"
        "The company had a staff of 140 in the financial year that ended in 2025.\n"
    )
    page = Page.of(URL, text)
    quote = page.quote_stating("140", pointed=(1, 1), about=["The company employs 250."])
    assert quote is not None and "a staff of 140" in quote, "company and staff, not company alone"


def test_short_words_do_not_say_what_a_passage_is_about() -> None:
    text = (
        "Number of staff 140\n"
        "The canteen serves 140 meals a day to visitors and guests of the house.\n"
        "The company has a staff that counts 140 in the year 2025.\n"
    )
    page = Page.of(URL, text)
    quote = page.quote_stating("140", pointed=(1, 1))
    assert quote is not None and quote.startswith("The company has a staff"), "staff, and not: of"


TABLE_ROW = "Staff 2025 23,807 2024 22,631 2023 21,800 2022 20,912 2021 19,401"


def test_a_row_of_a_table_with_the_same_label_is_preferred_to_the_rows_of_the_fact_box() -> None:
    """A quote inside one paragraph comes before one that runs over line breaks."""
    page = Page.of(URL, BOX + "\n" + TABLE_ROW)
    box = box_of(page, "Staff")
    assert page.quote_stating("23,807", pointed=(box, box)) == TABLE_ROW


def test_running_text_is_preferred_to_a_row_of_a_table() -> None:
    sentence = "In 2025 the company had a staff of 23,807 at its sites in four countries."
    page = Page.of(URL, "\n".join([BOX, TABLE_ROW, sentence]))
    box = box_of(page, "Staff")
    assert page.quote_stating("23,807", pointed=(box, box)) == sentence


def test_rows_elsewhere_are_not_preferred_to_the_rows_the_reader_pointed_at() -> None:
    """Short lines that read like running text and share a word are rows all the same."""
    verse = "The staff\ncount is\n23,807 people\nin all\nplants and\noffices"
    page = Page.of(URL, verse + "\n\n" + BOX)
    assert rows_around(page, locate(page.text, "23,807")[0]) == verse
    box = box_of(page, "Staff 23,807")
    quote = page.quote_stating("23,807", pointed=(box, box))
    assert quote is not None and "Staff 23,807 (2025)[1]" in quote.split("\n")


def test_without_a_fact_or_without_its_place_there_is_no_quote() -> None:
    page = Page.of(URL, REPORT)
    assert page.quote_stating("", pointed=(2, 2)) is None
    assert page.quote_stating("9,999", pointed=(2, 2)) is None
    assert page.quote_stating("140", pointed=(0, 0)) is not None, "a pointer to nowhere"
    assert page.quote_stating("140", pointed=(99, 99)) is not None


def test_of_a_fact_that_runs_over_a_line_break_the_figure_has_to_be_in_the_quote() -> None:
    text = "The registry gives the staff of the company as 140\npeople in 2025 and no more."
    page = Page.of(URL, text)
    quote = page.quote_stating("140 people", pointed=(1, 1))
    assert quote == "The registry gives the staff of the company as 140"


def test_a_name_that_runs_over_a_line_break_is_not_stated_by_a_quote_of_one_paragraph() -> None:
    """Every quote that is given states the fact. One that holds half a name does not."""
    text = "The largest chain of the country by revenue is still Acme\nSensors, and by far."
    page = Page.of(URL, text)
    assert locate(text, "Acme Sensors") != []
    assert page.quote_stating("Acme Sensors", pointed=(1, 1)) is None


# --- Words a model wrote down instead of pointing (feature F-061) ----------------------------


def test_words_a_model_wrote_down_are_replaced_by_the_words_of_the_page() -> None:
    page = (
        "Der Umsatz stieg 2025 auf 1.430,0 Mio. Euro, so der Verband.[4]"
        f" Das Gesch{AE}ft w{AE}chst."
    )
    wrote = "der umsatz stieg 2025 auf 1,430.0 mio. euro, so der Verband"
    assert (
        reanchor(page, wrote) == "Der Umsatz stieg 2025 auf 1.430,0 Mio. Euro, so der Verband.[4]"
    )
    assert reanchor(page, f"Das  Geschaft\n w{AE}chst") == f"Das Gesch{AE}ft w{AE}chst."


def test_words_that_are_not_on_the_page_are_discarded() -> None:
    page = "Der Umsatz stieg 2025 auf 1.430,0 Mio. Euro, so der Verband."
    assert reanchor(page, "Der Umsatz stieg 2025 auf 1.530,0 Mio. Euro") is None, "another figure"
    assert reanchor(page, "Der Umsatz stieg auf 1.430,0 Mio. Euro") is None, "a word left out"
    assert reanchor(page, "Der Umsatz sank 2025") is None
    assert reanchor(page, "") is None and reanchor(page, " ... ") is None
    assert reanchor("", "Der Umsatz") is None


def test_of_two_places_with_the_same_words_the_first_is_used() -> None:
    page = "STAFF 140 in 2024. Staff 140 in 2025."
    assert reanchor(page, "staff 140") == "STAFF 140"


# --- Words that a PDF broke at the end of a line (feature F-062) -----------------------------

SZ = "\N{LATIN SMALL LETTER SHARP S}"
PDF_TEXT = (
    "In der Umsatzklasse bis 125.000 Euro pro Jahr liegt der Meister bei einem Anteil von 61 Pro-"
    f" zent. Die Ma{SZ}nahme wirkt kurz- fristig. Der Gro{SZ}- und Einzelhandel meldet einen"
    " Umsatz - anstieg in H\N{LATIN SMALL LETTER O WITH DIAERESIS}he von 5,1 Prozent."
)


@pytest.mark.parametrize(
    ("fact", "expected"),
    [
        ("61 Prozent", ["61 Pro- zent."]),
        ("61 Pro- zent", ["61 Pro- zent."]),
        ("kurzfristig", ["kurz- fristig."]),
        ("Einzelhandel", ["Einzelhandel"]),
        ("Umsatz", ["Umsatz"]),
        ("5,1 Prozent", ["5,1 Prozent."]),
    ],
)
def test_a_word_that_a_pdf_broke_at_a_line_end_is_found_whole(
    fact: str, expected: list[str]
) -> None:
    assert found(PDF_TEXT, fact) == expected


def test_a_hyphen_that_stands_for_a_second_word_joins_nothing() -> None:
    """In "short- and long-term" the hyphen holds the place of "term"."""
    assert locate(PDF_TEXT, "grossund") == []
    assert found("short- and long-term debt fell", "short and long") == ["short- and long-term"]
    assert locate("short- and long-term debt fell", "shortand") == []
    assert found("Ein- oder Ausfuhr", "oder") == ["oder"]


def test_a_figure_and_a_line_of_the_page_end_where_they_end() -> None:
    assert found("eine 5- j\N{LATIN SMALL LETTER A WITH DIAERESIS}hrige Laufzeit", "5") == ["5-"]
    assert locate("ein Anteil von 61 Pro-\nzent im Jahr", "Prozent") == [], "two paragraphs"
    assert found("ein Anteil von 61 Pro-\tzent im Jahr", "Prozent") == ["Pro-\tzent"]


def test_a_dash_between_two_words_joins_nothing() -> None:
    assert locate(PDF_TEXT, "Umsatzanstieg") == [], "a hyphen with space on both sides is a dash"
    assert found("The company - founded in 2015 - grew.", "company") == ["company"]
    assert found("Der Pro- Kopf-Umsatz stieg.", "Kopf") == ["Kopf-Umsatz"], (
        "a capital starts a word"
    )


def test_a_quote_around_a_broken_word_is_cut_from_the_page_as_it_is() -> None:
    page = Page.of(URL, PDF_TEXT)
    quote = page.quote_stating("61 Prozent", pointed=(1, 1))
    assert quote is not None and "61 Pro- zent." in quote and quote in PDF_TEXT
    assert states(quote, "61 Prozent")
    assert ShimMatcher().match(quote, PDF_TEXT).valid


def test_the_recorded_report_has_such_words_and_they_are_found() -> None:
    """The text of a PDF as a live run fetched it on 2026-11-26."""
    page = kept_page("https://cache.pressmailing.net/")
    assert "Pro- zent" in page.text
    places = [page.text[start:end] for start, end in locate(page.text, "61 Prozent")]
    assert any("61 Pro- zent" in place for place in places)
    assert all(place.startswith("61 Pro") for place in places), "and no other 61"


# --- What the review of D2 found (decision D-051) --------------------------------------------


def test_a_figure_the_reader_wrote_with_a_space_is_one_figure() -> None:
    """ "5 000 Mitarbeiter" is five thousand. It is not on a page that says "5 plants"."""
    assert locate("The group had 5 plants and 000 problems in 2025.", "5 000 Mitarbeiter") == []
    assert not states("The group had 5 plants in 2025 and wants more of them.", "5 000 Mitarbeiter")
    assert found("Die Firma hat 5 000 Mitarbeiter.", "5 000 Mitarbeiter") == ["5 000"]
    assert found("Die Firma hat 5.000 Mitarbeiter.", "5 000 Mitarbeiter") == ["5.000 Mitarbeiter."]
    assert found(f"un effectif de 12{NBSP}345 personnes", f"12{NBSP}345 personnes") == [
        f"12{NBSP}345"
    ]


def test_the_words_of_a_fact_alone_are_looked_for_only_together() -> None:
    assert locate("a staff of 140", "140 people", figure_alone=False) == []
    assert locate("a staff of 140 people", "140 people", figure_alone=False) == [(11, 21)]
    assert found("a staff of 140", "140 people") == ["140"], "the figure alone, by default"


PLAN = (
    "Rang 2\n"
    "See table 2 for the details of the plan and for the other figures of the year.\n"
    f"Nach Umsatz liegt das Unternehmen in Deutschland auf Rang 2 hinter dem Marktf{UE}hrer.\n"
)


def test_elsewhere_on_the_page_a_small_figure_alone_is_not_the_fact() -> None:
    """The reader pointed at a line that cannot be quoted. A sentence elsewhere has to
    state the fact as the reader wrote it: any "2" on a page is not "Rang 2"."""
    page = Page.of(URL, PLAN)
    quote = page.quote_stating("Rang 2", pointed=(1, 1))
    assert quote is not None and quote.startswith("Nach Umsatz liegt das Unternehmen")
    other = PLAN.replace("Rang 2\n", "2. Rang\n").split("Nach Umsatz")[0]
    assert locate(other, "Rang 2", figure_alone=False) == [], "nowhere as the reader wrote it"
    assert len(locate(other, "Rang 2")) == 2, "the figure alone: in the box and at the table"
    without = Page.of(URL, other + "Mehr steht hier nicht.\n")
    assert without.quote_stating("Rang 2", pointed=(1, 1)) is None, "not the sentence on a table"


def test_where_the_reader_pointed_the_figure_alone_is_enough() -> None:
    """The reader pointed at the paragraph and named the figure. The words around it can
    differ: "Platz 2" for "Rang 2", "57 %" for "57 Prozent"."""
    page = Page.of(URL, PLAN)
    quote = page.quote_stating("Platz 2", pointed=(3, 3))
    assert quote is not None and quote.startswith("Nach Umsatz liegt das Unternehmen")
    share = Page.of(URL, "Heading\nIm Jahr 2025 lag der Anteil am Umsatz der Branche bei 57 %.\n")
    assert share.quote_stating("57 Prozent", pointed=(2, 2)) is not None


def test_elsewhere_on_the_page_a_figure_of_four_digits_or_with_a_fraction_is_the_fact() -> None:
    """A number of employees or a revenue is not on a page twice by chance."""
    text = (
        "Mitarbeiterzahl Rund 5.000 (2023)[3]\n"
        "In den Filialen und in der Zentrale arbeiten rund 5.000 Mitarbeiter.[3]\n"
        "Umsatz 818,8 Mio. EUR\n"
        f"Der Verband sch{AE}tzt den Umsatz des Unternehmens auf 818,8 Millionen Euro im Jahr.\n"
    )
    page = Page.of(URL, text)
    staff = page.quote_stating("5.000 (2023)", pointed=(1, 1))
    assert staff is not None and staff.startswith("In den Filialen")
    revenue = page.quote_stating("818,8 Mio. Euro", pointed=(3, 3))
    assert revenue is not None and revenue.startswith("Der Verband")


def test_elsewhere_on_the_page_a_year_alone_is_not_the_fact() -> None:
    """A page names a year many times, for many things."""
    text = (
        "2015 gegr.\n"
        "Im Jahr 2015 zog die Firma in ein neues Werk am Rand der Stadt um.\n"
        f"Die Firma hat 23.807 Besch{AE}ftigte an ihren Standorten in vier L{AE}ndern.\n"
        "23.807 Besch.\n"
    )
    page = Page.of(URL, text)
    assert page.quote_stating(f"Gr{UE}ndung 2015", pointed=(1, 1)) is None
    staff = page.quote_stating("Mitarbeiter 23.807", pointed=(4, 4))
    assert staff is not None and staff.startswith("Die Firma hat 23.807")
