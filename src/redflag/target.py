"""The Target: who a pitch is about, and which web addresses are its own (stage S2).

The names the company goes by, a rule that recognises its own domains from those names,
and what the analyst and the first searches tell of it: legal entity, country,
languages, sector, competitors, register numbers. Nothing here names a company: the
names come from the story at run time, and the domains are noticed as search results
come in (invariant I3).

The rule is deliberately on the cautious side. A site that carries the company's name
in its address is treated as the company's own and is never cited (invariant I5), even
if it turns out to be a fan page.
"""

from __future__ import annotations

import re
import threading
import unicodedata
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from urllib.parse import urlsplit

from redflag.urls import site

#: Words that say what kind of company it is, not which one.
_LEGAL_FORMS = frozenset(
    {
        "ab", "ag", "as", "bv", "co", "company", "corp", "corporation", "gmbh", "group",
        "holding", "holdings", "inc", "incorporated", "kg", "kgaa", "limited", "llc", "ltd",
        "mbh", "nv", "ohg", "oy", "plc", "sa", "sas", "se", "spa", "srl", "the", "ug",
    }
)  # fmt: skip
_WORD = re.compile(r"[a-z0-9]+")
_UMLAUTS = str.maketrans(
    {
        "\N{LATIN SMALL LETTER A WITH DIAERESIS}": "ae",
        "\N{LATIN SMALL LETTER O WITH DIAERESIS}": "oe",
        "\N{LATIN SMALL LETTER U WITH DIAERESIS}": "ue",
        "\N{LATIN SMALL LETTER SHARP S}": "ss",
    }
)
#: The placeholder the rules prescribe for the company. It is not a company's name.
PLACEHOLDER = "Target"


#: How a register writes the number it knows a company by, where a search result shows
#: one: the German commercial register, Companies House, the SEC, the Swiss and the
#: Austrian register, and the identifier of a legal entity.
_IDENTIFIERS = (
    ("Handelsregister", re.compile(r"\bHR[AB]\s?\d{2,6}(?:\s?[A-Z]{1,2}\b)?")),
    (
        "Companies House",
        re.compile(r"\b(?:company|registered) (?:number|no\.?):?\s*([A-Z]{0,2}\d{6,8})\b", re.I),
    ),
    ("SEC", re.compile(r"\bCIK:?\s*#?\s*(\d{4,10})\b")),
    ("Handelsregister CH", re.compile(r"\bCHE-\d{3}\.\d{3}\.\d{3}\b")),
    ("Firmenbuch", re.compile(r"\bFN\s?\d{1,6}\s?[a-z]\b")),
    ("LEI", re.compile(r"\bLEI:?\s*([A-Z0-9]{18}\d{2})\b")),
)


@dataclass(frozen=True, slots=True)
class Description:
    """What is known of the company beyond its names (stage S2).

    From the analyst, who reads the pitch and knows the world up to its training: leads
    for a search, never evidence (brief 6.1).
    """

    legal_entity: str = ""
    #: The country of its seat, as two letters ("DE").
    country: str = ""
    #: The languages its likely sources are written in, as two letters, the likeliest first.
    languages: tuple[str, ...] = ()
    sector: str = ""
    #: Companies it competes with: who could hold a rank that it claims.
    competitors: tuple[str, ...] = ()


def identifiers_in(text: str) -> dict[str, str]:
    """The register numbers that ``text`` states, by register."""
    found: dict[str, str] = {}
    for register, pattern in _IDENTIFIERS:
        match = pattern.search(text)
        if match is not None:
            found[register] = " ".join(
                (match.group(1) if match.groups() else match.group()).split()
            )
    return found


class TargetProfile:
    """The company: its names, what is known of it, and the domains that are its own.

    Safe to share between threads.
    """

    def __init__(self, name: str, aliases: Iterable[str] = ()) -> None:
        names = [" ".join(candidate.split()) for candidate in (name, *aliases)]
        self.names: tuple[str, ...] = tuple(
            dict.fromkeys(n for n in names if n and n.casefold() != PLACEHOLDER.casefold())
        )
        self._slugs = frozenset(slug for candidate in self.names for slug in _slugs(candidate))
        self._own: Counter[str] = Counter()
        self._excluded: tuple[str, ...] | None = None
        self._description = Description()
        self._identifiers: dict[str, str] = {}
        self._lock = threading.Lock()
        longest_first = sorted(self.names, key=len, reverse=True)
        self._names = (
            re.compile(
                r"(?<!\w)(?:"
                + "|".join(re.escape(candidate) for candidate in longest_first)
                + r")(?P<possessive>['\N{RIGHT SINGLE QUOTATION MARK}]s?)?(?!\w)",
                re.IGNORECASE,
            )
            if longest_first
            else None
        )

    @property
    def description(self) -> Description:
        """What is known of the company beyond its names; empty until ``describe``."""
        with self._lock:
            return self._description

    def describe(self, description: Description) -> None:
        with self._lock:
            self._description = description

    @property
    def identifiers(self) -> dict[str, str]:
        """The numbers that registers know the company by, as far as a search showed them."""
        with self._lock:
            return dict(self._identifiers)

    def note(self, text: str) -> None:
        """Keep the register numbers of a text that names the company. The first stands.

        The text has to name the company in full: by its legal entity where that is
        known, else by its name. A group has many companies, and a search for one of
        them lists its sisters, each with a number of its own.
        """
        with self._lock:
            whose = self._description.legal_entity or self.name
        if not whose or " ".join(whose.casefold().split()) not in " ".join(text.casefold().split()):
            return
        found = identifiers_in(text)
        with self._lock:
            for register, number in found.items():
                self._identifiers.setdefault(register, number)

    @property
    def name(self) -> str:
        """The company's name, or an empty text when the story does not give one."""
        return self.names[0] if self.names else ""

    @property
    def known(self) -> bool:
        """False when no name is known. Then no page can be told from the company's own."""
        return bool(self._slugs)

    @property
    def written(self) -> tuple[str, ...]:
        """The names as a text may write them: each one also without its legal form."""
        forms: list[str] = []
        for name in self.names:
            words = name.split()
            while len(words) > 1 and words[-1].strip(".,&").casefold() in _LEGAL_FORMS | {""}:
                words.pop()
            forms += [name, " ".join(words)]
        return tuple(dict.fromkeys(forms))

    @property
    def slugs(self) -> frozenset[str]:
        """The forms the company's names take in a web address."""
        return self._slugs

    def owns(self, label: str) -> bool:
        """True when a part of an address is the company's name: a host label, a path part."""
        label = label.lower()
        return any(
            label == slug or (len(slug) >= 4 and label.startswith(slug)) for slug in self._slugs
        )

    def is_own(self, url: str) -> bool:
        """True when the address looks like one of the company's own sites."""
        host = (urlsplit(url).hostname or "").lower()
        return any(self.owns(label) or self._behind_a_word(label) for label in host.split(".")[:-1])

    def _behind_a_word(self, label: str) -> bool:
        """True for a host label that is the company's name behind a short word.

        "get", "one", "join", "weare" and the like: a common form of a company's own
        address. Only for a name of six letters or more, which is no part of other
        words, and a word of two to five letters: one letter more is another name.
        """
        return any(
            len(slug) >= _LONG_NAME
            and label.endswith(slug)
            and 2 <= len(label) - len(slug) <= _SHORT_WORD
            and label[: len(label) - len(slug)].isalpha()
            for slug in self._slugs
        )

    def observe(self, url: str) -> bool:
        """Note the address if it is the company's own. Returns whether it is."""
        if not self.is_own(url):
            return False
        with self._lock:
            self._own[(urlsplit(url).hostname or "").lower()] += 1
        return True

    def settle(self, limit: int = 4) -> tuple[str, ...]:
        """Fix the sites that every search of this run is told to leave out.

        They are the sites of the company's own hosts seen so far, the most seen first.
        Fixed once, because sentences are researched side by side: a query must not
        depend on which sentence came first.
        """
        with self._lock:
            if self._excluded is None:
                seen: Counter[str] = Counter()
                for host, times in self._own.items():
                    seen[site(host)] += times
                ranked = sorted(seen, key=lambda name: (-seen[name], name))
                self._excluded = tuple(ranked[:limit])
            return self._excluded

    @property
    def excluded(self) -> tuple[str, ...]:
        """The sites a search leaves out; none before ``settle``."""
        with self._lock:
            return self._excluded or ()

    def own_domains(self) -> list[str]:
        """The company's own hosts that the run has come across, sorted."""
        with self._lock:
            return sorted(self._own)

    def scrub(self, text: str) -> str:
        """``text`` with the company's names replaced by "Target" (assumption U13)."""
        if self._names is None:
            return text
        return self._names.sub(
            lambda match: PLACEHOLDER + ("'s" if match.group("possessive") else ""), text
        )


#: A name this long is taken for the company's behind a word of at most `_SHORT_WORD`.
_LONG_NAME = 6
_SHORT_WORD = 5


def _slugs(name: str) -> set[str]:
    """The forms a company's name takes in a web address."""
    slugs: set[str] = set()
    lowered = name.casefold()
    for spelling in (lowered.translate(_UMLAUTS), lowered):
        ascii_only = (
            unicodedata.normalize("NFKD", spelling).encode("ascii", "ignore").decode("ascii")
        )
        words = [word for word in _WORD.findall(ascii_only) if word not in _LEGAL_FORMS]
        if not words:
            continue
        slugs.add("".join(words))
        slugs.add("-".join(words))
    return {slug for slug in slugs if len(slug) >= 2}
