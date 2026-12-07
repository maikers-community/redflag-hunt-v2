"""Evidence integrity (brief 6.3): the part of the system that must never fail.

Three things live here.

* **Segments.** The text of a page is cut into numbered pieces: every line is a
  paragraph, every sentence a segment, and a long sentence several. A model that reads
  a page answers with segment numbers. It never writes the words of a quote.
* **Quotes.** Code cuts the quote out of the canonical text, from the first to the last
  chosen segment, inside one paragraph, and sizes it to 12 to 45 words where the
  paragraph allows (the rule allows 6 to 60; the margin protects against a matcher
  that counts words differently, assumption U5). Of a selection that is longer, the
  end is kept: the first live runs lost a figure that stood in the last segment.
* **The fact in the quote.** A reader also names the fact that settles a claim: a
  figure, a name or a defining term, as the page writes it. Code finds where it stands
  (in any number format, whatever the case and the accents), cuts the quote around it
  when the reader's segments do not hold it, and checks that the quote states it. A
  figure in a fact box is quoted from running text where the page has it there. Quoting
  the rows of the box itself is built and switched off (question Q-020).
* **The gate.** A quote becomes evidence only here, after it has been found literally
  in the text of its page and the authoritative matcher has confirmed it
  (invariant I1). Everything that fails is dropped.
"""

from __future__ import annotations

import hashlib
import re
from bisect import bisect_left, bisect_right
from collections.abc import Collection, Sequence
from dataclasses import dataclass

from redflag.folding import fold
from redflag.interfaces import MatcherPort
from redflag.numbers import canonical_number
from redflag.output import Evidence

#: What the rule allows.
MIN_WORDS = 6
MAX_WORDS = 60
#: What a quote is sized to where the paragraph allows.
PREFERRED_MIN_WORDS = 12
PREFERRED_MAX_WORDS = 45
#: A quote that is begun earlier to name its subject may be this long: below the
#: 60 words a quote may have, with room for a matcher that counts words otherwise.
NAMING_MAX_WORDS = 55
#: No segment is longer than this, so that any single one fits into a quote.
SEGMENT_MAX_WORDS = 30

_WORD = re.compile(r"\S+")
_CLOSERS = (
    "\"')]}"
    "\N{RIGHT DOUBLE QUOTATION MARK}\N{RIGHT SINGLE QUOTATION MARK}"
    "\N{RIGHT-POINTING DOUBLE ANGLE QUOTATION MARK}"
)
_OPENERS = (
    "\"'([{"
    "\N{LEFT DOUBLE QUOTATION MARK}\N{LEFT SINGLE QUOTATION MARK}"
    "\N{DOUBLE LOW-9 QUOTATION MARK}\N{LEFT-POINTING DOUBLE ANGLE QUOTATION MARK}"
)
_CLAUSE_END = (",", ";", ":", "\N{EN DASH}", "\N{EM DASH}")
# A dot after one of these does not end a sentence. Lower case, without the dot.
_ABBREVIATIONS = frozenset(
    {
        "mio",
        "mrd",
        "tsd",
        "ca",
        "bzw",
        "ggf",
        "inkl",
        "exkl",
        "nr",
        "no",
        "vs",
        "approx",
        "est",
        "inc",
        "ltd",
        "corp",
        "co",
        "dr",
        "prof",
        "mr",
        "mrs",
        "ms",
        "st",
        "jr",
        "sr",
        "etc",
        "vgl",
        "abs",
        "art",
        "fig",
        "bn",
        "mn",
        "pp",
        "vol",
        "jan",
        "feb",
        "mar",
        "apr",
        "jun",
        "jul",
        "aug",
        "sep",
        "sept",
        "oct",
        "okt",
        "nov",
        "dec",
        "dez",
        "e.g",
        "i.e",
        "u.s",
        "u.k",
        "z.b",
        "u.a",
        "d.h",
        "s.a",
    }
)
_ORDINAL = re.compile(r"[0-9]{1,2}")


@dataclass(frozen=True, slots=True)
class Segment:
    #: The number a model uses to point at this segment. Counts from 1.
    number: int
    #: The paragraph it belongs to: the index of its line in the page text.
    line: int
    #: Where it starts and ends in the canonical text.
    start: int
    end: int
    words: int


def segment_text(text: str, *, max_words: int = SEGMENT_MAX_WORDS) -> tuple[Segment, ...]:
    """Cut the text of a page into numbered segments. Every word belongs to exactly one."""
    segments: list[Segment] = []
    offset = 0
    for line_number, line in enumerate(text.split("\n")):
        spans = [(offset + match.start(), offset + match.end()) for match in _WORD.finditer(line)]
        for sentence in _sentences(text, spans):
            for piece in _pieces(text, sentence, max_words):
                segments.append(
                    Segment(len(segments) + 1, line_number, piece[0][0], piece[-1][1], len(piece))
                )
        offset += len(line) + 1
    return tuple(segments)


type _Span = tuple[int, int]


def _sentences(text: str, spans: list[_Span]) -> list[list[_Span]]:
    """Group the words of one paragraph into sentences."""
    sentences: list[list[_Span]] = []
    current: list[_Span] = []
    for index, span in enumerate(spans):
        current.append(span)
        following = text[slice(*spans[index + 1])] if index + 1 < len(spans) else ""
        if following and _ends_sentence(text[slice(*span)], following):
            sentences.append(current)
            current = []
    if current:
        sentences.append(current)
    return sentences


def _ends_sentence(word: str, following: str) -> bool:
    core = word.rstrip(_CLOSERS)
    if not core.endswith((".", "!", "?")):
        return False
    start = following.lstrip(_OPENERS)[:1]
    if not (start.isupper() or start.isdigit()):
        return False
    if not core.endswith("."):
        return True
    stem = core[:-1].lstrip(_OPENERS).lower()
    # "ca.", "z. B.", "J. P. Morgan", "3. Quartal", "26. November": no sentence ends here.
    return not (stem in _ABBREVIATIONS or len(stem) <= 1 or _ORDINAL.fullmatch(stem))


def _pieces(text: str, sentence: list[_Span], max_words: int) -> list[list[_Span]]:
    """Cut a sentence that is too long into pieces of about equal length.

    A piece ends after a comma, semicolon, colon or dash when one is near, so that a
    quote built from pieces reads as a clause and not as a torn one.
    """
    if len(sentence) <= max_words:
        return [sentence]
    total = len(sentence)
    pieces: list[list[_Span]] = []
    start = 0
    for remaining in range(-(-total // max_words), 1, -1):
        # An even share of what is left. Cutting there always leaves the rest short
        # enough for the pieces still to come.
        target = start + -(-(total - start) // remaining)
        reach = max(1, (target - start) // 4)
        earliest = max(start + 1, target - reach, total - (remaining - 1) * max_words)
        latest = min(start + max_words, target + reach, total - (remaining - 1))
        cut = target
        for candidate in sorted(range(earliest, latest + 1), key=lambda at: abs(at - target)):
            if text[slice(*sentence[candidate - 1])].endswith(_CLAUSE_END):
                cut = candidate
                break
        pieces.append(sentence[start:cut])
        start = cut
    pieces.append(sentence[start:])
    return pieces


def quote_for(
    page_text: str,
    segments: Sequence[Segment],
    first: int,
    last: int,
    *,
    whole_up_to: int = PREFERRED_MAX_WORDS,
) -> str | None:
    """The quote for the segments numbered ``first`` to ``last``, or ``None``.

    The quote stays inside the paragraph of ``first``. A selection that is too long
    keeps its end, word for word: what a passage is about tends to come first and the
    fact after it. One that is too short takes neighbouring segments of the same
    paragraph, the earlier one first, because the subject of a fact tends to stand
    before it. If the paragraph cannot supply six words, there is no quote.
    """
    if first > last:
        first, last = last, first
    if not 1 <= first <= len(segments):
        return None
    line = segments[first - 1].line
    low = high = first - 1
    while high + 1 < min(last, len(segments)) and segments[high + 1].line == line:
        high += 1
    words = sum(segment.words for segment in segments[low : high + 1])
    if PREFERRED_MAX_WORDS < words <= whole_up_to:
        # A little over the preferred length and under the limit of a quote: what the
        # reader pointed at is quoted whole. Cut to its end, it has lost the fact
        # where that stood at its beginning (E-26).
        return page_text[segments[low].start : segments[high].end]
    if words > PREFERRED_MAX_WORDS:
        end = segments[high].end
        spans = [match.span() for match in _WORD.finditer(page_text, segments[low].start, end)]
        return page_text[spans[-PREFERRED_MAX_WORDS][0] : end]
    while words < PREFERRED_MIN_WORDS:
        before = low - 1 if low > 0 and segments[low - 1].line == line else None
        after = high + 1 if high + 1 < len(segments) and segments[high + 1].line == line else None
        if before is not None and words + segments[before].words <= PREFERRED_MAX_WORDS:
            low = before
            words += segments[low].words
        elif after is not None and words + segments[after].words <= PREFERRED_MAX_WORDS:
            high = after
            words += segments[high].words
        else:
            break
    if not MIN_WORDS <= words <= MAX_WORDS:
        return None
    return page_text[segments[low].start : segments[high].end]


def word_spans(text: str) -> list[_Span]:
    """Where every word of ``text`` starts and ends. Words are what white space separates."""
    return [match.span() for match in _WORD.finditer(text)]


# --- The deciding fact: where it stands -------------------------------------------------------

_SMALL_DIGITS = (
    "\N{SUPERSCRIPT TWO}\N{SUPERSCRIPT THREE}\N{SUPERSCRIPT ONE}"
    "\N{SUPERSCRIPT ZERO}-\N{SUBSCRIPT NINE}"
)
_SMALL = re.compile(f"[{_SMALL_DIGITS}]")
# What a text is compared by: its figures and its words. A footnote mark is neither.
_TOKEN = re.compile(
    rf"(?P<mark>\[[0-9]+\]|[{_SMALL_DIGITS}]+)"
    r"|(?P<figure>[0-9]+(?:[.,'][0-9]+)*)"
    r"|(?P<word>[^\W\d_]+)"
)
# A number whose thousands are set apart by spaces: "5 000", "1 234,5".
_SPACED = re.compile(
    r"(?<![0-9.,'])[0-9]{1,3}(?:[^\S\r\n][0-9]{3})+(?:[.,][0-9]+)?(?![0-9]|[.,'][0-9])"
)
# What stands between the two parts of a word that a PDF broke at the end of a line.
_LINE_END_HYPHEN = re.compile(r"-[^\S\n]+")
# After a hyphen, these say that the hyphen stands for the rest of a second word.
_PLACE_HOLDERS = frozenset({"und", "oder", "bzw", "sowie", "bis", "and", "or", "to", "et", "ou"})
# Two forms of one word agree in this many letters at their start: "Mitarbeiter" and
# "Mitarbeiterzahl", "employs" and "employees".
_STEM = 6
# Shorter words say too little about what a passage is about: "the", "und", "with".
_TELLING = 5


def _tokens(text: str) -> list[tuple[int, int, str]]:
    """The figures and words of ``text``: where each starts and ends, and what it is compared by.

    A figure is compared by its value, however it is written: ``1.234,5`` is ``1,234.5``.
    A word is compared without case and accents, and a word that a PDF broke at the end
    of a line ("Pro- zent") as the one word it is. Punctuation and footnote marks are
    left out. This is the normalisation of the published matching rule (brief 6.3).
    """
    tokens: list[tuple[int, int, str]] = []
    for match in _TOKEN.finditer(text):
        written = match.group()
        if match.lastgroup == "figure":
            tokens.append((*match.span(), "#" + (canonical_number(written) or written)))
        elif match.lastgroup == "word":
            key = fold(_SMALL.sub("", written))
            if tokens and _goes_on(text, tokens[-1], match.start(), written, key):
                start, _end, first = tokens.pop()
                tokens.append((start, match.end(), first + key))
            else:
                tokens.append((*match.span(), key))
    return tokens


def _goes_on(text: str, before: tuple[int, int, str], start: int, written: str, key: str) -> bool:
    """Whether a word is the rest of the one before it, broken at a line end: "Pro- zent".

    The hyphen hangs on the first part and a small letter follows the space. A hyphen
    with space on both sides is a dash. Before "und" or "and" it holds the place of a
    second word ("short- and long-term").
    """
    return (
        not before[2].startswith("#")
        and _LINE_END_HYPHEN.fullmatch(text, before[1], start) is not None
        and written[:1].islower()
        and key not in _PLACE_HOLDERS
    )


def _runs(tokens: Sequence[tuple[int, int, str]], wanted: Sequence[str]) -> list[_Span]:
    """Where the tokens ``wanted`` stand one after the other."""
    keys = [key for _start, _end, key in tokens]
    length = len(wanted)
    return [
        (tokens[index][0], tokens[index + length - 1][1])
        for index in range(len(keys) - length + 1)
        if keys[index] == wanted[0] and keys[index : index + length] == list(wanted)
    ]


def _whole_words(text: str, start: int, end: int) -> _Span:
    while start > 0 and not text[start - 1].isspace():
        start -= 1
    while end < len(text) and not text[end].isspace():
        end += 1
    return start, end


def _fact_keys(fact: str) -> list[str]:
    """What a fact is compared by: its figures and words, as ``_tokens`` gives them.

    A figure that a reader wrote with spaces between its thousands is one figure:
    "5 000 Mitarbeiter" is five thousand, and no "5" on a page states it.
    """
    groups = [
        (match.start(), match.end(), canonical_number("".join(match.group().split())))
        for match in _SPACED.finditer(fact)
    ]
    keys: list[str] = []
    for start, end, key in _tokens(fact):
        group = next((g for g in groups if g[0] <= start and end <= g[1] and g[2]), None)
        if group is None:
            keys.append(key)
        elif start == group[0]:
            keys.append(f"#{group[2]}")
    return keys


def _specific(figure: str) -> bool:
    """Whether a figure is one that a page does not hold twice by chance.

    Four digits or more, or a fraction: a number of employees, a revenue. Not a rank, a
    percentage of two digits or a year.
    """
    whole, _point, fraction = figure.lstrip("#").partition(".")
    if fraction:
        return True
    return len(whole) >= 4 and not (len(whole) == 4 and 1900 <= int(whole) <= 2100)


def _together(
    text: str, tokens: Sequence[tuple[int, int, str]], wanted: Sequence[str]
) -> list[_Span]:
    """Where ``wanted`` stand one after the other. A figure by itself is also found where
    the page sets its thousands apart by spaces."""
    places = _runs(tokens, wanted)
    if not places and len(wanted) == 1 and wanted[0].startswith("#"):
        places = [
            match.span()
            for match in _SPACED.finditer(text)
            if "#" + (canonical_number("".join(match.group().split())) or "") == wanted[0]
        ]
    return places


def locate(text: str, fact: str, *, figure_alone: bool = True) -> list[_Span]:
    """Every place in ``text`` where ``fact`` stands, as the start and the end of its words.

    ``fact`` is a figure, a name or a term as a reader wrote it down. If its words are
    not found together, its first figure is looked for alone, unless ``figure_alone`` is
    false: a reader writes "2.15bn pounds" where the page says "2.15 billion", and the
    figure is what has to be there.
    """
    wanted = _fact_keys(fact)
    if not wanted:
        return []
    tokens = _tokens(text)
    places = _together(text, tokens, wanted)
    figure = next((key for key in wanted if key.startswith("#")), None)
    if not places and figure_alone and figure is not None:
        places = _together(text, tokens, [figure])
    return list(dict.fromkeys(_whole_words(text, start, end) for start, end in places))


def states(quote: str, fact: str) -> bool:
    """Whether ``quote`` states ``fact``: the figure, the name or the term is in it."""
    return bool(locate(quote, fact))


def mentions(text: str, fact: str) -> bool:
    """Whether every figure and every word of ``fact`` is somewhere in ``text``.

    Stricter than ``states`` about what belongs to a fact: a figure does not stand for
    its unit, so "243 million" does not mention "243 billion". Looser about where: the
    words need not follow each other. An answer key is read this way.
    """
    wanted = _fact_keys(fact)
    return bool(wanted) and keys_of(text).issuperset(wanted)


def keys_of(text: str) -> frozenset[str]:
    """What a text is compared by: its figures by their value, its words without case
    and accents. A figure with spaces between its thousands is there as one figure too."""
    there = {key for _start, _end, key in _tokens(text)}
    there.update(
        "#" + (canonical_number("".join(match.group().split())) or "")
        for match in _SPACED.finditer(text)
    )
    return frozenset(there)


def fact_keys(fact: str) -> tuple[str, ...]:
    """What a fact is compared by, in the order it was written."""
    return tuple(_fact_keys(fact))


def reanchor(text: str, quoted: str) -> str | None:
    """The piece of ``text`` that a model wrote down as ``quoted``, or ``None``.

    A model is asked for segment numbers. If it answers with the words of the page
    anyway, they are never used as they came: the piece of the page that reads the same
    after normalisation is used in their place, and words that are not on the page are
    discarded (brief 6.3). When they stand on the page twice, the first place counts.
    """
    wanted = [key for _start, _end, key in _tokens(quoted)]
    places = _runs(_tokens(text), wanted) if wanted else []
    if not places:
        return None
    start, end = _whole_words(text, *places[0])
    return text[start:end]


# --- A quote around the fact ------------------------------------------------------------------

# Words kept after a fact when its sentence is too long to quote whole: its unit and period.
_AFTER_THE_FACT = 8
# Of the words of running text, at least this share has letters and no digit.
_PROSE_SHARE = 0.7
# This many figures with no word between them are a row of a table.
_FIGURES_IN_A_ROW = 3
#: Whether a quote may run over the rows of a fact box. The published rule normalises
#: spacing, and a line break is spacing (assumption U22), but brief 6.3 keeps a quote in
#: one paragraph. Off until Johannes has answered question Q-020 (decision D-051).
QUOTE_OVER_ROWS = False


def _paragraph(page: Page, word: int) -> tuple[int, int]:
    """The words of the paragraph of word number ``word``: its first, and its last plus one."""
    at = page.words[word][0]
    end = page.text.find("\n", at)
    return (
        bisect_left(page.words, (page.text.rfind("\n", 0, at) + 1, 0)),
        bisect_left(page.words, (len(page.text) if end < 0 else end, 0)),
    )


def quote_around(page: Page, place: _Span) -> str | None:
    """A quote that holds ``place``: its sentence, sized to 12 to 45 words, in its paragraph.

    A sentence of fewer than twelve words takes its neighbours, the one before it first,
    because what a fact is about tends to stand before it. Of a sentence of more than 45
    words the start is kept if the fact is within reach of it, and otherwise the fact
    with what stands before it. A paragraph of fewer than six words gives no quote.
    """
    first, last = page.word_at(place[0]), page.word_at(place[1] - 1)
    if first is None or last is None:
        return None
    low, high = _paragraph(page, first)
    if high - low < MIN_WORDS:
        return None
    # Of a fact that runs over a line break, the first line counts.
    last = max(first, min(last, high - 1))
    ranges: list[tuple[int, int]] = []
    for sentence in _sentences(page.text, list(page.words[low:high])):
        begin = ranges[-1][1] if ranges else low
        ranges.append((begin, begin + len(sentence)))
    home = next(n for n, (_begin, end) in enumerate(ranges) if first < end)
    until = next(n for n, (_begin, end) in enumerate(ranges) if last < end)
    lo, hi = ranges[home][0], ranges[until][1]
    if hi - lo > PREFERRED_MAX_WORDS:
        if last < lo + PREFERRED_MAX_WORDS:
            hi = lo + PREFERRED_MAX_WORDS
        else:
            hi = min(hi, last + 1 + _AFTER_THE_FACT)
            lo = hi - PREFERRED_MAX_WORDS
    else:
        before, after = home - 1, until + 1
        while hi - lo < PREFERRED_MIN_WORDS:
            if before >= 0 and hi - ranges[before][0] <= PREFERRED_MAX_WORDS:
                lo, before = ranges[before][0], before - 1
            elif after < len(ranges) and ranges[after][1] - lo <= PREFERRED_MAX_WORDS:
                hi, after = ranges[after][1], after + 1
            else:
                break
        # A neighbour that does not fit whole gives single words, those before the fact first.
        lo = max(low, lo - max(0, PREFERRED_MIN_WORDS - (hi - lo)))
        hi = min(high, hi + max(0, PREFERRED_MIN_WORDS - (hi - lo)))
    return page.text[page.words[lo][0] : page.words[hi - 1][1]]


def rows_around(page: Page, place: _Span) -> str | None:
    """A quote for a fact in a line too short to quote: the line with the rows around it.

    A fact box gives lines of two or three words, a label and its value. The quote takes
    whole neighbouring lines of that kind, the one before first, because a label can
    stand in the line before its value, until it has twelve words. It runs over line
    breaks. A line of six words or more ends the box, and so does an empty line.
    """
    first = page.word_at(place[0])
    if first is None:
        return None
    lo, hi = _paragraph(page, first)
    if hi - lo >= MIN_WORDS:
        return None
    before = after = True
    while hi - lo < PREFERRED_MIN_WORDS and (before or after):
        if before:
            row = _row(page, lo, lo - 1)
            before = row is not None
            lo = lo if row is None else row[0]
        if after and hi - lo < PREFERRED_MIN_WORDS:
            row = _row(page, hi - 1, hi)
            after = row is not None
            hi = hi if row is None else row[1]
    if hi - lo < MIN_WORDS:
        return None
    return page.text[page.words[lo][0] : page.words[hi - 1][1]]


def _row(page: Page, edge: int, beside: int) -> tuple[int, int] | None:
    """The line of word ``beside``, if it is a short line right next to that of word ``edge``."""
    if not 0 <= beside < len(page.words):
        return None
    earlier, later = min(edge, beside), max(edge, beside)
    if page.text.count("\n", page.words[earlier][1], page.words[later][0]) != 1:
        return None
    row = _paragraph(page, beside)
    return row if row[1] - row[0] < MIN_WORDS else None


def is_prose(quote: str) -> bool:
    """Running text, as opposed to a row of a table.

    Most of its words are words, and it puts words between its figures: a table sets
    figures side by side.
    """
    words = quote.split()
    plain = side_by_side = 0
    for word in words:
        letters = any(c.isalpha() for c in word)
        figure = any(c.isdigit() for c in word)
        plain += letters and not figure
        side_by_side = side_by_side + 1 if figure and not letters else 0
        if side_by_side >= _FIGURES_IN_A_ROW:
            return False
    return plain >= _PROSE_SHARE * len(words)


def _telling(texts: Collection[str]) -> set[str]:
    """What ``texts`` are about: their figures and their longer words, as they are compared."""
    return {
        key
        for text in texts
        for _start, _end, key in _tokens(text)
        if key.startswith("#") or len(key) >= _TELLING
    }


def _grade(there: bool, rows: bool, shared: int) -> int:
    """How good a place is for a quote: where the reader pointed, and inside one paragraph."""
    if there:
        return 1 if rows else 3
    return 2 if shared and not rows else 0


def _akin(one: str, other: str) -> bool:
    """The same figure or word, or two forms of one word."""
    if one == other:
        return True
    return not one.startswith("#") and len(one) >= _STEM and one[:_STEM] == other[:_STEM]


@dataclass(frozen=True, slots=True)
class Page:
    """A fetched page as the evidence code sees it: its canonical text, cut into segments."""

    url: str
    text: str
    sha256: str
    segments: tuple[Segment, ...]
    #: Where every word of the text starts and ends.
    words: tuple[_Span, ...]

    @classmethod
    def of(cls, url: str, text: str) -> Page:
        digest = "sha256:" + hashlib.sha256(text.encode("utf-8", errors="replace")).hexdigest()
        return cls(url, text, digest, segment_text(text), tuple(word_spans(text)))

    def word_at(self, offset: int) -> int | None:
        """The number of the word that holds the character at ``offset``, counted from 0."""
        index = bisect_right(self.words, (offset, len(self.text) + 1)) - 1
        if index < 0 or not self.words[index][0] <= offset < self.words[index][1]:
            return None
        return index

    def holding(self, quote: str, fact: str, *, max_words: int = NAMING_MAX_WORDS) -> str:
        """``quote``, widened within its paragraph so that it states ``fact``.

        The shortest run of whole segments of the paragraph that covers the quote
        and states the fact, if it has at most ``max_words`` words. Otherwise, and
        where the quote states the fact already, the quote as it is. One piece of
        the page, word for word.
        """
        if not fact.strip() or states(quote, fact):
            return quote
        start = self.text.find(quote)
        if start < 0:
            return quote
        end = start + len(quote)
        covered = [s for s in self.segments if s.start < end and s.end > start]
        if not covered:
            return quote
        line = [s for s in self.segments if s.line == covered[0].line]
        best: str | None = None
        for first in line:
            if first.start > start:
                break
            for last in reversed(line):
                if last.end < end:
                    break
                wider = self.text[min(first.start, start) : max(last.end, end)]
                if len(wider.split()) > max_words or not states(wider, fact):
                    continue
                if best is None or len(wider) < len(best):
                    best = wider
        return best if best is not None else quote

    def naming(
        self, quote: str, names: Collection[str], *, max_words: int = NAMING_MAX_WORDS
    ) -> str:
        """``quote``, begun earlier in its paragraph so that it names its subject.

        A quote that states a figure and not whose figure it is counts for little:
        "revenue rose to 4.6 billion" settles nothing about a company it does not
        name. Where the paragraph names the company (``names``) before the quote,
        the quote begins at the segment that does, if it then still has at most
        ``max_words`` words. Otherwise it stays as it is. The text between is kept
        word for word: a quote is one piece of the page.
        """
        wanted = [fold(name) for name in names if name.strip()]
        if not wanted or any(name in fold(quote) for name in wanted):
            return quote
        start = self.text.find(quote)
        if start < 0:
            return quote
        end = start + len(quote)
        here = next((s for s in self.segments if s.start <= start < s.end), None)
        if here is None:
            return quote
        earlier = [s for s in self.segments if s.line == here.line and s.start < start]
        for segment in reversed(earlier):
            longer = self.text[segment.start : end]
            if len(longer.split()) > max_words:
                break
            if any(
                name in fold(self.text[segment.start : min(segment.end, start)]) for name in wanted
            ):
                return longer
        return quote

    def quote_stating(
        self, fact: str, *, pointed: tuple[int, int], about: Collection[str] = ()
    ) -> str | None:
        """A quote from this page that states ``fact``, or ``None``.

        The fact can stand in several places. The best is the paragraph the reader
        pointed at (``pointed``: its first and last segment), if a quote can be cut
        there. Then a paragraph elsewhere that shares a word with that one or with the
        claim (``about``: the texts the claim is made of): a figure in a fact box is
        quoted from the sentence that states it. Then the rows around the place the
        reader pointed at. Then any other place. Among equals: running text before a row
        of a table, then the place that shares the most words, then the earliest.

        Where the reader pointed, the figure of the fact is enough: the words around it
        can differ ("57 %" for "57 Prozent"). Elsewhere on the page the fact has to stand
        as the reader wrote it, unless its figure is one that no page holds twice by
        chance: any "2" is not "Rang 2".
        """
        own = set(_fact_keys(fact))
        figure = next((key for key in _fact_keys(fact) if key.startswith("#")), None)
        exact = locate(self.text, fact, figure_alone=False)
        # The figure alone, as a text that reads back as the same figure.
        alone = locate(self.text, figure[1:]) if figure is not None else []
        home = self._lines(pointed)
        topic = _telling([*about, *(self.text[start:end] for start, end in home)])
        best: tuple[tuple[int, bool, int, int], str] | None = None
        for place in dict.fromkeys([*exact, *alone]):
            there = any(start <= place[0] < end for start, end in home)
            if not (there or place in exact or (figure is not None and _specific(figure))):
                continue
            quote = quote_around(self, place)
            rows = quote is None
            if rows and QUOTE_OVER_ROWS:
                quote = rows_around(self, place)
            if quote is None or not states(quote, fact):
                continue
            shared = sum(
                1
                for key in {key for _start, _end, key in _tokens(quote)} - own
                if any(_akin(key, other) for other in topic)
            )
            rank = (_grade(there, rows, shared), is_prose(quote), shared, -place[0])
            if best is None or rank > best[0]:
                best = (rank, quote)
        return None if best is None else best[1]

    def _lines(self, pointed: tuple[int, int]) -> list[_Span]:
        """The paragraphs of the segments ``pointed`` at, each as its start and end in the text."""
        first, last = min(pointed), max(pointed)
        if not 1 <= first <= last <= len(self.segments):
            return []
        lines: dict[int, _Span] = {}
        for segment in self.segments[first - 1 : last]:
            end = self.text.find("\n", segment.end)
            lines[segment.line] = (
                self.text.rfind("\n", 0, segment.start) + 1,
                len(self.text) if end < 0 else end,
            )
        return list(lines.values())

    def segment(self, number: int) -> str:
        """The text of the segment with this number."""
        segment = self.segments[number - 1]
        return self.text[segment.start : segment.end]

    def quote(self, first: int, last: int, *, whole_up_to: int = PREFERRED_MAX_WORDS) -> str | None:
        return quote_for(self.text, self.segments, first, last, whole_up_to=whole_up_to)


def _whole_words_at(page_text: str, quote: str) -> bool:
    """Whether ``quote`` stands in the page somewhere from the start of a word to the end of one.

    The system cuts its quotes at whole words. A piece that starts or ends inside a word
    is a defect, whatever a matcher makes of it.
    """
    if quote != quote.strip():
        return False
    at = page_text.find(quote)
    while at >= 0:
        end = at + len(quote)
        if (at == 0 or page_text[at - 1].isspace()) and (
            end == len(page_text) or page_text[end].isspace()
        ):
            return True
        at = page_text.find(quote, at + 1)
    return False


@dataclass(frozen=True, slots=True)
class Admission:
    """What the gate decided: evidence, or the reason why there is none."""

    evidence: Evidence | None
    reason: str


class EvidenceGate:
    """The one place where a quote becomes evidence (invariant I1)."""

    def __init__(self, matcher: MatcherPort) -> None:
        self._matcher = matcher

    def admit(self, url: str, quote: str, page_text: str) -> Admission:
        """Evidence for ``quote`` on the page at ``url``, if it really is there.

        Two checks. The quote has to be in the page text literally: the system cuts its
        quotes out of that text, so anything else is a defect. Then the authoritative
        matcher has to accept it. A matcher that fails admits nothing.
        """
        if not quote or quote not in page_text:
            return Admission(None, "the quote is not literally in the text of the page")
        if not _whole_words_at(page_text, quote):
            return Admission(None, "the quote is not made of whole words of the page")
        try:
            verdict = self._matcher.match(quote, page_text)
        except Exception as exc:  # noqa: BLE001 - a failing matcher must admit nothing
            return Admission(None, f"the matcher failed ({type(exc).__name__}: {exc})")
        if not verdict.valid:
            return Admission(None, verdict.reason)
        try:
            return Admission(Evidence(url=url, quote=quote), verdict.reason)
        except ValueError as exc:
            return Admission(None, str(exc))
