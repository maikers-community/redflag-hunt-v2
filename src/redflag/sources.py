"""The source policy (brief 6.4): which pages may be cited, and for what.

The rules are data: ``source_policy.toml`` holds one table per rule with a line that
says why the rule exists. This module reads the file and applies it at three moments.

* **An address**, before anything is fetched: the Target's own domain, its profile on a
  social network, a job portal, a release on a news wire, a page on the blocklist.
* **A fetched page**: where its text really came from, when it was published, and
  whether the text is a press release of the Target, a job advertisement or paid content.
* **A passage**: whether it reports what the Target says about itself. Such a passage
  can contradict a claim but never support one.

When in doubt, a page is the Target's own: a page that is wrongly left out costs a
sentence its evidence, a page that is wrongly cited breaks a rule of the challenge
(invariant I5). Nothing here names a company. The names come from the story at run time.
"""

from __future__ import annotations

import re
import tomllib
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from enum import StrEnum
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit

from redflag import pubdate
from redflag.folding import fold
from redflag.interfaces import FetchedPage
from redflag.target import TargetProfile

#: A release calls itself one in its first lines, and names its sender there. The first
#: lines are short ones: the text of a PDF has one line per page.
HEAD_LINES = 15
HEAD_CHARS = 800
#: A page that is paid for says so near its top, in a line of its own.
LABEL_LINES = 25
#: How far below the line "Press contact" the person and the address stand.
CONTACT_LINES = 8
#: And how many characters: a PDF is one line a page, and a contact stands close by.
CONTACT_CHARS = 400
#: A line that names a sender is short.
SENDER_CHARS = 120
# Bounded, and tried only where an address can start: a page supplies the text, and no
# page may make a pattern take long (invariant I2).
_MAIL = re.compile(
    r"(?<![a-z0-9._%+-])[a-z0-9._%+-]{1,64}@([a-z0-9-]{1,63}(?:\.[a-z0-9-]{1,63}){1,6})"
)
_PART = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")


class Admissibility(StrEnum):
    """What a page or a passage is good for."""

    FULL = "full"
    CONTRADICTION_ONLY = "contradiction_only"
    NONE = "none"


@dataclass(frozen=True, slots=True)
class Assessment:
    admissibility: Admissibility
    #: The rule that decided, by its name in the policy file. Empty when none applies.
    rule: str
    #: Why: the rationale of the rule, and what it was that the rule applied to.
    reason: str

    @property
    def may_contradict(self) -> bool:
        return self.admissibility is not Admissibility.NONE

    @property
    def may_support(self) -> bool:
        return self.admissibility is Admissibility.FULL


ADMISSIBLE = Assessment(Admissibility.FULL, "", "no rule of the source policy applies")
#: The rule for the pages of a register or a regulator, by its name in the policy file.
REGISTER = "official_register"


@dataclass(frozen=True, slots=True)
class Rule:
    admissibility: Admissibility
    rationale: str
    #: The lists of the rule: hosts, signals and the like, in lower case without accents.
    lists: Mapping[str, tuple[str, ...]]
    numbers: Mapping[str, int]


@dataclass(frozen=True, slots=True)
class Tier:
    """The sites of one credibility tier (brief 6.4)."""

    rationale: str
    hosts: tuple[str, ...]
    #: The ends of a site's name that put it in the tier ("gov" for "census.gov").
    suffixes: tuple[str, ...]


#: The tier of a site that no list names: trade press, local press, specialist blogs.
UNLISTED_TIER = 3
#: The rule whose hosts are tier 4, by its name in the policy file.
AGGREGATOR = "estimate_aggregator"


class SourcePolicy:
    """The rules of the policy file, ready to be applied. Safe to share between threads."""

    def __init__(
        self,
        document: Mapping[str, object],
        *,
        blocklist: Iterable[str] = (),
        cutoff: date | None = None,
        today: Callable[[], date] = date.today,
        cite_estimates: bool = True,
    ) -> None:
        self.version = document.get("version")
        #: False: a page of an estimate aggregator is never cited (rule
        #: ``estimate_aggregator``). True until experiment E-07 has measured the rule.
        self.cite_estimates = cite_estimates
        stated = cutoff or document.get("cutoff")
        if not isinstance(stated, date):
            raise ValueError("the source policy names no cutoff day")
        self.cutoff: date = stated
        self.rules: dict[str, Rule] = {}
        tables = document.get("rules")
        for name, table in (tables if isinstance(tables, Mapping) else {}).items():
            self.rules[str(name)] = _rule(str(name), table)
        self.tiers: dict[int, Tier] = _tiers(document.get("tiers"), self.rules)
        self._today = today
        self._blocked_sites: list[str] = []
        self._blocked_addresses: list[str] = []
        for entry in blocklist:
            entry = entry.strip().lower()
            if "://" in entry:
                self._blocked_addresses.append(entry)
            elif entry:
                self._blocked_sites.append(entry.removeprefix("www."))

    @staticmethod
    def path() -> Path:
        """Where the policy file lies."""
        return Path(__file__).with_name("source_policy.toml")

    @classmethod
    def load(
        cls,
        *,
        blocklist: Iterable[str] = (),
        cutoff: date | None = None,
        today: Callable[[], date] = date.today,
        cite_estimates: bool = True,
    ) -> SourcePolicy:
        """The policy of the file that ships with the code."""
        document = tomllib.loads(cls.path().read_text(encoding="utf-8"))
        return cls(
            document,
            blocklist=blocklist,
            cutoff=cutoff,
            today=today,
            cite_estimates=cite_estimates,
        )

    # --- An address ----------------------------------------------------------------------

    def assess_url(self, url: str, target: TargetProfile) -> Assessment:
        """What the address of a page says about it, before it is fetched."""
        parts = urlsplit(url.strip())
        host = (parts.hostname or "").lower().removeprefix("www.")
        if parts.scheme.lower() not in ("http", "https") or not host:
            return self._refuse("not_fetched", "not a web address")
        lowered = url.strip().lower()
        if any(_on(host, site) for site in self._blocked_sites) or any(
            lowered.startswith(address) for address in self._blocked_addresses
        ):
            return self._refuse("blocklist", host)
        if target.observe(url):
            return self._refuse("target_domain", host)
        segments = [segment for segment in parts.path.lower().split("/") if segment]
        if self._on_listed("social_profile", host):
            if segments[:1] and segments[0] in self._list("job_ads", "sections"):
                return self._refuse("job_ads", f"{host}, the section for job advertisements")
            whose = self._profile(segments)
            if whose is None:
                return self._refuse("social_profile", f"{host}, and the address does not say whose")
            if target.owns(whose):
                return self._refuse("social_profile", host)
        if self._on_listed("job_ads", host):
            return self._refuse("job_ads", host)
        if set(self._list("job_ads", "paths")).intersection(segments) or set(
            self._list("job_ads", "subdomains")
        ).intersection(host.split(".")[:1]):
            return self._refuse("job_ads", "the address names job advertisements")
        if self._prints_releases(host, segments) and any(
            len(slug) >= 4 and _names_in(parts.path.lower(), slug) for slug in target.slugs
        ):
            return self._refuse("press_release", f"{host}, the Target is named in the address")
        if not self.cite_estimates and self._on_listed(AGGREGATOR, host):
            return self._refuse(AGGREGATOR, host)
        if self._on_listed(REGISTER, host):
            return self._refuse(REGISTER, host)
        return ADMISSIBLE

    def tier(self, url: str) -> int:
        """The credibility tier of the site of ``url``: 1 (primary) to 4 (estimates)."""
        host = (urlsplit(url.strip()).hostname or "").lower().removeprefix("www.")
        if not host:
            return UNLISTED_TIER
        if self._on_listed(REGISTER, host):
            return min(self.tiers, default=UNLISTED_TIER)
        for number in sorted(self.tiers):
            listed = self.tiers[number]
            if any(_on(host, site) for site in listed.hosts) or any(
                host.endswith("." + suffix) for suffix in listed.suffixes
            ):
                return number
        return UNLISTED_TIER

    def counted_tier(self, url: str) -> int:
        """The tier a source is weighed as. While estimates are cited, an aggregator
        counts like any site that no list names."""
        tier = self.tier(url)
        return UNLISTED_TIER if self.cite_estimates and tier > UNLISTED_TIER else tier

    # --- A fetched page ------------------------------------------------------------------

    def assess_page(
        self, page: FetchedPage, target: TargetProfile, *, listed: str | None = None
    ) -> Assessment:
        """What a fetched page is good for. ``listed`` is the date a search engine showed."""
        if not page.ok or not page.text.strip():
            return self._refuse("not_fetched", page.error or "the page has no text")
        by_address = self.assess_url(page.final_url, target)
        if not by_address.may_contradict:
            return by_address
        published = self.published(page, listed=listed)
        if published is not None and published > self.cutoff:
            return self._refuse("after_cutoff", f"published on {published.isoformat()}")
        lines = [fold(line) for line in page.text.split("\n")]
        address = urlsplit(page.final_url)
        host = (address.hostname or "").lower().removeprefix("www.")
        segments = [segment for segment in address.path.lower().split("/") if segment]
        release = self._release(lines, target, on_wire=self._prints_releases(host, segments))
        if release:
            return self._refuse("press_release", release)
        text = "\n".join(lines)
        same = {fold(marker) for marker in self._list("job_ads", "same_signal")}
        found = sorted(
            {
                min(same) if match.group() in same else match.group()
                for match in self._words("job_ads", "signals").finditer(text)
            }
        )
        long = len(text.split()) >= self._number("job_ads", "long_page_words", 400)
        needed = self._number("job_ads", "signals_needed_long" if long else "signals_needed", 2)
        if len(found) >= needed:
            return self._refuse("job_ads", "the text says: " + ", ".join(found[:3]))
        labels = set(self._list("repeats_target", "page_labels"))
        for line in lines[:LABEL_LINES]:
            if line.strip(" :|-") in labels:
                return self._refuse("repeats_target", f'the page calls itself "{line.strip()}"')
        # Nothing in the text refuses the page: what its address said stands. That is
        # no rule at all, or the one for a register.
        return by_address

    def published(self, page: FetchedPage, *, listed: str | None = None) -> date | None:
        """The day a page was published, as far as anything says it.

        What the page states is believed first: its markup or file properties, then a
        line near its top. The date a search engine shows comes last.
        """
        try:
            stated = date.fromisoformat((page.published or "")[:10])
        except ValueError:
            stated = None
        today = self._today()
        return (
            stated
            or pubdate.from_text(page.text, today=today)
            or pubdate.from_listing(listed, today=today)
        )

    def _release(self, lines: Sequence[str], target: TargetProfile, *, on_wire: bool) -> str | None:
        """Why the text is a press release of the Target, or ``None`` if it is not one.

        ``on_wire`` says that the page stands where releases are printed: on a news wire,
        on a service that passes on what companies announce to a stock exchange, or in
        the release section of a site.

        The line that names the sender settles it, and so does a block that sends
        journalists to the Target: nobody else prints one. The Target's own paragraph
        ("About ...") also heads a profile in a database, and "Quelle: ..." also stands
        under a chart, so these count only where the text is a release at all: it calls
        itself one in its first lines, or it is on a wire. On a wire, a text that names
        the Target at its top is the Target's, unless a line names another sender: a
        trade association publishes there too, and its statement is independent evidence.
        """
        names = _alternatives(target.written)
        if names is None:
            return None
        text = "\n".join(lines)
        issuer = _phrases(self._list("press_release", "issuer"), names, at_line_start=True)
        if (sender := issuer.search(text)) is not None:
            return f'the sender is named: "{sender.group().strip()}"'
        head = "\n".join(lines[:HEAD_LINES])[:HEAD_CHARS]
        labelled = on_wire or any(label in head for label in self._list("press_release", "labels"))
        named = _phrases(self._list("press_release", "sender"), names, at_line_start=True)
        if labelled and (sender := named.search(text)) is not None:
            return f'the sender is named: "{sender.group().strip()}"'
        if self._contact(lines, target, names):
            return "the press contact is the company's"
        about = _phrases(self._list("press_release", "boilerplate"), names, at_line_start=True)
        if labelled and (own := about.search(text)) is not None:
            return f'a release with the company\'s own paragraph: "{own.group().strip()}"'
        at_the_top = re.search(rf"(?<![a-z0-9])(?:{names})(?![a-z0-9])", head) is not None
        if on_wire and at_the_top and not self._names_a_sender(text):
            return "an announcement that names the company at its top, where such are printed"
        return None

    def _names_a_sender(self, text: str) -> bool:
        """Whether a line names who sent the text, whoever it is."""
        phrases = (*self._list("press_release", "issuer"), *self._list("press_release", "sender"))
        starts = sorted({re.escape(phrase.split("{name}")[0]) for phrase in phrases}, key=len)
        if not starts:
            return False
        line = rf"(?m)^[ \t]*(?:{'|'.join(reversed(starts))})\S[^\n]{{0,{SENDER_CHARS}}}$"
        return re.search(line, text) is not None

    def _contact(self, lines: Sequence[str], target: TargetProfile, names: str) -> bool:
        """Whether a block for journalists leads to the Target: by its name or its address."""
        labels = self._list("press_release", "contact")
        named = re.compile(rf"(?<![a-z0-9])(?:{names})(?![a-z0-9])")
        for number, line in enumerate(lines):
            starts = sorted(
                match.start() for label in labels for match in re.finditer(re.escape(label), line)
            )
            if not starts:
                continue
            following = "\n".join(lines[number : number + CONTACT_LINES])
            if len(line) <= CONTACT_CHARS:
                # An ordinary line: the name may stand before the label.
                blocks = [following[:CONTACT_CHARS]]
            else:
                # A page of a PDF is one line: what stands far from a label is the
                # page's text. Every place the label stands at is looked at, because
                # the words also occur in a body ("for further information see ...").
                blocks = [following[start:][:CONTACT_CHARS] for start in starts]
            for block in blocks:
                if named.search(block):
                    return True
                if any(target.is_own(f"https://{domain}/") for domain in _MAIL.findall(block)):
                    return True
        return False

    # --- A passage -----------------------------------------------------------------------

    def assess_passage(self, quote: str, target: TargetProfile) -> Assessment:
        """Whether a passage reports what the Target says about itself (brief 6.4)."""
        text = " ".join(fold(quote).split())
        if (signal := self._words("repeats_target", "signals").search(text)) is not None:
            return self._refuse("repeats_target", f'the passage says "{signal.group()}"')
        names = _alternatives(target.written)
        if names is not None:
            said = _phrases(self._list("repeats_target", "named"), names, at_line_start=False)
            if (match := said.search(text)) is not None:
                return self._refuse("repeats_target", f'the passage says "{match.group()}"')
        return ADMISSIBLE

    # --- Helpers -------------------------------------------------------------------------

    def _refuse(self, rule: str, detail: str) -> Assessment:
        known = self.rules.get(rule)
        if known is None:
            # A policy file without the rule still must not let the page through.
            return Assessment(Admissibility.NONE, rule, f"{rule}: {detail}")
        return Assessment(known.admissibility, rule, f"{known.rationale} ({detail})")

    def _list(self, rule: str, name: str) -> tuple[str, ...]:
        known = self.rules.get(rule)
        return known.lists.get(name, ()) if known is not None else ()

    def _number(self, rule: str, name: str, default: int) -> int:
        known = self.rules.get(rule)
        return known.numbers.get(name, default) if known is not None else default

    def _profile(self, segments: Sequence[str]) -> str | None:
        """Whose page an address on a social network is, or ``None`` if it does not say.

        The name stands in the place for it: first, or after a part like "company" or a
        country code. A post names its author before an underscore
        ("posts/<author>_<title>"). A part that says what kind of page it is ("watch",
        "p"), or a number, names nobody.
        """
        prefixes = self._list("social_profile", "prefixes")
        nobody = self._list("social_profile", "no_author")
        for index, segment in enumerate(segments):
            if segment in prefixes or (len(segment) == 2 and segment.isalpha()):
                continue
            following = segments[index + 1] if index + 1 < len(segments) else ""
            if segment == "posts" and "_" in following:
                return following.split("_", 1)[0].lstrip("@") or None
            if segment in nobody or segment.isdigit():
                return None
            return segment.lstrip("@")
        return None

    def _prints_releases(self, host: str, segments: Sequence[str]) -> bool:
        """Whether a page stands where releases are printed: a wire, or such a section."""
        return self._on_listed("press_release", host) or bool(
            set(self._list("press_release", "paths")).intersection(segments)
        )

    def _words(self, rule: str, name: str) -> re.Pattern[str]:
        """One pattern for the phrases of a list, each as whole words."""
        return _phrases(self._list(rule, name), "", at_line_start=False)

    def _on_listed(self, rule: str, host: str) -> bool:
        return any(_on(host, site) for site in self._list(rule, "hosts"))


def _tiers(tables: object, rules: Mapping[str, Rule]) -> dict[int, Tier]:
    """The tiers of the policy file. The last one holds the hosts of the aggregator rule."""
    tiers: dict[int, Tier] = {}
    for name, table in (tables if isinstance(tables, Mapping) else {}).items():
        if not isinstance(table, Mapping) or not str(name).isdigit():
            raise ValueError(f"the source policy: tier {name} is not a numbered table")
        rationale = table.get("rationale")
        if not isinstance(rationale, str) or not rationale.strip() or "\n" in rationale:
            raise ValueError(f"the source policy: tier {name} needs a rationale of one line")
        hosts = tuple(fold(str(host)) for host in table.get("hosts", ()))
        suffixes = tuple(fold(str(suffix)) for suffix in table.get("suffixes", ()))
        tiers[int(name)] = Tier(rationale.strip(), hosts, suffixes)
    aggregators = rules.get(AGGREGATOR)
    if tiers and aggregators is not None:
        last = max(tiers)
        tiers[last] = Tier(tiers[last].rationale, aggregators.lists.get("hosts", ()), ())
    return tiers


def _rule(name: str, table: object) -> Rule:
    if not isinstance(table, Mapping):
        raise ValueError(f"the source policy: rule {name} is not a table")
    rationale = table.get("rationale")
    if not isinstance(rationale, str) or not rationale.strip() or "\n" in rationale:
        raise ValueError(f"the source policy: rule {name} needs a rationale of one line")
    try:
        admissibility = Admissibility(str(table.get("admissibility")))
    except ValueError:
        raise ValueError(f"the source policy: rule {name} has no known admissibility") from None
    lists = {
        key: tuple(fold(str(item)) for item in value)
        for key, value in table.items()
        if isinstance(value, list)
    }
    numbers = {key: value for key, value in table.items() if type(value) is int}
    return Rule(admissibility, rationale.strip(), lists, numbers)


def _on(host: str, site: str) -> bool:
    """Whether ``host`` is ``site`` or a part of it."""
    return host == site or host.endswith("." + site)


def _names_in(path: str, slug: str) -> bool:
    """Whether a name stands in the path of an address as a part of its own."""
    return any(part == slug or part.startswith(slug + "-") for part in _PART.findall(path))


def _alternatives(names: Sequence[str]) -> str | None:
    """The names of the Target as one alternation for a pattern, the longest first."""
    folded = sorted({fold(name) for name in names if name.strip()}, key=len, reverse=True)
    return "|".join(re.escape(name) for name in folded) or None


@lru_cache(maxsize=64)
def _phrases(phrases: tuple[str, ...], names: str, *, at_line_start: bool) -> re.Pattern[str]:
    """One pattern for phrases in which ``{name}`` stands for any name of the Target."""
    spelled = [re.escape(phrase).replace(re.escape("{name}"), f"(?:{names})") for phrase in phrases]
    body = "|".join(spelled) if spelled else r"(?!)"
    start = r"(?m)^[ \t]*" if at_line_start else r"(?<![a-z0-9])"
    return re.compile(rf"{start}(?:{body})(?![a-z0-9])")
