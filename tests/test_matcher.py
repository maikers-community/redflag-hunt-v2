"""The stand-in matcher: does a quote count as appearing on its page? (U1, U5)

The published rule: a quote has 6 to 60 consecutive words and appears in the text the
fetch helper extracts; "matching normalises case, spacing, accents and number formats".
"""

from __future__ import annotations

import unicodedata

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from kit_shim.matcher import ShimMatcher, normalise, word_count
from redflag.interfaces import MatcherPort

PAGE = (
    "Annual report 2025\n"
    "The company employed 140 people at the end of 2025, according to its filed accounts.\n"
    "Der Umsatz der Gesellschaft betrug im Gesch\N{LATIN SMALL LETTER A WITH DIAERESIS}ftsjahr"
    " 2025 rund 12,4 Mio. Euro (Vorjahr: 10,9 Mio. Euro).\n"
    "Imprint"
)
QUOTE = "The company employed 140 people at the end of 2025,"

A_UMLAUT = "\N{LATIN CAPITAL LETTER A WITH DIAERESIS}"

matcher = ShimMatcher()


def test_it_is_a_matcher() -> None:
    assert isinstance(matcher, MatcherPort)


def test_a_quote_from_the_page_is_valid() -> None:
    result = matcher.match(QUOTE, PAGE)
    assert result.valid, result.reason


@pytest.mark.parametrize(
    "variant",
    [
        QUOTE.upper(),
        QUOTE.lower(),
        "  The company\temployed 140   people at the\nend of 2025, ",
        "Der Umsatz der Gesellschaft betrug im Geschaftsjahr 2025 rund 12,4 Mio. Euro",
        f"DER UMSATZ DER GESELLSCHAFT BETRUG IM GESCH{A_UMLAUT}FTSJAHR 2025",
        # The same letter written as a base letter and a combining mark.
        "betrug im Gescha\N{COMBINING DIAERESIS}ftsjahr 2025 rund 12,4 Mio. Euro",
    ],
)
def test_case_spacing_and_accents_do_not_matter(variant: str) -> None:
    result = matcher.match(variant, PAGE)
    assert result.valid, result.reason


@pytest.mark.parametrize(
    "wrong",
    [
        "The company employed 150 people at the end of 2025",  # one word changed
        "The company employed 140 people at the end of 2024",
        "The company employed people at the end of 2025",  # a word left out
        "company The employed 140 people at the end of 2025",  # two words swapped
        "The company employed 140 people at the end of 2025 and grew",  # a word added
        "he company employed 140 people at the end of 202",  # cut inside a word
        "This sentence is nowhere on the page at all",
    ],
)
def test_a_quote_that_is_not_on_the_page_is_invalid(wrong: str) -> None:
    result = matcher.match(wrong, PAGE)
    assert not result.valid
    assert "does not appear" in result.reason


def test_consecutive_words_count_even_across_a_line_of_the_page() -> None:
    """The rule speaks of consecutive words. Our own quotes stay inside one paragraph."""
    assert matcher.match("Annual report 2025 The company employed 140 people", PAGE).valid


def test_a_quote_from_another_page_is_invalid() -> None:
    assert not matcher.match(QUOTE, "A different page about something else entirely.").valid
    assert not matcher.match(QUOTE, "").valid


def words(count: int) -> str:
    return " ".join(f"w{number}" for number in range(count))


@pytest.mark.parametrize(
    ("count", "valid"), [(1, False), (5, False), (6, True), (60, True), (61, False)]
)
def test_a_quote_has_6_to_60_words(count: int, valid: bool) -> None:
    result = matcher.match(words(count), words(200))
    assert result.valid is valid
    if not valid:
        assert f"{count} word" in result.reason


def test_an_empty_quote_is_invalid() -> None:
    assert not matcher.match("", PAGE).valid
    assert not matcher.match("   \n ", PAGE).valid


def test_words_are_counted_by_white_space() -> None:
    assert word_count("12,4 Mio. Euro (Vorjahr: 10,9 Mio. Euro)") == 7
    assert word_count("  one\ttwo\nthree ") == 3
    assert word_count("") == 0


def test_normalising_is_stable() -> None:
    o_umlaut, sharp_s = "\N{LATIN SMALL LETTER O WITH DIAERESIS}", "\N{LATIN SMALL LETTER SHARP S}"
    e_acute = "\N{LATIN SMALL LETTER E WITH ACUTE}"
    once = normalise(f"  Gr{o_umlaut}{sharp_s}E\tdes   March{e_acute}s ")
    assert once == "grosse des marches"
    assert normalise(once) == once


def test_a_quote_starts_and_ends_at_a_word_of_the_page() -> None:
    """The page says "2025," with a comma. A quote that stops before it is not accepted."""
    assert not matcher.match("The company employed 140 people at the end of 2025", PAGE).valid
    assert not matcher.match("company employed 140 people at the end of 2025, accord", PAGE).valid


@pytest.mark.parametrize(
    "variant",
    [
        "betrug im Geschaftsjahr 2025 rund 12.4 Mio. Euro (Vorjahr: 10.9 Mio. Euro).",
        "betrug im Geschaftsjahr 2025 rund 12,40 Mio. Euro (Vorjahr: 10,90 Mio. Euro).",
        "Sales reached 2.151 million pounds after 2.013 million in the year before.",
        "Sales reached 2151 million pounds after 2013 million in the year before.",
        "Sales reached 2,151.0 million pounds after 2,013.0 million in the year before.",
    ],
)
def test_number_formats_do_not_matter(variant: str) -> None:
    page = PAGE + "\nSales reached 2,151 million pounds after 2,013 million in the year before."
    result = matcher.match(variant, page)
    assert result.valid, result.reason


@pytest.mark.parametrize(
    "wrong",
    [
        "betrug im Geschaftsjahr 2025 rund 12,5 Mio. Euro (Vorjahr: 10,9 Mio. Euro).",
        "betrug im Geschaftsjahr 2025 rund 124 Mio. Euro (Vorjahr: 10,9 Mio. Euro).",
        "Sales reached 2,152 million pounds after 2,013 million in the year before.",
        "Sales reached 21,51 million pounds after 2,013 million in the year before.",
    ],
)
def test_another_number_is_another_number_in_any_format(wrong: str) -> None:
    page = PAGE + "\nSales reached 2,151 million pounds after 2,013 million in the year before."
    assert not matcher.match(wrong, page).valid


def test_a_date_is_not_reformatted_as_a_number() -> None:
    page = "Stand 31.12.2025 hatte die Gesellschaft 140 Mitarbeiter in drei Werken."
    assert matcher.match("Stand 31.12.2025 hatte die Gesellschaft 140 Mitarbeiter", page).valid
    assert not matcher.match("Stand 31122025 hatte die Gesellschaft 140 Mitarbeiter", page).valid


# The letters, digits and signs of English and German sources.
PAGE_WORDS = st.lists(
    st.text(
        alphabet=st.one_of(
            st.characters(categories=["Lu", "Ll", "Nd"], max_codepoint=0x24F),
            st.sampled_from(".,;:!?()%-/'\""),
        ),
        min_size=1,
        max_size=8,
    ),
    min_size=6,
    max_size=120,
)


@settings(max_examples=300)
@given(PAGE_WORDS, st.data())
def test_any_run_of_6_to_60_words_of_a_page_is_valid(
    page_words: list[str], data: st.DataObject
) -> None:
    page = " ".join(page_words)
    start = data.draw(st.integers(0, len(page_words) - 6))
    length = data.draw(st.integers(6, min(60, len(page_words) - start)))
    quote = " ".join(page_words[start : start + length])
    result = matcher.match(quote, page)
    assert result.valid, result.reason


@settings(max_examples=300)
@given(PAGE_WORDS, st.data())
def test_a_run_with_one_word_replaced_is_invalid(
    page_words: list[str], data: st.DataObject
) -> None:
    page = " ".join(page_words)
    start = data.draw(st.integers(0, len(page_words) - 6))
    length = data.draw(st.integers(6, min(60, len(page_words) - start)))
    run = page_words[start : start + length]
    run[data.draw(st.integers(0, length - 1))] = (
        "\N{GREEK SMALL LETTER OMEGA}never\N{GREEK SMALL LETTER OMEGA}"
    )
    assert not matcher.match(" ".join(run), page).valid


# --- The property suite of feature F-048 -------------------------------------------------------

ACCENTED = "abcdefghijklmnopqrstuvwxyz" + "".join(
    chr(code) for code in (0xE4, 0xF6, 0xFC, 0xE9, 0xE8, 0xE0, 0xE7, 0xF1, 0xDF, 0xF4, 0xEE)
)
PLAIN_WORDS = st.text(alphabet=ACCENTED, min_size=1, max_size=9)
NUMBERS = st.tuples(st.integers(0, 9_999_999), st.none() | st.integers(1, 99), st.integers(0, 3))


def spell(number: tuple[int, int | None, int], style: int | None = None) -> str:
    """The number in one of four formats: plain, English, German, Swiss."""
    whole, hundredths, own_style = number
    group, mark = [("", "."), (",", "."), (".", ","), ("'", ".")][
        own_style if style is None else style
    ]
    digits, groups = str(whole), []
    while group and len(digits) > 3:
        groups.insert(0, digits[-3:])
        digits = digits[:-3]
    text = group.join([digits, *groups])
    return text if hundredths is None else f"{text}{mark}{hundredths:02d}"


TOKENS = st.lists(PLAIN_WORDS | NUMBERS, min_size=6, max_size=90)


def written(tokens: list[object]) -> list[str]:
    return [token if isinstance(token, str) else spell(token) for token in tokens]  # type: ignore[arg-type]


@settings(max_examples=400)
@given(TOKENS, st.data())
def test_the_validator_property_suite(tokens: list[object], data: st.DataObject) -> None:
    """Feature F-048: random spans; case, accents, spacing and number formats perturbed;
    5, 6, 60 and 61 words; a quote from the wrong page."""
    words = written(tokens)
    page = " ".join(words)
    start = data.draw(st.integers(0, len(words) - 6))
    length = data.draw(st.sampled_from([6, 60]) | st.integers(6, 60))
    length = min(length, len(words) - start)
    assert matcher.match(" ".join(words[start : start + length]), page).valid

    perturbed = []
    for token in tokens[start : start + length]:
        if isinstance(token, str):
            choice = data.draw(st.integers(0, 4))
            word = [token, token.upper(), token.title(), token, token][choice]
            if choice == 3:  # the accents written as combining marks
                word = unicodedata.normalize("NFD", token)
            if choice == 4:  # the accents left out
                decomposed = unicodedata.normalize("NFD", token)
                word = "".join(c for c in decomposed if not unicodedata.combining(c))
            perturbed.append(word)
        else:
            perturbed.append(spell(token, data.draw(st.integers(0, 3))))  # type: ignore[arg-type]
    gaps = data.draw(
        st.lists(st.sampled_from([" ", "  ", "\t", "\n", " \n "]), min_size=length, max_size=length)
    )
    quote = "".join(word + gap for word, gap in zip(perturbed, gaps, strict=True))
    result = matcher.match(quote, page)
    assert result.valid, (quote, result.reason)

    assert not matcher.match(" ".join(words[start : start + 5]), page).valid, "five words"
    long_page = " ".join(words * 11)
    assert not matcher.match(" ".join((words * 11)[:61]), long_page).valid, "sixty-one words"
    assert matcher.match(" ".join((words * 11)[:60]), long_page).valid, "sixty words"

    other_page = " ".join(word + "x" for word in words)
    assert not matcher.match(" ".join(words[start : start + length]), other_page).valid
