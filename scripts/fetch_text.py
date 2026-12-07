"""Print the canonical text of a page, the way a run sees it.

usage: python scripts/fetch_text.py [--lines] <url>...

A quote counts only if it is in this text (brief 6.3). Use it when writing a benchmark
key or when checking a quote by hand. ``--lines`` numbers the lines for orientation;
copy quotes from the output without it.

The page is fetched with the authoritative fetch helper: the organiser's once the kit
is installed, the stand-in until then.
"""

from __future__ import annotations

import sys
from collections.abc import Sequence
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(_ROOT / "src"), str(_ROOT)]

from redflag.evidence import Page  # noqa: E402 - the import path is set just above
from redflag.interfaces import FetchPort  # noqa: E402
from redflag.kit import load_kit  # noqa: E402


def main(argv: Sequence[str] | None = None, fetch: FetchPort | None = None) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)
    numbered = "--lines" in arguments
    urls = [argument for argument in arguments if argument != "--lines"]
    if not urls:
        sys.stderr.write("usage: python scripts/fetch_text.py [--lines] <url>...\n")
        return 2
    fetch = load_kit(_ROOT).fetch if fetch is None else fetch
    failed = False
    for url in urls:
        page = fetch.fetch(url)
        lines = page.text.split("\n") if page.text else []
        header = [
            f"url: {page.url}",
            f"final_url: {page.final_url}",
            f"status: {page.status} {page.content_type or ''}".rstrip(),
        ]
        if page.ok:
            digest = Page.of(page.url, page.text).sha256
            header.append(f"text: {len(page.text.split())} words, {len(lines)} lines, {digest}")
        else:
            header.append(f"error: {page.error}")
            failed = True
        if numbered:
            lines = [f"{number:4d}  {line}" for number, line in enumerate(lines, start=1)]
        sys.stdout.write("\n".join([*header, "---", *lines]) + "\n")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
