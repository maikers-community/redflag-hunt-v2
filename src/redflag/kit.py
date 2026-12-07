"""Composition root for the five interfaces (brief 6.9).

``load_kit`` is the one place that decides whether the system talks to the organiser's
kit or to the stand-in. Kit intake (brief, section 3) adds the adapters here.
"""

from __future__ import annotations

from pathlib import Path

from redflag.interfaces import Kit

KIT_DIR = Path("vendor") / "kit"


def kit_present(root: Path) -> bool:
    """True when ``vendor/kit/`` holds at least one file that is not hidden."""
    kit_dir = root / KIT_DIR
    if not kit_dir.is_dir():
        return False
    for path in kit_dir.rglob("*"):
        hidden = any(part.startswith(".") for part in path.relative_to(kit_dir).parts)
        if not hidden and path.is_file():
            return True
    return False


def load_kit(root: Path) -> Kit:
    """One implementation of each interface for the repository at ``root``."""
    # Imported here so that importing this module never needs a third-party package.
    from kit_shim.fetch import ShimFetch
    from kit_shim.matcher import ShimMatcher
    from kit_shim.schema import ShimSchema
    from kit_shim.scorer import ShimScorer
    from kit_shim.search import ShimSearch

    warnings: tuple[str, ...] = ()
    if kit_present(root):
        # The kit of 7 December 2026 brings its own pipeline: a run for the kit goes
        # through `analyst.py` and `rfh.pipeline`, not through this function. `./run`
        # keeps the stand-ins, which the tests are written against (docs/KIT_NOTES.md).
        warnings = ()
    return Kit(
        search=ShimSearch(),
        fetch=ShimFetch(),
        matcher=ShimMatcher(),
        schema=ShimSchema(),
        scorer=ShimScorer(),
        source="shim",
        warnings=warnings,
    )
