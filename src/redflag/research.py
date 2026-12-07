"""Search, fetch and passage finding: the first research pass for a sentence (stage S4).

For one claim: run its queries, leave out what the source policy does not admit (the
Target's own pages, its profiles, job portals), fetch the first few results, leave out
what their text shows to be inadmissible (a press release, a page published after the
cutoff), and let the reader point at the passage of each page that states the deciding
fact. The reader answers with segment numbers and names the fact. Code cuts the quote out
of the page text, makes sure that it states the fact, and the evidence gate admits or
drops it (brief 6.3). What comes out are candidates: validated quotes with their page,
not yet judged.

Nothing here raises for a page that cannot be read or a call that fails. The sentence
simply gets fewer candidates.
"""

from __future__ import annotations

import math
import re
import threading
import time
from collections import Counter
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any

from redflag import prompts
from redflag.claims import Claim
from redflag.deadline import RunClock
from redflag.evidence import (
    NAMING_MAX_WORDS,
    PREFERRED_MAX_WORDS,
    EvidenceGate,
    Page,
    locate,
    states,
)
from redflag.interfaces import (
    FetchedPage,
    FetchPort,
    FreeResults,
    SearchError,
    SearchPort,
    SearchResult,
)
from redflag.models import ModelError, ModelRequest, Models
from redflag.output import Evidence
from redflag.planner import plan, register_query
from redflag.runlog import RunLog
from redflag.sources import REGISTER, Assessment, SourcePolicy
from redflag.target import PLACEHOLDER, TargetProfile
from redflag.trace import Trace
from redflag.urls import canonical

#: How far the research of one sentence goes: the queries that are asked, the results
#: taken of each, the addresses that are tried, the pages a reader reads, and the
#: candidates after which it stops. A page that cannot be fetched or that the source
#: policy refuses is tried and not read: it uses up no place among the pages.
MAX_QUERIES = 3
RESULTS_PER_QUERY = 10
MAX_ADDRESSES = 18
MAX_PAGES = 12
MAX_CANDIDATES = 6
#: How many segments of a page the reader is shown.
SEGMENTS_SHOWN = 60

SEARCH_TIMEOUT_S = 20.0
#: Seconds before a search is asked a second and a third time.
#: The refusals that hold for every further query: the key, or the account's credit.
_OUT_FOR_GOOD = ("auth", "billing")
#: The failures that say a service is down. A query it refuses as malformed, or for
#: its rate, says nothing of the kind.
_DOWN_KINDS = frozenset({"unavailable", "timeout", "transport"})
#: How many queries in a row a provider may fail before the next one takes over.
_BREAKER = 3
_SEARCH_PAUSES_S = (1.0, 3.0)
# For a whole call to the reader, and for one exchange of it. The reader answers in two
# seconds; in the first live run one call hung for the whole minute and was lost.
READER_TIMEOUT_S, READER_ATTEMPT_S = 60.0, 20.0
_SPEAKERS = ("source", "reported", "own", "unclear")
_TOKEN = re.compile(r"[^\W_]+")
_STOPWORDS = frozenset(
    """
    the and for that with from this have has are was were its their than more most over
    under about into per der die das und von mit auf den dem des ein eine einer eines als
    auch bei aus nach vor bis ist sind war wird sich nicht
    """.split()  # noqa: SIM905 - a word list reads better as text
) | {PLACEHOLDER.casefold()}

PASSAGE_SCHEMA: dict[str, object] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["found", "first_segment", "last_segment", "anchor", "fact", "speaker"],
    "properties": {
        "found": {"type": "boolean"},
        "first_segment": {"type": "integer"},
        "last_segment": {"type": "integer"},
        "anchor": {"type": "string"},
        "fact": {"type": "string"},
        "speaker": {"enum": list(_SPEAKERS)},
    },
}


@dataclass(frozen=True, slots=True)
class Engine:
    """One search provider of a run: where it is asked, its name, and what a query costs."""

    port: SearchPort
    name: str
    usd_per_query: float


@dataclass(frozen=True, slots=True)
class Candidate:
    """A quote that passed the gate, with what the reader noted about it."""

    evidence: Evidence
    page: Page
    final_url: str
    #: The deciding figure, name or term as the reader copied it. The quote states it.
    anchor: str
    #: What the passage says, in the reader's words. For the trace, never for the output.
    fact: str
    #: Who states the fact: ``source`` (the page in its own voice), ``reported`` (the
    #: page reports what the Target says), ``own`` (the Target's own text) or ``unclear``.
    #: The reader's word, or ``reported`` where the source policy is the more cautious.
    speaker: str
    #: The day the page was published (``2026-02-12``), as far as anything says it.
    published: str | None
    #: True for the passage of a second look at a page that already gave one (E-25).
    again: bool = False


def fuse(listings: Sequence[Mapping[str, int]]) -> list[str]:
    """The addresses of several result lists as one list, the most promising first.

    Each listing gives the rank of an address among the results of one query. An
    address scores 1 / rank for every list that holds it. So the best result of every
    query comes before the second-best of any, and an address that several queries
    found comes before one that a single query found at the same rank. Addresses that
    score the same stay in the order they were listed in.

    Measured on dev against the usual damped form, 1 / (10 + rank), which lets a result
    that two queries list far down pass the best result of a third: the same key items
    were found by both (experiment E-11).
    """
    scores: dict[str, float] = {}
    for listing in listings:
        for address, rank in listing.items():
            scores[address] = scores.get(address, 0.0) + 1.0 / rank
    listed = {address: index for index, address in enumerate(scores)}
    return sorted(scores, key=lambda address: (-scores[address], listed[address]))


def terms_of(*texts: str) -> list[str]:
    """The words of ``texts`` that are worth looking for on a page."""
    words = (word for text in texts for word in _TOKEN.findall(text.casefold()))
    return list(
        dict.fromkeys(
            word for word in words if word not in _STOPWORDS and (len(word) >= 3 or word.isdigit())
        )
    )


def cut_quote(
    page: Page,
    first: int,
    last: int,
    anchor: str,
    about: Sequence[str],
    *,
    whole_up_to: int = PREFERRED_MAX_WORDS,
) -> tuple[str | None, str]:
    """The quote for what a reader found, and how it was cut or why there is none.

    The segments the reader pointed at are quoted if that quote states the deciding fact
    (``anchor``). Otherwise the quote is cut around the fact, where the page states it
    (``about``: the texts of the claim, to tell two places apart). A quote that would
    not state the fact is never given (brief 6.3).
    """
    if not terms_of(anchor):
        # Nothing, or words like "the" and "und", which every passage states.
        return None, "the reader named no deciding fact"
    quote = page.quote(first, last, whole_up_to=whole_up_to)
    if quote is not None and states(quote, anchor):
        return quote, "the segments the reader pointed at"
    quote = page.quote_stating(anchor, pointed=(first, last), about=about)
    if quote is not None:
        return quote, "around the deciding fact"
    if locate(page.text, anchor):
        return None, "the deciding fact stands where the page is too short for a quote"
    return None, "the deciding fact is not on the page as the reader wrote it"


#: A year that stands alone: a date, not a quantity.
_YEAR_ALONE = re.compile(r"(?<![\d.,])(?:19|20)\d{2}(?![\d%]|[.,]\d)")
#: Words that state a quantity without a digit, in the languages of the sources.
_QUANTITY_WORDS = frozenset(
    {
        "half", "third", "thirds", "quarter", "quarters", "fifth", "tenth", "double", "doubled",
        "twice", "triple", "tripled", "dozen", "hundred", "hundreds", "thousand", "thousands",
        "million", "millions", "billion", "billions", "trillion", "percent", "hälfte",
        "drittel", "viertel", "fünftel", "zehntel", "doppelt", "doppelte", "verdoppelt",
        "verdoppelte", "dreifach", "verdreifacht", "dutzend", "hundert", "tausend", "millionen",
        "milliarde", "milliarden", "billionen", "prozent", "mio", "mrd", "moitié", "tiers",
        "quart", "doublé", "triplé", "mille", "millier", "milliers", "milliard", "milliards",
        "pourcent",
    }
)  # fmt: skip


def has_quantity(text: str) -> bool:
    """Whether ``text`` states a quantity: a figure that is no year, or a word for one."""
    if re.search(r"\d", _YEAR_ALONE.sub(" ", text)):
        return True
    return not _QUANTITY_WORDS.isdisjoint(_TOKEN.findall(text.casefold()))


def score_segments(page: Page, terms: Sequence[str], *, quantity: bool = False) -> list[float]:
    """How promising each segment of ``page`` is for a claim, in page order.

    A segment scores by the words it shares with the claim, a rare word more than a
    common one: the company's name counts for much on a page about a whole industry and
    for little on a page about the company. With ``quantity`` (the claim is about a
    quantity) every sharing segment that states a quantity comes before every one that
    does not: the deciding fact of such a claim is a quantity, and talk about the topic
    cannot hold it (feature F-086).
    """
    total = len(page.segments)
    wanted = set(terms)
    texts = [page.segment(n) for n in range(1, total + 1)]
    words_of = [set(_TOKEN.findall(text.casefold())) for text in texts]
    frequency = Counter(word for words in words_of for word in words & wanted)
    scores = [
        sum(math.log(1 + total / frequency[word]) for word in words & wanted) for words in words_of
    ]
    if quantity:
        above = 1.0 + sum(math.log(1 + total / count) for count in frequency.values())
        scores = [
            score + above if score > 0 and has_quantity(text) else score
            for score, text in zip(scores, texts, strict=True)
        ]
    return scores


def pick_segments(
    page: Page,
    terms: Sequence[str],
    *,
    limit: int = SEGMENTS_SHOWN,
    quantity: bool = False,
    without: Collection[int] = (),
) -> list[int]:
    """The numbers of the segments to show a reader, in page order.

    A short page is shown whole. Of a long one: the most promising segments
    (``score_segments``), each with its neighbours, because a figure and what it refers
    to often stand in adjacent sentences. Without any match, the start of the page.
    ``without`` are segments that are not shown again: a second look at a page.
    """
    total = len(page.segments)
    left_out = {number - 1 for number in without}
    if total <= limit:
        return [number for number in range(1, total + 1) if number - 1 not in left_out]
    scores = score_segments(page, terms, quantity=quantity)
    best = sorted(
        (n for n in range(total) if scores[n] > 0 and n not in left_out),
        key=lambda n: (-scores[n], n),
    )
    chosen: set[int] = set()
    for index in best:
        for neighbour in (index, index - 1, index + 1):
            if 0 <= neighbour < total and neighbour not in left_out and len(chosen) < limit:
                chosen.add(neighbour)
        if len(chosen) >= limit:
            break
    if not chosen:
        chosen = {n for n in range(total) if n not in left_out}
        chosen = set(sorted(chosen)[:limit])
    return [index + 1 for index in sorted(chosen)]


class Research:
    """What a run needs to research a claim. Safe to share between threads."""

    def __init__(
        self,
        *,
        search: SearchPort | None,
        search_provider: str,
        usd_per_query: float,
        fetch: FetchPort,
        models: Models,
        gate: EvidenceGate,
        policy: SourcePolicy,
        clock: RunClock,
        trace: Trace,
        log: RunLog,
        more_search: Sequence[Engine] = (),
        standby_search: Sequence[Engine] = (),
        name_quotes: bool = False,
        second_looks: bool = False,
        whole_quotes: bool = False,
    ) -> None:
        #: Whether a quote is begun earlier in its paragraph to name the company (E-24).
        self._name_quotes = name_quotes
        #: Whether a page that gave a passage is looked at once more without it: the
        #: fact that decides often stands elsewhere on the same page (E-25).
        self._second_looks = second_looks
        #: Up to how many words a passage the reader pointed at is quoted whole (E-26).
        self._whole_up_to = NAMING_MAX_WORDS if whole_quotes else PREFERRED_MAX_WORDS
        #: Which pages may be cited, and for what (brief 6.4).
        self.policy = policy
        #: The search providers of the run. The first one also finds the company's own
        #: sites; each one's results for a query are a list of their own (E-01).
        self._engines: tuple[Engine, ...] = (
            (Engine(search, search_provider, usd_per_query), *more_search)
            if search is not None
            else ()
        )
        #: Providers whose key is set and that are not asked. One takes the place of a
        #: provider that refuses for its key or its credit, for the rest of the run.
        self._standby: list[Engine] = list(standby_search) if search is not None else []
        self._replaced: dict[str, Engine] = {}
        #: Queries in a row that a provider failed for good, by its name.
        self._failed: dict[str, int] = {}
        self._fetch_port = fetch
        self._models = models
        self._gate = gate
        self._clock = clock
        self._trace = trace
        self._log = log
        self._pages: dict[str, FetchedPage] = {}
        self._page_locks: dict[str, threading.Lock] = {}
        #: The addresses that were tried for a sentence, so that no round tries one again.
        self._tried: dict[str, set[str]] = {}
        self._lock = threading.Lock()

    def profile(self, target: TargetProfile) -> None:
        """Find the Target's own sites, so that every later search leaves them out.

        Stage S2, as far as searching needs it. Four of ten search results of the
        baseline were pages of the company itself: never cited, and in the way of the
        pages that are (decision D-061).
        """
        if not self._engines or not target.known:
            return
        queries = [target.name, f"{target.name} investor relations"]
        # The register of its country, once the company was described (feature F-081).
        queries += [query for query in (register_query(target),) if query]
        for query in queries:
            if not self._clock.may_start_research():
                return
            for result in self.search(query, None):
                target.observe(result.url)
                # A register number, where a result shows one (feature F-081).
                target.note(f"{result.title} {result.snippet}")
        self._trace.event("target", None, excluded=list(target.settle()))

    def holding(self, candidate: Candidate, fact: str, sentence: str) -> Candidate:
        """``candidate`` with its quote widened in its paragraph so that it states ``fact``.

        After a judgement that rests on a name, a term or a figure which stands
        beside the quote and not in it (experiments E-30, E-31): the judgement
        stands as it was made, the quote grows and passes the gate again (invariant
        I1). The candidate as it is where the quote states the fact already, the
        paragraph does not, or the wider quote is refused.
        """
        quote = candidate.evidence.quote
        longer = candidate.page.holding(quote, fact)
        if longer == quote:
            return candidate
        admission = self._gate.admit(candidate.evidence.url, longer, candidate.page.text)
        self._trace.event(
            "gate",
            sentence,
            url=candidate.evidence.url,
            admitted=admission.evidence is not None,
            reason=admission.reason,
            words=len(longer.split()),
            quote=longer,
            cut="widened: the quote holds what the judgement rests on",
            speaker=candidate.speaker,
        )
        if admission.evidence is None:
            return candidate
        return replace(candidate, evidence=admission.evidence)

    def candidates(
        self,
        claim: Claim,
        target: TargetProfile,
        queries: Sequence[str] | None = None,
        *,
        round_no: int = 1,
    ) -> list[Candidate]:
        """Validated evidence candidates for ``claim``, in the order their pages were read.

        ``queries`` are what this round asks; without them, the queries of the first
        round. A later round (``round_no``) tries no address that an earlier round of the
        same sentence tried, and its reader calls say which round they belong to.
        """
        sentence = claim.sentence_id
        if queries is None:
            queries = plan(claim, None, target).first
        part = "" if round_no == 1 else f"{round_no}."
        told = {} if round_no == 1 else {"round": round_no}
        with self._lock:
            tried = self._tried.setdefault(sentence, set())
        without = "".join(f" -site:{name}" for name in target.excluded)
        # One page under two addresses is read once (feature F-084): the first address
        # a search gave stands for it.
        listed: dict[str, SearchResult] = {}
        ranks: list[dict[str, int]] = []
        # One more than a model may write: the query that code builds (E-19).
        for query in queries[: MAX_QUERIES + 1]:
            if not self._clock.may_start_research():
                break
            self._trace.event("query", sentence, query=query + without, **told)
            # Every provider's results for a query are a list of their own.
            for engine in self._engines or (None,):
                ranks.append({})
                results = self.search(query + without, sentence, engine)
                for rank, result in enumerate(results, start=1):
                    by_address = self.policy.assess_url(result.url, target)
                    address = canonical(result.url)
                    if not by_address.may_contradict:
                        self._skip(sentence, result.url, by_address)
                    elif address not in tried:
                        listed.setdefault(address, result)
                        ranks[-1].setdefault(address, rank)
        # A page keeps the number of its place among the results as they were listed,
        # whatever the order they are read in: the label of its reader call says which
        # page it was.
        number = {address: place for place, address in enumerate(listed, start=1)}
        found: list[Candidate] = []
        #: What second looks gave. Kept apart: the first looks decide, as they always
        #: did, how many pages are read.
        more: list[Candidate] = []
        read = 0
        for address in fuse(ranks)[:MAX_ADDRESSES]:
            url, index = listed[address].url, number[address]
            enough = read >= MAX_PAGES or len(found) >= MAX_CANDIDATES
            if enough or not self._clock.may_start_research():
                break
            tried.add(address)
            fetched = self.fetch(url, sentence)
            if not fetched.ok:
                continue
            # What counts is where the text came from and what it is, not what the link
            # looked like: a short link to the Target's site, a release on a news page.
            as_page = self.policy.assess_page(fetched, target, listed=listed[address].date)
            if not as_page.may_contradict:
                self._skip(sentence, url, as_page, redirected=fetched.final_url != url)
                continue
            read += 1
            label = f"passage:{sentence}:{part}{index}"
            looks = self._read(claim, target, fetched, as_page, label)
            if looks:
                published = self.policy.published(fetched, listed=listed[address].date)
                day = published.isoformat() if published else None
                found.append(replace(looks[0], published=day))
                more.extend(replace(look, published=day, again=True) for look in looks[1:])
        return [*found, *more]

    def from_store(
        self, claim: Claim, target: TargetProfile, *, round_no: int, most: int
    ) -> list[Candidate]:
        """Candidates for ``claim`` from the pages that other sentences of the run fetched.

        A page found for one sentence often speaks to another: a report that gives one
        figure also says what became of something else. The pages of the run that this
        sentence has not tried are ranked by how many of the claim's words their best
        passage holds, and the ``most`` best are read for it. Nothing is searched and
        nothing fetched.
        """
        sentence = claim.sentence_id
        with self._lock:
            tried = self._tried.setdefault(sentence, set())
            pages = sorted(self._pages.items())
        own = {word for name in target.names for word in terms_of(name)}
        terms = [word for word in terms_of(claim.text, claim.sentence) if word not in own]
        wanted = set(terms)
        ranked: list[tuple[int, str, FetchedPage]] = []
        for url, fetched in pages:
            if not fetched.ok or canonical(url) in tried:
                continue
            # By its best passage, not by the page as a whole: a long page holds every
            # word somewhere, and the passage that matters holds several together.
            page = Page.of(url, fetched.text)
            held = max(
                (
                    len(wanted & set(_TOKEN.findall(page.segment(n).casefold())))
                    for n in range(1, len(page.segments) + 1)
                ),
                default=0,
            )
            if held >= 2:
                ranked.append((-held, url, fetched))
        found: list[Candidate] = []
        for place, (_held, url, fetched) in enumerate(sorted(ranked)[:most], start=1):
            if not self._clock.may_start_research():
                break
            tried.add(canonical(url))
            as_page = self.policy.assess_page(fetched, target)
            if not as_page.may_contradict:
                continue
            looks = self._read(
                claim, target, fetched, as_page, f"passage:{sentence}:{round_no}.s{place}"
            )
            if looks:
                published = self.policy.published(fetched)
                day = published.isoformat() if published else None
                found.extend(replace(look, published=day) for look in looks[:1])
        return found

    def _skip(
        self, sentence: str, url: str, assessment: Assessment, *, redirected: bool = False
    ) -> None:
        reason = assessment.reason + ("; the address redirects there" if redirected else "")
        self._trace.event("skipped", sentence, url=url, rule=assessment.rule, reason=reason)

    def search(
        self, query: str, sentence: str | None, engine: Engine | None = None
    ) -> Sequence[SearchResult]:
        """The results of ``engine`` for ``query``, or none when the search fails.

        Counted and traced. Without an ``engine``, the first provider of the run.
        """
        if not self._engines:
            self._trace.event("search", sentence, query=query, status="no search provider")
            return []
        engine = self._in_place_of(engine or self._engines[0])
        results: Sequence[SearchResult] = []
        attempt = 0
        while True:
            attempt += 1
            # A run with one provider reads as it always did; with several, each says who.
            who = {"provider": engine.name} if len(self._engines) > 1 or self._replaced else {}
            started = time.monotonic()
            status, charged = "ok", True
            successor: Engine | None = None
            try:
                results = engine.port.search(query, max_results=RESULTS_PER_QUERY)
            except SearchError as error:
                status, charged = error.kind, error.charged
                # A search that failed is asked once more if that may help; one that
                # was refused for its rate, twice, and the second time after a longer
                # pause: the limit of a provider lasts longer than a second.
                attempts = 3 if error.kind == "rate_limit" else 2
                retry = error.retryable and attempt < attempts and self._clock.may_start_research()
                if error.kind in _OUT_FOR_GOOD or (
                    not retry and error.kind in _DOWN_KINDS and self._down(engine)
                ):
                    # Out for good, or failing query after query: the next provider.
                    successor = self._replace(engine, error)
            else:
                retry = False
                self._answered(engine)
            # A cache answered: nothing was asked, so nothing is charged.
            cached = isinstance(results, FreeResults)
            self._log.call(
                "search",
                engine.name,
                engine.usd_per_query if charged and not cached else 0.0,
                saved_usd=engine.usd_per_query if cached else 0.0,
                query=query,
                results=len(results),
                latency_s=round(time.monotonic() - started, 3),
                status=status,
                **({"cached": True} if cached else {}),
                **({"replaced_by": successor.name} if successor is not None else {}),
            )
            self._trace.event(
                "search",
                sentence,
                query=query,
                status=status,
                urls=[result.url for result in results],
                **who,
            )
            if successor is not None:
                # The same query, at once, to the provider that took over.
                engine, attempt = successor, 0
                continue
            if not retry or attempt >= 3:
                break
            time.sleep(_SEARCH_PAUSES_S[attempt - 1])
        return results

    def _down(self, engine: Engine) -> bool:
        """Count a query that ``engine`` failed for good; say whether it is down.

        A provider is down when ``_BREAKER`` queries in a row failed after their
        retries: a service that does not answer costs every sentence its searches,
        and the time they wait for (brief 6.8, feature F-125).
        """
        with self._lock:
            self._failed[engine.name] = self._failed.get(engine.name, 0) + 1
            return self._failed[engine.name] >= _BREAKER and bool(self._standby)

    def _answered(self, engine: Engine) -> None:
        with self._lock:
            self._failed.pop(engine.name, None)

    def _in_place_of(self, engine: Engine) -> Engine:
        """The provider that answers for ``engine`` now."""
        with self._lock:
            while engine.name in self._replaced:
                engine = self._replaced[engine.name]
        return engine

    def _replace(self, engine: Engine, error: SearchError) -> Engine | None:
        """Put the next provider that stands by in the place of one that is out for good.

        ``None`` when nobody stands by. Said once in the run log: a run that changes its
        search provider is not the run that was asked for, and its numbers say so.
        """
        with self._lock:
            if engine.name in self._replaced:
                return self._replaced[engine.name]
            if not self._standby:
                return None
            successor = self._standby.pop(0)
            if error.kind not in _OUT_FOR_GOOD:
                # It only failed to answer: it may be well again, and stands by
                # behind the others for the day its successor fails.
                self._standby.append(engine)
                self._replaced.pop(successor.name, None)
            self._failed.pop(engine.name, None)
            self._replaced[engine.name] = successor
            self._engines = tuple(successor if e is engine else e for e in self._engines)
        self._log.warn(
            f"SEARCH PROVIDER REPLACED: {engine.name} refused ({error.kind}: {error.detail}); "
            f"{successor.name} answers the searches from here on"
        )
        self._trace.event("failover", None, provider=engine.name, successor=successor.name)
        return successor

    def fetch(self, url: str, sentence: str | None) -> FetchedPage:
        """The page at ``url``. Each address is fetched once per run, whoever asks."""
        with self._lock:
            lock = self._page_locks.setdefault(url, threading.Lock())
        with lock:
            page = self._pages.get(url)
            if page is None:
                page = self._fetch_port.fetch(url)
                self._pages[url] = page
                self._log.fetched()
        self._trace.event(
            "fetch",
            sentence,
            url=url,
            ok=page.ok,
            status=page.status,
            words=len(page.text.split()),
            error=page.error,
        )
        return page

    def _read(
        self,
        claim: Claim,
        target: TargetProfile,
        fetched: FetchedPage,
        as_page: Assessment,
        label: str,
    ) -> list[Candidate]:
        """Let the reader point at the deciding passage of one page, and validate the quote.

        A passage that is the Target's own text is never cited (brief 6.4). A news page
        often quotes the company and states the same fact in its own voice a line
        further on, so the reader gets a second look at the page without the passage it
        pointed at. One second look, not more.
        """
        sentence = claim.sentence_id
        page = Page.of(fetched.url, fetched.text)
        terms = terms_of(claim.text, claim.sentence, *claim.queries)
        quantity = has_quantity(claim.text)
        seen: set[int] = set()
        own = False
        for look in (label, f"{label}:again"):
            shown = pick_segments(page, terms, quantity=quantity, without=seen)
            answer = self._ask_reader(claim, target, fetched, page, shown, look) if shown else None
            if answer is None or not answer["found"]:
                break
            # JSON has one kind of number: 2.0 is a valid answer for segment 2.
            first, last = int(answer["first_segment"]), int(answer["last_segment"])
            # What a company filed with a register is its own text too, and is cited:
            # as the company's statement, to contradict and never to support.
            if answer["speaker"] != "own" or as_page.rule == REGISTER:
                first_look = self._candidate(claim, target, fetched, as_page, page, shown, answer)
                if first_look is None:
                    return []
                pointed = {number for number in shown if first <= number <= last}
                if not self._second_looks or look != label or not pointed:
                    return [first_look]
                # Once more, without the passage it pointed at.
                rest = pick_segments(page, terms, quantity=quantity, without=seen | pointed)
                other = (
                    self._ask_reader(claim, target, fetched, page, rest, f"{label}:more")
                    if rest
                    else None
                )
                if other is None or not other["found"] or other["speaker"] == "own":
                    return [first_look]
                second = self._candidate(claim, target, fetched, as_page, page, rest, other)
                if second is None or second.evidence.quote == first_look.evidence.quote:
                    return [first_look]
                return [first_look, second]
            own = True
            # Of what the reader was shown, never by what it says: its numbers are the
            # answer to a page, and neither is to be trusted with the memory of a run.
            pointed = {number for number in shown if first <= number <= last}
            if not pointed:
                break
            seen |= pointed
        if own:
            # A press release, the Target's site, a job advertisement: never cited,
            # wherever it is hosted.
            self._trace.event(
                "skipped", sentence, url=fetched.url, reason="the passage is the Target's own text"
            )
        return []

    def _ask_reader(
        self,
        claim: Claim,
        target: TargetProfile,
        fetched: FetchedPage,
        page: Page,
        shown: Sequence[int],
        label: str,
    ) -> Mapping[str, Any] | None:
        """What the reader says about the segments it is shown, or ``None`` if it fails."""
        sentence = claim.sentence_id
        prompt = prompts.load("passage")
        try:
            answer = self._models.ask(
                ModelRequest(
                    role=prompt.model_role,
                    label=label,
                    system=prompt.system,
                    user=prompt.render(
                        claim=claim.text,
                        sentence=claim.sentence,
                        target=target.name,
                        url=fetched.url,
                        segments="\n".join(f"[{n}] {page.segment(n)}" for n in shown),
                    ),
                    schema=PASSAGE_SCHEMA,
                    timeout_s=self._clock.budget(READER_TIMEOUT_S),
                    attempt_timeout_s=READER_ATTEMPT_S,
                )
            ).data
        except ModelError as error:
            self._trace.event("problem", sentence, url=fetched.url, step=label, error=str(error))
            return None
        self._trace.event(
            "passage",
            sentence,
            url=fetched.url,
            found=answer["found"],
            first=int(answer["first_segment"]),
            last=int(answer["last_segment"]),
            anchor=str(answer["anchor"]).strip(),
            fact=answer["fact"],
            speaker=answer["speaker"],
            shown=len(shown),
        )
        return answer

    def _candidate(
        self,
        claim: Claim,
        target: TargetProfile,
        fetched: FetchedPage,
        as_page: Assessment,
        page: Page,
        shown: Sequence[int],
        answer: Mapping[str, Any],
    ) -> Candidate | None:
        """The validated quote for the passage a reader pointed at, with what it noted."""
        sentence = claim.sentence_id
        first, last = int(answer["first_segment"]), int(answer["last_segment"])
        anchor = str(answer["anchor"]).strip()
        there = set(shown)
        # Both ends first: they bound what lies between by the size of the page.
        if not {first, last} <= there or not there.issuperset(range(first, last + 1)):
            # A model can only point at what it was shown, every segment of it: on a
            # second look the company's own words lie between two segments that are
            # shown, and of a long page most segments are not shown at all.
            self._trace.event(
                "gate",
                sentence,
                url=fetched.url,
                admitted=False,
                reason="the reader named a segment it was not shown",
            )
            return None
        about = (claim.text, claim.sentence, *claim.queries)
        quote, cut = cut_quote(page, first, last, anchor, about, whole_up_to=self._whole_up_to)
        if quote is None:
            self._trace.event("gate", sentence, url=fetched.url, admitted=False, reason=cut)
            return None
        if self._name_quotes:
            named = page.naming(quote, target.names)
            if named != quote:
                quote, cut = named, f"{cut}, begun earlier to name the company"
        # Who states the fact: the reader's word, unless the policy is the more cautious.
        speaker, policy = str(answer["speaker"]), {}
        as_passage = self.policy.assess_passage(quote, target)
        cautious = next((a for a in (as_page, as_passage) if not a.may_support), None)
        if speaker in ("source", "own") and cautious is not None:
            speaker, policy = "reported", {"policy": cautious.reason}
        admission = self._gate.admit(fetched.url, quote, page.text)
        self._trace.event(
            "gate",
            sentence,
            url=fetched.url,
            admitted=admission.evidence is not None,
            reason=admission.reason,
            words=len(quote.split()),
            quote=quote,
            cut=cut,
            speaker=speaker,
            **policy,
        )
        if admission.evidence is None:
            return None
        return Candidate(
            evidence=admission.evidence,
            page=page,
            final_url=fetched.final_url,
            anchor=anchor,
            fact=str(answer["fact"]),
            speaker=speaker,
            published=None,
        )
