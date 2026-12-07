"""Evidence integrity (brief 6.3, invariant I1): segments, quotes cut by code, the gate."""

from __future__ import annotations

import hashlib

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from kit_shim.matcher import ShimMatcher, word_count
from redflag import evidence
from redflag.evidence import EvidenceGate, Page, quote_for, segment_text
from redflag.interfaces import MatchResult

matcher = ShimMatcher()


def texts(text: str, **options: int) -> list[str]:
    return [text[segment.start : segment.end] for segment in segment_text(text, **options)]


# --- Segments --------------------------------------------------------------------------------


def test_each_line_of_a_page_is_a_paragraph_and_each_sentence_a_segment() -> None:
    text = "Annual report 2025\nRevenue grew to 12.4 million euros. Staff rose to 140.\nImprint"
    segments = segment_text(text)
    assert [text[s.start : s.end] for s in segments] == [
        "Annual report 2025",
        "Revenue grew to 12.4 million euros.",
        "Staff rose to 140.",
        "Imprint",
    ]
    assert [s.number for s in segments] == [1, 2, 3, 4]
    assert [s.line for s in segments] == [0, 1, 1, 2]
    assert [s.words for s in segments] == [3, 6, 4, 1]


def test_sentences_end_at_full_stops_question_marks_and_exclamation_marks() -> None:
    assert texts('He asked: "Is it true?" It was not! The report (2025) says so. End') == [
        'He asked: "Is it true?"',
        "It was not!",
        "The report (2025) says so.",
        "End",
    ]


@pytest.mark.parametrize(
    "sentence",
    [
        "Der Umsatz betrug ca. 12,4 Mio. Euro im 3. Quartal 2026.",
        "Am 26. November 2026 meldete die Firma z. B. 1.200 Kunden.",
        "Revenue was approx. 5 million euros, i.e. Twice the figure of Acme Inc. Germany.",
        "The U.S. Market grew by 3.5 percent, says Dr. Meier of J. P. Morgan.",
        "Version 2.0 of the product was released in 2025 at a price of 9.99 dollars.",
    ],
)
def test_a_dot_that_does_not_end_a_sentence_does_not_end_a_segment(sentence: str) -> None:
    assert texts(sentence) == [sentence]


def test_a_year_at_the_end_of_a_sentence_ends_it() -> None:
    assert texts("Staff rose to 140 in 2025. Revenue followed in 2026. The end.") == [
        "Staff rose to 140 in 2025.",
        "Revenue followed in 2026.",
        "The end.",
    ]


def test_a_long_sentence_is_cut_into_pieces_a_quote_can_be_built_from() -> None:
    clause = "the market for industrial sensors grew by eleven percent overall,"
    sentence = " ".join([clause] * 7)  # 70 words, a comma after every tenth
    pieces = texts(sentence, max_words=30)
    assert " ".join(pieces) == sentence
    # An even cut would fall after the 24th and the 45th word, inside a clause. The
    # pieces end at the nearest comma instead.
    assert [word_count(piece) for piece in pieces] == [20, 20, 30]
    assert all(piece.endswith(",") for piece in pieces)


def test_a_long_sentence_without_punctuation_is_cut_evenly() -> None:
    sentence = " ".join(f"word{n}" for n in range(61))
    assert [word_count(piece) for piece in texts(sentence, max_words=30)] == [21, 20, 20]


def test_an_empty_page_has_no_segments() -> None:
    assert segment_text("") == ()
    assert segment_text("\n \n\t\n") == ()


def canonical_texts(alphabet: st.SearchStrategy[str]) -> st.SearchStrategy[str]:
    word = st.text(alphabet=alphabet, min_size=1, max_size=10)
    line = st.lists(word, min_size=0, max_size=80).map(" ".join)
    return st.lists(line, min_size=0, max_size=8).map("\n".join)


#: Whatever a page may contain, short of white space.
ANY_TEXT = canonical_texts(st.characters(categories=["L", "N", "P", "S"]))
#: The letters, digits and signs of English and German sources. Normalising a word made
#: of these never makes it vanish, which some exotic characters do.
LATIN_TEXT = canonical_texts(
    st.one_of(
        st.characters(categories=["Lu", "Ll", "Nd"], max_codepoint=0x24F),
        st.sampled_from(".,;:!?()%-/'\""),
    )
)


@given(ANY_TEXT, st.integers(3, 40))
def test_segments_cover_every_word_once_and_in_order(text: str, max_words: int) -> None:
    segments = segment_text(text, max_words=max_words)
    assert [s.number for s in segments] == list(range(1, len(segments) + 1))
    previous_end, previous_line = 0, -1
    lines: dict[int, list[str]] = {}
    for segment in segments:
        piece = text[segment.start : segment.end]
        assert segment.start >= previous_end
        assert piece == piece.strip() != ""
        assert "\n" not in piece
        assert segment.words == word_count(piece) <= max_words
        assert segment.line >= previous_line
        # What lies between two segments is white space only.
        assert text[previous_end : segment.start].strip() == ""
        lines.setdefault(segment.line, []).append(piece)
        previous_end, previous_line = segment.end, segment.line
    assert text[previous_end:].strip() == ""
    expected = [" ".join(line.split()) for line in text.split("\n")]
    assert [" ".join(" ".join(pieces).split()) for pieces in lines.values()] == [
        line for line in expected if line
    ]


# --- Quotes ----------------------------------------------------------------------------------

REPORT = "\n".join(
    [
        "Annual report",  # 1
        # 2, 3, 4
        "The company was founded in Munich in 2015 and builds sensors for industry. "
        "Staff: 140. "
        "It sells to customers in eleven countries and opened a second plant in 2024.",
        "2025 140",  # 5
        # 6: one sentence of 20 words
        "According to the filed accounts for 2025 the company reported revenue of 12.4 million"
        " euros and a small net loss.",
    ]
)


def quote(first: int, last: int, text: str = REPORT) -> str | None:
    return quote_for(text, segment_text(text), first, last)


def test_a_segment_of_suitable_length_is_the_quote() -> None:
    assert quote(6, 6) == (
        "According to the filed accounts for 2025 the company reported revenue of 12.4 million"
        " euros and a small net loss."
    )


def test_a_short_segment_takes_its_neighbours_in_the_same_paragraph() -> None:
    assert quote(3, 3) == (
        "The company was founded in Munich in 2015 and builds sensors for industry. Staff: 140."
    )
    # The first sentence of a paragraph has nothing before it, so it grows forwards.
    short_first = "Staff: 140. The company builds sensors for industry and sells them worldwide."
    assert quote(1, 1, short_first) == short_first


def test_a_paragraph_that_is_too_short_gives_no_quote() -> None:
    assert quote(1, 1) is None  # "Annual report"
    assert quote(5, 5) is None  # "2025 140", a table row


def test_a_quote_stays_inside_one_paragraph() -> None:
    assert quote(4, 6) == (
        "It sells to customers in eleven countries and opened a second plant in 2024."
    )


def test_a_selection_that_is_too_long_keeps_its_end() -> None:
    """What a passage is about tends to come first and the fact after it. Until
    2026-11-26 the end was cut off; see the test below for what that cost."""
    text = " ".join(f"Sentence number {n} has exactly eight words here." for n in range(1, 11))
    selected = quote_for(text, segment_text(text), 2, 9)
    assert selected is not None
    assert word_count(selected) == 45
    assert selected.endswith("Sentence number 9 has exactly eight words here.")
    assert selected.startswith("has exactly eight words here. Sentence number 5 ")
    assert selected in text


def test_the_segment_with_the_figure_is_not_cut_off_when_two_segments_are_too_long() -> None:
    """From the first live runs (2026-11-26). The reader pointed at the heading of a table
    and at the row with the figure: 30 and 21 words. The quote kept the heading and lost
    the row, and the entry went out with a quote that does not state its fact."""
    text = (
        "Dies liegt \N{LATIN SMALL LETTER U WITH DIAERESIS}ber dem Branchenwachstum.\n"
        "Allerdings ist zu ber\N{LATIN SMALL LETTER U WITH DIAERESIS}cksichtigen, dass "
        "gleichzeitig die Anzahl der Tabelle 5 "
        "Umsatzst\N{LATIN SMALL LETTER A WITH DIAERESIS}rkste "
        "Unternehmen 2025 2024 Filialen Umsatz in Mio. Euro (netto) Filialen Umsatz in Mio. Euro "
        "(netto) \N{DINGBAT NEGATIVE CIRCLED DIGIT ONE} Fielmann Hamburg, Niederlassungen "
        "Deutschland 633 1.483,0 626 1.430,0 \N{DINGBAT NEGATIVE CIRCLED DIGIT TWO} Apollo Optik "
        "Schwabach, inkl. Franchisepartner 901\N{SUPERSCRIPT TWO} 820,0\N{SUPERSCRIPT ONE} "
        "901\N{SUPERSCRIPT TWO} 818,8\N{SUPERSCRIPT ONE} "
        "\N{DINGBAT NEGATIVE CIRCLED DIGIT THREE} Pro Optik Wendlingen,"
    )
    segments = segment_text(text)
    table = [s.number for s in segments if s.line == 1]
    assert len(table) == 2, "the heading and the row with the figure are two segments"
    selected = quote_for(text, segments, table[0], table[1])
    assert selected is not None
    assert "818,8" in selected, "the row with the figure is in the quote"
    assert "Umsatz in Mio. Euro (netto)" in selected, "and as much of the heading as fits"
    assert word_count(selected) == 45
    assert selected in text and "\n" not in selected


@pytest.mark.parametrize(("first", "last"), [(0, 1), (7, 7), (-1, 2), (99, 100), (3, 99)])
def test_numbers_outside_the_page_give_no_quote_or_are_cut_back(first: int, last: int) -> None:
    result = quote(first, last)
    if first == 3:
        assert result is not None and "Staff: 140." in result
    else:
        assert result is None


def test_a_selection_given_backwards_is_read_forwards() -> None:
    assert quote(4, 2) == quote(2, 4)


@settings(max_examples=300)
@given(LATIN_TEXT, st.integers(1, 60), st.integers(0, 10))
def test_any_quote_is_cut_from_one_paragraph_and_passes_the_matcher(
    text: str, first: int, span: int
) -> None:
    segments = segment_text(text)
    selected = quote_for(text, segments, first, first + span)
    if selected is None:
        return
    assert selected in text
    assert "\n" not in selected
    assert 6 <= word_count(selected) <= 60
    assert first <= len(segments)
    anchor = segments[first - 1]
    pointed = [s for s in segments[first - 1 : first + span] if s.line == anchor.line]
    if sum(segment.words for segment in pointed) > 45:
        # Too long: exactly the last 45 words of what was pointed at.
        assert word_count(selected) == 45
        assert text[pointed[0].start : pointed[-1].end].endswith(selected)
    else:
        assert text[anchor.start : anchor.end] in selected
    assert matcher.match(selected, text).valid


@settings(max_examples=200)
@given(
    st.lists(st.text(alphabet="abcdefg,.", min_size=1, max_size=8), min_size=46, max_size=150),
    st.integers(1, 6),
    st.integers(1, 6),
)
def test_of_any_selection_that_is_too_long_exactly_its_last_45_words_are_kept(
    words: list[str], first: int, span: int
) -> None:
    """The review of the fix (2026-11-26) found that the property above had only passed
    by luck: its texts rarely have a long paragraph. These always have one."""
    text = " ".join(words)
    segments = segment_text(text)
    if first > len(segments):
        return
    pointed = segments[first - 1 : first + span]
    selected = quote_for(text, segments, first, first + span)
    if sum(segment.words for segment in pointed) > 45:
        assert selected is not None
        assert word_count(selected) == 45
        assert text[pointed[0].start : pointed[-1].end].endswith(selected)
        assert selected.endswith(text[pointed[-1].start : pointed[-1].end])
    if selected is not None:
        assert selected in text and matcher.match(selected, text).valid


def test_what_keeping_the_end_costs() -> None:
    """A rule of thumb has a price, and this is it: a fact in the first words of a
    selection that is too long is cut off. Accepted until code knows where the fact
    stands and cuts around it (feature F-054)."""
    text = "Revenue of 12.4 million euros was reported for the year, " + " ".join(
        f"and then word{n}" for n in range(16)
    )
    segments = segment_text(text)
    assert sum(segment.words for segment in segments) == 58 and len(segments) == 2
    selected = quote_for(text, segments, 1, 2)
    assert selected is not None and word_count(selected) == 45
    assert "12.4" not in selected


# --- The gate --------------------------------------------------------------------------------

URL = "https://registry.example/accounts/2025"


def test_the_gate_admits_a_quote_cut_from_the_page() -> None:
    selected = quote(6, 6)
    assert selected is not None
    admission = EvidenceGate(matcher).admit(URL, selected, REPORT)
    assert admission.evidence is not None
    assert (admission.evidence.url, admission.evidence.quote) == (URL, selected)


def test_the_gate_refuses_what_is_not_literally_on_the_page() -> None:
    """Stricter than the matcher on purpose: our quotes are cut out, so they match exactly."""
    selected = quote(6, 6)
    assert selected is not None
    gate = EvidenceGate(matcher)
    for altered in (selected.upper(), selected.replace("12.4", "12,4"), selected + " indeed"):
        admission = gate.admit(URL, altered, REPORT)
        assert admission.evidence is None
        assert admission.reason


def test_the_gate_refuses_what_the_matcher_refuses() -> None:
    admission = EvidenceGate(matcher).admit(URL, "Staff: 140.", REPORT)
    assert admission.evidence is None
    assert "2 words" in admission.reason


def test_the_gate_refuses_a_quote_from_another_page() -> None:
    selected = quote(6, 6)
    assert selected is not None
    assert EvidenceGate(matcher).admit(URL, selected, "Some other page entirely.").evidence is None
    assert EvidenceGate(matcher).admit(URL, selected, "").evidence is None


def test_a_matcher_that_fails_admits_nothing() -> None:
    class Broken:
        def match(self, quote: str, page_text: str) -> MatchResult:
            raise RuntimeError("the matcher fell over")

    selected = quote(6, 6)
    assert selected is not None
    admission = EvidenceGate(Broken()).admit(URL, selected, REPORT)
    assert admission.evidence is None
    assert "RuntimeError" in admission.reason


@pytest.mark.parametrize(
    "url", ["", "ftp://files.example/x", "registry.example/accounts", "javascript:1"]
)
def test_the_gate_refuses_a_url_that_is_not_a_web_address(url: str) -> None:
    selected = quote(6, 6)
    assert selected is not None
    assert EvidenceGate(matcher).admit(url, selected, REPORT).evidence is None


def test_a_page_knows_its_hash_and_its_segments() -> None:
    page = Page.of(URL, REPORT)
    assert page.sha256 == "sha256:" + hashlib.sha256(REPORT.encode("utf-8")).hexdigest()
    assert page.segments == segment_text(REPORT)
    assert page.quote(6, 6) == quote(6, 6)


def test_a_quote_stays_in_one_line_of_the_page_until_question_q020_is_answered() -> None:
    """Brief 6.3: a quote lies within one paragraph. Quoting the rows of a fact box is
    built (decision D-051) and off by default. With it off, a figure that stands only in
    a fact box has no quote."""
    assert evidence.QUOTE_OVER_ROWS is False
    box = "Acme Sensors GmbH\nFounded 2015\nSeat Munich, Germany\nStaff 140 (2025)\nRevenue 12 m\n"
    page = Page.of("https://registry.example/acme", box)
    assert page.quote_stating("140", pointed=(4, 4)) is None
    with_prose = Page.of(page.url, box + "The company had a staff of 140 on average in 2025.\n")
    quote = with_prose.quote_stating("140", pointed=(4, 4))
    assert quote == "The company had a staff of 140 on average in 2025."


@pytest.mark.parametrize(
    ("quote", "expected"),
    [
        ("In the financial year 2025 Acme Sensors GmbH employed 140 people on average.", True),
        ("Zum Stichtag 30. Juni 2025 hatte das Unternehmen weltweit 19.018 Mitarbeiter.", True),
        ("Revenue rose from 11.9 to 12.4 million euros, the staff from 132 to 140.", True),
        # Mostly figures.
        ("Acme Sensors GmbH Munich 140 132 128 12.4 11.9 10.2 1987 employees", False),
        ("Employees 13.420 14.490 14.325", False),
        # The head and a row of a table, with enough words between: figures side by side.
        (
            "Largest makers of industrial sensors 2025 2024 Plants Revenue in million euros"
            " (net) Acme Sensors Munich, Germany 12 1.430,0 11 1.344,0 Beta Sensorik Stuttgart,",
            False,
        ),
        ("", True),
    ],
)
def test_running_text_is_told_from_a_row_of_a_table(quote: str, expected: bool) -> None:
    """Brief 6.3: key facts sit in running text. A sentence puts words between its
    figures; a table sets them side by side."""
    assert evidence.is_prose(quote) is expected


# --- A quote that names its subject (experiment E-24) -------------------------------------------

PARAGRAPH = (
    "Acme Sensors published its annual accounts on Tuesday. The figures were better than "
    "the year before. Revenue rose to 4.6 million euros, and the order book grew as well.\n"
    "Another paragraph follows, about the weather in the region and nothing else at all."
)


def test_a_quote_is_begun_earlier_in_its_paragraph_so_that_it_names_the_company() -> None:
    page = Page.of("https://a.example/1", PARAGRAPH)
    quote = "Revenue rose to 4.6 million euros, and the order book grew as well."
    assert quote in page.text
    named = page.naming(quote, ["Acme Sensors GmbH", "Acme Sensors"])
    assert named.startswith("Acme Sensors published") and named.endswith(quote)
    assert named in page.text, "one piece of the page, word for word"
    assert 6 <= len(named.split()) <= 60


def test_a_quote_that_names_the_company_or_has_no_name_before_it_stays() -> None:
    page = Page.of("https://a.example/1", PARAGRAPH)
    with_name = "Acme Sensors published its annual accounts on Tuesday."
    assert page.naming(with_name, ["Acme Sensors"]) == with_name
    other = "Another paragraph follows, about the weather in the region and nothing else at all."
    assert page.naming(other, ["Acme Sensors"]) == other, "the name is in another paragraph"
    quote = "Revenue rose to 4.6 million euros, and the order book grew as well."
    assert page.naming(quote, []) == quote
    assert page.naming(quote, ["Beta Sensorik"]) == quote
    assert page.naming("words that are not on the page at all", ["Acme Sensors"]) == (
        "words that are not on the page at all"
    )


def test_a_quote_is_not_begun_so_early_that_it_grows_too_long() -> None:
    filler = " ".join(f"word{n}" for n in range(70))
    text = (
        f"Acme Sensors opened the meeting. {filler}. Revenue rose to 4.6 million euros in the year."
    )
    page = Page.of("https://a.example/1", text)
    quote = "Revenue rose to 4.6 million euros in the year."
    assert page.naming(quote, ["Acme Sensors"]) == quote
    assert len(page.naming(quote, ["Acme Sensors"], max_words=200).split()) > 60


# --- A pointed passage a little over the preferred length (experiment E-26) -------------------


def _one_paragraph(words: int) -> tuple[str, tuple]:
    text = "Start " + " ".join(f"w{n}" for n in range(words - 2)) + " end."
    return text, segment_text(text)


def test_a_pointed_passage_of_up_to_55_words_can_be_quoted_whole() -> None:
    """The reader pointed at 50 words whose beginning holds the fact. Cut to the last 45,
    the quote has lost it (dev, 3 December). Quoted whole, it is still under the 60
    words a quote may have."""
    text, segments = _one_paragraph(50)
    last = len(segments)
    usual = quote_for(text, segments, 1, last)
    assert usual is not None and len(usual.split()) == 45 and not usual.startswith("Start")
    whole = quote_for(text, segments, 1, last, whole_up_to=55)
    assert whole == text and len(whole.split()) == 50


def test_a_longer_passage_is_cut_as_before_whatever_the_setting() -> None:
    text, segments = _one_paragraph(58)
    last = len(segments)
    assert quote_for(text, segments, 1, last, whole_up_to=55) == quote_for(text, segments, 1, last)
    short_text, short = _one_paragraph(30)
    assert quote_for(short_text, short, 1, len(short), whole_up_to=55) == short_text


# --- A quote widened to hold the fact its judgement rests on (experiment E-31) ------------------

WIDER = (
    "Acme and Beta announced a partnership today. It combines a radar that Beta has yet to"
    " develop with a laser of Acme. The system is to be ready by 2028. Both companies are"
    " based in the south.\n"
    "Another paragraph, which says that the radar was yet to develop in the old days too."
)


def test_a_quote_is_widened_within_its_paragraph_to_hold_the_deciding_fact() -> None:
    page = Page.of("https://a.example/1", WIDER)
    quote = "Acme and Beta announced a partnership today."
    wider = page.holding(quote, "yet to develop")
    assert wider == (
        "Acme and Beta announced a partnership today. It combines a radar that Beta has yet"
        " to develop with a laser of Acme."
    )
    # Backwards as well, and no further than it has to.
    late = "The system is to be ready by 2028."
    assert page.holding(late, "yet to develop") == (
        "It combines a radar that Beta has yet to develop with a laser of Acme. The system"
        " is to be ready by 2028."
    )
    assert wider in page.text


def test_a_quote_stays_where_widening_does_not_help() -> None:
    page = Page.of("https://a.example/1", WIDER)
    quote = "Acme and Beta announced a partnership today."
    assert page.holding(quote, "partnership") == quote, "it holds the fact already"
    assert page.holding(quote, "") == quote
    assert page.holding(quote, "a word that is nowhere") == quote
    assert page.holding("not on the page", "yet to develop") == "not on the page"
    assert page.holding(quote, "old days") == quote, "the fact is in another paragraph"
    assert page.holding(quote, "yet to develop", max_words=12) == quote, "it would be too long"
