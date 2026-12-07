"""Test doubles for everything a run would otherwise reach over the network."""

from __future__ import annotations

import json
import threading
from collections.abc import Callable, Mapping, Sequence

from redflag.interfaces import FetchedPage, SearchResult
from redflag.models import Completion, ModelRequest, ModelSpec, ProviderError, Role, Usage
from redflag.net import HttpRequest, HttpResponse, TransportError

type Route = HttpResponse | Exception | Callable[[HttpRequest], HttpResponse]


def response(
    body: bytes | str = b"",
    *,
    status: int = 200,
    content_type: str | None = "text/html; charset=utf-8",
    truncated: bool = False,
    **headers: str,
) -> HttpResponse:
    """An ``HttpResponse`` as the transport would build it (header names in lower case)."""
    lowered = {name.lower().replace("_", "-"): value for name, value in headers.items()}
    if content_type is not None:
        lowered["content-type"] = content_type
    data = body.encode("utf-8") if isinstance(body, str) else body
    return HttpResponse(status, lowered, data, truncated)


class FakeTransport:
    """Answers each URL with what the test scripted for it, and remembers what was asked.

    A URL without a route is an error, so that no test reaches the network by accident.
    """

    def __init__(self, routes: Mapping[str, Route] | None = None) -> None:
        self.routes: dict[str, Route] = dict(routes or {})
        self.requests: list[HttpRequest] = []
        self._lock = threading.Lock()

    def send(self, request: HttpRequest) -> HttpResponse:
        with self._lock:
            self.requests.append(request)
            route = self.routes.get(request.url)
        if route is None:
            raise TransportError("connect", f"no route was scripted for {request.url}")
        if isinstance(route, Exception):
            raise route
        if isinstance(route, HttpResponse):
            return route
        return route(request)

    def urls(self) -> list[str]:
        with self._lock:
            return [request.url for request in self.requests]


def make_pdf(pages: list[list[str]]) -> bytes:
    """A small, valid PDF with the given lines of text on each page.

    Text is set in Helvetica with the Windows-1252 encoding, so umlauts work.
    """
    objects: list[bytes] = []

    def add(body: bytes) -> int:
        objects.append(body)
        return len(objects)

    catalog = add(b"")  # filled in below, once the page tree exists
    tree = add(b"")
    font = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
    kids: list[int] = []
    for lines in pages:
        text = b" T* ".join(b"(" + _pdf_string(line) + b") Tj" for line in lines)
        stream = b"BT /F1 11 Tf 72 720 Td 14 TL " + text + b" ET"
        content = add(
            b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream"
        )
        kids.append(
            add(
                b"<< /Type /Page /Parent "
                + str(tree).encode()
                + b" 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 "
                + str(font).encode()
                + b" 0 R >> >> /Contents "
                + str(content).encode()
                + b" 0 R >>"
            )
        )
    objects[catalog - 1] = b"<< /Type /Catalog /Pages " + str(tree).encode() + b" 0 R >>"
    objects[tree - 1] = (
        b"<< /Type /Pages /Kids ["
        + b" ".join(str(kid).encode() + b" 0 R" for kid in kids)
        + b"] /Count "
        + str(len(kids)).encode()
        + b" >>"
    )

    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets: list[int] = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += str(number).encode() + b" 0 obj\n" + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 " + str(len(objects) + 1).encode() + b"\n0000000000 65535 f \n"
    for offset in offsets:
        out += f"{offset:010d} 00000 n \n".encode()
    out += (
        b"trailer\n<< /Size "
        + str(len(objects) + 1).encode()
        + b" /Root "
        + str(catalog).encode()
        + b" 0 R >>\nstartxref\n"
        + str(xref).encode()
        + b"\n%%EOF\n"
    )
    return bytes(out)


def _pdf_string(text: str) -> bytes:
    raw = text.encode("cp1252")
    return raw.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")


# --- Doubles for the stages of the pipeline ---------------------------------------------------


class ManualClock:
    """A clock for ``RunClock`` that only moves when a test moves it."""

    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class LabelProvider:
    """A model provider that answers by the label of the step, like a recording."""

    name = "fake"

    def __init__(self, answers: Mapping[str, object]) -> None:
        """An answer is the data to return, an exception to raise, or a function of the
        request that returns the data."""
        self.answers = dict(answers)
        self.asked: list[ModelRequest] = []
        self._lock = threading.Lock()

    def spec(self, role: Role) -> ModelSpec:
        return ModelSpec(f"fake-{role}", 1.0, 2.0)

    def complete(self, request: ModelRequest, user: str, timeout_s: float) -> Completion:
        with self._lock:
            self.asked.append(request)
        answer = self.answers.get(request.label)
        if answer is None:
            raise ProviderError("fake", f"no answer scripted for {request.label!r}")
        if isinstance(answer, Exception):
            raise answer
        if callable(answer):
            answer = answer(request)
        return Completion(json.dumps(answer), Usage(100, 10), f"fake-{request.role}")

    def labels(self) -> list[str]:
        with self._lock:
            return [request.label for request in self.asked]


class ListSearch:
    """A search that returns what the test scripted for each query."""

    def __init__(self, results: Mapping[str, object]) -> None:
        """A value is a list of URLs, or an exception (or a list of them) to raise."""
        self.results = dict(results)
        self.queries: list[str] = []
        #: How many results each search was asked for.
        self.asked_for: list[int] = []
        #: The snippet a result shows, by address. Without one it is empty.
        self.snippets: dict[str, str] = {}
        self._lock = threading.Lock()

    def search(self, query: str, *, max_results: int = 10) -> Sequence[SearchResult]:
        with self._lock:
            self.queries.append(query)
            self.asked_for.append(max_results)
            scripted = self.results.get(query, [])
            if isinstance(scripted, list) and scripted and isinstance(scripted[0], Exception):
                scripted = scripted.pop(0)
        if isinstance(scripted, Exception):
            raise scripted
        assert isinstance(scripted, list)
        return [
            SearchResult(url, f"title {n}", self.snippets.get(url, ""), n)
            for n, url in enumerate(scripted, start=1)
        ]


class MapFetch:
    """A fetch helper that returns the text the test gives for each address."""

    def __init__(self, pages: Mapping[str, str | Exception]) -> None:
        self.pages = dict(pages)
        #: Where an address redirects to, if anywhere.
        self.redirects: dict[str, str] = {}
        self.fetched: list[str] = []
        self._lock = threading.Lock()

    def fetch(self, url: str) -> FetchedPage:
        with self._lock:
            self.fetched.append(url)
        page = self.pages.get(url)
        if isinstance(page, Exception):
            raise page
        if page is None:
            return FetchedPage(url, url, ok=False, text="", status=404, error="HTTP 404")
        final_url = self.redirects.get(url, url)
        return FetchedPage(url, final_url, ok=True, text=page, status=200, content_type="text/html")
