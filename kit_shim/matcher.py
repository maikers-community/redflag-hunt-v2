"""Stand-in quote matcher (assumptions U1 and U5).

The published rule: a quote has 6 to 60 consecutive words and "appears in the text the
fetch helper extracts"; "matching normalises case, spacing, accents and number formats".

This version normalises all four. A number is the same number in the English, the
German and the Swiss way of writing it: ``1,234.5``, ``1.234,5`` and ``1'234.5``. How the
organiser's matcher treats number formats is not known (assumption U5). It does not
matter for what the system emits: its quotes are cut out of the page text, so they match
letter for letter, and the gate asks for exactly that before it asks this matcher.

A quote has to start and end where a word of the page starts and ends: ``2025`` does
not match a page that says ``2025,``. The organiser's matcher may be more lenient.
"""

from __future__ import annotations

import re
import unicodedata

from redflag.interfaces import MatchResult
from redflag.numbers import canonical_number

MIN_WORDS = 6
MAX_WORDS = 60

# Combining marks as they are left over when an accented Latin letter is decomposed:
# the Unicode blocks of combining diacritical marks.
_ACCENT_BLOCKS = (
    (0x0300, 0x036F),
    (0x1AB0, 0x1AFF),
    (0x1DC0, 0x1DFF),
    (0x20D0, 0x20FF),
    (0xFE20, 0xFE2F),
)
_ACCENTS = re.compile(
    "[" + "".join(f"{chr(first)}-{chr(last)}" for first, last in _ACCENT_BLOCKS) + "]"
)


def word_count(text: str) -> int:
    """Words are what white space separates (assumption U5)."""
    return len(text.split())


# A number that is written with a separator. One without has nothing to normalise.
_FORMATTED = re.compile(r"(?<![0-9.,'])[0-9]+(?:[.,'][0-9]+)+(?![0-9]|[.,'][0-9])")


def normalise(text: str) -> str:
    """Lower case, no accents, single spaces, and every number in one format."""
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    spaced = " ".join(_ACCENTS.sub("", decomposed).split())
    return _FORMATTED.sub(lambda match: canonical_number(match.group()) or match.group(), spaced)


class ShimMatcher:
    """Decides whether a quote appears in the fetched text of its page."""

    def match(self, quote: str, page_text: str) -> MatchResult:
        words = word_count(quote)
        if not MIN_WORDS <= words <= MAX_WORDS:
            return MatchResult(
                False,
                f"the quote has {words} word{'' if words == 1 else 's'}; "
                f"the rule asks for {MIN_WORDS} to {MAX_WORDS}",
            )
        # Padding both sides with a space makes the search respect word boundaries.
        if f" {normalise(quote)} " not in f" {normalise(page_text)} ":
            return MatchResult(False, "the quote does not appear in the text of the page")
        return MatchResult(True, "the quote appears in the text of the page")
