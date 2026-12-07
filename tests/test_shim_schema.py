"""The stand-in output schema (assumption U3) accepts what we mean and rejects the rest."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator

from kit_shim.schema import SCHEMA_PATH, ShimSchema

VALID: dict[str, Any] = {
    "schema_version": "shim-0",
    "story_id": "t",
    "entries": [
        {
            "sentence_id": "S1",
            "claim": "The market grows by 25% a year.",
            "judgement": "contradicted",
            "evidence": {
                "url": "https://example.org/report",
                "quote": "the market grew by 11% in 2025",
            },
        },
        {"sentence_id": "S2", "claim": "c", "judgement": "not_verifiable", "evidence": None},
    ],
    "verdict": {"decision": "no", "findings": ["S1: claimed 25%, found 11%"]},
}


def mutated(path: list[str | int], value: object = None, *, delete: bool = False) -> dict[str, Any]:
    document = copy.deepcopy(VALID)
    node: Any = document
    for key in path[:-1]:
        node = node[key]
    if delete:
        del node[path[-1]]
    else:
        node[path[-1]] = value
    return document


def test_the_schema_file_is_itself_a_valid_schema() -> None:
    Draft202012Validator.check_schema(json.loads(Path(SCHEMA_PATH).read_text(encoding="utf-8")))


def test_a_valid_document_has_no_violations() -> None:
    assert ShimSchema().violations(VALID) == []


@pytest.mark.parametrize(
    "document",
    [
        mutated(["entries", 0, "evidence"], None),  # judged without evidence
        mutated(["entries", 0, "evidence"], delete=True),
        mutated(["entries", 0, "evidence", "quote"], ""),
        mutated(["entries", 0, "evidence", "quote"], delete=True),
        mutated(["entries", 0, "evidence", "url"], "ftp://example.org"),
        mutated(["entries", 0, "evidence", "extra"], "x"),
        mutated(["entries", 1, "evidence"], {"url": "https://example.org", "quote": "q"}),
        mutated(["entries", 0, "judgement"], "refuted"),
        mutated(["entries", 0, "judgement"], delete=True),
        mutated(["entries", 0, "sentence_id"], ""),
        mutated(["entries", 0, "sentence_id"], 1),
        mutated(["entries", 0, "claim"], delete=True),
        mutated(["entries", 0, "note"], "x"),
        mutated(["entries"], {}),
        mutated(["entries"], delete=True),
        mutated(["verdict"], delete=True),
        mutated(["verdict", "decision"], "maybe"),
        mutated(["verdict", "findings"], ["a", "b", "c", "d"]),
        mutated(["verdict", "findings"], [""]),
        mutated(["verdict", "findings"], delete=True),
        mutated(["schema_version"], delete=True),
        mutated(["story_id"], ""),
        mutated(["unexpected"], 1),
    ],
)
def test_invalid_documents_are_rejected(document: dict[str, Any]) -> None:
    assert ShimSchema().violations(document) != []


@pytest.mark.parametrize("document", [None, [], "text", 3])
def test_non_objects_are_rejected(document: Any) -> None:
    assert ShimSchema().violations(document) != []


def test_violations_are_reported_in_a_stable_order() -> None:
    broken = mutated(["verdict", "decision"], "maybe")
    broken["entries"][0]["judgement"] = "refuted"
    first = ShimSchema().violations(broken)
    assert first == ShimSchema().violations(copy.deepcopy(broken))
    assert first == sorted(first)
    assert len(first) >= 2
