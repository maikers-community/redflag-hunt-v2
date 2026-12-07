"""Web search through the Brave Search API, which has an index of its own.

Read on 2026-11-26 from the API reference of the service and checked against its
answers of that day: a GET with the key in ``X-Subscription-Token``; the results are
``web.results``, each with ``title``, ``url``, ``description`` and usually ``page_age``,
the day of the page. A German query is answered with German pages without being told
the language. A key that is not valid is answered with status 422 and the code
``SUBSCRIPTION_TOKEN_INVALID``, not with 401, so an error is classified by its code
first. The reference documents no more than 20 results for one query.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any
from urllib.parse import urlencode

from redflag.interfaces import SearchError, SearchResult
from redflag.net import HttpRequest, Transport, TransportError
from redflag.providers import SearchProviderConfig

MAX_RESULTS = 20
# The reference gives two limits for a query on two pages; these are the smaller ones.
_MAX_QUERY_CHARS = 400
_MAX_QUERY_WORDS = 50
_MAX_RESPONSE_BYTES = 4_000_000
#: Parts of an error code that say the key is the problem.
_KEY_CODES = ("TOKEN", "SUBSCRIPTION")


class BraveSearch:
    name = "brave"

    def __init__(
        self,
        api_key: str,
        transport: Transport,
        config: SearchProviderConfig,
        *,
        timeout_s: float = 15.0,
    ) -> None:
        self._api_key = api_key
        self._transport = transport
        self._config = config
        self._timeout_s = timeout_s

    def search(self, query: str, *, max_results: int = 10) -> Sequence[SearchResult]:
        text = " ".join(query.split()[:_MAX_QUERY_WORDS])[:_MAX_QUERY_CHARS]
        if not text:
            raise SearchError("bad_request", "the query is empty")
        wanted = max(1, min(max_results, MAX_RESULTS))
        asked = {
            "q": text,
            "count": wanted,
            # Plain text in the descriptions, the query as it was written, web pages only.
            "text_decorations": "false",
            "spellcheck": "false",
            "result_filter": "web",
        }
        try:
            response = self._transport.send(
                HttpRequest(
                    "GET",
                    f"{self._config.endpoint}?{urlencode(asked)}",
                    headers={"X-Subscription-Token": self._api_key, "Accept": "application/json"},
                    timeout_s=self._timeout_s,
                    max_bytes=_MAX_RESPONSE_BYTES,
                )
            )
        except TransportError as exc:
            kind = "timeout" if exc.kind == "timeout" else "transport"
            retryable = exc.kind in ("timeout", "dns", "connect", "protocol")
            raise SearchError(kind, exc.detail, retryable=retryable) from exc
        payload = _json(response.body)
        if response.status != 200:
            raise _refusal(response.status, payload.get("error"))
        web = payload.get("web", {})
        found = web.get("results", []) if isinstance(web, dict) else None
        if response.truncated or payload.get("type") != "search" or not isinstance(found, list):
            # Answered with 200: the service has counted this query.
            raise SearchError(
                "malformed", "the response has no result list", retryable=True, charged=True
            )
        results: list[SearchResult] = []
        seen: set[str] = set()
        for index, item in enumerate(found, start=1):
            result = _result(item, index)
            if result is not None and result.url not in seen:
                seen.add(result.url)
                results.append(result)
        return results[:wanted]


def _refusal(status: int, error: object) -> SearchError:
    """What an answer other than 200 means. The service counts only what it answered."""
    said = error if isinstance(error, dict) else {}
    detail = said.get("detail")
    reason = detail[:300] if isinstance(detail, str) and detail.strip() else f"HTTP {status}"
    code = str(said.get("code") or "").upper()
    if status in (401, 403) or any(part in code for part in _KEY_CODES):
        return SearchError("auth", reason)
    if status == 429:
        return SearchError("rate_limit", reason, retryable=True)
    if status >= 500:
        return SearchError("unavailable", reason, retryable=True)
    return SearchError("bad_request", reason)


def _result(item: object, index: int) -> SearchResult | None:
    if not isinstance(item, dict):
        return None
    url = item.get("url")
    if not isinstance(url, str) or not url.startswith(("http://", "https://")):
        return None
    # The day of the page where the service knows it, else the age it states in words.
    dates = (item.get("page_age"), item.get("age"))
    date = next((value for value in dates if isinstance(value, str) and value.strip()), None)
    return SearchResult(
        url=url,
        title=_text(item.get("title")),
        snippet=_text(item.get("description")),
        rank=index,
        date=date,
    )


def _text(value: object) -> str:
    return " ".join(value.split()) if isinstance(value, str) else ""


def _json(body: bytes) -> dict[str, Any]:
    try:
        payload = json.loads(body)
    except ValueError:
        return {}
    return payload if isinstance(payload, dict) else {}
