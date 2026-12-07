"""Put the estimates of p and q of an evaluation run beside what turned out (brief 6.6).

usage: python scripts/calibrate.py <evals/runs/RUN> [--plot docs/calibration.svg]

Writes ``calibration.md`` into the run directory and, with ``--plot``, the reliability
plot to the path given. The run has to be one whose pipeline decided with the policy of
milestone D5: its traces hold a ``policy`` event for every decided sentence. Exit code 1
when the run holds no such event.
"""

from __future__ import annotations

import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(_ROOT / "src"), str(_ROOT)]

from redflag.calibrate import as_markdown, as_svg, calibrate  # noqa: E402 - path set above


def main(arguments: list[str]) -> int:
    plot: Path | None = None
    if "--plot" in arguments:
        at = arguments.index("--plot")
        if at + 1 >= len(arguments):
            sys.stderr.write(__doc__ or "")
            return 2
        plot = Path(arguments[at + 1])
        arguments = arguments[:at] + arguments[at + 2 :]
    if len(arguments) != 1:
        sys.stderr.write(__doc__ or "")
        return 2
    run_dir = Path(arguments[0])
    if not (run_dir / "scores.json").is_file():
        sys.stderr.write(f"{run_dir} holds no scores.json: not an evaluation run\n")
        return 2
    p, q = calibrate(run_dir)
    if not p.points:
        sys.stderr.write(
            f"{run_dir} holds no decision of the policy: the run is older than milestone D5\n"
        )
        return 1
    page = as_markdown(run_dir.name, p, q)
    (run_dir / "calibration.md").write_text(page, encoding="utf-8")
    if plot is not None:
        plot.parent.mkdir(parents=True, exist_ok=True)
        plot.write_text(as_svg(run_dir.name, p, q), encoding="utf-8")
    sys.stdout.write(page)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
