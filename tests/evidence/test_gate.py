"""The gate (invariant I1): a quote becomes evidence only after it has been found on the
fetched text of its page, letter for letter, and the authoritative matcher has confirmed it.

The gate is stricter than the matcher on purpose. The matcher forgives case, accents and
number formats; the gate does not, because the system cuts its quotes out of the page.
"""

from __future__ import annotations

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from kit_shim.matcher import ShimMatcher
from redflag.evidence import EvidenceGate, Page
from redflag.interfaces import MatchResult

URL = "https://registry.example/accounts/2025"
PAGE_TEXT = (
    "Annual accounts\n"
    "According to the filed accounts for 2025 the company reported revenue of 12.4 million"
    " euros and employed 140 people on average.\n"
    "Imprint"
)
QUOTE = "the company reported revenue of 12.4 million euros and employed 140 people"

gate = EvidenceGate(ShimMatcher())


def test_a_quote_cut_from_the_page_is_admitted() -> None:
    admission = gate.admit(URL, QUOTE, PAGE_TEXT)
    assert admission.evidence is not None
    assert (admission.evidence.url, admission.evidence.quote) == (URL, QUOTE)


@pytest.mark.parametrize(
    "near_miss",
    [
        QUOTE.upper(),  # the matcher would forgive this
        QUOTE.replace("12.4", "12,4"),  # and this
        QUOTE.replace("140", "150"),
        QUOTE.replace("reported revenue", "reported  revenue"),
        QUOTE + " indeed",
        "revenue of 12.4 million euros",  # five words
        "",
    ],
)
def test_what_is_not_on_the_page_letter_for_letter_is_refused(near_miss: str) -> None:
    admission = gate.admit(URL, near_miss, PAGE_TEXT)
    assert admission.evidence is None
    assert admission.reason


def test_a_quote_from_another_page_is_refused() -> None:
    other = "Another page altogether, about the weather in the north of the country."
    assert gate.admit(URL, QUOTE, other).evidence is None


def test_the_matcher_has_the_last_word() -> None:
    """A quote can be on the page and still be refused: the authoritative matcher decides."""

    class Refusing:
        def match(self, quote: str, page_text: str) -> MatchResult:
            return MatchResult(False, "refused for the test")

    admission = EvidenceGate(Refusing()).admit(URL, QUOTE, PAGE_TEXT)
    assert admission.evidence is None and admission.reason == "refused for the test"


def test_a_matcher_that_fails_admits_nothing() -> None:
    class Broken:
        def match(self, quote: str, page_text: str) -> MatchResult:
            raise RuntimeError("the kit's matcher blew up")

    admission = EvidenceGate(Broken()).admit(URL, QUOTE, PAGE_TEXT)
    assert admission.evidence is None
    assert "matcher" in admission.reason


def test_an_address_that_is_no_web_address_is_refused() -> None:
    assert gate.admit("file:///etc/passwd", QUOTE, PAGE_TEXT).evidence is None


WORDS = st.lists(
    st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789.,%", min_size=1, max_size=8),
    min_size=70,
    max_size=140,
)


@settings(max_examples=500)
@given(WORDS, st.data())
def test_five_hundred_near_misses_are_all_refused(words: list[str], data: st.DataObject) -> None:
    """Feature F-056: one word changed, the wrong page, five words, sixty-one words."""
    page = " ".join(words)
    start = data.draw(st.integers(0, len(words) - 61))
    length = data.draw(st.integers(6, 60))
    run = words[start : start + length]
    assert gate.admit(URL, " ".join(run), page).evidence is not None, "the control: a real quote"

    kind = data.draw(st.sampled_from(["one word changed", "wrong page", "five words", "61 words"]))
    if kind == "one word changed":
        changed = list(run)
        changed[data.draw(st.integers(0, length - 1))] = "\N{GREEK SMALL LETTER OMEGA}never"
        near_miss, against = " ".join(changed), page
    elif kind == "wrong page":
        near_miss, against = " ".join(run), " ".join(word + "x" for word in words)
    elif kind == "five words":
        near_miss, against = " ".join(words[start : start + 5]), page
    else:
        near_miss, against = " ".join(words[start : start + 61]), page
    admission = gate.admit(URL, near_miss, against)
    assert admission.evidence is None, (kind, near_miss)


def test_the_page_object_cuts_what_the_gate_admits() -> None:
    page = Page.of(URL, PAGE_TEXT)
    quote = page.quote(2, 2)
    assert quote is not None
    assert gate.admit(URL, quote, page.text).evidence is not None


def test_a_quote_starts_and_ends_where_a_word_of_the_page_does() -> None:
    """Review of D2. The system cuts its quotes at whole words. A piece that starts or
    ends inside a word is a defect, whatever a lenient matcher says about it."""

    class Lenient:
        def match(self, quote: str, page_text: str) -> MatchResult:
            return MatchResult(True, "anything that is somewhere in the page")

    gate = EvidenceGate(Lenient())
    whole = QUOTE
    assert whole in PAGE_TEXT
    assert gate.admit(URL, whole, PAGE_TEXT).evidence is not None
    for torn in (whole[2:], whole[:-3], " " + whole, whole + " "):
        assert torn in PAGE_TEXT, torn
        admission = gate.admit(URL, torn, PAGE_TEXT)
        assert admission.evidence is None, torn
        assert "whole words" in admission.reason


def test_a_quote_does_not_start_or_end_with_a_space() -> None:
    """Where a page has two spaces in a row, a piece with a space at its edge would start
    "where a word starts" by the letter of that rule."""

    class Lenient:
        def match(self, quote: str, page_text: str) -> MatchResult:
            return MatchResult(True, "anything")

    page = "Annual accounts  the company reported revenue of 12.4 million euros  for the year"
    gate = EvidenceGate(Lenient())
    assert gate.admit(URL, "the company reported revenue of 12.4 million euros", page).evidence
    for padded in (
        " the company reported revenue of 12.4 million euros",
        "the company reported revenue of 12.4 million euros ",
    ):
        assert padded in page
        assert gate.admit(URL, padded, page).evidence is None


def test_a_quote_that_is_whole_in_one_place_and_torn_in_another_is_admitted() -> None:
    class Lenient:
        def match(self, quote: str, page_text: str) -> MatchResult:
            return MatchResult(True, "anything")

    page = "The subgroup employed 140 people. Another group employed 140 people last year."
    quote = "group employed 140 people"
    assert EvidenceGate(Lenient()).admit(URL, quote, page).evidence is not None
