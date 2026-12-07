"""The schemas a model is asked to answer in, against what a provider accepts.

A run constrains every model answer with a JSON schema (structured output). The
provider compiles the schema and refuses a request whose schema uses what it does not
support, which a run would only learn from its first live call. The limits checked here
are the documented ones of the Anthropic API as read on 2026-11-27: every object closes
with ``additionalProperties: false``; no numerical, string-length or array-length
constraints; no recursion; the basic types, ``enum``, ``const``, ``anyOf``, ``allOf``.

No request is sent here. That the service accepts these schemas is shown by a live run.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest

from redflag import claims, judge, profile, research

SCHEMAS: dict[str, dict[str, object]] = {
    "claims": claims.SCHEMA,
    "profile": profile.SCHEMA,
    "passage": research.PASSAGE_SCHEMA,
    "judge": judge.SCHEMA,
}
ALLOWED = {
    "type", "properties", "required", "additionalProperties", "items", "enum", "const",
    "anyOf", "allOf", "format", "description",
}  # fmt: skip
TYPES = {"object", "array", "string", "integer", "number", "boolean", "null"}


def nodes(schema: object, path: str = "$") -> Iterator[tuple[str, dict[str, Any]]]:
    """Every schema inside ``schema``, with where it stands."""
    if not isinstance(schema, dict):
        return
    yield path, schema
    for name, inner in (schema.get("properties") or {}).items():
        yield from nodes(inner, f"{path}.{name}")
    yield from nodes(schema.get("items"), f"{path}[]")
    for keyword in ("anyOf", "allOf"):
        for index, inner in enumerate(schema.get(keyword) or []):
            yield from nodes(inner, f"{path}.{keyword}[{index}]")


@pytest.mark.parametrize("name", list(SCHEMAS))
def test_a_schema_uses_only_what_structured_output_supports(name: str) -> None:
    seen = 0
    for path, node in nodes(SCHEMAS[name]):
        seen += 1
        assert set(node) <= ALLOWED, f"{name} {path}: {sorted(set(node) - ALLOWED)}"
        kind = node.get("type")
        assert kind is None or kind in TYPES, f"{name} {path}: type {kind!r}"
        assert kind is not None or "enum" in node or "const" in node or "anyOf" in node, (
            f"{name} {path}: neither a type nor a list of values"
        )
        if kind == "object":
            assert node.get("additionalProperties") is False, f"{name} {path}: an open object"
            properties = node.get("properties")
            assert isinstance(properties, dict) and properties, f"{name} {path}: no properties"
            required = node.get("required", [])
            assert set(required) <= set(properties), f"{name} {path}: requires what it lacks"
        if kind == "array":
            assert isinstance(node.get("items"), dict), f"{name} {path}: items of no kind"
        if "enum" in node:
            assert node["enum"] and all(isinstance(value, str) for value in node["enum"])
    assert seen >= 5, "the schema was walked"


def test_the_walk_finds_what_it_is_there_to_find() -> None:
    """The check can fail: an open object, a length and a range are each found."""
    bad: dict[str, object] = {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "open": {"type": "object", "properties": {"x": {"type": "string"}}},
            "long": {"type": "string", "maxLength": 5},
            "listed": {"type": "array", "items": {"type": "integer", "minimum": 1}},
        },
    }
    found = dict(nodes(bad))
    assert set(found) == {"$", "$.open", "$.open.x", "$.long", "$.listed", "$.listed[]"}
    assert "additionalProperties" not in found["$.open"]
    assert not set(found["$.long"]) <= ALLOWED
    assert not set(found["$.listed[]"]) <= ALLOWED


def test_no_schema_asks_for_more_optional_fields_than_it_can_explain() -> None:
    """Every field that is not required is one the code has a default for: counted, so
    that a schema does not grow optional fields unnoticed."""
    optional = {
        name: sum(
            len(set(node.get("properties", {})) - set(node.get("required", [])))
            for _, node in nodes(schema)
            if node.get("type") == "object"
        )
        for name, schema in SCHEMAS.items()
    }
    assert optional == {"claims": 10, "profile": 0, "passage": optional["passage"], "judge": 13}
    assert optional["passage"] <= 2
