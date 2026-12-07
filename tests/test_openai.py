"""The OpenAI client: what it sends, and what it makes of each kind of response.

The responses here are written by hand in the shape the documentation shows (read on
2026-12-03). They are not recordings: no key of this provider was available. The first
live call checks them (feature F-123).
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from redflag import claims, judge, profile, research
from redflag.models import Completion, ModelRequest, ProviderError, Usage
from redflag.net import HttpRequest, HttpResponse, TransportError
from redflag.providers import load_config, select
from redflag.providers.openai import OpenAIProvider, strict, without_nulls
from tests.doubles import FakeTransport, response

CONFIG = next(provider for provider in load_config().models if provider.name == "openai")
URL = CONFIG.endpoint
KEY = "canary-second-key-0ddba11"  # not shaped like a real key: the secret scan stays quiet
SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["answer"],
    "properties": {"answer": {"type": "string"}},
}


def answer(**changes: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "id": "resp_01",
        "object": "response",
        "status": "completed",
        "model": "strong-model-2026",
        "output": [
            {"type": "reasoning", "id": "rs_1", "summary": []},
            {
                "type": "message",
                "role": "assistant",
                "content": [{"type": "output_text", "text": '{"answer": "yes"}'}],
            },
        ],
        "usage": {
            "input_tokens": 1200,
            "input_tokens_details": {"cached_tokens": 0},
            "output_tokens": 340,
            "output_tokens_details": {"reasoning_tokens": 300},
            "total_tokens": 1540,
        },
    }
    payload.update(changes)
    return payload


def ok(**changes: Any) -> HttpResponse:
    return response(json.dumps(answer(**changes)), content_type="application/json")


def failure(status: int, code: str, text: str, **headers: str) -> HttpResponse:
    body = {"error": {"message": text, "type": code, "code": code, "param": None}}
    return response(json.dumps(body), status=status, content_type="application/json", **headers)


def call(client: OpenAIProvider, role: str = "analyst", timeout_s: float = 10.0) -> Completion:
    request = ModelRequest(role, "test", "You judge.", "not sent", SCHEMA)  # type: ignore[arg-type]
    return client.complete(request, "Claim: ...", timeout_s)


def provider(route: Any) -> tuple[OpenAIProvider, FakeTransport]:
    transport = FakeTransport({URL: route})
    return OpenAIProvider(KEY, transport, CONFIG), transport


def sent(transport: FakeTransport) -> tuple[HttpRequest, dict[str, Any]]:
    request = transport.requests[-1]
    assert request.body is not None
    return request, json.loads(request.body)


def test_the_request_follows_the_documented_shape() -> None:
    client, transport = provider(ok())
    call(client, "analyst", 42.0)
    request, body = sent(transport)
    assert (request.method, request.url, request.timeout_s) == ("POST", URL, 42.0)
    assert URL == "https://api.openai.com/v1/responses"
    assert request.headers["Authorization"] == f"Bearer {KEY}"
    assert request.headers["Content-Type"] == "application/json"
    analyst = CONFIG.roles["analyst"]
    assert body == {
        "model": analyst.model,
        "max_output_tokens": analyst.max_tokens,
        "input": [
            {"role": "system", "content": "You judge."},
            {"role": "user", "content": "Claim: ..."},
        ],
        "reasoning": {"effort": analyst.effort},
        "text": {
            "format": {"type": "json_schema", "name": "answer", "strict": True, "schema": SCHEMA}
        },
    }
    assert KEY not in json.dumps(body)


def test_each_role_asks_its_own_model() -> None:
    client, transport = provider(ok())
    call(client, "reader")
    assert sent(transport)[1]["model"] == CONFIG.roles["reader"].model
    assert client.spec("reader").model != client.spec("analyst").model
    assert client.name == "openai"


def test_the_answer_its_cost_and_who_gave_it() -> None:
    client, _transport = provider(
        response(json.dumps(answer()), content_type="application/json", x_request_id="req_77")
    )
    completion = call(client)
    assert completion.text == '{"answer": "yes"}'
    assert completion.usage == Usage(1200, 340)
    assert completion.model == "strong-model-2026"
    assert completion.request_id == "req_77"


def test_without_a_request_header_the_identifier_of_the_response_stands_in() -> None:
    client, _transport = provider(ok())
    assert call(client).request_id == "resp_01"


def test_tokens_the_providers_cache_held_are_part_of_the_input_and_counted_apart() -> None:
    usage = {
        "input_tokens": 2400,
        "input_tokens_details": {"cached_tokens": 2000},
        "output_tokens": 5,
    }
    client, _transport = provider(ok(usage=usage))
    counted = call(client).usage
    assert counted == Usage(2400, 5, cache_read_tokens=2000)
    spec = client.spec("analyst")
    plain = spec.cost_usd(Usage(2400, 5))
    assert 0 < spec.cost_usd(counted) < plain


@pytest.mark.parametrize(
    "usage",
    [
        {},
        {"input_tokens": "many"},
        {"input_tokens": 10, "input_tokens_details": {"cached_tokens": 99}},
    ],
)
def test_counts_that_cannot_be_right_are_not_believed(usage: dict[str, Any]) -> None:
    client, _transport = provider(ok(usage=usage))
    counted = call(client).usage
    assert counted.cache_read_tokens <= counted.input_tokens


def test_a_refusal_is_no_answer() -> None:
    refused = [
        {
            "type": "message",
            "role": "assistant",
            "content": [{"type": "refusal", "refusal": "I cannot help with that."}],
        }
    ]
    client, _transport = provider(ok(output=refused))
    with pytest.raises(ProviderError) as caught:
        call(client)
    assert caught.value.kind == "refusal" and not caught.value.retryable
    assert caught.value.usage == Usage(1200, 340), "it was billed all the same"


@pytest.mark.parametrize(
    ("reason", "kind"), [("max_output_tokens", "truncated"), ("content_filter", "refusal")]
)
def test_an_incomplete_response_is_no_answer(reason: str, kind: str) -> None:
    cut = ok(status="incomplete", incomplete_details={"reason": reason}, output=[])
    client, _transport = provider(cut)
    with pytest.raises(ProviderError) as caught:
        call(client)
    assert caught.value.kind == kind and caught.value.usage == Usage(1200, 340)


@pytest.mark.parametrize(
    "broken",
    [
        response("<html>502</html>", content_type="text/html"),
        response("[]", content_type="application/json"),
        response(json.dumps(answer(output=[])), content_type="application/json"),
        response(json.dumps(answer(output="none")), content_type="application/json"),
        response(json.dumps(answer(output=[{"type": "message", "content": [7]}]))),
    ],
)
def test_a_response_without_text_may_be_asked_again(broken: HttpResponse) -> None:
    client, _transport = provider(broken)
    with pytest.raises(ProviderError) as caught:
        call(client)
    assert caught.value.kind == "malformed" and caught.value.retryable


def test_a_response_that_reports_an_error_of_its_own() -> None:
    client, _transport = provider(ok(status="failed", error={"code": "server_error"}, output=[]))
    with pytest.raises(ProviderError) as caught:
        call(client)
    assert caught.value.kind == "error" and "server_error" in caught.value.detail


@pytest.mark.parametrize(
    ("status", "code", "kind", "retryable"),
    [
        (400, "invalid_request_error", "bad_request", False),
        (401, "invalid_api_key", "auth", False),
        (403, "unsupported_country_region_territory", "auth", False),
        (404, "model_not_found", "not_found", False),
        (429, "rate_limit_exceeded", "rate_limit", True),
        (429, "slow_down", "rate_limit", True),
        (429, "insufficient_quota", "billing", False),
        (429, "credit_balance_exhausted", "billing", False),
        (429, "project_spend_limit_exceeded", "billing", False),
        (500, "server_error", "overloaded", True),
        (503, "server_is_overloaded", "overloaded", True),
    ],
)
def test_what_each_refusal_of_the_service_means(
    status: int, code: str, kind: str, retryable: bool
) -> None:
    client, _transport = provider(failure(status, code, f"said about {code}"))
    with pytest.raises(ProviderError) as caught:
        call(client)
    assert (caught.value.kind, caught.value.retryable) == (kind, retryable)
    assert code in caught.value.detail


def test_the_pause_the_service_asks_for_is_passed_on() -> None:
    client, _transport = provider(failure(429, "rate_limit_exceeded", "slow", retry_after="7"))
    with pytest.raises(ProviderError) as caught:
        call(client)
    assert caught.value.retry_after_s == 7.0
    client, _transport = provider(failure(429, "rate_limit_exceeded", "slow", retry_after="soon"))
    with pytest.raises(ProviderError) as caught:
        call(client)
    assert caught.value.retry_after_s is None


def test_an_error_without_a_body_names_its_status() -> None:
    client, _transport = provider(response("", status=502))
    with pytest.raises(ProviderError) as caught:
        call(client)
    assert caught.value.kind == "overloaded" and "502" in caught.value.detail


@pytest.mark.parametrize(
    ("fault", "kind", "retryable"),
    [("timeout", "timeout", True), ("connect", "transport", True), ("tls", "transport", False)],
)
def test_a_failure_of_the_connection(fault: str, kind: str, retryable: bool) -> None:
    client, _transport = provider(TransportError(fault, "no answer"))
    with pytest.raises(ProviderError) as caught:
        call(client)
    assert (caught.value.kind, caught.value.retryable) == (kind, retryable)


def test_the_key_is_in_no_error() -> None:
    client, _transport = provider(failure(401, "invalid_api_key", "Incorrect API key provided"))
    with pytest.raises(ProviderError) as caught:
        call(client)
    assert KEY not in str(caught.value)


# --- What the provider's strict mode asks of a schema ----------------------------------------


def _objects(schema: object) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    if isinstance(schema, dict):
        if schema.get("type") == "object":
            found.append(schema)
        for value in schema.values():
            found.extend(_objects(value))
    elif isinstance(schema, list):
        for value in schema:
            found.extend(_objects(value))
    return found


@pytest.mark.parametrize(
    "schema",
    [claims.SCHEMA, judge.SCHEMA, profile.SCHEMA, research.PASSAGE_SCHEMA],
    ids=["claims", "judge", "profile", "passage"],
)
def test_every_schema_of_the_project_is_sent_in_a_form_the_strict_mode_accepts(
    schema: dict[str, Any],
) -> None:
    """The documentation: the root is an object, every object is closed, every property
    is required, and ``allOf``, ``not``, ``if`` and the like are not supported. Two
    schemas of this project leave properties optional; those are sent as nullable."""
    sent_as = strict(schema)
    assert sent_as["type"] == "object" and "anyOf" not in sent_as
    objects = _objects(sent_as)
    assert objects
    for found in objects:
        assert found.get("additionalProperties") is False
        assert set(found["required"]) == set(found["properties"])
        assert len(found["required"]) == len(set(found["required"]))
    text = json.dumps(sent_as)
    for keyword in ("allOf", '"not"', "dependentRequired", '"if"', "patternProperties"):
        assert keyword not in text
    assert schema == json.loads(json.dumps(schema)), "the project's schema is not touched"


def test_an_optional_property_is_sent_as_required_and_nullable_and_a_null_is_left_out() -> None:
    schema = {
        "type": "object",
        "additionalProperties": False,
        "required": ["stance"],
        "properties": {
            "stance": {"enum": ["supports", "neither"]},
            "term": {"type": "string"},
            "kind": {"enum": ["a", "b"]},
            "parts": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["id"],
                    "properties": {"id": {"type": "integer"}, "note": {"type": "string"}},
                },
            },
        },
    }
    sent_as = strict(schema)
    assert sent_as["required"] == ["stance", "term", "kind", "parts"]
    assert sent_as["properties"]["stance"] == {"enum": ["supports", "neither"]}
    assert sent_as["properties"]["term"] == {"type": ["string", "null"]}
    assert sent_as["properties"]["kind"] == {"anyOf": [{"enum": ["a", "b"]}, {"type": "null"}]}
    inner = sent_as["properties"]["parts"]["items"]
    assert inner["required"] == ["id", "note"]
    assert inner["properties"]["note"] == {"type": ["string", "null"]}
    answered = json.dumps(
        {"stance": "neither", "term": None, "kind": None, "parts": [{"id": 1, "note": None}]}
    )
    assert json.loads(without_nulls(answered, schema)) == {
        "stance": "neither",
        "parts": [{"id": 1}],
    }
    assert without_nulls("no json", schema) == "no json"


def test_a_null_in_an_answer_never_reaches_the_caller_where_the_schema_left_the_field_out() -> None:
    optional = {
        "type": "object",
        "additionalProperties": False,
        "required": ["answer"],
        "properties": {"answer": {"type": "string"}, "doubt": {"type": "string"}},
    }
    said = [
        {
            "type": "message",
            "content": [{"type": "output_text", "text": '{"answer": "yes", "doubt": null}'}],
        }
    ]
    client, transport = provider(ok(output=said))
    request = ModelRequest("analyst", "test", "s", "not sent", optional)  # type: ignore[arg-type]
    completion = client.complete(request, "u", 10.0)
    assert json.loads(completion.text) == {"answer": "yes"}
    assert sent(transport)[1]["text"]["format"]["schema"]["required"] == ["answer", "doubt"]


# --- Which provider a run takes ----------------------------------------------------------------


def test_with_only_the_second_providers_key_the_second_provider_is_chosen() -> None:
    """Feature F-123, the part that needs no key: nothing but the keys decides."""
    config = load_config()
    known = ["ANTHROPIC_API_KEY", "OPENAI_API_KEY", "SERPER_API_KEY", "BRAVE_API_KEY"]
    only_second = select(config, ("OPENAI_API_KEY", "SERPER_API_KEY"), known)
    assert only_second.model is not None and only_second.model.name == "openai"
    both = select(config, ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "SERPER_API_KEY"), known)
    assert both.model is not None and both.model.name == "anthropic", "the order of the file"


def test_a_typed_enum_that_may_be_left_out_has_null_among_its_values() -> None:
    """Review of D8: a type that allows null is not enough where the values are listed."""
    schema = {
        "type": "object",
        "additionalProperties": False,
        "required": [],
        "properties": {"kind": {"type": "string", "enum": ["a", "b"]}},
    }
    assert strict(schema)["properties"]["kind"] == {
        "type": ["string", "null"],
        "enum": ["a", "b", None],
    }
