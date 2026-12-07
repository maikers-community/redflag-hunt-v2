"""``python -m redflag.inspect <run>``: what a run decided, sentence by sentence.

The argument is a run directory or a story directory under ``out/`` (its ``latest`` run
is shown). One line per sentence: the judgement, the mechanism of a contradiction, the
site of the source, and the start of the quote or the reason why there is none. It reads
only what the run left on disk (brief 6.11).
"""

from __future__ import annotations

import json
import sys
from collections.abc import Sequence
from pathlib import Path
from urllib.parse import urlsplit

from redflag.trace import read_trace

_QUOTE_CHARS = 70


def summary(run_dir: Path) -> list[str]:
    """The lines to print for the run in ``run_dir``. Raises ``OSError`` or ``ValueError``."""
    output = json.loads((run_dir / "output.json").read_text(encoding="utf-8"))
    try:
        log = json.loads((run_dir / "run_log.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        log = {}
    decisions: dict[str, dict[str, object]] = {}
    checkable: dict[str, bool] = {}
    for event in read_trace(run_dir / "trace.jsonl"):
        sentence = event.get("sentence")
        if not isinstance(sentence, str):
            continue
        if event.get("kind") == "decision":
            decisions[sentence] = event
        elif event.get("kind") == "claim":
            checkable[sentence] = event.get("checkable") is True
    entries = output["entries"]
    judged = sum(entry["judgement"] != "not_verifiable" for entry in entries)
    cost = log.get("cost", {}).get("total_usd", 0.0)
    lines = [
        f"{output['story_id']}: {log.get('status', 'no run log')}, "
        f"{log.get('runtime_s', 0):.1f} s, {cost:.4f} USD, "
        f"{judged} of {len(entries)} sentences judged"
    ]
    for entry in entries:
        sentence = entry["sentence_id"]
        decision = decisions.get(sentence, {})
        evidence = entry["evidence"]
        if evidence:
            mechanism = str(decision.get("mechanism") or "none")
            source = urlsplit(evidence["url"]).hostname or evidence["url"]
            quote = evidence["quote"]
            shown = quote if len(quote) <= _QUOTE_CHARS else quote[:_QUOTE_CHARS].rstrip() + "..."
            detail = f'"{shown}"'
        else:
            mechanism, source = "-", "-"
            if sentence in checkable and not checkable[sentence]:
                detail = "nothing to check in this sentence"
            else:
                detail = str(decision.get("reason") or "not researched")
        lines.append(
            f"{sentence:<4} {entry['judgement']:<15} {mechanism:<13} {source:<28} {detail}"
        )
    return lines


def _resolve(path: Path) -> Path:
    return path if (path / "output.json").exists() else path / "latest"


def main(argv: Sequence[str] | None = None) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)
    if len(arguments) != 1:
        sys.stderr.write("usage: python -m redflag.inspect <run directory | out/<story>>\n")
        return 2
    try:
        lines = summary(_resolve(Path(arguments[0])))
    except (OSError, ValueError, KeyError, TypeError) as exc:
        sys.stdout.write(f"cannot read a run in {arguments[0]}: {type(exc).__name__}: {exc}\n")
        return 1
    sys.stdout.write("\n".join(lines) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
