"""The OpenAI Responses API, spoken over plain HTTPS: the second model provider (F-123).

One call here is one exchange, as in ``redflag.providers.anthropic``: the instructions
of a role, one user message and the JSON schema of the answer go out; the answer text
and what it cost in tokens come back. Retries, the repair attempt and the accounting
live in ``redflag.models``.

Written against the documentation at developers.openai.com as read on 2026-12-03
(guides: structured outputs, reasoning, prompt caching, error codes). No key was
available on that day: the responses in ``tests/test_openai.py`` are written by hand in
the documented shape, and the first live call checks them.

What the documentation says and this file relies on:

* ``POST /v1/responses`` with ``model``, ``input`` (messages with a role and content),
  ``reasoning.effort``, ``max_output_tokens`` and ``text.format`` of the type
  ``json_schema`` with ``strict``. A strict schema lists every property as required and
  closes every object; the schemas of this project are written that way for both
  providers.
* The answer is the ``output_text`` part of a ``message`` item of ``output``; a
  ``refusal`` part instead means that the model declined. ``status`` is ``incomplete``
  with ``incomplete_details.reason`` when the answer was cut off.
* ``usage.input_tokens`` counts every input token, ``input_tokens_details.cached_tokens``
  those of them that the provider's cache held (caching is automatic), and
  ``output_tokens`` includes the tokens of the reasoning.
* 429 has several causes, told apart by ``error.code``: a rate (wait and retry) or the
  account's credit or limit (retrying does not help).
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

from redflag.models import Completion, ModelRequest, ModelSpec, ProviderError, Role, Usage
from redflag.net import HttpRequest, HttpResponse, Transport, TransportError
from redflag.providers import ModelProviderConfig

_MAX_RESPONSE_BYTES = 4_000_000
_KIND_BY_STATUS = {
    400: "bad_request",
    401: "auth",
    403: "auth",
    404: "not_found",
    408: "timeout",
    409: "conflict",
    413: "too_large",
    429: "rate_limit",
}
_RETRYABLE = frozenset({408, 409, 429})
#: Codes of a 429 that mean the account, not the rate: "Retrying billing, spend, or quota
#: errors won't restore API access."
_ACCOUNT = frozenset(
    {
        "insufficient_quota",
        "credit_balance_exhausted",
        "organization_spend_limit_exceeded",
        "project_spend_limit_exceeded",
        "api_key_spend_limit_exceeded",
        "organization_usage_limit_exceeded",
    }
)
#: The name a schema is sent under. It says nothing to the model that the schema does not.
_FORMAT_NAME = "answer"


class OpenAIProvider:
    name = "openai"

    def __init__(self, api_key: str, transport: Transport, config: ModelProviderConfig) -> None:
        self._api_key = api_key
        self._transport = transport
        self._config = config

    def spec(self, role: Role) -> ModelSpec:
        return self._config.roles[role].spec()

    def complete(self, request: ModelRequest, user: str, timeout_s: float) -> Completion:
        settings = self._config.roles[request.role]
        body: dict[str, Any] = {
            "model": settings.model,
            "max_output_tokens": settings.max_tokens,
            # The instructions first and unchanged: the provider caches a repeated
            # beginning of a prompt by itself.
            "input": [
                {"role": "system", "content": request.system},
                {"role": "user", "content": user},
            ],
            "reasoning": {"effort": request.effort or settings.effort},
            "text": {
                "format": {
                    "type": "json_schema",
                    "name": _FORMAT_NAME,
                    "strict": True,
                    "schema": strict(request.schema),
                }
            },
        }
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self._api_key}",
        }
        try:
            response = self._transport.send(
                HttpRequest(
                    "POST",
                    self._config.endpoint,
                    headers=headers,
                    body=json.dumps(body, ensure_ascii=False).encode("utf-8"),
                    timeout_s=timeout_s,
                    max_bytes=_MAX_RESPONSE_BYTES,
                )
            )
        except TransportError as exc:
            kind = "timeout" if exc.kind == "timeout" else "transport"
            retryable = exc.kind in ("timeout", "dns", "connect", "protocol")
            raise ProviderError(kind, exc.detail, retryable=retryable) from exc
        if response.status != 200:
            raise _failure(response)
        return _completion(response, settings.model, request.schema)


def strict(schema: object) -> Any:
    """``schema`` in the form the strict mode accepts.

    There every property of an object is required. A property that this project's
    schema leaves optional becomes required and may be null ("to make a field
    effectively optional, use a union with null"). Nothing else changes.
    """
    if isinstance(schema, list):
        return [strict(item) for item in schema]
    if not isinstance(schema, dict):
        return schema
    changed = {key: strict(value) for key, value in schema.items()}
    properties = schema.get("properties")
    if schema.get("type") == "object" and isinstance(properties, dict):
        required = list(schema.get("required", []))
        changed["properties"] = {
            name: strict(inner) if name in required else _nullable(strict(inner))
            for name, inner in properties.items()
        }
        changed["required"] = [*required, *(name for name in properties if name not in required)]
    return changed


def _nullable(schema: Any) -> Any:
    if not isinstance(schema, dict):
        return schema
    if "enum" in schema and "type" not in schema:
        return {"anyOf": [schema, {"type": "null"}]}
    kind = schema.get("type")
    if "enum" in schema:
        # A type that allows null is not enough where the values are listed.
        schema = {**schema, "enum": [*schema["enum"], None]}
    if isinstance(kind, str):
        return {**schema, "type": [kind, "null"]}
    if isinstance(kind, list):
        return {**schema, "type": [*kind, *(["null"] if "null" not in kind else [])]}
    return {"anyOf": [schema, {"type": "null"}]}


def without_nulls(text: str, schema: Mapping[str, Any]) -> str:
    """The answer ``text`` without the nulls that stand for properties left out.

    Only where the project's schema does not require the property; an answer that is
    no JSON is passed on as it is, for the caller to refuse.
    """
    try:
        data = json.loads(text)
    except ValueError:
        return text
    return json.dumps(_pruned(data, schema), ensure_ascii=False)


def _pruned(data: Any, schema: object) -> Any:
    if not isinstance(schema, Mapping):
        return data
    if isinstance(data, list):
        return [_pruned(item, schema.get("items")) for item in data]
    properties = schema.get("properties")
    if not isinstance(data, dict) or not isinstance(properties, Mapping):
        return data
    required = schema.get("required", [])
    return {
        name: _pruned(value, properties.get(name))
        for name, value in data.items()
        if not (value is None and name in properties and name not in required)
    }


def _failure(response: HttpResponse) -> ProviderError:
    error = _json(response).get("error")
    error = error if isinstance(error, dict) else {}
    message = str(error.get("message") or f"HTTP {response.status}")[:500]
    kind = _KIND_BY_STATUS.get(response.status, "overloaded" if response.status >= 500 else "error")
    retryable = response.status in _RETRYABLE or response.status >= 500
    if response.status == 429 and (error.get("code") in _ACCOUNT or error.get("type") in _ACCOUNT):
        kind, retryable = "billing", False
    return ProviderError(kind, message, retryable=retryable, retry_after_s=_retry_after(response))


def _completion(
    response: HttpResponse, asked: str, request_schema: Mapping[str, Any]
) -> Completion:
    payload = _json(response)
    counts = payload.get("usage")
    counts = counts if isinstance(counts, dict) else {}
    details = counts.get("input_tokens_details")
    cached = _count(details.get("cached_tokens")) if isinstance(details, dict) else 0
    total = _count(counts.get("input_tokens"))
    usage = Usage(
        input_tokens=total,
        output_tokens=_count(counts.get("output_tokens")),
        # Never more than there were: a count that says otherwise is not believed.
        cache_read_tokens=min(cached, total),
    )
    if response.truncated or not payload:
        raise ProviderError("malformed", "the response is not complete JSON", retryable=True)
    failed = payload.get("error")
    if isinstance(failed, dict) and failed:
        message = str(failed.get("message") or failed.get("code") or "the response failed")[:500]
        raise ProviderError("error", message, retryable=True, usage=usage)
    if payload.get("status") == "incomplete":
        why = payload.get("incomplete_details")
        reason = why.get("reason") if isinstance(why, dict) else None
        if reason == "content_filter":
            raise ProviderError("refusal", "the answer was withheld (content_filter)", usage=usage)
        raise ProviderError(
            "truncated", f"the answer is incomplete ({reason or 'no reason given'})", usage=usage
        )
    items = payload.get("output")
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict) or item.get("type") != "message":
            continue
        parts = item.get("content")
        for part in parts if isinstance(parts, list) else []:
            if not isinstance(part, dict):
                continue
            if part.get("type") == "refusal":
                said = str(part.get("refusal") or "no reason given")[:200]
                raise ProviderError("refusal", f"the model declined ({said})", usage=usage)
            if part.get("type") == "output_text" and isinstance(part.get("text"), str):
                return Completion(
                    text=without_nulls(part["text"], request_schema),
                    usage=usage,
                    model=str(payload.get("model") or asked),
                    request_id=response.header("x-request-id") or str(payload.get("id") or ""),
                )
    raise ProviderError("malformed", "the response has no text", retryable=True, usage=usage)


def _json(response: HttpResponse) -> dict[str, Any]:
    try:
        payload = json.loads(response.body)
    except ValueError:
        return {}
    return payload if isinstance(payload, dict) else {}


def _count(value: object) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else 0


def _retry_after(response: HttpResponse) -> float | None:
    try:
        seconds = float(response.header("retry-after"))
    except ValueError:
        return None
    return seconds if 0 <= seconds <= 600 else None
