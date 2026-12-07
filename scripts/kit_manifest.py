"""SHA-256 manifest of the organiser's kit (invariant I4: the kit is never changed).

Kit intake writes ``vendor/kit.manifest.json`` once, right after the kit was placed in
``vendor/kit/`` and before anything runs it::

    python scripts/kit_manifest.py --write [--runtime-dir cache ...]

``tests/test_kit_manifest.py`` then fails when a kit file changes, disappears, or when a
file appears that was not part of the kit as received. Directories the kit itself writes
to while running (for example the fetch helper's cache) are named at intake with
``--runtime-dir`` and may grow.
"""

from __future__ import annotations

import fnmatch
import hashlib
import json
import sys
from pathlib import Path

KIT = Path("vendor") / "kit"
MANIFEST = Path("vendor") / "kit.manifest.json"
#: Files that appear by themselves and say nothing about the kit.
LITTER = ("__pycache__/*", "*/__pycache__/*", "*.pyc", ".DS_Store", "*/.DS_Store")


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _kit_files(root: Path) -> list[str]:
    kit = root / KIT
    if not kit.is_dir():
        return []
    names = [path.relative_to(kit).as_posix() for path in kit.rglob("*") if path.is_file()]
    return sorted(name for name in names if not any(fnmatch.fnmatch(name, p) for p in LITTER))


def write_manifest(root: Path, runtime_dirs: list[str] | None = None) -> Path:
    """Record the kit as received. Refuses to replace an existing manifest."""
    target = root / MANIFEST
    if target.exists():
        raise FileExistsError(f"{MANIFEST} exists; the kit as received is already recorded")
    manifest = {
        "about": "SHA-256 of every file of the organiser's kit as received. Never edit.",
        "runtime_dirs": sorted(runtime_dirs or []),
        "files": {name: _digest(root / KIT / name) for name in _kit_files(root)},
    }
    target.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return target


def violations(root: Path) -> list[str]:
    """How the kit differs from its manifest. Empty when it is untouched or absent."""
    present = _kit_files(root)
    manifest_path = root / MANIFEST
    if not manifest_path.exists():
        if present:
            return [
                f"{KIT}/ holds files but {MANIFEST} is missing: run kit intake (brief, section 3)"
            ]
        return []
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    recorded: dict[str, str] = manifest["files"]
    runtime_dirs: list[str] = manifest.get("runtime_dirs", [])
    problems = []
    for name, digest in sorted(recorded.items()):
        path = root / KIT / name
        if not path.is_file():
            problems.append(f"{KIT.as_posix()}/{name} is missing")
        elif _digest(path) != digest:
            problems.append(f"{KIT.as_posix()}/{name} was changed")
    for name in present:
        in_runtime_dir = any(
            name == d or name.startswith(d.rstrip("/") + "/") for d in runtime_dirs
        )
        if name not in recorded and not in_runtime_dir:
            problems.append(f"{KIT.as_posix()}/{name} is not part of the kit as received")
    return problems


def main(argv: list[str]) -> int:
    root = Path(__file__).resolve().parent.parent
    if argv[:1] == ["--write"]:
        runtime_dirs = [
            value
            for flag, value in zip(argv[1::2], argv[2::2], strict=False)
            if flag == "--runtime-dir"
        ]
        path = write_manifest(root, runtime_dirs)
        sys.stdout.write(f"wrote {path}\n")
        return 0
    problems = violations(root)
    for problem in problems:
        sys.stdout.write(problem + "\n")
    sys.stdout.write("the kit is untouched\n" if not problems else "")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
