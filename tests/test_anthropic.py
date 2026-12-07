"""The Anthropic client: what it sends, and what it makes of each kind of response.

The responses here are written by hand in the shape the API reference documents. They
are not recordings: no key was available on 2026-11-26. The first live call checks them.
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from redflag.models import Completion, ModelRequest, ProviderError, Usage
from redflag.net import HttpRequest, HttpResponse, TransportError
from redflag.providers import load_config
from redflag.providers.anthropic import FALLBACK_BETA, AnthropicProvider
from tests.doubles import FakeTransport, response

CONFIG = load_config().models[0]
URL = CONFIG.endpoint
KEY = "canary-model-key-51c0de"  # not shaped like a real key: the secret scan stays quiet
SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["answer"],
    "properties": {"answer": {"type": "string"}},
}


def message(**changes: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "id": "msg_01",
        "type": "message",
        "role": "assistant",
        "model": "claude-opus-5-5",
        "content": [
            {"type": "thinking", "thinking": "", "signature": "abc"},
            {"type": "text", "text": '{"answer": "yes"}'},
        ],
        "stop_reason": "end_turn",
        "usage": {
            "input_tokens": 1200,
            "output_tokens": 340,
            "cache_creation_input_tokens": 0,
            "cache_read_input_tokens": 0,
        },
    }
    payload.update(changes)
    return payload


def ok(**changes: Any) -> HttpResponse:
    return response(
        json.dumps(message(**changes)), content_type="application/json", request_id="req_011"
    )


def failure(status: int, kind: str, text: str, **headers: str) -> HttpResponse:
    body = {"type": "error", "error": {"type": kind, "message": text}, "request_id": "req_x"}
    return response(json.dumps(body), status=status, content_type="application/json", **headers)


def call(
    client: AnthropicProvider,
    role: str = "analyst",
    system: str = "s",
    user: str = "u",
    timeout_s: float = 10.0,
) -> Completion:
    request = ModelRequest(role, "test", system, "not sent", SCHEMA)  # type: ignore[arg-type]
    return client.complete(request, user, timeout_s)


def provider(route: Any) -> tuple[AnthropicProvider, FakeTransport]:
    transport = FakeTransport({URL: route})
    return AnthropicProvider(KEY, transport, CONFIG), transport


def sent(transport: FakeTransport, index: int = -1) -> tuple[HttpRequest, dict[str, Any]]:
    request = transport.requests[index]
    assert request.body is not None
    return request, json.loads(request.body)


def test_the_request_follows_the_documented_shape() -> None:
    client, transport = provider(ok())
    call(client, "analyst", "You judge.", "Claim: ...", 42.0)
    request, body = sent(transport)
    assert (request.method, request.url, request.timeout_s) == ("POST", URL, 42.0)
    assert request.headers["x-api-key"] == KEY
    assert request.headers["anthropic-version"] == "2026-10-21"
    assert request.headers["Content-Type"] == "application/json"
    assert body["model"] == "claude-opus-5-5"
    assert body["system"] == [
        {"type": "text", "text": "You judge.", "cache_control": {"type": "ephemeral"}}
    ], "the instructions are marked for the provider's cache (F-163)"
    assert body["messages"] == [{"role": "user", "content": "Claim: ..."}]
    assert body["max_tokens"] == CONFIG.roles["analyst"].max_tokens
    assert body["output_config"] == {
        "effort": "medium",
        "format": {"type": "json_schema", "schema": SCHEMA},
    }


def test_nothing_is_sent_that_the_current_api_version_rejects() -> None:
    client, transport = provider(ok())
    call(client, "reader", "s", "u", 10)
    _request, body = sent(transport)
    for removed in ("temperature", "top_p", "top_k", "thinking", "tool_choice", "output_format"):
        assert removed not in body
    assert body["messages"][-1]["role"] == "user", "no prefilled assistant turn"


def test_each_role_sends_its_own_model_and_effort() -> None:
    client, transport = provider(ok())
    call(client, "reader", "s", "u", 10)
    _request, body = sent(transport)
    assert body["model"] == "claude-haiku-5-5"
    assert body["output_config"]["effort"] == "low"
    assert client.spec("reader").model == "claude-haiku-5-5"
    assert client.spec("analyst").usd_per_mtok_out == 20.0


def test_the_refusal_fallback_is_asked_for_only_where_the_file_says_so() -> None:
    client, transport = provider(ok())
    call(client, "analyst", "s", "u", 10)
    request, body = sent(transport)
    assert body["fallbacks"] == "default"
    assert request.headers["anthropic-beta"] == FALLBACK_BETA
    call(client, "reader", "s", "u", 10)
    request, body = sent(transport)
    assert "fallbacks" not in body
    assert "anthropic-beta" not in request.headers


def test_the_answer_text_and_the_token_counts_come_back() -> None:
    client, _transport = provider(ok())
    completion = call(client, "analyst", "s", "u", 10)
    assert completion.text == '{"answer": "yes"}'
    assert completion.usage == Usage(1200, 340)
    assert completion.model == "claude-opus-5-5"
    assert completion.request_id == "req_011"


def test_cached_input_is_counted_as_input() -> None:
    usage = {
        "input_tokens": 100,
        "output_tokens": 5,
        "cache_creation_input_tokens": 2000,
        "cache_read_input_tokens": 300,
    }
    client, _transport = provider(ok(usage=usage))
    assert call(client, "analyst", "s", "u", 10).usage == Usage(2400, 5, 300, 2000)


def test_the_model_that_answered_is_reported_when_a_fallback_took_over() -> None:
    client, _transport = provider(ok(model="claude-opus-4-8"))
    assert call(client, "analyst", "s", "u", 10).model == "claude-opus-4-8"


def raised(route: Any, role: str = "analyst") -> ProviderError:
    client, _transport = provider(route)
    with pytest.raises(ProviderError) as caught:
        call(client, role)
    return caught.value


def test_a_refusal_is_an_error_that_is_not_tried_again_but_is_billed() -> None:
    error = raised(
        ok(stop_reason="refusal", stop_details={"type": "refusal", "category": "cyber"}, content=[])
    )
    assert (error.kind, error.retryable) == ("refusal", False)
    assert "cyber" in error.detail
    assert error.usage == Usage(1200, 340)


def test_an_answer_cut_off_at_the_token_limit_is_not_used() -> None:
    error = raised(ok(stop_reason="max_tokens"))
    assert (error.kind, error.retryable) == ("truncated", False)
    assert error.usage == Usage(1200, 340)


@pytest.mark.parametrize(
    "broken",
    [
        response("<html>gateway error</html>", content_type="text/html"),
        response("", content_type="application/json"),
        response('{"content": [{"type": "text", "text": "x"}', content_type="application/json"),
        response(json.dumps(message(content=[])), content_type="application/json"),
        response(
            json.dumps(message(content=[{"type": "thinking", "thinking": ""}])),
            content_type="application/json",
        ),
        response(json.dumps(message()), content_type="application/json", truncated=True),
        response("[1, 2, 3]", content_type="application/json"),
    ],
)
def test_a_response_that_is_not_what_the_api_promises_can_be_tried_again(
    broken: HttpResponse,
) -> None:
    error = raised(broken)
    assert (error.kind, error.retryable) == ("malformed", True)


@pytest.mark.parametrize(
    ("status", "api_type", "kind", "retryable"),
    [
        (400, "invalid_request_error", "bad_request", False),
        (401, "authentication_error", "auth", False),
        (402, "billing_error", "billing", False),
        (403, "permission_error", "auth", False),
        (404, "not_found_error", "not_found", False),
        (408, "timeout_error", "timeout", True),
        (409, "conflict", "conflict", True),
        (413, "request_too_large", "too_large", False),
        (429, "rate_limit_error", "rate_limit", True),
        (500, "api_error", "overloaded", True),
        (529, "overloaded_error", "overloaded", True),
    ],
)
def test_each_error_status_is_classified(
    status: int, api_type: str, kind: str, retryable: bool
) -> None:
    error = raised(failure(status, api_type, "the reason given by the API"))
    assert (error.kind, error.retryable) == (kind, retryable)
    assert error.detail == "the reason given by the API"


def test_the_pause_the_api_asks_for_is_passed_on() -> None:
    assert (
        raised(failure(429, "rate_limit_error", "slow down", retry_after="12")).retry_after_s
        == 12.0
    )
    assert raised(failure(429, "rate_limit_error", "slow down")).retry_after_s is None
    assert (
        raised(failure(429, "rate_limit_error", "slow down", retry_after="soon")).retry_after_s
        is None
    )
    assert (
        raised(failure(429, "rate_limit_error", "slow down", retry_after="86400")).retry_after_s
        is None
    )


def test_the_monthly_spend_limit_is_not_tried_again() -> None:
    body = {
        "type": "error",
        "error": {
            "type": "rate_limit_error",
            "message": "spend limit reached",
            "details": {"error_code": "enforced_spend_limit_reached"},
        },
    }
    error = raised(response(json.dumps(body), status=429, content_type="application/json"))
    assert (error.kind, error.retryable) == ("spend_limit", False)


def test_the_api_can_say_itself_whether_to_try_again() -> None:
    assert raised(failure(500, "api_error", "no", x_should_retry="false")).retryable is False
    assert (
        raised(failure(400, "invalid_request_error", "odd", x_should_retry="true")).retryable
        is True
    )


def test_an_error_without_a_readable_body_still_has_a_reason() -> None:
    error = raised(response("Bad Gateway", status=502, content_type="text/plain"))
    assert (error.kind, error.retryable, error.detail) == ("overloaded", True, "HTTP 502")


@pytest.mark.parametrize(
    ("transport_kind", "kind", "retryable"),
    [
        ("timeout", "timeout", True),
        ("connect", "transport", True),
        ("dns", "transport", True),
        ("protocol", "transport", True),
        ("tls", "transport", False),
        ("unsafe", "transport", False),
    ],
)
def test_a_failure_of_the_connection_is_classified(
    transport_kind: str, kind: str, retryable: bool
) -> None:
    error = raised(TransportError(transport_kind, "what happened"))
    assert (error.kind, error.retryable) == (kind, retryable)


def test_a_key_that_may_not_use_the_fallback_goes_on_without_it() -> None:
    answers = iter(
        [
            failure(
                400,
                "invalid_request_error",
                "Unexpected value(s) `x` for the `anthropic-beta` header.",
            ),
            ok(),
            ok(),
        ]
    )
    client, transport = provider(lambda _request: next(answers))
    with pytest.raises(ProviderError) as caught:
        call(client, "analyst", "s", "u", 10)
    assert caught.value.retryable is True
    assert caught.value.retry_after_s == 0.0
    for _ in range(2):
        call(client, "analyst", "s", "u", 10)
        request, body = sent(transport)
        assert "fallbacks" not in body
        assert "anthropic-beta" not in request.headers


def test_another_bad_request_does_not_switch_the_fallback_off() -> None:
    answers = iter([failure(400, "invalid_request_error", "max_tokens: too large"), ok()])
    client, transport = provider(lambda _request: next(answers))
    with pytest.raises(ProviderError) as caught:
        call(client, "analyst", "s", "u", 10)
    assert caught.value.retryable is False
    call(client, "analyst", "s", "u", 10)
    _request, body = sent(transport)
    assert body["fallbacks"] == "default"


def test_the_key_appears_in_no_error_and_in_no_description_of_the_request() -> None:
    client, transport = provider(failure(401, "authentication_error", "invalid x-api-key"))
    with pytest.raises(ProviderError) as caught:
        call(client, "analyst", "s", "u", 10)
    assert KEY not in str(caught.value)
    assert KEY not in repr(caught.value)
    assert KEY not in repr(transport.requests[0])
    assert KEY not in str(transport.requests[0])
    assert KEY not in repr(client.__dict__.get("_config"))


def test_a_request_with_an_effort_of_its_own_is_sent_with_it() -> None:
    client, transport = provider(ok())
    asked = ModelRequest("analyst", "judge:S1:1", "s", "not sent", SCHEMA, effort="high")  # type: ignore[arg-type]
    client.complete(asked, "u", 10.0)
    assert sent(transport)[1]["output_config"]["effort"] == "high"
    call(client)
    assert sent(transport)[1]["output_config"]["effort"] == CONFIG.roles["analyst"].effort
