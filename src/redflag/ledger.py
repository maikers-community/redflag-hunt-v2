"""The ledger of pipeline spend (brief 9.9): what every run cost, by day and in total.

``python -m redflag.ledger`` prints today's and the total figure against the caps of
A7. A run that spent something adds one line to ``evals/ledger.jsonl``; spend outside a
run (benchmark authoring) is added with ``add``. Standard library only.
"""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path

from redflag.config import default_root
from redflag.runlog import EUR_PER_USD

LEDGER = Path("evals") / "ledger.jsonl"
#: The caps of A7, in EUR.
DAY_CAP_EUR = 25.0
TOTAL_CAP_EUR = 300.0


@dataclass(frozen=True, slots=True)
class Summary:
    today_usd: float
    total_usd: float
    entries: int

    @property
    def today_eur(self) -> float:
        return self.today_usd * EUR_PER_USD

    @property
    def total_eur(self) -> float:
        return self.total_usd * EUR_PER_USD

    def line(self) -> str:
        return (
            f"today \N{EURO SIGN}{self.today_eur:.2f} of \N{EURO SIGN}{DAY_CAP_EUR:.0f}"
            f" \N{MIDDLE DOT} total \N{EURO SIGN}{self.total_eur:.2f} of"
            f" \N{EURO SIGN}{TOTAL_CAP_EUR:.0f} ({self.entries} entries; charged in USD,"
            f" counted at {EUR_PER_USD:g} EUR per USD)"
        )


def add(
    path: Path,
    *,
    day: date,
    purpose: str,
    cost_usd: float,
    by_provider: Mapping[str, float] | None = None,
    run_id: str = "",
    story_id: str = "",
) -> None:
    """Append one entry. One short write, so that two runs cannot tear each other's line."""
    entry = {
        "day": day.isoformat(),
        "purpose": purpose,
        "cost_usd": round(cost_usd, 6),
        "by_provider": {name: round(cost, 6) for name, cost in sorted((by_provider or {}).items())},
        "run_id": run_id,
        "story_id": story_id,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    line = (json.dumps(entry, ensure_ascii=True) + "\n").encode("ascii")
    descriptor = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
    try:
        os.write(descriptor, line)
    finally:
        os.close(descriptor)


def add_run(path: Path, run_log: Mapping[str, object]) -> bool:
    """Add the spend of a finished run from its log. Runs that cost nothing are left out."""
    cost = run_log.get("cost")
    if not isinstance(cost, dict):
        return False
    total = cost.get("total_usd")
    if not isinstance(total, int | float) or isinstance(total, bool) or total <= 0:
        return False
    started = str(run_log.get("started_at") or "")
    try:
        day = (
            datetime.strptime(started, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC).astimezone().date()
        )
    except ValueError:
        day = datetime.now().astimezone().date()
    by_provider = cost.get("by_provider")
    add(
        path,
        day=day,
        purpose="run",
        cost_usd=float(total),
        by_provider=by_provider if isinstance(by_provider, dict) else None,
        run_id=str(run_log.get("run_id") or ""),
        story_id=str(run_log.get("story_id") or ""),
    )
    return True


def summary(path: Path, today: date) -> Summary:
    """Today's and the total spend. Lines that cannot be read are skipped."""
    today_usd = total_usd = 0.0
    entries = 0
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        lines = []
    for line in lines:
        try:
            entry = json.loads(line)
            cost = float(entry["cost_usd"])
            day = str(entry["day"])
        except (ValueError, KeyError, TypeError):
            continue
        entries += 1
        total_usd += cost
        if day == today.isoformat():
            today_usd += cost
    return Summary(today_usd, total_usd, entries)


def main(argv: Sequence[str] | None = None) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)
    path = Path(arguments[0]) if arguments else default_root() / LEDGER
    sys.stdout.write(summary(path, datetime.now().astimezone().date()).line() + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
