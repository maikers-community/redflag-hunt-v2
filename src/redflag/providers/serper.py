"""Web search through Serper, which returns Google's results as JSON.

The response shape (``organic`` with ``title``, ``link``, ``snippet``, ``position`` and
sometimes ``date``) and the price are from serper.dev, read on 2026-11-26. The request
(a POST with the key in ``X-API-KEY``) is the one the service has documented in its
dashboard for years; the public page does not show it, and no key was available that
day, so the first live search is its check.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

from redflag.interfaces import SearchError, SearchResult
from redflag.net import HttpRequest, Transport, TransportError
from redflag.providers import SearchProviderConfig

MAX_RESULTS = 10  # more than ten results in one query cost a second credit
_MAX_QUERY_CHARS = 400
_MAX_RESPONSE_BYTES = 2_000_000


class SerperSearch:
    name = "serper"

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

    def search(self, query: str, *, max_results: int = MAX_RESULTS) -> Sequence[SearchResult]:
        text = " ".join(query.split())[:_MAX_QUERY_CHARS]
        if not text:
            raise SearchError("bad_request", "the query is empty")
        wanted = max(1, min(max_results, MAX_RESULTS))
        try:
            response = self._transport.send(
                HttpRequest(
                    "POST",
                    self._config.endpoint,
                    headers={"X-API-KEY": self._api_key, "Content-Type": "application/json"},
                    body=json.dumps({"q": text, "num": wanted}, ensure_ascii=False).encode("utf-8"),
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
            reason = str(payload.get("message") or f"HTTP {response.status}")[:300]
            if response.status == 402 or (
                response.status in (400, 403) and "credit" in reason.lower()
            ):
                # "Not enough credits" comes with 400: the account is used up, and
                # every further query gets the same answer.
                raise SearchError("billing", reason)
            if response.status in (401, 403):
                raise SearchError("auth", reason)
            if response.status == 429:
                raise SearchError("rate_limit", reason, retryable=True)
            if response.status >= 500:
                raise SearchError("unavailable", reason, retryable=True)
            raise SearchError("bad_request", reason)
        organic = payload.get("organic")
        if response.truncated or not isinstance(organic, list):
            # Answered with 200: the service has counted this query.
            raise SearchError(
                "malformed", "the response has no result list", retryable=True, charged=True
            )
        results: list[SearchResult] = []
        seen: set[str] = set()
        for index, item in enumerate(organic, start=1):
            result = _result(item, index)
            if result is not None and result.url not in seen:
                seen.add(result.url)
                results.append(result)
        return results[:wanted]


def _result(item: object, index: int) -> SearchResult | None:
    if not isinstance(item, dict):
        return None
    url = item.get("link")
    if not isinstance(url, str) or not url.startswith(("http://", "https://")):
        return None
    position = item.get("position")
    date = item.get("date")
    return SearchResult(
        url=url,
        title=_text(item.get("title")),
        snippet=_text(item.get("snippet")),
        rank=position if isinstance(position, int) and not isinstance(position, bool) else index,
        date=date if isinstance(date, str) and date.strip() else None,
    )


def _text(value: object) -> str:
    return " ".join(value.split()) if isinstance(value, str) else ""


def _json(body: bytes) -> dict[str, Any]:
    try:
        payload = json.loads(body)
    except ValueError:
        return {}
    return payload if isinstance(payload, dict) else {}
