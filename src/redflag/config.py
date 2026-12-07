"""Settings from the environment and ``.env``.

Loading never raises: an unusable value falls back to its default and is reported in
``Settings.warnings``. Real environment variables override ``.env``, so keys handed out
on the event day can simply be exported (invariant I9).

``ENV_VARS`` is the single list of variables the system knows. A test keeps
``.env.example`` identical to it. The values of secret variables are held in a
``Secrets`` object that shows names only, whatever is done to it, and they are never
logged. Standard library only.
"""

from __future__ import annotations

import math
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from redflag.faults import FaultPlan, parse_faults
from redflag.output import keep_out

#: The rules allow 20 minutes per story. The watchdog fires at 17 (brief 6.8).
DEFAULT_HARD_DEADLINE_S = 17 * 60.0
#: No setting may push the watchdog to within a minute of the 20-minute rule.
MAX_HARD_DEADLINE_S = 19 * 60.0
#: Of the watchdog's 17 minutes, new research may start during the first 13, and the run
#: finalises at 15 (brief 6.8). A shorter hard deadline shortens both in proportion.
RESEARCH_STOP_MINUTE, FINALISE_MINUTE, WATCHDOG_MINUTE = 13, 15, 17
#: A run stops asking models when it has spent this much. The aim is 2 EUR per story
#: (brief 4); the limit is there to stop a loop, not to steer a normal run.
DEFAULT_MAX_RUN_COST_USD = 5.0
#: How many sentences are worked on at the same time.
DEFAULT_WORKERS = 4
#: One round of research for a sentence, until a second one is shown to pay (E-06).
DEFAULT_RESEARCH_ROUNDS = 1
#: How many candidates of a sentence the judge sees: five since experiment E-12 (D-076).
DEFAULT_JUDGED_AT_MOST = 5
#: A sentence that the first pass leaves open gets one more, with queries worded anew
#: (experiment E-23, decision D-086).
DEFAULT_PASSES = 2
#: Research finds no more candidates than this for a sentence.
MAX_JUDGED_AT_MOST = 6
MAX_WORKERS = 16


@dataclass(frozen=True, slots=True)
class EnvVar:
    name: str
    purpose: str
    secret: bool
    #: The milestone whose code first reads the variable.
    used_from: str


ENV_VARS: tuple[EnvVar, ...] = (
    EnvVar("ANTHROPIC_API_KEY", "Model provider: Anthropic.", True, "D1"),
    EnvVar("OPENAI_API_KEY", "Model provider: OpenAI.", True, "D1"),
    EnvVar("SERPER_API_KEY", "Search provider: Serper (Google results).", True, "D1"),
    EnvVar("BRAVE_API_KEY", "Search provider: Brave Search.", True, "D1"),
    EnvVar("TAVILY_API_KEY", "Search provider: Tavily.", True, "D1"),
    EnvVar("EXA_API_KEY", "Search provider: Exa.", True, "D1"),
    EnvVar(
        "REDFLAG_OUT_DIR",
        "Directory for run outputs. Default: out/. Export it: ./run reads it before Python.",
        False,
        "D0",
    ),
    EnvVar(
        "REDFLAG_HARD_DEADLINE_S",
        "Seconds until the watchdog ends the run. Default: 1020.",
        False,
        "D0",
    ),
    EnvVar(
        "REDFLAG_SUPERVISOR_GRACE_S",
        "Seconds after the hard deadline at which ./run ends a stuck process. Default: 30. "
        "Export it.",
        False,
        "D8",
    ),
    EnvVar(
        "REDFLAG_PYTHON",
        "Interpreter for ./run. Default: .venv/bin/python. Export it.",
        False,
        "D0",
    ),
    EnvVar(
        "REDFLAG_RESEARCH_STOP_S",
        "Seconds after which no new research starts. Default: 13/17 of the hard deadline.",
        False,
        "D1",
    ),
    EnvVar(
        "REDFLAG_FINALISE_S",
        "Seconds after which the run finalises. Default: 15/17 of the hard deadline.",
        False,
        "D1",
    ),
    EnvVar(
        "REDFLAG_MAX_RUN_COST_USD",
        "A run stops asking models when it has spent this much. Default: 5.",
        False,
        "D1",
    ),
    EnvVar(
        "REDFLAG_WORKERS",
        "How many sentences are worked on at the same time. Default: 4.",
        False,
        "D1",
    ),
    EnvVar(
        "REDFLAG_RESEARCH_ROUNDS",
        "2: a sentence that the first round of research left open gets a second one, with "
        "typed queries. Default: 1 (experiment E-06).",
        False,
        "D4",
    ),
    EnvVar(
        "REDFLAG_JUDGED_AT_MOST",
        "How many candidates of a sentence the judge sees, 1 to 6. Default: 3 (experiment E-12).",
        False,
        "D5",
    ),
    EnvVar(
        "REDFLAG_EFFORT",
        "The effort of a role or of one step (claims, passage, judge), instead of the one "
        "in providers.toml: reader=medium, or judge=high. Default: empty (experiment E-10).",
        False,
        "D8",
    ),
    EnvVar(
        "REDFLAG_FIXED_QUERY",
        "1: the first query of a claim is built by code from its sentence, the same in "
        "every run. Default: off (experiment E-19).",
        False,
        "D8",
    ),
    EnvVar(
        "REDFLAG_PASSES",
        "How many passes a sentence gets at most, 1 to 3: one that a pass left without a "
        "judgement is researched again with queries the analyst words anew. Default: 2 "
        "(experiment E-23).",
        False,
        "D8",
    ),
    EnvVar(
        "REDFLAG_NAMED_QUOTES",
        "1: a quote that does not name the company is begun earlier in its paragraph, "
        "where a segment does. Default: off (experiment E-24).",
        False,
        "D7",
    ),
    EnvVar(
        "REDFLAG_SECOND_LOOKS",
        "1 to 6: a page that gave a passage is read once more without it, and so many "
        "of those passages are judged besides the others. Default: 0 (experiment E-25).",
        False,
        "D7",
    ),
    EnvVar(
        "REDFLAG_WHOLE_QUOTES",
        "1: a passage of 46 to 55 words that the reader pointed at is quoted whole, not "
        "cut to its last 45. Default: off (experiment E-26).",
        False,
        "D7",
    ),
    EnvVar(
        "REDFLAG_VARIANT",
        "A variant of a role from providers.toml, by its name: reader-strong. Default: "
        "empty (experiment E-27).",
        False,
        "D7",
    ),
    EnvVar(
        "REDFLAG_REPORTED_SUPPORT",
        "0 to 1: the share of an independent support that a passage is worth which "
        "reports the company's own statement. Default: the 0 of decision.toml (E-29).",
        False,
        "D10",
    ),
    EnvVar(
        "REDFLAG_STRICT_LIMITS",
        '0: a source whose figure is short of a line the claim draws ("more than 100" '
        "and a source that says 90) supports the claim, by the 20% rule alone. "
        "Default: on, it does not (experiment E-39, D-108).",
        False,
        "D10",
    ),
    EnvVar(
        "REDFLAG_PITCH_CONTEXT",
        "0: the judge of a claim to be largest, leading, first or only is not shown "
        "the other sentences of the pitch. Default: on (experiment E-32, D-099).",
        False,
        "D10",
    ),
    EnvVar(
        "REDFLAG_LATEST_QUERY",
        "0: a sentence that names no year is not also searched with the year of the "
        "cutoff. Default: on (experiment E-34, D-100).",
        False,
        "D10",
    ),
    EnvVar(
        "REDFLAG_SECOND_JUDGEMENT",
        "1: a borderline judgement is asked for a second time with the quote alone, and "
        "disagreement lowers its confidence. Default: off (experiment E-08).",
        False,
        "D5",
    ),
    EnvVar(
        "REDFLAG_NO_ESTIMATES",
        "1: a page of an estimate aggregator or data broker is never cited (brief 6.4, "
        "tier 4). Default: off (experiment E-07).",
        False,
        "D5",
    ),
    EnvVar(
        "REDFLAG_REPLAY_DIR",
        "Answer searches, fetches and model calls from recordings in this directory. "
        "For tests and development; nothing is sent over the network.",
        False,
        "D1",
    ),
    EnvVar(
        "REDFLAG_RECORD_DIR",
        "Write every search result, page and model answer of the run into this directory, "
        "in the form that REDFLAG_REPLAY_DIR reads. For development.",
        False,
        "D1",
    ),
    EnvVar(
        "REDFLAG_CACHE_DIR",
        "Keep every search result, page and model answer in this directory by its content, "
        "and answer from there what was asked before. For development and evaluation.",
        False,
        "D3",
    ),
    EnvVar(
        "REDFLAG_CACHE_FROZEN",
        "Set to 1 to answer from REDFLAG_CACHE_DIR only: nothing is asked, paid or written.",
        False,
        "D3",
    ),
    EnvVar(
        "REDFLAG_CACHE_SALTS",
        "Stages whose cached answers are not to be used, as stage=word pairs with commas "
        "(search, fetch, claims, passage, judge). A new word makes that stage ask again.",
        False,
        "D3",
    ),
    EnvVar(
        "REDFLAG_RESEARCH_ONLY",
        "Set to 1 to stop every sentence after its research: no judge is asked and every "
        "entry stays not_verifiable. For measuring retrieval.",
        False,
        "D4",
    ),
    EnvVar(
        "REDFLAG_OFFLINE",
        "Set to 1 to use no provider at all, whatever keys are set. The tests set it.",
        False,
        "D1",
    ),
    EnvVar("REDFLAG_RUN_DIR", "Exact directory for one run. Set by ./run.", False, "D0"),
    EnvVar("REDFLAG_ROOT", "Repository root. Set by ./run.", False, "D0"),
    EnvVar(
        "REDFLAG_FAULTS",
        "Failure injection for tests only. Never set it for a real run.",
        False,
        "D0",
    ),
)

_ASSIGNMENT = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=(.*)$")
# A value in quotes, with nothing after the closing quote but perhaps a comment.
_QUOTED = re.compile(r"""^(["'])(.*?)\1\s*(?:#.*)?$""")


class Secrets:
    """The keys that are set. Whatever is done to this object, it shows names only."""

    __slots__ = ("_values",)

    def __init__(self, values: Mapping[str, str] | None = None) -> None:
        self._values = dict(values or {})
        # No file of a run and no printed line holds one of these (feature F-131).
        keep_out(list(self._values.values()))

    def get(self, name: str) -> str | None:
        """The value of the key variable ``name``, or ``None`` when it is not set."""
        return self._values.get(name)

    def names(self) -> tuple[str, ...]:
        """The names of the key variables that are set, sorted."""
        return tuple(sorted(self._values))

    def __repr__(self) -> str:
        return f"Secrets({', '.join(self.names()) or 'none'})"

    def __reduce__(self) -> str:
        raise TypeError("keys are not written anywhere")


@dataclass(frozen=True, slots=True)
class Settings:
    root: Path
    out_dir: Path
    run_dir: Path | None
    hard_deadline_s: float
    faults: FaultPlan
    warnings: tuple[str, ...]
    #: No new research starts after this many seconds.
    research_stop_s: float
    #: The run finalises after this many seconds.
    finalise_s: float
    max_run_cost_usd: float
    #: How many sentences are worked on at the same time.
    workers: int
    #: How many rounds of research a sentence gets at most: 1 or 2.
    research_rounds: int
    #: True: pages of estimate aggregators are never cited (experiment E-07).
    no_estimates: bool
    fixed_query: bool
    named_quotes: bool
    latest_query: bool
    pitch_context: bool
    #: True, the default: a figure short of a claimed line is no support (E-39).
    strict_limits: bool
    #: The share of a reported support; None: that of the weights' file.
    reported_support: float | None
    #: Variants of roles that an experiment asks for, by their names.
    variants: tuple[str, ...]
    whole_quotes: bool
    #: How many passages of second looks are judged; 0: no second looks.
    second_looks: int
    #: How many passes a sentence gets at most: 1 to 3.
    passes: int
    #: True: a borderline judgement is asked for a second time (experiment E-08).
    second_judgement: bool
    #: How many candidates of a sentence the judge sees (experiment E-12).
    judged_at_most: int
    #: The effort of a role where an experiment sets it, by the role's name.
    efforts: Mapping[str, str]
    #: When set, searches, fetches and model calls are answered from recordings there.
    replay_dir: Path | None
    #: When set, the answers of this run are written there as recordings.
    record_dir: Path | None
    #: When set, searches, pages and model answers are kept there by their content.
    cache_dir: Path | None
    #: True: the cache only answers. Nothing is asked, paid or written.
    cache_frozen: bool
    #: Per stage, a word that is part of the cache keys of that stage.
    cache_salts: Mapping[str, str]
    #: True: no provider is used and nothing is sent, whatever keys are set.
    offline: bool
    #: True: every sentence stops after its research; nothing is judged.
    research_only: bool
    secrets: Secrets


def _salts(raw: str | None, warnings: list[str]) -> dict[str, str]:
    """``stage=word`` pairs with commas between them. What cannot be read is left out."""
    salts: dict[str, str] = {}
    for part in (raw or "").split(","):
        stage, equals, word = part.partition("=")
        if stage.strip() and equals and word.strip():
            salts[stage.strip()] = word.strip()
        elif part.strip():
            warnings.append(
                f"REDFLAG_CACHE_SALTS: {part.strip()!r} is not a stage=word pair and is left out"
            )
    return salts


def default_root() -> Path:
    """The repository root, found from this file (``<root>/src/redflag/config.py``)."""
    return Path(__file__).resolve().parents[2]


def load_dotenv(path: Path) -> dict[str, str]:
    """Read ``KEY=VALUE`` lines from ``path``. A missing or unreadable file gives ``{}``."""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return {}
    values: dict[str, str] = {}
    for line in text.splitlines():
        match = _ASSIGNMENT.match(line)
        if not match:
            continue
        name, value = match.group(1), match.group(2).strip()
        quoted = _QUOTED.match(value)
        # Without quotes, a comment starts at a "#" that follows a space.
        value = quoted.group(2) if quoted else re.split(r"\s+#", value, maxsplit=1)[0].strip()
        values[name] = value
    return values


def load_settings(environ: Mapping[str, str] | None = None) -> Settings:
    """Build the settings for one run from ``environ`` (default: the process environment)."""
    environ = os.environ if environ is None else environ
    warnings: list[str] = []
    root = Path(environ.get("REDFLAG_ROOT") or default_root())
    merged = {**load_dotenv(root / ".env"), **environ}

    out_dir = Path(merged.get("REDFLAG_OUT_DIR") or "out")
    if not out_dir.is_absolute():
        out_dir = root / out_dir
    run_dir = Path(merged["REDFLAG_RUN_DIR"]) if merged.get("REDFLAG_RUN_DIR") else None

    faults, fault_problems = parse_faults(merged.get("REDFLAG_FAULTS", ""))
    warnings.extend(f"REDFLAG_FAULTS: {problem}" for problem in fault_problems)

    hard = _hard_deadline(merged.get("REDFLAG_HARD_DEADLINE_S"), warnings)
    # Multiplied before dividing, so that the defaults are whole seconds: 900 and 780.
    finalise = _before(
        "REDFLAG_FINALISE_S",
        merged,
        hard,
        hard * FINALISE_MINUTE / WATCHDOG_MINUTE,
        "the hard deadline",
        warnings,
    )
    research_default = hard * RESEARCH_STOP_MINUTE / WATCHDOG_MINUTE
    if research_default >= finalise:
        research_default = finalise * RESEARCH_STOP_MINUTE / FINALISE_MINUTE
    research_stop = _before(
        "REDFLAG_RESEARCH_STOP_S",
        merged,
        finalise,
        research_default,
        "the time the run finalises",
        warnings,
    )
    replay_dir = _directory(merged.get("REDFLAG_REPLAY_DIR"), root)
    record_dir = _directory(merged.get("REDFLAG_RECORD_DIR"), root)

    return Settings(
        root=root,
        out_dir=out_dir,
        run_dir=run_dir,
        hard_deadline_s=hard,
        faults=faults,
        research_stop_s=research_stop,
        finalise_s=finalise,
        max_run_cost_usd=_max_cost(merged.get("REDFLAG_MAX_RUN_COST_USD"), warnings),
        workers=_workers(merged.get("REDFLAG_WORKERS"), warnings),
        research_rounds=_rounds(merged.get("REDFLAG_RESEARCH_ROUNDS"), warnings),
        no_estimates=merged.get("REDFLAG_NO_ESTIMATES", "").strip().lower() in ("1", "true", "yes"),
        fixed_query=merged.get("REDFLAG_FIXED_QUERY", "").strip().lower() in ("1", "true", "yes"),
        passes=_passes(merged.get("REDFLAG_PASSES"), warnings),
        second_looks=_second_looks(merged.get("REDFLAG_SECOND_LOOKS"), warnings),
        latest_query=merged.get("REDFLAG_LATEST_QUERY", "").strip().lower()
        not in ("0", "false", "no"),
        pitch_context=merged.get("REDFLAG_PITCH_CONTEXT", "").strip().lower()
        not in ("0", "false", "no"),
        strict_limits=merged.get("REDFLAG_STRICT_LIMITS", "").strip().lower()
        not in ("0", "false", "no"),
        reported_support=_share(
            "REDFLAG_REPORTED_SUPPORT", merged.get("REDFLAG_REPORTED_SUPPORT"), warnings
        ),
        variants=tuple(
            name.strip() for name in merged.get("REDFLAG_VARIANT", "").split(",") if name.strip()
        ),
        whole_quotes=merged.get("REDFLAG_WHOLE_QUOTES", "").strip().lower() in ("1", "true", "yes"),
        named_quotes=merged.get("REDFLAG_NAMED_QUOTES", "").strip().lower() in ("1", "true", "yes"),
        second_judgement=merged.get("REDFLAG_SECOND_JUDGEMENT", "").strip().lower()
        in ("1", "true", "yes"),
        judged_at_most=_judged(merged.get("REDFLAG_JUDGED_AT_MOST"), warnings),
        efforts=_efforts(merged.get("REDFLAG_EFFORT"), warnings),
        replay_dir=replay_dir,
        record_dir=record_dir,
        cache_dir=_directory(merged.get("REDFLAG_CACHE_DIR"), root),
        cache_frozen=merged.get("REDFLAG_CACHE_FROZEN", "").strip().lower() in ("1", "true", "yes"),
        cache_salts=_salts(merged.get("REDFLAG_CACHE_SALTS"), warnings),
        offline=merged.get("REDFLAG_OFFLINE", "").strip().lower() in ("1", "true", "yes"),
        research_only=merged.get("REDFLAG_RESEARCH_ONLY", "").strip().lower()
        in ("1", "true", "yes"),
        secrets=Secrets(
            {
                variable.name: merged[variable.name].strip()
                for variable in ENV_VARS
                if variable.secret and merged.get(variable.name, "").strip()
            }
        ),
        warnings=tuple(warnings),
    )


def _directory(raw: str | None, root: Path) -> Path | None:
    """The directory a setting names, relative to the repository root unless absolute."""
    if raw is None or not raw.strip():
        return None
    path = Path(raw.strip())
    return path if path.is_absolute() else root / path


def _seconds(raw: str | None) -> float | None:
    """A positive, finite number of seconds, or ``None``."""
    try:
        seconds = float(raw) if raw is not None else math.nan
    except ValueError:
        return None
    return seconds if math.isfinite(seconds) and seconds > 0 else None


def _before(
    name: str,
    merged: Mapping[str, str],
    limit: float,
    default: float,
    limit_is: str,
    warnings: list[str],
) -> float:
    """The soft limit ``name``: what is set if it is usable and lies before ``limit``."""
    raw = merged.get(name)
    if raw is None or not raw.strip():
        return default
    seconds = _seconds(raw)
    if seconds is None:
        warnings.append(f"{name}={raw!r} is not a positive number of seconds; using {default:.0f}")
        return default
    if seconds >= limit:
        warnings.append(f"{name}={raw!r} does not lie before {limit_is}; using {default:.0f}")
        return default
    return seconds


def _workers(raw: str | None, warnings: list[str]) -> int:
    if raw is None or not raw.strip():
        return DEFAULT_WORKERS
    try:
        workers = int(raw)
    except ValueError:
        workers = 0
    if not 1 <= workers <= MAX_WORKERS:
        warnings.append(
            f"REDFLAG_WORKERS={raw!r} is not a whole number from 1 to {MAX_WORKERS}; "
            f"using {DEFAULT_WORKERS}"
        )
        return DEFAULT_WORKERS
    return workers


_ROLES = ("reader", "analyst")
#: The steps whose calls can be asked with an effort of their own, by their label.
STEPS = ("claims", "passage", "judge", "profile")
_EFFORTS = ("low", "medium", "high", "xhigh", "max")


def _efforts(raw: str | None, warnings: list[str]) -> dict[str, str]:
    found: dict[str, str] = {}
    for part in (piece.strip() for piece in (raw or "").split(",")):
        if not part:
            continue
        role, _, effort = (word.strip() for word in part.partition("="))
        if role in (*_ROLES, *STEPS) and effort in _EFFORTS:
            found[role] = effort
        else:
            warnings.append(
                f"REDFLAG_EFFORT: {part!r} is not a role or a step "
                f"({', '.join((*_ROLES, *STEPS))}) with an effort ({', '.join(_EFFORTS)}); ignored"
            )
    return found


def _share(name: str, raw: str | None, warnings: list[str]) -> float | None:
    """A number from 0 to 1, or None where nothing or nothing usable is set."""
    wanted = (raw or "").strip()
    if not wanted:
        return None
    try:
        share = float(wanted)
    except ValueError:
        share = -1.0
    if not 0 <= share <= 1:
        warnings.append(f"{name}={raw!r} is not a number from 0 to 1; ignored")
        return None
    return share


def _second_looks(raw: str | None, warnings: list[str]) -> int:
    wanted = (raw or "").strip()
    if not wanted:
        return 0
    if wanted not in ("0", "1", "2", "3", "4", "5", "6"):
        warnings.append(f"REDFLAG_SECOND_LOOKS={raw!r} is not a number from 0 to 6; using 0")
        return 0
    return int(wanted)


def _passes(raw: str | None, warnings: list[str]) -> int:
    wanted = (raw or "").strip()
    if not wanted:
        return DEFAULT_PASSES
    if wanted not in ("1", "2", "3"):
        warnings.append(f"REDFLAG_PASSES={raw!r} is not 1, 2 or 3; using {DEFAULT_PASSES}")
        return DEFAULT_PASSES
    return int(wanted)


def _judged(raw: str | None, warnings: list[str]) -> int:
    if raw is None or not raw.strip():
        return DEFAULT_JUDGED_AT_MOST
    wanted = raw.strip()
    if not wanted.isascii() or not wanted.isdigit() or not 1 <= int(wanted) <= MAX_JUDGED_AT_MOST:
        warnings.append(
            f"REDFLAG_JUDGED_AT_MOST={raw!r} is not a whole number from 1 to "
            f"{MAX_JUDGED_AT_MOST}; using {DEFAULT_JUDGED_AT_MOST}"
        )
        return DEFAULT_JUDGED_AT_MOST
    return int(wanted)


def _rounds(raw: str | None, warnings: list[str]) -> int:
    if raw is None or not raw.strip():
        return DEFAULT_RESEARCH_ROUNDS
    if raw.strip() not in ("1", "2"):
        warnings.append(
            f"REDFLAG_RESEARCH_ROUNDS={raw!r} is neither 1 nor 2; using {DEFAULT_RESEARCH_ROUNDS}"
        )
        return DEFAULT_RESEARCH_ROUNDS
    return int(raw)


def _max_cost(raw: str | None, warnings: list[str]) -> float:
    if raw is None or not raw.strip():
        return DEFAULT_MAX_RUN_COST_USD
    try:
        amount = float(raw)
    except ValueError:
        amount = math.nan
    if not math.isfinite(amount) or amount < 0:
        warnings.append(
            f"REDFLAG_MAX_RUN_COST_USD={raw!r} is not an amount of zero or more; "
            f"using {DEFAULT_MAX_RUN_COST_USD:g}"
        )
        return DEFAULT_MAX_RUN_COST_USD
    return amount


def _hard_deadline(raw: str | None, warnings: list[str]) -> float:
    if raw is None or not raw.strip():
        return DEFAULT_HARD_DEADLINE_S
    try:
        seconds = float(raw)
    except ValueError:
        seconds = math.nan
    if not math.isfinite(seconds) or seconds <= 0:
        warnings.append(
            f"REDFLAG_HARD_DEADLINE_S={raw!r} is not a positive number of seconds; "
            f"using {DEFAULT_HARD_DEADLINE_S:.0f}"
        )
        return DEFAULT_HARD_DEADLINE_S
    if seconds > MAX_HARD_DEADLINE_S:
        warnings.append(
            f"REDFLAG_HARD_DEADLINE_S={raw!r} exceeds the limit; using {MAX_HARD_DEADLINE_S:.0f}"
        )
        return MAX_HARD_DEADLINE_S
    return seconds
