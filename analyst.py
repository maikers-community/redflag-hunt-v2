"""The entry point for the organiser's kit: one command, the story path as its only argument.

    python analyst.py stories/unseen.json            full run through the eight fixed steps
    python analyst.py stories/unseen.json --from 05  the same pages, read and judged anew
    python analyst.py --render out/<story_id>        rebuild the outputs from the stored steps
    python analyst.py --replay out/<story_id>        rebuild in memory and compare byte for byte

Run it with the project's environment (``make setup``, then ``.venv/bin/python analyst.py
...``). The steps are in ``src/redflag/kitrun.py``; the frame is the kit's
``rfh.pipeline.main``, the report this system's own, built from the stored steps.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path[:0] = [str(ROOT / "vendor" / "kit"), str(ROOT / "src"), str(ROOT)]

from rfh import pipeline  # noqa: E402 - the path is set above

from redflag import kitrun  # noqa: E402

if __name__ == "__main__":
    pipeline.main(kitrun.steps(ROOT), kitrun.render)
