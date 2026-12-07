"""The Brave adapter: what it sends, and what it makes of each kind of response.

``tests/fixtures/brave`` holds what the service answered on 2026-11-26, cut down: a
search with four of its results, the answer to a parameter it refused, and the answer
to a key that is not valid (status 422, not 401). The other responses are written by
hand in the same shape.
"""

from __future__ import annotations

import json
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest

from redflag.interfaces import SearchError, SearchPort, SearchResult
from redflag.net import HttpRequest, HttpResponse, TransportError
from redflag.providers import load_config
from redflag.providers.brave import MAX_RESULTS, BraveSearch
from tests.conftest import FIXTURES
from tests.doubles import response

CONFIG = next(provider for provider in load_config().search if provider.name == "brave")
KEY = "canary-search-key-b7a4e0"
RECORDED = FIXTURES / "brave"


def recorded(name: str, status: int = 200) -> HttpResponse:
    text = (RECORDED / f"{name}.json").read_text(encoding="utf-8")
    return response(text, status=status, content_type="application/json")


def answer(results: Any, **more: Any) -> HttpResponse:
    payload = {"type": "search", "query": {"original": "x"}, "web": {"results": results}}
    payload.update(more)
    return response(json.dumps(payload), content_type="application/json")


class Service:
    """Answers every request to the endpoint with one scripted route, and keeps the requests."""

    def __init__(self, route: Any) -> None:
        self.route = route
        self.requests: list[HttpRequest] = []

    def send(self, request: HttpRequest) -> HttpResponse:
        self.requests.append(request)
        assert request.url.split("?", 1)[0] == CONFIG.endpoint
        if isinstance(self.route, Exception):
            raise self.route
        assert isinstance(self.route, HttpResponse)
        return self.route

    def asked(self) -> list[dict[str, str]]:
        return [
            {name: values[0] for name, values in parse_qs(urlsplit(request.url).query).items()}
            for request in self.requests
        ]


def search(route: Any) -> tuple[BraveSearch, Service]:
    service = Service(route)
    return BraveSearch(KEY, service, CONFIG), service


def failed(route: Any, query: str = "q") -> SearchError:
    engine, _service = search(route)
    with pytest.raises(SearchError) as caught:
        engine.search(query)
    return caught.value


def test_it_is_a_search_port_with_a_price() -> None:
    assert isinstance(search(answer([]))[0], SearchPort)
    assert CONFIG.key == "BRAVE_API_KEY" and CONFIG.usd_per_query == 0.005
    assert CONFIG.endpoint == "https://api.search.brave.com/res/v1/web/search"


def test_the_request() -> None:
    engine, service = search(answer([]))
    engine.search("  industrial  sensors\nmarket growth ", max_results=5)
    (request,) = service.requests
    assert request.method == "GET" and request.body is None
    assert request.headers == {"X-Subscription-Token": KEY, "Accept": "application/json"}
    assert service.asked() == [
        {
            "q": "industrial sensors market growth",
            "count": "5",
            # Plain text in the descriptions, the query as it was written, web pages only.
            "text_decorations": "false",
            "spellcheck": "false",
            "result_filter": "web",
        }
    ]
    assert KEY not in request.url


def test_the_results_of_a_recorded_answer_come_back_in_order_with_their_dates() -> None:
    engine, _service = search(recorded("search-200"))
    found = engine.search("industrial sensors market growth Europe")
    raw = json.loads((RECORDED / "search-200.json").read_text(encoding="utf-8"))["web"]["results"]
    assert len(found) == len(raw) == 4
    assert [result.url for result in found] == [entry["url"] for entry in raw]
    assert [result.rank for result in found] == [1, 2, 3, 4]
    first = found[0]
    assert first.title == " ".join(raw[0]["title"].split())
    assert first.snippet == " ".join(raw[0]["description"].split()) and first.snippet
    assert first.date == raw[0]["page_age"], "the day of the page, which the cutoff is checked by"


def test_a_result_without_the_day_of_its_page_gives_the_age_the_service_states() -> None:
    entries = [
        {"title": "a", "url": "https://site.example/a", "description": "x", "age": "June 9, 2026"},
        {"title": "b", "url": "https://site.example/b", "description": "y"},
    ]
    engine, _service = search(answer(entries))
    assert [result.date for result in engine.search("q")] == ["June 9, 2026", None]


def test_never_more_results_than_asked_for_and_never_more_than_the_service_gives() -> None:
    many = [{"title": f"t{n}", "url": f"https://site.example/{n}"} for n in range(1, 41)]
    engine, service = search(answer(many))
    assert len(engine.search("q", max_results=3)) == 3
    assert len(engine.search("q", max_results=99)) == MAX_RESULTS == 20
    assert len(engine.search("q", max_results=0)) == 1
    assert [asked["count"] for asked in service.asked()] == ["3", "20", "1"]


def test_odd_entries_are_left_out_and_duplicates_count_once() -> None:
    entries = [
        {"title": "no address"},
        "not an object",
        {"title": "mail", "url": "mailto:someone@example.org"},
        {"title": "file", "url": "ftp://files.example/report.pdf"},
        {"title": " first\n one ", "url": "https://site.example/a", "description": 7},
        {"title": "again", "url": "https://site.example/a"},
        {"url": "https://site.example/b", "page_age": "  "},
    ]
    engine, _service = search(answer(entries))
    assert engine.search("q") == [
        SearchResult(url="https://site.example/a", title="first one", snippet="", rank=5),
        SearchResult(url="https://site.example/b", title="", snippet="", rank=7),
    ]


@pytest.mark.parametrize(
    "nothing",
    [
        answer([]),
        response('{"type": "search", "query": {"original": "x"}}', content_type="application/json"),
        response('{"type": "search", "mixed": {}, "web": {}}', content_type="application/json"),
    ],
)
def test_a_search_that_finds_nothing_is_not_an_error(nothing: HttpResponse) -> None:
    engine, _service = search(nothing)
    assert engine.search("q") == []


def test_a_key_that_is_not_valid_is_told_apart_from_a_request_that_is_not() -> None:
    """Both come with status 422. Recorded on 2026-11-26."""
    wrong_key = failed(recorded("search-422-token", status=422))
    assert (wrong_key.kind, wrong_key.retryable) == ("auth", False)
    assert wrong_key.detail == "The provided subscription token is invalid."
    refused = failed(recorded("search-422-validation", status=422))
    assert (refused.kind, refused.retryable) == ("bad_request", False)
    assert refused.detail == "Unable to validate request parameter(s)"


@pytest.mark.parametrize(
    ("status", "code", "kind", "retryable"),
    [
        (400, "BAD_REQUEST", "bad_request", False),
        (401, "UNAUTHORIZED", "auth", False),
        (403, "FORBIDDEN", "auth", False),
        (404, "NOT_FOUND", "bad_request", False),
        (422, "VALIDATION", "bad_request", False),
        (422, "SUBSCRIPTION_NOT_FOUND", "auth", False),
        (429, "RATE_LIMITED", "rate_limit", True),
        (500, "INTERNAL", "unavailable", True),
        (503, "UNAVAILABLE", "unavailable", True),
    ],
)
def test_each_error_is_classified(status: int, code: str, kind: str, retryable: bool) -> None:
    body = {
        "type": "ErrorResponse",
        "error": {"code": code, "detail": "what it says", "status": status},
    }
    error = failed(response(json.dumps(body), status=status, content_type="application/json"))
    assert (error.kind, error.retryable, error.detail) == (kind, retryable, "what it says")
    assert error.charged is False, "the service counts only what it answered"


def test_an_error_without_a_readable_body_still_has_a_reason() -> None:
    error = failed(response("<html>Bad Gateway</html>", status=502))
    assert (error.kind, error.detail) == ("unavailable", "HTTP 502")
    plain = failed(response('{"error": "nope"}', status=400, content_type="application/json"))
    assert (plain.kind, plain.detail) == ("bad_request", "HTTP 400")


@pytest.mark.parametrize(
    "broken",
    [
        response("not json", content_type="application/json"),
        response('{"credits": 1}', content_type="application/json"),
        response('{"type": "search", "web": {"results": "none"}}', content_type="application/json"),
        response('{"type": "search", "web": "none"}', content_type="application/json"),
        response(
            '{"type": "search", "web": {"results": []}}',
            content_type="application/json",
            truncated=True,
        ),
    ],
)
def test_a_response_without_a_result_list_can_be_tried_again(broken: HttpResponse) -> None:
    error = failed(broken)
    assert (error.kind, error.retryable) == ("malformed", True)
    assert error.charged is True, "the service answered the query, so it counted it"


def test_a_query_that_never_arrived_is_not_counted_as_paid() -> None:
    assert failed(TransportError("connect", "nobody there")).charged is False


@pytest.mark.parametrize(
    ("transport_kind", "kind", "retryable"),
    [("timeout", "timeout", True), ("connect", "transport", True), ("tls", "transport", False)],
)
def test_a_failure_of_the_connection_is_classified(
    transport_kind: str, kind: str, retryable: bool
) -> None:
    error = failed(TransportError(transport_kind, "what happened"))
    assert (error.kind, error.retryable) == (kind, retryable)


def test_an_empty_query_is_not_sent() -> None:
    engine, service = search(answer([]))
    with pytest.raises(SearchError) as caught:
        engine.search(" \n ")
    assert caught.value.kind == "bad_request"
    assert service.requests == []


def test_a_very_long_query_is_cut_to_what_the_service_takes() -> None:
    engine, service = search(answer([]))
    engine.search("word " * 500)
    engine.search("x" * 900)
    first, second = (asked["q"] for asked in service.asked())
    assert len(first.split()) == 50 and len(first) <= 400
    assert len(second) == 400


def test_the_key_appears_in_no_error() -> None:
    for error in (
        failed(recorded("search-422-token", status=422)),
        failed(TransportError("connect", "nobody there")),
    ):
        assert KEY not in str(error) and KEY not in repr(error)
