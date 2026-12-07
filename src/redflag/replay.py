"""Recorded answers for the three things a run asks the outside world (brief 6.8).

With ``REDFLAG_REPLAY_DIR`` set, a run sends nothing over the network: searches, pages
and model answers come from files in that directory. Tests use it to run the real
pipeline through ``./run``, and development uses it to repeat a run without paying
twice. It is never active in a real run, and a run that uses it says so in its log.

The files:

* ``search.json``: a mapping from a query to its list of results.
* ``pages/*.json``: one fetched page per file, with its address and its text.
* ``models.json``: a mapping from the label of a step (``claims``, ``passage:S2:1``,
  ``judge:S2:1``) to the answer of the model, as ``data``, with its token counts.

What is not recorded fails the way the real thing fails: a search error, a page that
cannot be fetched, a model call without an answer. The sentence concerned degrades.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from redflag.interfaces import FetchedPage, SearchError, SearchResult
from redflag.models import Completion, ModelRequest, ModelSpec, ProviderError, Role, Usage

NAME = "replay"


class Replay:
    def __init__(
        self,
        directory: Path,
        *,
        delay_s: float = 0.0,
        sleep: Callable[[float], object] = time.sleep,
    ) -> None:
        """``delay_s`` makes every answer take that long, so that a test can catch a run
        in the middle of its work."""
        self.directory = directory
        self._delay_s = delay_s
        self._sleep = sleep
        self._searches = _mapping(directory / "search.json")
        self._models = _mapping(directory / "models.json")
        self._pages: dict[str, dict[str, Any]] = {}
        for path in sorted((directory / "pages").glob("*.json")):
            page = _mapping(path)
            if isinstance(page.get("url"), str):
                self._pages[page["url"]] = page

    def _wait(self) -> None:
        if self._delay_s > 0:
            self._sleep(self._delay_s)

    # --- SearchPort ----------------------------------------------------------------------

    def search(self, query: str, *, max_results: int = 10) -> Sequence[SearchResult]:
        self._wait()
        recorded = self._searches.get(" ".join(query.split()))
        if not isinstance(recorded, list):
            raise SearchError(NAME, f"no recording for the query {query!r}")
        results = [
            SearchResult(
                url=str(item["url"]),
                title=str(item.get("title", "")),
                snippet=str(item.get("snippet", "")),
                rank=int(item.get("rank", index)),
                date=item.get("date"),
            )
            for index, item in enumerate(recorded, start=1)
            if isinstance(item, dict) and "url" in item
        ]
        return results[:max_results]

    # --- FetchPort -----------------------------------------------------------------------

    def fetch(self, url: str) -> FetchedPage:
        self._wait()
        page = self._pages.get(url)
        if page is None:
            return FetchedPage(url, url, ok=False, text="", error="no recording for this address")
        return FetchedPage(
            url=url,
            final_url=str(page.get("final_url") or url),
            ok=bool(page.get("ok", True)),
            text=str(page.get("text", "")),
            status=page.get("status"),
            content_type=page.get("content_type"),
            error=page.get("error"),
            published=page.get("published"),
        )

    # --- ModelProvider -------------------------------------------------------------------

    name = NAME

    def spec(self, role: Role) -> ModelSpec:
        return ModelSpec(NAME, 0.0, 0.0)

    def complete(self, request: ModelRequest, user: str, timeout_s: float) -> Completion:
        self._wait()
        recorded = self._models.get(request.label)
        if not isinstance(recorded, dict):
            raise ProviderError(NAME, f"no recording for the step {request.label!r}")
        text = recorded.get("text")
        if not isinstance(text, str):
            text = json.dumps(recorded.get("data"), ensure_ascii=False)
        usage = Usage(int(recorded.get("input_tokens", 0)), int(recorded.get("output_tokens", 0)))
        return Completion(text, usage, NAME)


def _mapping(path: Path) -> dict[str, Any]:
    """The JSON object in ``path``, or an empty one when the file is missing or broken."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}
