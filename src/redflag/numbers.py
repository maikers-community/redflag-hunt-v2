"""Numbers (brief 6.5): read them, and compare them, in code.

A pitch writes "more than \N{POUND SIGN}2.9 billion", a source "\N{POUND SIGN}2,151 million" or
"1,48 Milliarden Euro". This module turns such text into quantities and says whether a
source value contradicts a claimed one. No model does these sums.

* Formats: English ``1,234.5``, German ``1.234,5``, French ``1 234,5``; magnitudes
  (k, m, mn, million, Mio., bn, billion, Mrd., Tsd.); percent and percentage points;
  currencies; ranges; approximators ("around", "over", "nearly", "rund", "knapp").
* Periods are explicit (fiscal year, calendar year, as-of date), and year-on-year growth
  is told apart from compound annual growth.
* Deviation is relative to the claimed value and knows which direction flatters: for a
  higher-is-better figure the claim is contradicted when the source is below 80% of it.
  At exactly 80% it is not. "Over X" claims X.
* The same definition is a precondition. Other units, another kind of growth, or the
  caller's word that period, geography, entity or metric differ: no numeric verdict.

Standard library only, and nothing here knows a company or a story.
"""

from __future__ import annotations

import calendar
import dataclasses
import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum

# Letters outside ASCII by name, so that this file stays ASCII and its lines short.
_AE = "\N{LATIN SMALL LETTER A WITH DIAERESIS}"
_OE = "\N{LATIN SMALL LETTER O WITH DIAERESIS}"
_UE = "\N{LATIN SMALL LETTER U WITH DIAERESIS}"
_E_ACUTE = "\N{LATIN SMALL LETTER E WITH ACUTE}"
_A_GRAVE = "\N{LATIN SMALL LETTER A WITH GRAVE}"


def _set(words: str) -> frozenset[str]:
    return frozenset(words.split())


# --- What a quantity is ----------------------------------------------------------------------


class Bound(StrEnum):
    """How the text hedges a value."""

    EXACT = "exact"
    ABOUT = "about"
    #: "over", "more than", "at least": the value is a lower limit.
    AT_LEAST = "at_least"
    #: "nearly", "almost", "knapp": a little below the value.
    NEARLY = "nearly"
    #: "under", "up to", "less than": the value is an upper limit.
    AT_MOST = "at_most"


class Growth(StrEnum):
    NONE = "none"
    YEAR_ON_YEAR = "year_on_year"
    COMPOUND = "compound_annual"


@dataclass(frozen=True, slots=True)
class Quantity:
    #: The number with its magnitude applied: "1,2 Mio." is 1200000.
    value: Decimal
    #: ``""``, ``"%"``, ``"pp"`` (percentage points) or a currency code.
    unit: str = ""
    bound: Bound = Bound.EXACT
    #: The upper end of a range; ``value`` is then its lower end.
    upper: Decimal | None = None
    growth: Growth = Growth.NONE
    #: True when the digits can be read in two ways ("1.234") and nothing settled it.
    ambiguous: bool = False
    #: As written, without the approximator, and where it stands in the text.
    text: str = ""
    start: int = 0
    end: int = 0


# --- Reading one number ----------------------------------------------------------------------

_GROUPING = "'\N{NO-BREAK SPACE}\N{NARROW NO-BREAK SPACE}\N{THIN SPACE} "
_NUMBER = re.compile(rf"[+-]?[0-9]+(?:[.,{_GROUPING}][0-9]+)*")


def parse_number(text: str, *, decimal_comma: bool | None = None) -> Decimal | None:
    """The value of ``text`` if it is one number and nothing else.

    ``decimal_comma`` is the convention of the text around it: ``True`` for German and
    French, ``False`` for English. It only matters for one separator followed by three
    digits ("1.234"); without it such a number is read as a thousand and more.
    """
    text = text.strip()
    if not _NUMBER.fullmatch(text):
        return None
    sign = -1 if text.startswith("-") else 1
    parsed = _read(text.lstrip("+-"), decimal_comma)
    return None if parsed is None else sign * parsed[0]


def canonical_number(text: str) -> str | None:
    """One spelling for a number, however it is formatted: "1.234,5" and "1,234.5" both
    give "1234.5". ``None`` when ``text`` is not a number.

    For comparing texts, not values: one separator followed by three digits is read as
    thousands in either convention, so "2,151" and "2.151" are the same spelling.
    """
    value = parse_number(text)
    if value is None or text.strip()[:1] in "+-":
        return None
    return format(value.normalize(), "f")


def _read(token: str, decimal_comma: bool | None) -> tuple[Decimal, bool] | None:
    """The value of a run of digits and separators, and whether it was ambiguous."""
    groups = re.split(rf"[.,{_GROUPING}]", token)
    separators = [character for character in token if not character.isdigit()]
    if not separators:
        return Decimal(token), False
    kinds = ["space" if separator in _GROUPING else separator for separator in separators]
    dots, commas = kinds.count("."), kinds.count(",")
    if dots and commas:
        # Both: the one that comes last is the decimal mark, and it comes once.
        mark = kinds[-1]
        if mark == "space" or kinds.count(mark) != 1:
            return None
        return _certain(_joined(groups[:-1], groups[-1]))
    if "space" in kinds:
        # Spaces group thousands. A single point or comma may follow, as the decimal mark.
        if dots + commas == 0:
            return _certain(_joined(groups, ""))
        if dots + commas == 1 and kinds[-1] != "space":
            return _certain(_joined(groups[:-1], groups[-1]))
        return None
    mark, count = (".", dots) if dots else (",", commas)
    if count > 1:
        return _certain(_joined(groups, ""))
    whole, fraction = groups
    if len(fraction) == 3 and 1 <= len(whole) <= 3 and not whole.startswith("0"):
        # "1.234" and "1,234": thousands in one convention, decimals in the other.
        if decimal_comma is None:
            return Decimal(whole + fraction), True
        if (mark == ",") == decimal_comma:
            return Decimal(f"{whole}.{fraction}"), False
        return Decimal(whole + fraction), False
    return Decimal(f"{whole}.{fraction}"), False


def _joined(whole_groups: list[str], fraction: str) -> Decimal | None:
    """Groups of thousands and an optional fraction as one number, if the groups fit."""
    first, *rest = whole_groups
    if rest and not 1 <= len(first) <= 3:
        return None
    if any(len(group) != 3 for group in rest):
        return None
    digits = first + "".join(rest)
    return Decimal(f"{digits}.{fraction}" if fraction else digits)


def _certain(value: Decimal | None) -> tuple[Decimal, bool] | None:
    return None if value is None else (value, False)


# --- The convention of a text ----------------------------------------------------------------

_DECIMAL = re.compile(r"(?<![0-9.,])[0-9]+([.,])[0-9]{1,2}(?![0-9]|[.,][0-9])")
_MIXED = re.compile(r"[0-9]([.,])[0-9]{3}([.,])[0-9]")
_WORDS = re.compile(r"[^\W\d_]+")
_COMMA_WORDS = _set(
    f"der die das und von f{_UE}r mit ein eine einen im den dem "
    "rund etwa prozent mitarbeiter unternehmen umsatz filialen hat ist sind wurde bei nach "
    "le la les et est pour une dans sur chiffre environ"
)
_POINT_WORDS = _set(
    "the and of for with is are was has have percent revenue employees company about around "
    "over from its sales grew"
)


def decimal_comma_of(text: str) -> bool | None:
    """Whether ``text`` writes decimals with a comma. ``None`` when nothing tells."""
    comma = point = 0
    for match in _DECIMAL.finditer(text):
        comma, point = comma + (match.group(1) == ","), point + (match.group(1) == ".")
    for match in _MIXED.finditer(text):
        if match.group(1) != match.group(2):
            comma, point = comma + (match.group(2) == ","), point + (match.group(2) == ".")
    if comma == point:
        words = [word.casefold() for word in _WORDS.findall(text)]
        comma = sum(word in _COMMA_WORDS for word in words)
        point = sum(word in _POINT_WORDS for word in words)
    return None if comma == point else comma > point


# --- Finding quantities in a text ------------------------------------------------------------

_LETTER = r"[^\W\d_]"
_TOKEN = re.compile(
    r"[0-9]+(?:[.,'\N{NO-BREAK SPACE}\N{NARROW NO-BREAK SPACE}\N{THIN SPACE}][0-9]+)*"
)
_END = rf"(?!{_LETTER})"
_ATTACHED_MAGNITUDE = re.compile(rf"(k|mn|m|bn|b){_END}", re.IGNORECASE)
_SPACED_MAGNITUDE = re.compile(
    r"[ \N{NO-BREAK SPACE}]?(thousand|tsd\.?|tausend|mille|milliers|mn|mln|mio\.?|millionen|"
    r"millions?|mill\.|bn|billionen|billions?|mrd\.?|milliarden?|milliards?|mds?|trillions?|tn)"
    + _END,
    re.IGNORECASE,
)
_SPACED_LETTER = re.compile(rf" (k|m|b){_END}", re.IGNORECASE)
_POWERS = {
    3: "k thousand tsd tausend mille milliers",
    6: "m mn mln mio million millions millionen mill",
    9: "b bn billion billions mrd milliarde milliarden milliard milliards md mds",
    12: "trillion trillions tn billionen",
}
_POWER_OF = {word: power for power, words in _POWERS.items() for word in words.split()}
_POINTS = re.compile(
    r"[ \N{NO-BREAK SPACE}]?(?:percentage points?|prozentpunkte?n?|points? de pourcentage|"
    r"%-punkte?n?|pp)" + _END,
    re.IGNORECASE,
)
_PERCENT = re.compile(
    r"[ \N{NO-BREAK SPACE}]?(?:%|percent|per cent|prozent|pour cent|pourcent)" + _END,
    re.IGNORECASE,
)
_CURRENCY_AFTER = re.compile(
    r"[ \N{NO-BREAK SPACE}]?(\N{EURO SIGN}|\$|\N{POUND SIGN}|euros?|eur|us-dollars?|dollars?|usd|"
    r"pounds?|pfund|gbp|chf|franken|francs?)" + _END,
    re.IGNORECASE,
)
_CURRENCY_BEFORE = re.compile(
    rf"(US\$|\N{{EURO SIGN}}|\$|\N{{POUND SIGN}}|(?<!{_LETTER})(?:EUR|USD|GBP|CHF))"
    r"[ \N{NO-BREAK SPACE}]?$"
)
_CODES = {
    "EUR": "\N{EURO SIGN} euro euros eur",
    "USD": "$ us$ us-dollar us-dollars dollar dollars usd",
    "GBP": "\N{POUND SIGN} pound pounds pfund gbp",
    "CHF": "chf franken franc francs",
}
_CODE_OF = {word: code for code, words in _CODES.items() for word in words.split()}
_BEFORE = [
    (
        Bound.AT_LEAST,
        "more than|over|above|at least|upwards of|in excess of|mehr als|"
        f"{_UE}ber|mindestens|plus de|au moins|>|\N{GREATER-THAN OR EQUAL TO}",
    ),
    (
        Bound.AT_MOST,
        "less than|fewer than|under|below|up to|at most|weniger als|unter|bis zu|"
        f"h{_OE}chstens|maximal|moins de|<|\N{LESS-THAN OR EQUAL TO}",
    ),
    (
        Bound.NEARLY,
        "nearly|almost|close to|knapp|fast|beinahe|nahezu|presque",
    ),
    (
        Bound.ABOUT,
        "around|about|approximately|approx\\.?|roughly|some|circa|ca\\.?|rund|etwa|"
        f"ungef{_AE}hr|zirka|environ|~|\N{ALMOST EQUAL TO}",
    ),
]
_BEFORE_PATTERNS = [
    (bound, re.compile(rf"(?<!{_LETTER})(?:{phrases})[ \N{{NO-BREAK SPACE}}]*$", re.IGNORECASE))
    for bound, phrases in _BEFORE
]
_OR_MORE = re.compile(r"\+|[ \N{NO-BREAK SPACE}](?:or more|und mehr|oder mehr|ou plus)" + _END)
_CONNECTOR = re.compile(
    rf"\s*(?:-|\N{{EN DASH}}|\N{{EM DASH}}|to|bis|{_A_GRAVE})\s*", re.IGNORECASE
)
_AND = re.compile(r"\s*(?:and|und|et)\s*", re.IGNORECASE)
_BETWEEN = re.compile(rf"(?<!{_LETTER})(?:between|zwischen|entre)\s*$", re.IGNORECASE)
_FRENCH = _set("environ le la les et est pour une dans sur chiffre")
_DOT_GROUPED = re.compile(r"[0-9][.,][0-9]{3}(?![0-9])")
_YEAR_ON_YEAR = re.compile(
    r"year[- ]on[- ]year|year[- ]over[- ]year|\byoy\b|y/y|"
    rf"gegen{_UE}ber dem vorjahr|im vorjahresvergleich|zum vorjahr|sur un an|"
    rf"par rapport {_A_GRAVE} l'ann{_E_ACUTE}e pr{_E_ACUTE}c{_E_ACUTE}dente",
    re.IGNORECASE,
)
_COMPOUND = re.compile(
    r"\bcagr\b|compound|per year on average|a year on average|average annual|annual average|"
    r"durchschnittlich\w* .{0,30}pro jahr|im jahresdurchschnitt|"
    rf"im schnitt (?:pro jahr|j{_AE}hrlich)|"
    r"en moyenne par an|par an en moyenne",
    re.IGNORECASE,
)
_SENTENCE_END = re.compile(r"[.!?](?:\s|$)|\n")
_MINUS_SIGNS = "-\N{MINUS SIGN}\N{EN DASH}"


_NUMBER_WORDS = {
    "0.5": "half a half an",
    "1": "a an one ein eine einer einem un une",
    "2": "two zwei deux",
    "3": "three drei trois",
    "4": "four vier quatre",
    "5": "five f\N{LATIN SMALL LETTER U WITH DIAERESIS}nf cinq",
    "6": "six sechs",
    "7": "seven sieben sept",
    "8": "eight acht huit",
    "9": "nine neun neuf",
    "10": "ten zehn dix",
    "11": "eleven elf onze",
    "12": "twelve zw\N{LATIN SMALL LETTER O WITH DIAERESIS}lf douze",
}
_DIGITS_OF = {
    word: digits
    for digits, words in _NUMBER_WORDS.items()
    for word in (words.split() if digits != "0.5" else ("half a", "half an"))
}
_WORD_BEFORE_MAGNITUDE = re.compile(
    rf"(?<!{_LETTER})(half an?|"
    + "|".join(sorted((w for w in _DIGITS_OF if " " not in w), key=len, reverse=True))
    + r")(?=[ \N{NO-BREAK SPACE}](?:thousand|tausend|milliers|millions?|millionen|"
    r"billions?|billionen|milliarden?|milliards?|trillions?)" + _END + ")",
    re.IGNORECASE,
)


def with_digits(text: str) -> str:
    """``text`` with a number word before a magnitude written in digits.

    "about one million" becomes "about 1 million", "zwei Milliarden" "2 Milliarden".
    For the figures a judge copies out, which are parsed on their own: a pitch
    often writes a round figure as a word, and a figure that is not read cannot be
    compared (experiment E-35).
    """
    return _WORD_BEFORE_MAGNITUDE.sub(
        lambda match: _DIGITS_OF[" ".join(match.group(1).casefold().split())], text
    )


def parse_quantity(text: str, *, decimal_comma: bool | None = None) -> Quantity | None:
    """The first quantity in ``text``, or ``None``."""
    found = find_quantities(text, decimal_comma=decimal_comma)
    return found[0] if found else None


def find_quantities(text: str, *, decimal_comma: bool | None = None) -> list[Quantity]:
    """Every quantity in ``text``, in order, each with where it stands."""
    hinted = decimal_comma is not None
    if decimal_comma is None:
        decimal_comma = decimal_comma_of(text)
    tokens = _tokens(text)
    quantities: list[Quantity] = []
    index = 0
    while index < len(tokens):
        start, end = tokens[index]
        first = _read(text[start:end], decimal_comma)
        if first is None:
            index += 1
            continue
        value, ambiguous = first
        if ambiguous and _decimal_before_billions(text, start, end):
            value, ambiguous = value / 1000, False
        upper: Decimal | None = None
        number_end = end
        if index + 1 < len(tokens):
            second = _range_end(text, tokens[index], tokens[index + 1], decimal_comma)
            if second is not None and second[0] > value:
                upper, number_end = second[0], tokens[index + 1][1]
                ambiguous = ambiguous or second[1]
                index += 1
        quantity = _dressed(text, start, number_end, value, upper, decimal_comma)
        quantities.append(
            _with(quantity, ambiguous=ambiguous and not hinted and decimal_comma is None)
        )
        index += 1
    return quantities


def _tokens(text: str) -> list[tuple[int, int]]:
    """Where the numbers of ``text`` stand, labels such as "B2B" and "[3]" left out."""
    spans: list[tuple[int, int]] = []
    for match in _TOKEN.finditer(text):
        start, end = match.span()
        before, after = text[start - 1 : start], text[end : end + 1]
        if before.isalpha() or before.isdigit() or before == "_":
            continue  # a label: B2B, Q3, FY2025
        if before == "[" and after == "]":
            continue  # a footnote mark
        if after.isalpha() and not (
            _ATTACHED_MAGNITUDE.match(text, end)
            or _SPACED_MAGNITUDE.match(text, end)
            or _POINTS.match(text, end)
            or _PERCENT.match(text, end)
            or _CURRENCY_AFTER.match(text, end)
        ):
            continue  # 1st, 5G, 10x
        spans.append((start, end))
    if _groups_with_spaces(text):
        spans = _merged(text, spans)
    return spans


def _groups_with_spaces(text: str) -> bool:
    """French writes 5 000. A table writes 640 512,3 and means two cells.

    A plain space groups thousands only in a text that is French and that does not
    group its thousands with points or commas elsewhere.
    """
    if _DOT_GROUPED.search(text):
        return False
    return any(word.casefold() in _FRENCH for word in _WORDS.findall(text))


def _merged(text: str, spans: list[tuple[int, int]]) -> list[tuple[int, int]]:
    merged: list[tuple[int, int]] = []
    for start, end in spans:
        if merged:
            before_start, before_end = merged[-1]
            head = text[before_start:before_end]
            tail = text[start:end]
            if (
                text[before_end:start] == " "
                and re.fullmatch(r"[0-9]{1,3}(?: [0-9]{3})*", head)
                and re.fullmatch(r"[0-9]{3}(?:,[0-9]+)?", tail)
            ):
                merged[-1] = (before_start, end)
                continue
        merged.append((start, end))
    return merged


def _range_end(
    text: str, first: tuple[int, int], second: tuple[int, int], decimal_comma: bool | None
) -> tuple[Decimal, bool] | None:
    """The value of the second number if the two form a range ("10 to 12")."""
    between = text[first[1] : second[0]]
    if not (
        _CONNECTOR.fullmatch(between)
        or (_AND.fullmatch(between) and _BETWEEN.search(text[: first[0]]))
    ):
        return None
    if _is_year(text[first[0] : first[1]]) and _is_year(text[second[0] : second[1]]):
        return None  # "from 2019 to 2024" is a time span
    return _read(text[second[0] : second[1]], decimal_comma)


def _is_year(token: str) -> bool:
    return len(token) == 4 and token.isdigit() and 1900 <= int(token) <= 2100


def _dressed(
    text: str,
    start: int,
    end: int,
    value: Decimal,
    upper: Decimal | None,
    decimal_comma: bool | None,
) -> Quantity:
    """The number at ``start`` to ``end`` with what stands around it: currency, magnitude,
    unit, approximator."""
    unit = ""
    negative = _negative(text, start)
    start -= negative
    prefix = _CURRENCY_BEFORE.search(text[max(0, start - 5) : start])
    if prefix:
        unit = _CODE_OF[prefix.group(1).casefold()]
        start -= len(prefix.group(0))
        if not negative and _negative(text, start):
            negative = True
            start -= 1
    if negative:
        value = -value
    magnitude = (
        _ATTACHED_MAGNITUDE.match(text, end)
        or _SPACED_MAGNITUDE.match(text, end)
        or (_SPACED_LETTER.match(text, end) if prefix else None)
    )
    if magnitude:
        word = magnitude.group(1)
        power = _POWER_OF[word.casefold().rstrip(".")]
        if word in ("Billion", "Billionen") and decimal_comma:
            power = 12  # the German word
        value *= Decimal(10) ** power
        upper = upper * Decimal(10) ** power if upper is not None else None
        end = magnitude.end()
    points = _POINTS.match(text, end)
    percent = None if points else _PERCENT.match(text, end)
    if points or percent:
        unit, end = ("pp", points.end()) if points else ("%", percent.end())  # type: ignore[union-attr]
    else:
        currency = _CURRENCY_AFTER.match(text, end)
        if currency:
            unit, end = _CODE_OF[currency.group(1).casefold()], currency.end()
    bound = Bound.EXACT
    for candidate, pattern in _BEFORE_PATTERNS:
        if pattern.search(text[max(0, start - 20) : start]):
            bound = candidate
            break
    if _OR_MORE.match(text, end):
        bound = Bound.AT_LEAST
    growth = _growth(text, start, end) if unit == "%" else Growth.NONE
    return Quantity(value, unit, bound, upper, growth, False, text[start:end], start, end)


def _negative(text: str, start: int) -> bool:
    """Whether a minus sign stands right before ``start``, at the head of a number.

    After a space, a bracket or nothing. A hyphen between two things is none: "10-12%",
    "COVID-19", "2024-25".
    """
    if start == 0 or text[start - 1] not in _MINUS_SIGNS:
        return False
    return start == 1 or text[start - 2].isspace() or text[start - 2] in "(["


def _growth(text: str, start: int, end: int) -> Growth:
    """What kind of growth the sentence around a percentage speaks of."""
    left = max((match.end() for match in _SENTENCE_END.finditer(text, 0, start)), default=0)
    following = _SENTENCE_END.search(text, end)
    sentence = text[left : following.start() if following else len(text)]
    if _COMPOUND.search(sentence):
        return Growth.COMPOUND
    if _YEAR_ON_YEAR.search(sentence):
        return Growth.YEAR_ON_YEAR
    return Growth.NONE


#: Words for billions and more whose language writes decimals with a point, and with a comma.
_BILLIONS_WITH_POINT = frozenset({"b", "bn", "billion", "billions", "trillion", "trillions", "tn"})
_BILLIONS_WITH_COMMA = frozenset(
    {"mrd", "milliarde", "milliarden", "milliard", "milliards", "md", "mds", "billionen"}
)


def _decimal_before_billions(text: str, start: int, end: int) -> bool:
    """Whether one separator and three digits before a word for billions is a decimal.

    The word says which language writes the figure. "3.517 billion" is English, and
    English groups thousands with a comma: the point is the decimal mark. "3,517
    Milliarden" is German or French, where the comma is. The other two stay as they
    were: "4.305 Milliarden" is four thousand billions in German (a country's output),
    and "3,517 billion" is read as thousands, as any English figure with a comma.
    """
    for pattern in (_ATTACHED_MAGNITUDE, _SPACED_MAGNITUDE, _SPACED_LETTER):
        match = pattern.match(text, end)
        if match:
            word = match.group(1).lower().rstrip(".")
            point = "." in text[start:end]
            return word in (_BILLIONS_WITH_POINT if point else _BILLIONS_WITH_COMMA)
    return False


def _with(quantity: Quantity, *, ambiguous: bool) -> Quantity:
    return Quantity(
        quantity.value,
        quantity.unit,
        quantity.bound,
        quantity.upper,
        quantity.growth,
        ambiguous,
        quantity.text,
        quantity.start,
        quantity.end,
    )


# --- Periods ---------------------------------------------------------------------------------

_MONTHS = {
    name: number
    for number, names in enumerate(
        [
            "january januar janvier jan",
            "february februar f\N{LATIN SMALL LETTER E WITH ACUTE}vrier feb",
            "march m\N{LATIN SMALL LETTER A WITH DIAERESIS}rz mars mar",
            "april avril apr",
            "may mai",
            "june juni juin jun",
            "july juli juillet jul",
            "august ao\N{LATIN SMALL LETTER U WITH CIRCUMFLEX}t aug",
            "september septembre sep sept",
            "october oktober octobre oct okt",
            "november novembre nov",
            "december dezember d\N{LATIN SMALL LETTER E WITH ACUTE}cembre dec dez",
        ],
        start=1,
    )
    for name in names.split()
}
_MONTH = "|".join(sorted(_MONTHS, key=len, reverse=True))
_YEAR = r"((?:19|20)[0-9]{2})(?![0-9])"
_AS_OF = r"(?:as of|as at|stand:?|zum|per|au)\s+"
_DATED = re.compile(
    rf"(?<![^\W_])(?:{_MONTH})\.?,?\s+[0-9]{{1,4}}(?![0-9])"
    rf"|(?<![0-9])[0-9]{{1,2}}\.?\s+(?:{_MONTH})(?![^\W_])",
    re.IGNORECASE,
)
_DIGITS = re.compile(r"[0-9]+")


def date_kind(text: str) -> str | None:
    """``"day"`` for a value that names a month next to a day or a year ("April 2019",
    "12 April"), ``"year"`` for one whose only number is a year, else ``None``: a value with
    another number beside its date ("1,200 in March 2019") is a figure. A date is a
    point in time, and its numbers are no quantity to compare."""
    numbers = _DIGITS.findall(text)
    if len(numbers) == 1 and _is_year(numbers[0]) and not _DATED.search(text):
        return "year"
    rest = [number for number in _DIGITS.findall(_DATED.sub(" ", text)) if not _is_year(number)]
    return "day" if _DATED.search(text) and not rest else None


_ORDINALS = {
    "first": 1, "second": 2, "third": 3, "fourth": 4, "erstes": 1, "zweites": 2, "drittes": 3,
    "viertes": 4, "premier": 1, "1": 1, "2": 2, "3": 3, "4": 4,
}  # fmt: skip
_PERIODS: list[tuple[str, re.Pattern[str]]] = [
    ("day", re.compile(rf"{_AS_OF}([0-9]{{1,2}})\.?\s+({_MONTH})\.?\s+{_YEAR}", re.IGNORECASE)),
    ("numeric", re.compile(rf"{_AS_OF}([0-9]{{1,2}})\.([0-9]{{1,2}})\.{_YEAR}", re.IGNORECASE)),
    ("month", re.compile(rf"{_AS_OF}({_MONTH})\.?\s+{_YEAR}", re.IGNORECASE)),
    ("quarter", re.compile(rf"(?<![^\W_])Q([1-4])\s*{_YEAR}", re.IGNORECASE)),
    (
        "quarter",
        re.compile(
            rf"(first|second|third|fourth|erstes|zweites|drittes|viertes|[1-4])\.?\s+"
            rf"(?:quarter|quartal)\s+(?:of\s+)?{_YEAR}",
            re.IGNORECASE,
        ),
    ),
    ("half_year", re.compile(rf"(?<![^\W_])H([12])\s*{_YEAR}", re.IGNORECASE)),
    (
        "half_year",
        re.compile(
            rf"(first|second|erstes|zweites|premier|[12])\.?\s+"
            rf"(?:half|halbjahr|semestre)\s+(?:of\s+)?{_YEAR}",
            re.IGNORECASE,
        ),
    ),
    (
        "fiscal_year",
        re.compile(
            r"(?<![^\W_])(?:FY|GJ|fiscal year|financial year|"
            r"gesch\N{LATIN SMALL LETTER A WITH DIAERESIS}ftsjahr|exercice)\s*"
            r"((?:19|20)[0-9]{2})(?:\s*[/-]\s*([0-9]{2,4}))?(?![0-9])",
            re.IGNORECASE,
        ),
    ),
    ("calendar_year", re.compile(rf"(?<![0-9]){_YEAR}")),
]


@dataclass(frozen=True, slots=True)
class Period:
    """The time a figure refers to."""

    #: ``calendar_year``, ``fiscal_year``, ``as_of``, ``quarter`` or ``half_year``.
    kind: str
    #: For a fiscal year: the year in which it ends.
    year: int
    month: int | None = None
    day: int | None = None
    #: The quarter (1 to 4) or the half (1 or 2).
    part: int | None = None

    def as_date(self) -> date:
        """The last day the period covers, as far as it is known."""
        if self.kind == "as_of":
            return date(self.year, self.month or 1, self.day or 1)
        if self.kind in ("quarter", "half_year") and self.part:
            month = self.part * (3 if self.kind == "quarter" else 6)
            return date(self.year, month, calendar.monthrange(self.year, month)[1])
        return date(self.year, 12, 31)


def parse_period(text: str) -> Period | None:
    """The period ``text`` names, the most exact one if there are several."""
    for kind, pattern in _PERIODS:
        match = pattern.search(text)
        if not match:
            continue
        try:
            return _period(kind, match)
        except ValueError:
            continue  # the 31st of February
    return None


def _period(kind: str, match: re.Match[str]) -> Period:
    if kind == "day":
        day, month, year = int(match[1]), _MONTHS[match[2].casefold()], int(match[3])
        date(year, month, day)
        return Period("as_of", year, month, day)
    if kind == "numeric":
        day, month, year = int(match[1]), int(match[2]), int(match[3])
        date(year, month, day)
        return Period("as_of", year, month, day)
    if kind == "month":
        return Period("as_of", int(match[2]), _MONTHS[match[1].casefold()])
    if kind in ("quarter", "half_year"):
        return Period(kind, int(match[2]), part=_ORDINALS[match[1].casefold()])
    if kind == "fiscal_year":
        year = int(match[1])
        if match[2]:
            end = int(match[2])
            year = end if end > 99 else year - year % 100 + end
        return Period("fiscal_year", year)
    return Period("calendar_year", int(match[1]))


def same_period(one: Period | None, other: Period | None) -> bool:
    """Whether two figures refer to the same time.

    A fiscal year is not the calendar year of the same number: it can end in March. A
    day inside a calendar year counts as that year's data.
    """
    if one is None or other is None:
        return False
    if one.kind == other.kind:
        return one == other
    kinds = {one.kind, other.kind}
    if kinds == {"calendar_year", "as_of"}:
        return one.year == other.year
    return False


# --- Comparing a claim with a source ---------------------------------------------------------


class Direction(StrEnum):
    """Which way a figure flatters the company."""

    HIGHER = "higher_is_better"
    #: Churn, costs, delivery times.
    LOWER = "lower_is_better"


class Outcome(StrEnum):
    CONTRADICTS = "contradicts"
    AGREES = "agrees"
    #: The source is more than 20% better than the claim. No red flag.
    CLAIM_UNDERSTATES = "claim_understates"
    NO_BASIS = "no_basis"


@dataclass(frozen=True, slots=True)
class Comparison:
    outcome: Outcome
    #: The source value over the claimed value, or ``None`` without a basis.
    ratio: Decimal | None
    reason: str
    #: True when a contradiction rests on reading a limit as a value a little beyond it:
    #: "more than 70" as a little above 70, "under 5%" as a little below. A source writes
    #: so and means so, but read strictly the limit says less. Whoever decides should
    #: trust such a comparison less (decision D-053).
    by_limit: bool = False
    #: True when the claim draws a line ("more than 100", "under 3%") and the source's
    #: figure is on the wrong side of it, within the tolerance: by the 20% rule the two
    #: agree, and the source does not show that the line was crossed (experiment E-39).
    short_of_limit: bool = False
    #: True when both figures name a unit and the units differ: dollars and euros, a
    #: share and an amount. The two cannot be compared, in neither direction.
    other_unit: bool = False


def compare(
    claimed: Quantity,
    source: Quantity,
    *,
    direction: Direction = Direction.HIGHER,
    same_definition: bool = True,
) -> Comparison:
    """Does ``source`` contradict ``claimed``? The 20% rule of the challenge, in code."""
    if not same_definition:
        return _no_basis("not the same definition (period, geography, entity or metric)")
    if claimed.unit != source.unit:
        return dataclasses.replace(
            _no_basis(f"different units ({claimed.unit or 'none'} and {source.unit or 'none'})"),
            other_unit=bool(claimed.unit and source.unit),
        )
    if Growth.NONE not in (claimed.growth, source.growth) and claimed.growth != source.growth:
        return _no_basis("two kinds of growth (year-on-year and compound annual)")
    higher = direction is Direction.HIGHER
    # The side on which a limit favours the claim: "more than" where more is better.
    good, bad = (Bound.AT_LEAST, Bound.AT_MOST) if higher else (Bound.AT_MOST, Bound.AT_LEAST)
    if claimed.bound is bad:
        return _no_basis('the claim names only a limit ("up to ..."), not a value')
    if higher:
        # A claimed range or "over X" claims its lower end. Of a range in the source,
        # the end that is kindest to the claim counts.
        claim, found = claimed.value, source.upper if source.upper is not None else source.value
    else:
        claim, found = claimed.upper if claimed.upper is not None else claimed.value, source.value
    if claim <= 0:
        return _no_basis("the claimed value is not positive")
    ratio = found / claim
    below, above = found * 5 < claim * 4, found * 5 > claim * 6
    worse, better = (below, above) if higher else (above, below)
    limit = source.bound
    if limit is bad and not worse:
        # "Up to 130" does not say that there are at least 80.
        return _no_basis("the source gives only a limit, which says nothing for the claim")
    percent = f"{ratio * 100:.1f}%"
    if worse:
        outcome, reason = Outcome.CONTRADICTS, f"the source value is {percent} of the claimed one"
    elif better:
        outcome = Outcome.CLAIM_UNDERSTATES
        reason = f"the source value is {percent} of the claimed one: the claim understates"
    else:
        outcome, reason = Outcome.AGREES, f"the source value is {percent} of the claimed one"
    short = claimed.bound is good and not worse and (found < claim if higher else found > claim)
    return Comparison(
        outcome, ratio, reason, by_limit=worse and limit is good, short_of_limit=short
    )


def _no_basis(reason: str) -> Comparison:
    return Comparison(Outcome.NO_BASIS, None, reason)
