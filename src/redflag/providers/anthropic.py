"""The Anthropic Messages API, spoken over plain HTTPS (decision D-042).

One call here is one exchange: a request with a system prompt, one user message and the
JSON schema of the answer; back comes the answer text and what it cost in tokens.
Retries, the repair attempt and the accounting are the same for every provider and live
in ``redflag.models``.

Written against the API reference as bundled with Claude Code on 2026-11-26 (API version
2026-10-21): no sampling parameters, thinking left to the model and steered by
``output_config.effort``, the answer constrained by ``output_config.format``.
"""

from __future__ import annotations

import json
from typing import Any

from redflag.models import Completion, ModelRequest, ModelSpec, ProviderError, Role, Usage
from redflag.net import HttpRequest, HttpResponse, Transport, TransportError
from redflag.providers import ModelProviderConfig

FALLBACK_BETA = "server-side-fallback-2026-07-01"
_MAX_RESPONSE_BYTES = 4_000_000
_KIND_BY_STATUS = {
    400: "bad_request",
    401: "auth",
    402: "billing",
    403: "auth",
    404: "not_found",
    408: "timeout",
    409: "conflict",
    413: "too_large",
    429: "rate_limit",
}
_RETRYABLE = frozenset({408, 409, 429})


class AnthropicProvider:
    name = "anthropic"

    def __init__(self, api_key: str, transport: Transport, config: ModelProviderConfig) -> None:
        self._api_key = api_key
        self._transport = transport
        self._config = config
        # Set when the API says that this key may not use the refusal fallback.
        self._fallback_refused = False

    def spec(self, role: Role) -> ModelSpec:
        return self._config.roles[role].spec()

    def complete(self, request: ModelRequest, user: str, timeout_s: float) -> Completion:
        settings = self._config.roles[request.role]
        body: dict[str, Any] = {
            "model": settings.model,
            "max_tokens": settings.max_tokens,
            # The instructions of a role are the same for every call of a run: marked,
            # the provider keeps them for five minutes and bills a read at a fraction
            # (feature F-163). What changes, the message, comes after the mark.
            "system": [{"type": "text", "text": request.system, "cache_control": _KEEP}],
            "messages": [{"role": "user", "content": user}],
            "output_config": {
                "effort": request.effort or settings.effort,
                "format": {"type": "json_schema", "schema": request.schema},
            },
        }
        headers = {
            "Content-Type": "application/json",
            "x-api-key": self._api_key,
            "anthropic-version": self._config.api_version,
        }
        with_fallback = settings.refusal_fallback and not self._fallback_refused
        if with_fallback:
            body["fallbacks"] = "default"
            headers["anthropic-beta"] = FALLBACK_BETA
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
            raise self._failure(response, with_fallback)
        return _completion(response, settings.model)

    def _failure(self, response: HttpResponse, with_fallback: bool) -> ProviderError:
        error = _json(response).get("error")
        error = error if isinstance(error, dict) else {}
        message = str(error.get("message") or f"HTTP {response.status}")[:500]
        kind = _KIND_BY_STATUS.get(
            response.status, "overloaded" if response.status >= 500 else "error"
        )
        retryable = response.status in _RETRYABLE or response.status >= 500
        details = error.get("details")
        if (
            isinstance(details, dict)
            and details.get("error_code") == "enforced_spend_limit_reached"
        ):
            # The monthly limit of the account: waiting a few seconds changes nothing.
            kind, retryable = "spend_limit", False
        hint = response.header("x-should-retry")
        if hint in ("true", "false"):
            retryable = hint == "true"
        if response.status == 400 and with_fallback and "anthropic-beta" in message:
            # This key may not use the refusal fallback. Go on without it.
            self._fallback_refused = True
            return ProviderError(kind, message, retryable=True, retry_after_s=0.0)
        return ProviderError(
            kind, message, retryable=retryable, retry_after_s=_retry_after(response)
        )


_KEEP = {"type": "ephemeral"}


def _completion(response: HttpResponse, asked: str) -> Completion:
    payload = _json(response)
    counts = payload.get("usage")
    counts = counts if isinstance(counts, dict) else {}
    read = _count(counts.get("cache_read_input_tokens"))
    written = _count(counts.get("cache_creation_input_tokens"))
    usage = Usage(
        # The provider counts what its cache read and wrote apart from the rest.
        input_tokens=_count(counts.get("input_tokens")) + read + written,
        output_tokens=_count(counts.get("output_tokens")),
        cache_read_tokens=read,
        cache_write_tokens=written,
    )
    if response.truncated or not payload:
        raise ProviderError("malformed", "the response is not complete JSON", retryable=True)
    stop = payload.get("stop_reason")
    if stop == "refusal":
        details = payload.get("stop_details")
        category = details.get("category") if isinstance(details, dict) else None
        raise ProviderError(
            "refusal", f"the model declined ({category or 'no category'})", usage=usage
        )
    if stop == "max_tokens":
        raise ProviderError("truncated", "the answer was cut off at max_tokens", usage=usage)
    blocks = payload.get("content")
    for block in blocks if isinstance(blocks, list) else []:
        if (
            isinstance(block, dict)
            and block.get("type") == "text"
            and isinstance(block.get("text"), str)
        ):
            return Completion(
                text=block["text"],
                usage=usage,
                model=str(payload.get("model") or asked),
                request_id=response.header("request-id"),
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
