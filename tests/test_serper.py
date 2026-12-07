"""The Serper adapter: what it sends, and what it makes of each kind of response.

The responses are written by hand in the shape shown on serper.dev. They are not
recordings: no key was available on 2026-11-26.
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from redflag.interfaces import SearchError, SearchPort, SearchResult
from redflag.net import TransportError
from redflag.providers import load_config
from redflag.providers.serper import SerperSearch
from tests.doubles import FakeTransport, response

CONFIG = load_config().search[0]
URL = CONFIG.endpoint
KEY = "canary-search-key-51c0de"
ORGANIC = [
    {
        "title": "Sensor market grew 11% in 2025",
        "link": "https://analyst.example/sensors-2026",
        "snippet": "The European market for industrial sensors grew by 11 percent ...",
        "date": "Mar 10, 2026",
        "position": 1,
    },
    {
        "title": "Acme Sensors GmbH - annual accounts",
        "link": "https://registry.example/acme/accounts-2025",
        "snippet": "In the financial year 2025 the company employed 140 people ...",
        "position": 2,
    },
]


def results(organic: Any = ORGANIC, **more: Any) -> Any:
    payload = {"searchParameters": {"q": "x", "type": "search"}, "organic": organic, "credits": 1}
    payload.update(more)
    return response(json.dumps(payload), content_type="application/json")


def search(route: Any) -> tuple[SerperSearch, FakeTransport]:
    transport = FakeTransport({URL: route})
    return SerperSearch(KEY, transport, CONFIG), transport


def test_it_is_a_search_port() -> None:
    assert isinstance(search(results())[0], SearchPort)


def test_the_request() -> None:
    engine, transport = search(results())
    engine.search("  industrial  sensors\nmarket growth ", max_results=5)
    (request,) = transport.requests
    assert (request.method, request.url) == ("POST", URL)
    assert request.headers == {"X-API-KEY": KEY, "Content-Type": "application/json"}
    assert request.body is not None
    assert json.loads(request.body) == {"q": "industrial sensors market growth", "num": 5}


def test_results_come_back_in_order_with_their_dates() -> None:
    engine, _transport = search(results())
    assert engine.search("q") == [
        SearchResult(
            url="https://analyst.example/sensors-2026",
            title="Sensor market grew 11% in 2025",
            snippet="The European market for industrial sensors grew by 11 percent ...",
            rank=1,
            date="Mar 10, 2026",
        ),
        SearchResult(
            url="https://registry.example/acme/accounts-2025",
            title="Acme Sensors GmbH - annual accounts",
            snippet="In the financial year 2025 the company employed 140 people ...",
            rank=2,
        ),
    ]


def test_never_more_results_than_asked_for_and_never_more_than_one_credit() -> None:
    many = [
        {"title": f"t{n}", "link": f"https://site.example/{n}", "position": n} for n in range(1, 31)
    ]
    engine, transport = search(results(many))
    assert len(engine.search("q", max_results=3)) == 3
    assert len(engine.search("q", max_results=50)) == 10
    assert [json.loads(r.body or b"{}")["num"] for r in transport.requests] == [3, 10]
    assert len(engine.search("q", max_results=0)) == 1


def test_odd_entries_are_left_out_and_duplicates_count_once() -> None:
    organic = [
        {"title": "no link"},
        "not an object",
        {"title": "mail", "link": "mailto:someone@example.org"},
        {"title": "file", "link": "ftp://files.example/report.pdf"},
        {"title": "first", "link": "https://site.example/a", "position": "one"},
        {"title": "again", "link": "https://site.example/a", "position": 6},
        {"link": "https://site.example/b"},
    ]
    engine, _transport = search(results(organic))
    assert engine.search("q") == [
        SearchResult(url="https://site.example/a", title="first", snippet="", rank=5),
        SearchResult(url="https://site.example/b", title="", snippet="", rank=7),
    ]


def test_a_search_that_finds_nothing_is_not_an_error() -> None:
    engine, _transport = search(results([]))
    assert engine.search("q") == []


def failed(route: Any, query: str = "q") -> SearchError:
    engine, _transport = search(route)
    with pytest.raises(SearchError) as caught:
        engine.search(query)
    return caught.value


def test_an_account_without_credit_is_named_so() -> None:
    """Seen on 2026-11-30: status 400 with the message "Not enough credits"."""
    error = failed(
        response('{"message": "Not enough credits"}', status=400, content_type="application/json")
    )
    assert error.kind == "billing" and not error.retryable and "credits" in error.detail
    paid = failed(response("{}", status=402, content_type="application/json"))
    assert paid.kind == "billing"
    # The word alone does not make it one: a failing service may use it in any message.
    down = failed(
        response('{"message": "credit service down"}', status=503, content_type="application/json")
    )
    assert down.kind == "unavailable" and down.retryable


@pytest.mark.parametrize(
    ("status", "kind", "retryable"),
    [
        (400, "bad_request", False),
        (401, "auth", False),
        (403, "auth", False),
        (429, "rate_limit", True),
        (500, "unavailable", True),
        (503, "unavailable", True),
    ],
)
def test_each_error_status_is_classified(status: int, kind: str, retryable: bool) -> None:
    body = json.dumps({"message": "what the service says", "statusCode": status})
    error = failed(response(body, status=status, content_type="application/json"))
    assert (error.kind, error.retryable, error.detail) == (kind, retryable, "what the service says")


def test_an_error_without_a_readable_body_still_has_a_reason() -> None:
    error = failed(response("<html>Bad Gateway</html>", status=502))
    assert (error.kind, error.detail) == ("unavailable", "HTTP 502")


@pytest.mark.parametrize(
    "broken",
    [
        response("not json", content_type="application/json"),
        response('{"credits": 1}', content_type="application/json"),
        response('{"organic": "none"}', content_type="application/json"),
        response('{"organic": []}', content_type="application/json", truncated=True),
    ],
)
def test_a_response_without_a_result_list_can_be_tried_again(broken: Any) -> None:
    error = failed(broken)
    assert (error.kind, error.retryable) == ("malformed", True)
    assert error.charged is True, "the service answered the query, so it counted it"


@pytest.mark.parametrize("status", [400, 401, 403, 429, 500, 503])
def test_a_query_the_service_turned_down_is_not_counted_as_paid(status: int) -> None:
    error = failed(response("{}", status=status, content_type="application/json"))
    assert error.charged is False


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
    engine, transport = search(results())
    with pytest.raises(SearchError) as caught:
        engine.search(" \n ")
    assert caught.value.kind == "bad_request"
    assert transport.requests == []


def test_a_very_long_query_is_cut() -> None:
    engine, transport = search(results())
    engine.search("word " * 500)
    assert len(json.loads(transport.requests[0].body or b"{}")["q"]) <= 400


def test_the_key_appears_in_no_error() -> None:
    error = failed(
        response('{"message": "Unauthorized."}', status=403, content_type="application/json")
    )
    assert KEY not in str(error) and KEY not in repr(error)
