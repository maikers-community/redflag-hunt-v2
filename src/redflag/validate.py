"""``python -m redflag.validate <path>...``: is this output file valid?

A path may be an output file, a run directory, or a story directory under ``out/``
(its ``latest`` run is checked). Exit code 0 when every file is valid, 1 otherwise.
The schema is the authoritative one: the organiser's once the kit is installed, the
stand-in until then.
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from collections.abc import Sequence
from pathlib import Path

from redflag.config import default_root
from redflag.interfaces import SchemaPort
from redflag.kit import load_kit

_ORDER = ("contradicted", "supported", "not_verifiable")


def main(argv: Sequence[str] | None = None) -> int:
    paths = list(sys.argv[1:] if argv is None else argv)
    if not paths:
        sys.stderr.write("usage: python -m redflag.validate <output.json | run directory>...\n")
        return 2
    schema = load_kit(default_root()).schema
    results = [_check(_resolve(Path(path)), schema) for path in paths]
    return 0 if all(results) else 1


def _resolve(path: Path) -> Path:
    if not path.is_dir():
        return path
    if (path / "output.json").exists():
        return path / "output.json"
    return path / "latest" / "output.json"


def _check(path: Path, schema: SchemaPort) -> bool:
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        sys.stdout.write(f"INVALID: {path}\n  {exc}\n")
        return False
    problems = schema.violations(document)
    if problems:
        sys.stdout.write(f"INVALID: {path}\n" + "".join(f"  {p}\n" for p in problems))
        return False
    counts = Counter(entry["judgement"] for entry in document["entries"])
    summary = ", ".join(f"{counts[name]} {name}" for name in _ORDER)
    sys.stdout.write(f"valid: {path} ({len(document['entries'])} entries: {summary})\n")
    return True


if __name__ == "__main__":
    sys.exit(main())
