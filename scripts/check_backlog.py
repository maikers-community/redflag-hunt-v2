"""Checks ``backlog/features.json``, the definition of done (brief 9.2).

* It validates against ``backlog/features.schema.json``.
* Its IDs count up without gaps, and every milestone has entries and an exit criterion.
* Its history is append-only: compared with the last two commits and with the newest
  milestone tag, no entry was removed or reordered, and only ``passes`` and ``evidence``
  of an entry changed. Any other change needs an approved entry in
  ``backlog/amendments.json`` (invariant I8).

Run by ``tests/test_backlog.py`` as part of ``make check``. Usage on its own::

    python scripts/check_backlog.py                # run all checks
    python scripts/check_backlog.py --open D1      # features of a milestone still to do
    python scripts/check_backlog.py --hash F-021   # hash for an amendment entry
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator

Feature = dict[str, Any]

MILESTONES = ("D0", "KIT", "D1", "D2", "D3", "D4", "D5", "D6", "D7", "D8", "D9", "D10", "D11")
#: Everything except ``passes`` and ``evidence``.
FIXED_FIELDS = ("id", "milestone", "area", "tier", "description", "acceptance", "refs")
FEATURES = Path("backlog") / "features.json"
_MILESTONE_TAG = re.compile(r"^(m|rc)([0-9]+)$|^(event)$")


def load(path: Path) -> dict[str, Any]:
    document: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return document


def schema_violations(document: dict[str, Any], backlog_dir: Path) -> list[str]:
    schema = json.loads((backlog_dir / "features.schema.json").read_text(encoding="utf-8"))
    return sorted(
        f"{'/'.join(str(part) for part in error.absolute_path) or '<root>'}: {error.message}"
        for error in Draft202012Validator(schema).iter_errors(document)
    )


def structure_violations(features: list[Feature]) -> list[str]:
    violations = [
        f"entry {position} should have the id F-{position:03d}, found {entry.get('id')!r}"
        for position, entry in enumerate(features, start=1)
        if entry.get("id") != f"F-{position:03d}"
    ]
    for milestone in MILESTONES:
        entries = [entry for entry in features if entry.get("milestone") == milestone]
        if len(entries) < 3:
            violations.append(
                f"milestone {milestone} has {len(entries)} entries; at least 3 expected"
            )
        if not any(entry.get("tier") == "exit" for entry in entries):
            violations.append(f"milestone {milestone} has no exit criterion")
    return violations


def fixed_hash(entry: Feature) -> str:
    """SHA-256 over the fields of an entry that must not change."""
    fixed = {name: entry.get(name) for name in FIXED_FIELDS}
    canonical = json.dumps(fixed, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def append_only_violations(
    old: list[Feature], new: list[Feature], amendments: dict[str, str]
) -> list[str]:
    """What ``new`` did to ``old`` beyond appending entries and updating passes/evidence.

    ``amendments`` maps a feature ID to the approved hash of its fixed fields.
    """
    violations: list[str] = []
    new_ids = [entry.get("id") for entry in new]
    for position, old_entry in enumerate(old):
        feature_id = old_entry["id"]
        if feature_id not in new_ids:
            violations.append(f"{feature_id} was removed")
            continue
        if position >= len(new) or new[position].get("id") != feature_id:
            violations.append(f"{feature_id} moved; entries keep their order")
            continue
        new_entry = new[position]
        changed = [name for name in FIXED_FIELDS if old_entry.get(name) != new_entry.get(name)]
        if changed and amendments.get(feature_id) != fixed_hash(new_entry):
            violations.append(
                f"{feature_id} changed in {', '.join(changed)} without an approved amendment"
            )
    return violations


def load_amendments(backlog_dir: Path) -> dict[str, str]:
    document = json.loads((backlog_dir / "amendments.json").read_text(encoding="utf-8"))
    return {entry["id"]: entry["sha256"] for entry in document["amendments"]}


def _features_at(ref: str, root: Path) -> list[Feature] | None:
    """The feature list as committed at ``ref``, or None when that commit lacks the file."""
    shown = subprocess.run(
        ["git", "show", f"{ref}:{FEATURES.as_posix()}"],
        cwd=root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    if shown.returncode != 0:
        return None
    features: list[Feature] = json.loads(shown.stdout)["features"]
    return features


def history_refs(root: Path) -> list[str]:
    """What the working tree is compared with.

    The last two commits catch a change before and right after it is committed. The
    newest milestone tag (``m0`` to ``m11``, ``rc1``, ``event``) is a baseline that a
    change cannot slip past by hiding among several commits pushed together. Only a tag
    that the checked-out commit contains counts: seen from an older commit, a later tag
    is not its past, and everything appended since would look removed.
    """
    refs = ["HEAD", "HEAD~1"]
    listed = subprocess.run(
        ["git", "tag", "--list", "--merged", "HEAD"],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )
    ranked = []
    for tag in listed.stdout.split() if listed.returncode == 0 else []:
        match = _MILESTONE_TAG.match(tag)
        if match:
            kind, number, event = match.groups()
            ranked.append(((3, 0) if event else (2 if kind == "rc" else 1, int(number)), tag))
    if ranked:
        refs.append(max(ranked)[1])
    return refs


def history_violations(root: Path) -> list[str]:
    """Compare the working tree with the commits named by ``history_refs``."""
    current = load(root / FEATURES)["features"]
    amendments = load_amendments(root / "backlog")
    violations: list[str] = []
    for ref in history_refs(root):
        committed = _features_at(ref, root)
        if committed is not None:
            violations.extend(
                f"since {ref}: {violation}"
                for violation in append_only_violations(committed, current, amendments)
            )
    return violations


def open_features(features: list[Feature], milestone: str) -> list[str]:
    """One line per feature of ``milestone`` that does not pass yet, exit criteria first."""
    order = {"exit": 0, "build": 1, "depth": 2}
    todo = [entry for entry in features if entry["milestone"] == milestone and not entry["passes"]]
    todo.sort(key=lambda entry: (order[entry["tier"]], entry["id"]))
    return [f"{entry['id']}  {entry['tier']:5}  {entry['description']}" for entry in todo]


def main(argv: list[str]) -> int:
    root = Path(__file__).resolve().parent.parent
    document = load(root / FEATURES)
    if argv[:1] == ["--hash"] and len(argv) == 2:
        matches = [entry for entry in document["features"] if entry["id"] == argv[1]]
        if not matches:
            sys.stderr.write(f"no feature {argv[1]}\n")
            return 2
        sys.stdout.write(fixed_hash(matches[0]) + "\n")
        return 0
    if argv[:1] == ["--open"] and len(argv) == 2:
        lines = open_features(document["features"], argv[1])
        sys.stdout.write("\n".join(lines) + "\n" if lines else f"no open features in {argv[1]}\n")
        return 0
    violations = [
        *schema_violations(document, root / "backlog"),
        *structure_violations(document["features"]),
        *history_violations(root),
    ]
    for violation in violations:
        sys.stdout.write(violation + "\n")
    features = document["features"]
    passing = sum(1 for entry in features if entry["passes"])
    sys.stdout.write(f"{len(features)} features, {passing} passing, {len(violations)} violations\n")
    return 1 if violations else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
