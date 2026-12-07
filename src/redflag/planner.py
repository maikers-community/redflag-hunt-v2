"""The query planner: what a search asks for a claim, and in which round (stage S4).

Two sources of queries (brief 6.2). The analyst writes up to three for each claim; they
are the first round. Typed templates are the second round, which only a claim gets that
the first round left open: for a quantity the plain metric in the language of the
likely sources and in English, and the register of the company's country by the
company's legal name; for "the largest" or "the first" what is known of its rivals, and
rankings and market shares; for anything else what the claim is about.

No query holds the value the claim states. A stretched figure does not appear in
independent sources, so a query that contains it finds nothing, or finds the company's
own words. The prompts say so; ``without_values`` makes sure of it.

Nothing here names a company or a market: the names and the metric come from the story
and from the analyst at run time (invariant I3). The words of a template are the names
of registers and the words for a ranking in three languages.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass

from redflag.claims import Claim
from redflag.numbers import parse_number
from redflag.target import TargetProfile

#: How many queries one round asks for one claim.
MAX_PER_ROUND = 3
_MAX_QUERY_CHARS = 200
#: How many rivals a superlative is looked up by.
_RIVALS = 2

KINDS = ("quantity", "superlative", "other")

#: Where a company of a country files its accounts, in the words a search finds it by.
#: The source guide in docs/DOMAIN.md says what each register holds.
_REGISTERS = {
    "DE": "Jahresabschluss Bundesanzeiger",
    "AT": "Jahresabschluss Firmenbuch",
    "CH": "Gesch\N{LATIN SMALL LETTER A WITH DIAERESIS}ftsbericht Handelsregister",
    "GB": "annual accounts Companies House",
    "US": "annual report 10-K SEC",
    "FR": "comptes annuels",
    "NL": "jaarverslag KvK",
}
_ANY_REGISTER = "annual report filed accounts"
#: The register that numbers the companies of a country, with the mark of its numbers.
_REGISTER_NUMBERS = {
    "DE": "Handelsregister HRB",
    "AT": "Firmenbuch FN",
    "CH": "Handelsregister UID CHE",
    "GB": "Companies House company number",
    "US": "SEC EDGAR CIK",
}
#: The words for a ranking, by the language of the likely sources.
_RANKING = {
    "en": "market share ranking",
    "de": "Marktanteile Ranking",
    "fr": "parts de march\N{LATIN SMALL LETTER E WITH ACUTE} classement",
}

_YEAR = re.compile(r"(?:19|20)\d{2}")
#: A figure inside a text or inside a word of a query: its digits with their separators.
_FIGURE = re.compile(r"\d[\d.,']*\d|\d")
#: The powers of ten that a word or an ending after a figure stands for.
_SCALES = {
    "k": 3, "thousand": 3, "tsd": 3, "tausend": 3,
    "m": 6, "mn": 6, "mio": 6, "million": 6, "millions": 6, "millionen": 6,
    "bn": 9, "billion": 9, "billions": 9, "mrd": 9, "milliarde": 9, "milliarden": 9,
    "milliard": 9, "milliards": 9,
    "trillion": 12,
}  # fmt: skip
#: Words that belong to the value before them and go with it.
_GOES_WITH_A_VALUE = frozenset(_SCALES) | {"percent", "pct", "prozent", "pourcent"}
#: What may stand before a figure in one word and leave it a value: a currency.
_CURRENCY = re.compile(r"(?:[A-Z]{1,3}\$|USD|EUR|GBP|CHF|JPY|CAD|AUD|SEK|NOK|DKK|PLN|CNY)$")
_LETTERS_AFTER = re.compile(r"[\s-]?([^\W\d_]+)")


@dataclass(frozen=True, slots=True)
class Lead:
    """What a search for one claim has to look for. From the analyst: a lead, never evidence."""

    #: ``quantity`` (a figure), ``superlative`` (the largest, the first, the only) or ``other``.
    kind: str = "other"
    #: What is measured or compared, without the company and without the value, in English.
    metric: str = ""
    #: The same in the language of the likely sources; empty when that is English.
    metric_local: str = ""
    #: For a superlative: who could hold the rank instead.
    rivals: tuple[str, ...] = ()
    #: Whether what is measured is the company's own (its revenue, its staff). False for
    #: a claim about a market, a region or other companies.
    own: bool = True


#: How many of the queries a model wrote are asked for a claim.
MODEL_QUERIES = 3
_WORD = re.compile(r"[^\W_]+(?:-[^\W_]+)*")
_FEWEST_WORDS, _MOST_WORDS = 2, 6
#: The words a company uses for itself, in whatever case or number.
_SELF = re.compile(r"(?:unternehmen|konzern|gesellschaft|firma|compan|firm|societe|entreprise)")
#: Words of a pitch that say nothing a search could find: function words of English,
#: German and French, the words a company uses for itself, and words of praise and time.
_FILLER = frozenset(
    """
    target company group firm business unternehmen konzern gruppe firma societe entreprise
    the and for that with from this have has had are was were its their than more most over
    under about into per also only just very well each every which while when where there
    been being will would could should today now currently already still since during
    last year years annual annually recent recently around approximately roughly nearly
    almost some than then them they these those what whose
    der die das und von mit auf den dem des ein eine einer eines einen einem als auch bei
    aus nach vor bis ist sind war wird sich nicht mehr rund etwa fast über unter seit heute bereits
    jahr jahre jahren jährlich derzeit inzwischen sowie oder aber dass wurde wurden hatte
    les des une dans pour avec sur par est sont plus que qui ses son leur cette depuis
    proud strong leading unique impressive remarkable successfully stolz stark
    """.split()  # noqa: SIM905 - a word list reads better as text
)


@dataclass(frozen=True, slots=True)
class Plan:
    """The queries for one claim."""

    #: Asked for every checkable claim.
    first: tuple[str, ...]
    #: Asked only for a claim that the first round left open.
    second: tuple[str, ...]


def plan(
    claim: Claim,
    lead: Lead | None,
    target: TargetProfile,
    *,
    fixed: bool = False,
    latest: int | None = None,
) -> Plan:
    """The queries of both rounds for ``claim``. Without a ``lead`` there is no second round.

    With ``fixed`` the first query is one that code builds from the sentence (experiment
    E-19): the same in every run, whatever words the model finds for the others.
    """
    claimed = (claim.text, claim.sentence)
    worded = (without_values(query, *claimed) for query in claim.queries[:MODEL_QUERIES])
    first = _distinct(worded, ())
    built = fixed_query(claim, target) if fixed else None
    if built and _folded(built) not in {_folded(query) for query in first}:
        first = (built, *first)
    if latest is not None and first and not _YEAR.search(" ".join((*claimed, *first))):
        # Nothing names a period: the latest figure is the one that counts, and a
        # search without a year finds older ones as readily (experiment E-34).
        first = (*first, f"{first[0]} {latest}")
    second = _distinct(
        (without_values(query, *claimed) for query in _templates(lead, target)), first
    )
    return Plan(first, second)


#: A year as a sentence or a query writes it.
_YEAR = re.compile(r"(?<!\d)(?:19|20)\d{2}(?!\d)")


def fixed_query(claim: Claim, target: TargetProfile) -> str | None:
    """A query for ``claim`` that depends on the story alone: the company's name and the
    words of the sentence that carry its matter, in their order, without the claimed
    values. ``None`` when the company has no name or the sentence leaves too little.

    The queries a model writes are worded anew in every run, and two runs then read
    different pages (E-18). This one is the same each time.
    """
    name = target.name.strip()
    if not name:
        return None
    own = {word.casefold() for known in target.names for word in _WORD.findall(known)}
    words: list[str] = []
    for word in _WORD.findall(without_values(claim.sentence, claim.text, claim.sentence)):
        folded = word.casefold()
        if folded in own or folded in _FILLER or _SELF.match(folded):
            continue
        if len(folded) < 4 and not folded.isdigit():
            continue
        if folded not in (kept.casefold() for kept in words):
            words.append(word)
    if len(words) < _FEWEST_WORDS:
        return None
    return " ".join([name, *words[:_MOST_WORDS]])


def register_query(target: TargetProfile) -> str | None:
    """The query that shows the number a register knows the company by, or ``None``.

    Asked once per run, when the company's country is known and has a register here
    (stage S2, feature F-081). The number is read off the results.
    """
    known = target.description
    words = _REGISTER_NUMBERS.get(known.country.upper())
    name = known.legal_entity or target.name
    return f"{name} {words}" if words and name else None


def _templates(lead: Lead | None, target: TargetProfile) -> Iterable[str]:
    """The typed queries for a claim, the most promising first."""
    if lead is None:
        return
    known = target.description
    name = target.name
    if lead.kind == "superlative":
        if lead.metric:
            for rival in (lead.rivals or known.competitors)[:_RIVALS]:
                yield f"{rival} {lead.metric}"
        language = next((code for code in known.languages if code in _RANKING), "en")
        ours, english = lead.metric_local, lead.metric
        market = (english or ours) if language == "en" else (ours or english)
        if market:
            yield f"{market} {_RANKING[language]}"
        return
    if lead.own and not name:
        # Without the company's name a query for its metric finds every company's.
        return
    whose = f"{name} " if lead.own else ""
    for metric in (lead.metric_local, lead.metric):
        if metric:
            yield whose + metric
    if lead.kind == "quantity" and lead.own:
        register = _REGISTERS.get(known.country.upper(), _ANY_REGISTER)
        yield f"{known.legal_entity or name} {register}"


def without_values(query: str, *claimed: str) -> str:
    """``query`` without the values that the texts of a claim state.

    A value is found however it is written: with separators or without ("1,200",
    "1.200", "1200"), with its magnitude or written out ("12.4 million", "12.4m",
    "12,400,000"), glued to a currency or a unit ("US$12.4", "500MW", "25%"), in a range
    ("10-15"). It goes with the word it stands in and with the magnitude after it. A
    figure that the claim does not state stays ("top 10"), and so does a figure inside
    a name ("Q3"). A year stays as well, also where the year is what the claim states:
    a year is the period of most claims, and nothing here can tell the two apart.
    """
    values = {value for text in claimed for value in _values(text)}
    words = query.split()
    kept: list[str] = []
    dropped = False
    for index, word in enumerate(words):
        if dropped and word.casefold().strip("().,;:") in _GOES_WITH_A_VALUE:
            dropped = False
            continue
        following = words[index + 1] if index + 1 < len(words) else ""
        written = _values(f"{word} {following}", upto=len(word), years=True)
        dropped = not values.isdisjoint(written)
        if not dropped:
            kept.append(word)
    return " ".join(kept)


def _values(text: str, *, upto: int | None = None, years: bool = False) -> set[str]:
    """The values that ``text`` states, each as it is compared: the figure, and the
    figure times the magnitude that follows it. Only figures that start before ``upto``.

    No value: a figure with a letter right before it that is no currency ("Q3",
    "A320"), which is part of a name; and, unless ``years`` is set, a year. In a claim a
    year is a period. In a query it is compared like any figure, so that "1950" goes
    when the claim states 1,950 of something.
    """
    found: set[str] = set()
    for match in _FIGURE.finditer(text):
        if upto is not None and match.start() >= upto:
            break
        figure = match.group()
        before = text[: match.start()].rsplit(None, 1)[-1:] if match.start() else []
        prefix = before[0] if before and not text[match.start() - 1].isspace() else ""
        named = prefix[-1:].isalpha() and not _CURRENCY.search(prefix)
        number = parse_number(figure)
        if number is None or named or (not years and _YEAR.fullmatch(figure)):
            continue
        found.add(format(number.normalize(), "f"))
        after = _LETTERS_AFTER.match(text, match.end())
        scale = _SCALES.get(after.group(1).casefold()) if after else None
        if scale is not None:
            found.add(format((number * 10**scale).normalize(), "f"))
    return found


def _distinct(queries: Iterable[str], asked: tuple[str, ...]) -> tuple[str, ...]:
    """The first few of ``queries`` that say something and repeat neither each other
    nor ``asked``."""
    seen = {_folded(query) for query in asked}
    kept: list[str] = []
    for query in queries:
        query = " ".join(query.split())[:_MAX_QUERY_CHARS]
        if query and _folded(query) not in seen and len(kept) < MAX_PER_ROUND:
            seen.add(_folded(query))
            kept.append(query)
    return tuple(kept)


def _folded(query: str) -> str:
    return " ".join(query.casefold().split())
