"""Stand-in for the organiser's search wrapper (assumption U6).

Nobody knows yet what the wrapper searches with. Until the kit arrives, a run searches
through its own adapter for the provider whose key is present
(``redflag/providers``), and this stand-in only says that the kit's wrapper is missing.
"""

from __future__ import annotations

from collections.abc import Sequence

from redflag.interfaces import SearchError, SearchResult


class ShimSearch:
    def search(self, query: str, *, max_results: int = 10) -> Sequence[SearchResult]:
        raise SearchError("unavailable", "the organiser's search wrapper is not installed")
