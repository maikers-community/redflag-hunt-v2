"""Stand-in output schema (assumptions U3 and U9)."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator

SCHEMA_PATH = Path(__file__).with_name("output.schema.json")


class ShimSchema:
    """Validates an output document against ``output.schema.json``."""

    def __init__(self) -> None:
        schema: dict[str, Any] = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
        self._validator = Draft202012Validator(schema)

    def violations(self, output: Mapping[str, object]) -> Sequence[str]:
        """Return one message per violation, sorted so that the result is stable."""
        messages = {
            f"{'/'.join(str(part) for part in error.absolute_path) or '<root>'}: {error.message}"
            for error in self._validator.iter_errors(output)
        }
        return sorted(messages)
