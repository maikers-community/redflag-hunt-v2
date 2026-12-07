"""Stand-in fetch helper (assumption U7: static HTML and PDF text, no script rendering).

A URL goes in, the text of the page comes out. The text it returns is the canonical
text of the page: quotes are cut from it and validated against it (brief 6.3).

The helper never raises. A page that cannot be read comes back with ``ok=False`` and a
reason, because a failed fetch degrades one sentence and must not fail a run. Redirects
are followed hop by hop, and every hop passes the checks of ``redflag.net`` (http and
https only, public addresses only).

It asks politely (brief 6.4): it names itself as an automated client, pauses between
two requests to the same host, and makes no attempt to get past a login or a paywall.
"""

from __future__ import annotations

import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from urllib.parse import urldefrag, urljoin

from kit_shim.extract import (
    ExtractionError,
    decode,
    html_to_text,
    plain_to_text,
    read_pdf_apart,
)
from redflag import pubdate
from redflag.interfaces import FetchedPage
from redflag.net import (
    HttpRequest,
    HttpResponse,
    HttpTransport,
    Transport,
    TransportError,
    parse_http_url,
)

#: Says what the client is and names nobody: no project, no person, no address.
USER_AGENT = "Mozilla/5.0 (compatible; evidence-check/0.1; automated research client)"

_HEADERS = {"User-Agent": USER_AGENT, "Accept": "*/*"}
_REDIRECTS = frozenset({301, 302, 303, 307, 308})
_HTML_TYPES = frozenset({"text/html", "application/xhtml+xml"})
_PLAIN_TYPES = frozenset({"text/plain", "text/markdown"})
_UNLABELLED = frozenset({"", "application/octet-stream", "binary/octet-stream"})
_LOOKS_LIKE_HTML = re.compile(rb"<(?:!doctype\s+html|html|head|body)\b", re.IGNORECASE)
_CHARSET = re.compile(r"""charset\s*=\s*["']?([A-Za-z0-9_.:-]+)""", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class FetchLimits:
    #: Seconds for one page, redirects included.
    timeout_s: float = 20.0
    #: What is downloaded at most. A PDF report can be large.
    max_bytes: int = 25_000_000
    #: What is read of an HTML or plain-text page.
    max_html_bytes: int = 5_000_000
    #: The longest text a page may have; it is cut at the end of a line.
    max_text_chars: int = 1_500_000
    max_redirects: int = 5
    #: Seconds between two requests to the same host.
    host_interval_s: float = 1.0


class ShimFetch:
    """Fetches a public page or PDF and extracts its text. Safe to share between threads."""

    def __init__(
        self,
        transport: Transport | None = None,
        *,
        limits: FetchLimits | None = None,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], object] = time.sleep,
        today: Callable[[], date] = lambda: datetime.now(UTC).date(),
    ) -> None:
        self._today = today
        self._transport: Transport = HttpTransport() if transport is None else transport
        self._limits = FetchLimits() if limits is None else limits
        self._clock = clock
        self._throttle = _HostThrottle(self._limits.host_interval_s, clock, sleep)

    def fetch(self, url: str) -> FetchedPage:
        try:
            return self._fetch(url)
        except Exception as exc:  # noqa: BLE001 - a page that cannot be read must not break a run
            return _failure(url, url, f"{type(exc).__name__}: {exc}")

    def _fetch(self, url: str) -> FetchedPage:
        deadline = self._clock() + self._limits.timeout_s
        current = urldefrag(url).url
        visited = {current}
        for _hop in range(self._limits.max_redirects + 1):
            try:
                host = parse_http_url(current).host
                self._throttle.wait(host)
                remaining = deadline - self._clock()
                if remaining <= 0:
                    raise TransportError(
                        "timeout", f"the page took longer than {self._limits.timeout_s:g} seconds"
                    )
                response = self._transport.send(
                    HttpRequest(
                        "GET",
                        current,
                        headers=_HEADERS,
                        timeout_s=remaining,
                        max_bytes=self._limits.max_bytes,
                    )
                )
            except TransportError as exc:
                return _failure(url, current, str(exc))
            if response.status not in _REDIRECTS:
                return self._page(url, current, response)
            location = response.header("location")
            if not location:
                return _failure(
                    url, current, f"HTTP {response.status} without a destination", response.status
                )
            current = urldefrag(urljoin(current, location)).url
            if current in visited:
                return _failure(url, current, "redirect loop", response.status)
            visited.add(current)
        return _failure(url, current, "too many redirects")

    def _page(self, url: str, final_url: str, response: HttpResponse) -> FetchedPage:
        declared = response.header("content-type")
        content_type = declared.split(";", 1)[0].strip().lower()
        if response.status != 200:
            return _failure(
                url, final_url, f"HTTP {response.status}", response.status, content_type
            )
        found = _CHARSET.search(declared)
        charset = found.group(1) if found else None
        body = response.body
        published = None
        if content_type == "application/pdf" or b"%PDF-" in body[:1024]:
            content_type = "application/pdf"
            if response.truncated:
                # Cut at the limit, or the server stopped before the end: either way
                # half a PDF is no PDF.
                over = len(body) >= self._limits.max_bytes
                reason = (
                    f"the PDF is larger than {self._limits.max_bytes} bytes"
                    if over
                    else "the PDF did not arrive whole"
                )
                return _failure(url, final_url, reason, 200, content_type)
            try:
                # In a process of its own: a PDF that hangs the library cannot hold a
                # worker of the run.
                text, created = read_pdf_apart(body)
            except ExtractionError as exc:
                return _failure(url, final_url, str(exc), 200, content_type)
            published = pubdate.from_pdf(created)
            if published is not None and published >= self._today() - timedelta(days=1):
                # Made when it was asked for (a register's or a regulator's print of a
                # page): the file is of today, and that says nothing of its content.
                published = None
        elif content_type in _HTML_TYPES or (
            content_type in _UNLABELLED and _LOOKS_LIKE_HTML.search(body[:2048])
        ):
            content_type = content_type if content_type in _HTML_TYPES else "text/html"
            text = html_to_text(body[: self._limits.max_html_bytes], charset=charset)
            # The day of publication stands in the markup, which the text does not keep.
            published = pubdate.from_html(decode(body[: self._limits.max_html_bytes], charset))
        elif content_type in _PLAIN_TYPES:
            text = plain_to_text(body[: self._limits.max_html_bytes], charset=charset)
        else:
            shown = content_type or "no content type"
            return _failure(url, final_url, f"not a text document ({shown})", 200, content_type)
        text = _cut_at_a_line(text, self._limits.max_text_chars)
        if not text:
            return _failure(
                url, final_url, "the page has no text (it may need scripts)", 200, content_type
            )
        return FetchedPage(
            url=url,
            final_url=final_url,
            ok=True,
            text=text,
            status=200,
            content_type=content_type,
            published=published.isoformat() if published else None,
        )


class _HostThrottle:
    """Hands out one slot per host every ``interval_s`` seconds."""

    def __init__(
        self, interval_s: float, clock: Callable[[], float], sleep: Callable[[float], object]
    ) -> None:
        self._interval_s = interval_s
        self._clock = clock
        self._sleep = sleep
        self._next_slot: dict[str, float] = {}
        self._lock = threading.Lock()

    def wait(self, host: str) -> None:
        with self._lock:
            now = self._clock()
            slot = max(now, self._next_slot.get(host, now))
            self._next_slot[host] = slot + self._interval_s
        if slot > now:
            self._sleep(slot - now)


def _cut_at_a_line(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    cut = text.rfind("\n", 0, limit + 1)
    return text[:cut] if cut > 0 else text[:limit]


def _failure(
    url: str,
    final_url: str,
    error: str,
    status: int | None = None,
    content_type: str | None = None,
) -> FetchedPage:
    return FetchedPage(
        url=url,
        final_url=final_url,
        ok=False,
        text="",
        status=status,
        content_type=content_type or None,
        error=error,
    )
