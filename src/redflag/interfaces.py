"""The five narrow interfaces between the system and the organiser's kit (brief 6.9).

The system talks to search, fetch, matcher, schema and scorer only through these
protocols. Until the kit arrives ``kit_shim`` implements them from the published rules;
afterwards adapters delegate to ``vendor/kit/``. Swapping in the kit must change adapters,
not the system, so keep these small. Their exact shape is provisional until kit intake.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal, Protocol, runtime_checkable


@dataclass(frozen=True, slots=True)
class SearchResult:
    url: str
    title: str
    snippet: str
    rank: int
    #: The date the search engine shows for the page, the way it writes it, if any.
    date: str | None = None


class FreeResults(list[SearchResult]):
    """Search results that were not paid for: a cache answered, not the search service."""


class SearchError(Exception):
    """A search failed, which is not the same as a search that found nothing.

    ``kind`` is a short word for the log: ``auth``, ``rate_limit``, ``timeout``,
    ``transport``, ``bad_request``, ``malformed``, ``unavailable``. ``charged`` says
    that the service answered the query and therefore counted it, although the answer
    was of no use.
    """

    def __init__(
        self, kind: str, detail: str, *, retryable: bool = False, charged: bool = False
    ) -> None:
        super().__init__(f"{kind}: {detail}")
        self.kind = kind
        self.detail = detail
        self.retryable = retryable
        self.charged = charged


@dataclass(frozen=True, slots=True)
class FetchedPage:
    """A page as the authoritative fetch helper returned it.

    ``text`` is the canonical text: quotes are cut from it and validated against it, and
    nothing else counts as the content of the page (brief 6.3).
    """

    url: str
    final_url: str
    ok: bool
    text: str
    status: int | None = None
    content_type: str | None = None
    error: str | None = None
    #: The day of publication as the markup or the file states it (``2026-02-12``), if
    #: the helper can tell. The text of a page cannot always say it (brief 6.4).
    published: str | None = None


@dataclass(frozen=True, slots=True)
class MatchResult:
    valid: bool
    reason: str


@dataclass(frozen=True, slots=True)
class ScoreLine:
    sentence_id: str
    points: int
    reason: str


@dataclass(frozen=True, slots=True)
class ScoreReport:
    points: int
    max_points: int
    lines: tuple[ScoreLine, ...]


@dataclass(frozen=True, slots=True)
class PointsTable:
    """What an entry scores, as the scorer counts it (brief 2.1)."""

    #: A red flag that is contradicted with valid evidence.
    red_flag_contradicted: int
    red_flag_supported: int
    #: A true claim that is supported with valid evidence.
    true_claim_supported: int
    true_claim_contradicted: int
    #: A quote that is not on its page, on top of whatever else the entry scores.
    invalid_quote: int


@runtime_checkable
class SearchPort(Protocol):
    def search(self, query: str, *, max_results: int = 10) -> Sequence[SearchResult]:
        """Return web results for ``query``, best first. Raises ``SearchError`` on failure."""
        ...


@runtime_checkable
class FetchPort(Protocol):
    def fetch(self, url: str) -> FetchedPage:
        """Return the extracted text of a public page or PDF. Never raises for a bad page."""
        ...


@runtime_checkable
class MatcherPort(Protocol):
    def match(self, quote: str, page_text: str) -> MatchResult:
        """Decide whether ``quote`` counts as appearing in ``page_text`` (invariant I1)."""
        ...


@runtime_checkable
class SchemaPort(Protocol):
    def violations(self, output: Mapping[str, object]) -> Sequence[str]:
        """Return the schema violations of an output document; empty means valid."""
        ...


@runtime_checkable
class ScorerPort(Protocol):
    #: The points table the scorer applies. The decision policy reads it from here.
    points: PointsTable

    def score(
        self,
        output: Mapping[str, object],
        key: Mapping[str, object],
        pages: Mapping[str, str],
    ) -> ScoreReport:
        """Score an output against an answer key; ``pages`` maps each cited URL to its text."""
        ...


@dataclass(frozen=True, slots=True)
class Kit:
    """One implementation of each interface, plus where it came from."""

    search: SearchPort
    fetch: FetchPort
    matcher: MatcherPort
    schema: SchemaPort
    scorer: ScorerPort
    source: Literal["shim", "kit"]
    #: Anything the run log should say about how the kit was loaded.
    warnings: tuple[str, ...] = ()
    #: Pages the organiser forbids to cite: sites ("example.com") and addresses that
    #: start with an entry ("https://example.com/section/"). Empty until the kit names any.
    blocklist: tuple[str, ...] = ()
