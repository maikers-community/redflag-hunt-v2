"""When a page was published (brief 6.4).

A page published after the cutoff is not cited. The day is read from where a page
states it: its meta tags, a line near its top, the properties of a PDF, or the date a
search engine shows next to a result. Only the day of publication counts. The day of a
later change, of a visit or of an event that the text tells about is not it.

Every reader returns ``None`` when it finds no certain day, and none of them raises.
Standard library only.
"""

from __future__ import annotations

import re
from datetime import date, timedelta
from itertools import islice, pairwise

from redflag.folding import fold

#: How many lines from the top of a page can hold its date line.
TOP_LINES = 40
#: So many different bare days near the top of a page are a list, not its date.
_A_LIST = 3
#: A date line is short. A longer line is a sentence that tells when something happened.
BYLINE_WORDS = 12
BYLINE_CHARS = 200
_EARLIEST_YEAR, _LATEST_YEAR = 1990, 2100

_MONTHS: dict[str, int] = {}
for _number, _names in enumerate(
    [
        "january jan januar janvier janv",
        "february feb februar fevrier fevr fev",
        "march mar marz mrz mars",
        "april apr avril avr",
        "may mai",
        "june jun juni juin",
        "july jul juli juillet juil",
        "august aug aout",
        "september sep sept septembre",
        "october oct oktober okt octobre",
        "november nov novembre",
        "december dec dezember dez decembre",
    ],
    start=1,
):
    for _name in _names.split():
        _MONTHS[_name] = _number

_ISO = re.compile(r"(?<![0-9])([0-9]{4})-([0-9]{2})-([0-9]{2})(?![0-9])")
_COMPACT = re.compile(r"(?:d:)?([0-9]{4})([0-9]{2})([0-9]{2})")
_DOTTED = re.compile(r"(?<![0-9.])([0-9]{1,2})\.([0-9]{1,2})\.([0-9]{4})(?![0-9])")
_SLASHED = re.compile(r"(?<![0-9/])([0-9]{1,2})/([0-9]{1,2})/([0-9]{4})(?![0-9])")
# Every pattern here is tried on text that a page supplies. Each is bounded, so that no
# page can make one of them take long (invariant I2): a month has three to nine letters,
# a tag is short, and a pattern starts only where a word or a number starts.
_GAP = r"[ \t]{1,3}"
_DAY_FIRST = re.compile(
    rf"(?<![0-9])([0-9]{{1,2}})(?:st|nd|rd|th|er)?\.?{_GAP}([a-z]{{3,9}})\.?,?{_GAP}"
    r"([0-9]{4})(?![0-9])"
)
_MONTH_FIRST = re.compile(
    rf"(?<![a-z])([a-z]{{3,9}})\.?{_GAP}([0-9]{{1,2}})(?:st|nd|rd|th)?,?{_GAP}([0-9]{{4}})(?![0-9])"
)
# Words that say a date is the day of a change, of a visit or of a status.
_NOT_PUBLICATION = re.compile(
    r"\b(?:updated?|modified|edited|aktualisiert|bearbeitet|geandert|zuletzt|stand|abgerufen|"
    r"retrieved|accessed|copyright|mis a jour|modifie|consulte)\b|\N{COPYRIGHT SIGN}"
)
# Words that say it is the day of publication. "Date" and "Datum" say so only where no
# word for a change stands before them in the line: "last modified date".
_PUBLICATION = re.compile(
    r"\b(?:published|posted|veroffentlicht|erschienen|erstellt|publie|paru)\b"
)
_DATE_WORD = re.compile(r"\b(?:date|datum)\b")
_ANY_LABEL = re.compile(f"{_NOT_PUBLICATION.pattern}|{_PUBLICATION.pattern}|{_DATE_WORD.pattern}")
_META = re.compile(r"<meta\b[^<>]{0,2000}>", re.IGNORECASE)
_TIME = re.compile(r"<time\b[^<>]{0,500}>", re.IGNORECASE)
_ATTRIBUTE = re.compile(
    r"(?<![a-z0-9:._-])([a-z][a-z0-9:._-]{0,60})\s{0,5}=\s{0,5}"
    r"(\"[^\"<>]{0,300}\"|'[^'<>]{0,300}'|[^\s\"'<>]{1,300})",
    re.IGNORECASE,
)
_JSON_LD = re.compile(r"\"datePublished\"\s{0,20}:\s{0,20}\"([^\"]{4,40})\"")
# A time element is the day of publication only where it says so.
_SAYS_PUBLICATION = re.compile(r"publish|pubdate", re.IGNORECASE)
_MAX_TAGS = 400
# Meta tags that name the day of publication, the most telling first, and vaguer ones.
_PUBLISHED = (
    "article:published_time",
    "og:article:published_time",
    "datepublished",
    "dc.date.issued",
    "dcterms.issued",
    "dcterms.created",
    "dc.date.created",
    "parsely-pub-date",
    "sailthru.date",
    "pubdate",
    "publishdate",
    "publish-date",
    "publication_date",
)
_DATED = ("date", "dc.date", "dcterms.date")
_HTML_HEAD_CHARS = 400_000
_RELATIVE = re.compile(
    r"\b([0-9]{1,3})\s+(sec|sek|min|hour|stunde|heure|day|tag|jour|week|woche|semaine)"
)
_YESTERDAY = re.compile(r"\b(?:yesterday|gestern|hier)\b")
_PER_UNIT = {"day": 1, "tag": 1, "jour": 1, "week": 7, "woche": 7, "semaine": 7}


def _day(year: str | int, month: str | int, day: str | int) -> date | None:
    try:
        found = date(int(year), int(month), int(day))
    except ValueError:
        return None
    return found if _EARLIEST_YEAR <= found.year <= _LATEST_YEAR else None


def _day_in(folded: str) -> date | None:
    """The first certain day that ``folded`` names, a text in lower case without accents."""
    for match in _ISO.finditer(folded):
        if (found := _day(*match.groups())) is not None:
            return found
    for match in _DOTTED.finditer(folded):
        if (found := _day(match[3], match[2], match[1])) is not None:
            return found
    for match in _DAY_FIRST.finditer(folded):
        if match[2] in _MONTHS and (found := _day(match[3], _MONTHS[match[2]], match[1])):
            return found
    for match in _MONTH_FIRST.finditer(folded):
        if match[1] in _MONTHS and (found := _day(match[3], _MONTHS[match[1]], match[2])):
            return found
    for match in _SLASHED.finditer(folded):
        one, two = int(match[1]), int(match[2])
        # Day first in Europe, month first in America: certain only if one number
        # cannot be a month.
        if (one > 12) != (two > 12):
            return _day(match[3], min(one, two), max(one, two))
    return None


def _stamp(value: str) -> date | None:
    """The day of a machine-readable date: ISO 8601, or eight digits in a row."""
    folded = fold(value).strip()
    compact = _COMPACT.match(folded)
    if compact is not None:
        return _day(*compact.groups())
    return _day_in(folded)


def _attributes(tag: str) -> dict[str, str]:
    return {name.lower(): value.strip("\"'") for name, value in _ATTRIBUTE.findall(tag)}


def from_html(html: str, *, today: date | None = None) -> date | None:
    """The day of publication that the markup of a page states, or ``None``.

    Meta tags that name the day of publication are believed first, then structured
    data, then vaguer meta tags, then a ``time`` element that says it is the day of
    publication. A day after ``today`` is not one.
    """
    head = html[:_HTML_HEAD_CHARS]
    tags: dict[str, str] = {}
    for tag in islice(_META.findall(head), _MAX_TAGS):
        attributes = _attributes(tag)
        content = attributes.get("content")
        for kind in ("property", "name", "itemprop"):
            if kind in attributes and content:
                tags.setdefault(attributes[kind].lower(), content)
    candidates = [tags[key] for key in _PUBLISHED if key in tags]
    candidates += _JSON_LD.findall(head)
    candidates += [tags[key] for key in _DATED if key in tags]
    for tag in islice(_TIME.findall(head), _MAX_TAGS):
        if _SAYS_PUBLICATION.search(tag):
            candidates.append(_attributes(tag).get("datetime", ""))
    for candidate in candidates:
        found = _stamp(candidate)
        if found is not None and (today is None or found <= today):
            return found
    return None


def from_text(text: str, *, today: date | None = None) -> date | None:
    """The day of publication that a line near the top of a page states, or ``None``.

    A line that calls itself the date of publication is believed before a line that is
    a date and nothing else, and three or more such lines with different days are a
    list of headlines that says nothing. In a line that names two days ("Published ... | Updated
    ..."), the one after a word for a change is passed over. A day after ``today`` is
    the day of an event to come, not of publication.
    """
    bare: list[date] = []
    for line in text.split("\n", TOP_LINES)[:TOP_LINES]:
        if len(line) > BYLINE_CHARS or len(line.split()) > BYLINE_WORDS:
            continue
        folded = fold(line)
        changed = False
        cuts = [0, *(label.start() for label in _ANY_LABEL.finditer(folded)), len(folded)]
        for start, end in pairwise(cuts):
            piece = folded[start:end]
            if _NOT_PUBLICATION.match(piece):
                changed = True
                continue
            found = _day_in(piece)
            if found is None or (today is not None and found > today):
                continue
            if _PUBLICATION.match(piece) or (_DATE_WORD.match(piece) and not changed):
                return found
            if not _DATE_WORD.match(piece) and found not in bare:
                bare.append(found)
    # Of two bare days the first; three or more are a list of dated headlines, the
    # newest articles of a site, and none of them is the day of this page.
    return bare[0] if 0 < len(bare) < _A_LIST else None


def from_pdf(written: str | None) -> date | None:
    """The day a PDF was made, from its ``CreationDate``: ``D:20260212093000+01'00'``."""
    match = _COMPACT.match(fold(written or "").strip())
    return _day(*match.groups()) if match is not None else None


def from_listing(shown: str | None, *, today: date) -> date | None:
    """The day a search engine shows next to a result: "Dec 2, 2026" or "4 days ago".

    Hours and minutes ago are today. Months and years ago name no day.
    """
    folded = fold(shown or "")
    found = _day_in(folded)
    if found is not None:
        return found
    if _YESTERDAY.search(folded):
        return today - timedelta(days=1)
    relative = _RELATIVE.search(folded)
    if relative is None:
        return None
    return today - timedelta(days=int(relative[1]) * _PER_UNIT.get(relative[2], 0))
