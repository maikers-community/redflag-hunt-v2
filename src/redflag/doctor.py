"""``make doctor``: what would a run find on this machine?

Prints which keys and settings are present, by name only. No value from the environment
or from ``.env`` is ever printed, so the output is safe to paste into a chat or a report.
What a run would make of the settings is shown as numbers, and a switch that makes a
run something other than a real run (no provider, recordings, failure injection) means
"not ready": nothing left over from development should go unseen on the day.
"""

from __future__ import annotations

import os
import platform
import re
import sys
from collections.abc import Mapping
from pathlib import Path

from redflag.config import ENV_VARS, default_root, load_dotenv, load_settings
from redflag.kit import kit_present
from redflag.providers import ConfigError, load_config, select

#: Set by ``./run`` for itself or for one run: not worth a line.
_INTERNAL = frozenset({"REDFLAG_ROOT", "REDFLAG_RUN_DIR", "REDFLAG_PYTHON"})
_NAMED = re.compile(r"REDFLAG_[A-Z_]+")
#: Below these a run researches nothing, or asks no model anything, worth the name.
#: (Too long a run cannot be set: the settings cap the hard deadline at 19 minutes.)
_LEAST_RESEARCH_S = 60.0
_LEAST_COST_USD = 0.10


def _looks_damaged(key: str) -> bool:
    """A quote, a space, a control character or a letter outside ASCII: no key has those."""
    return any(not "!" <= character <= "~" or character in "\"'" for character in key)


def report(root: Path, environ: Mapping[str, str]) -> tuple[list[str], bool]:
    """The lines to print and whether this machine is ready for a real run."""
    dotenv_path = root / ".env"
    dotenv = load_dotenv(dotenv_path)
    venv = (root / ".venv" / "bin" / "python").exists()
    kit = "present in vendor/kit/" if kit_present(root) else "not received (stand-in in use)"
    lines = [
        f"python: {platform.python_version()}",
        f".venv: {'present' if venv else 'missing (run: make setup)'}",
        f"kit: {kit}",
        f".env: {'present' if dotenv_path.is_file() else 'missing (run: make setup)'}",
    ]
    problems = []
    if not venv:
        problems.append("no .venv")
    try:
        config = load_config()
    except ConfigError as exc:
        return [*lines, f"providers: {exc}", "NOT READY: the provider file cannot be used"], False
    used = {provider.key for provider in config.models} | {
        provider.key for provider in config.search
    }
    present: set[str] = set()
    for variable in ENV_VARS:
        if not variable.secret:
            continue
        if environ.get(variable.name, "").strip():
            source = "set (environment)"
        elif dotenv.get(variable.name, "").strip():
            source = "set (.env)"
        else:
            source = "missing"
        if source != "missing":
            present.add(variable.name)
            value = (environ.get(variable.name, "").strip() or dotenv[variable.name]).strip()
            if _looks_damaged(value):
                source += ", but it has a character no key has (a quote, a space, a letter"
                source += " outside ASCII)"
                if variable.name in used:
                    problems.append(f"{variable.name} looks damaged")
            if variable.name not in used:
                source += ", but no adapter uses it yet"
        lines.append(f"{variable.name}: {source}")

    chosen = select(config, present)
    if chosen.model is None:
        lines.append("models: none")
        problems.append("no model provider key")
    else:
        roles = ", ".join(
            f"{role} {settings.model}" for role, settings in chosen.model.roles.items()
        )
        lines.append(f"models: {chosen.model.name} ({roles})")
    if chosen.search is None:
        lines.append("search: none")
        problems.append("no search provider key")
    else:
        lines.append(f"search: {chosen.search.name}")
    for variable in ENV_VARS:
        if variable.secret or variable.name in _INTERNAL:
            continue
        for where, values in (("environment", environ), (".env", dotenv)):
            if values.get(variable.name, "").strip():
                lines.append(f"{variable.name}: set ({where})")
                break
    # The settings as a run would read them say what all of this amounts to.
    settings = load_settings({**environ, "REDFLAG_ROOT": str(root)})
    workers = "1 worker" if settings.workers == 1 else f"{settings.workers} workers"
    lines.append(
        f"a run would: stop research at {settings.research_stop_s:.0f} s, finalise at "
        f"{settings.finalise_s:.0f} s, end at {settings.hard_deadline_s:.0f} s at the latest, "
        f"use {workers}, spend at most {settings.max_run_cost_usd:.2f} USD"
    )
    for warning in settings.warnings:
        # By name only: the warning itself quotes the value.
        named = _NAMED.search(warning)
        lines.append(f"warning: {named.group(0) if named else 'a setting'} cannot be used as given")
    if settings.replay_dir is not None:
        problems.append("REDFLAG_REPLAY_DIR is set (answers would come from recordings)")
    elif settings.cache_frozen:
        problems.append("REDFLAG_CACHE_FROZEN is set (answers would come from the cache only)")
    elif settings.offline:
        problems.append("REDFLAG_OFFLINE is set (no provider would be used)")
    if settings.cache_dir is not None and not settings.cache_frozen:
        problems.append("REDFLAG_CACHE_DIR is set (answers that were given before would be reused)")
    if settings.research_only:
        problems.append("REDFLAG_RESEARCH_ONLY is set (no sentence would be judged)")
    if settings.faults.active:
        problems.append("REDFLAG_FAULTS is set (failure injection)")
    # A value left over from a test can make a run useless without making it unreal.
    if settings.research_stop_s < _LEAST_RESEARCH_S:
        problems.append(f"research would stop after {settings.research_stop_s:.0f} s")
    if settings.max_run_cost_usd < _LEAST_COST_USD:
        problems.append(f"model calls would stop after {settings.max_run_cost_usd:.2f} USD")
    lines.append("READY for a real run" if not problems else "NOT READY: " + ", ".join(problems))
    return lines, not problems


def main() -> int:
    lines, ready = report(default_root(), os.environ)
    sys.stdout.write("\n".join(lines) + "\n")
    return 0 if ready else 1


if __name__ == "__main__":
    sys.exit(main())
