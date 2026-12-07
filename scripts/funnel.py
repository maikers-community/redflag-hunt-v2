"""Where an evaluation run loses its points, stage by stage.

usage: python scripts/funnel.py <evals/runs/RUN> [--set bench/dev] [--cache .cache/replay]

Prints, for the key items of the run that do not score in full, the stage of the
pipeline at which each is lost (``redflag.funnel``). Without the cache that the run was
made with, the items without a counting quote among their candidates are listed as one
group: which of them a search lost and which the reader, only the pages' texts say.
Exit code 1 when the run has no scores.
"""

from __future__ import annotations

import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(_ROOT / "src"), str(_ROOT)]

from redflag.funnel import as_text, funnel, pages_of  # noqa: E402 - path set above


def main(arguments: list[str]) -> int:
    options = {"--set": str(_ROOT / "bench" / "dev"), "--cache": str(_ROOT / ".cache" / "replay")}
    rest: list[str] = []
    index = 0
    while index < len(arguments):
        if arguments[index] in options and index + 1 < len(arguments):
            options[arguments[index]] = arguments[index + 1]
            index += 2
        else:
            rest.append(arguments[index])
            index += 1
    if len(rest) != 1:
        sys.stderr.write(__doc__ or "")
        return 2
    run_dir = Path(rest[0])
    if not (run_dir / "scores.json").is_file():
        sys.stderr.write(f"{run_dir} holds no scores.json: not an evaluation run\n")
        return 1
    cache = Path(options["--cache"])
    result = funnel(run_dir, Path(options["--set"]), pages_of(cache if cache.is_dir() else None))
    sys.stdout.write(as_text(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
