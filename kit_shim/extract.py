"""From the bytes of a page to its text (assumption U7: static HTML and PDF, no scripts).

What these functions return is the canonical text of a page while the stand-in is in
use: one line per block of text, single spaces, nothing invisible. Quotes are cut from
it and validated against it (brief 6.3). The organiser's fetch helper will have its own
idea of a page's text; from kit intake on, that one counts and this module only serves
tests.
"""

from __future__ import annotations

import codecs
import io
import json
import logging
import re
import subprocess
import sys
import time
import unicodedata
from collections.abc import Callable, Sequence
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

from pypdf import PdfReader

MAX_PDF_PAGES = 60
PDF_BUDGET_S = 20.0
#: Seconds after which the process that reads a PDF is killed: the budget for reading,
#: and time for the process to start and to hand over the text.
PDF_KILL_AFTER_S = PDF_BUDGET_S + 10.0

# pypdf reports oddities of a file through the logging module. Without this they land
# on the terminal of a run.
logging.getLogger("pypdf").setLevel(logging.CRITICAL)

#: Elements whose content is never part of what a reader sees as text.
_SKIPPED = frozenset(
    {
        "script",
        "style",
        "noscript",
        "template",
        "head",
        "svg",
        "math",
        "iframe",
        "object",
        "canvas",
        "select",
        "textarea",
    }
)
#: Elements that start and end a line.
_BLOCKS = frozenset(
    {
        "address",
        "article",
        "aside",
        "blockquote",
        "body",
        "br",
        "caption",
        "dd",
        "details",
        "dialog",
        "div",
        "dl",
        "dt",
        "fieldset",
        "figcaption",
        "figure",
        "footer",
        "form",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "header",
        "hr",
        "html",
        "li",
        "main",
        "nav",
        "ol",
        "p",
        "pre",
        "section",
        "summary",
        "table",
        "tbody",
        "tfoot",
        "thead",
        "title",
        "tr",
        "ul",
    }
)
#: Table cells sit on one line, a space apart.
_CELLS = frozenset({"td", "th"})

_META_CHARSET = re.compile(rb"""<meta[^>]*?charset\s*=\s*["']?\s*([A-Za-z0-9_.:-]+)""", re.I)
# What a page calls Latin-1 or ASCII is Windows-1252 in practice, and browsers read it so.
_WESTERN = frozenset({"iso8859-1", "ascii", "cp1252"})


class ExtractionError(Exception):
    """The bytes could not be turned into text."""


class _Cleaner(dict[int, str | None]):
    """A translation table, filled in as characters are met.

    Every kind of white space becomes a space, and so does a control character.
    Characters without width (soft hyphens, zero-width marks, private-use glyphs of
    icon fonts) are dropped, so that a word reads the way it looks.
    """

    def __missing__(self, codepoint: int) -> str | None:
        character = chr(codepoint)
        cleaned: str | None
        if character.isspace() or unicodedata.category(character) == "Cc":
            cleaned = " "
        elif character.isprintable():
            cleaned = character
        else:
            cleaned = None
        self[codepoint] = cleaned
        return cleaned


_CLEAN = _Cleaner()


def clean_line(text: str) -> str:
    """One line of canonical text: visible characters, single spaces, no line breaks."""
    return " ".join(text.translate(_CLEAN).split())


def decode(raw: bytes, charset: str | None) -> str:
    """Decode the bytes of a page. Never raises: what cannot be read becomes U+FFFD."""
    for mark, encoding in (
        (codecs.BOM_UTF8, "utf-8-sig"),
        (codecs.BOM_UTF16_LE, "utf-16"),
        (codecs.BOM_UTF16_BE, "utf-16"),
    ):
        if raw.startswith(mark):
            return raw.decode(encoding, errors="replace")
    declared = charset
    if not declared:
        found = _META_CHARSET.search(raw[:4096])
        declared = found.group(1).decode("ascii", errors="replace") if found else None
    if declared:
        try:
            name = codecs.lookup(declared.strip()).name
        except LookupError:
            name = ""
        if name and name not in _WESTERN and name != "utf-8":
            return raw.decode(name, errors="replace")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("cp1252", errors="replace")


class _TextBuilder(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.lines: list[str] = []
        self._parts: list[str] = []
        self._skipping: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in _SKIPPED:
            self._skipping.append(tag)
        elif tag in _BLOCKS:
            self._end_line()

    def handle_endtag(self, tag: str) -> None:
        if tag in _SKIPPED:
            if tag in self._skipping:
                # Close everything opened inside it as well: markup is often unbalanced.
                while self._skipping.pop() != tag:
                    pass
        elif tag in _BLOCKS:
            self._end_line()
        elif tag in _CELLS:
            self._parts.append(" ")

    def handle_data(self, data: str) -> None:
        if not self._skipping:
            self._parts.append(data)

    def finish(self) -> list[str]:
        self._end_line()
        return self.lines

    def _end_line(self) -> None:
        line = clean_line("".join(self._parts))
        self._parts.clear()
        if line:
            self.lines.append(line)


def html_to_text(raw: bytes, *, charset: str | None) -> str:
    """The visible text of an HTML page, one line per block. Never raises."""
    builder = _TextBuilder()
    try:
        builder.feed(decode(raw, charset))
        builder.close()
    except Exception:  # noqa: BLE001 - broken markup must still yield what was read so far
        pass
    return "\n".join(builder.finish())


def plain_to_text(raw: bytes, *, charset: str | None) -> str:
    """A plain-text document, line by line. Never raises."""
    lines = (clean_line(line) for line in decode(raw, charset).splitlines())
    return "\n".join(line for line in lines if line)


def pdf_created(raw: bytes) -> str | None:
    """The ``CreationDate`` of a PDF as the file writes it, or ``None``. Never raises."""
    try:
        info = PdfReader(io.BytesIO(raw)).metadata
        written = info.get("/CreationDate") if info is not None else None
    except Exception:  # noqa: BLE001 - a date that cannot be read is no date
        return None
    return str(written) if written else None


def pdf_to_text(
    raw: bytes,
    *,
    max_pages: int = MAX_PDF_PAGES,
    budget_s: float = PDF_BUDGET_S,
    clock: Callable[[], float] = time.monotonic,
) -> str:
    """The text of a PDF, one line per page. Raises ``ExtractionError`` when there is none.

    Only the first ``max_pages`` pages are read, and reading stops when ``budget_s``
    seconds have passed: a long report must not use up the time of a run.
    """
    started = clock()
    lines: list[str] = []
    try:
        reader = PdfReader(io.BytesIO(raw))
        if reader.is_encrypted and not reader.decrypt(""):
            raise ExtractionError("the PDF needs a password")
        for number, page in enumerate(reader.pages):
            if number >= max_pages or clock() - started >= budget_s:
                break
            line = clean_line(page.extract_text() or "")
            if line:
                lines.append(line)
    except ExtractionError:
        raise
    except Exception as exc:
        raise ExtractionError(f"the PDF cannot be read ({type(exc).__name__}: {exc})") from exc
    if not lines:
        raise ExtractionError("the PDF contains no text (it may be a scan)")
    return "\n".join(lines)


def read_pdf_apart(
    raw: bytes,
    *,
    max_pages: int = MAX_PDF_PAGES,
    budget_s: float = PDF_BUDGET_S,
    kill_after_s: float = PDF_KILL_AFTER_S,
    command: Sequence[str] | None = None,
) -> tuple[str, str | None]:
    """The text of a PDF as ``pdf_to_text`` gives it and its ``CreationDate``, read in a
    process of its own.

    ``pdf_to_text`` looks at its budget between two pages. A page that the library never
    finishes, because the file leads it in a circle, is beyond that, and a thread that
    reads it cannot be stopped. A process can be killed (feature F-088): after
    ``kill_after_s`` seconds this one is, and the PDF counts as unreadable. The process
    of a run does not parse a PDF at all.
    """
    if command is None:
        # This file, run as a program: "-I" keeps the caller's directory and
        # environment off its import path.
        reader = str(Path(__file__).resolve())
        command = [sys.executable, "-I", reader, str(max_pages), str(budget_s)]
    try:
        done = subprocess.run(
            command, input=raw, capture_output=True, timeout=kill_after_s, check=False
        )
    except subprocess.TimeoutExpired:
        raise ExtractionError(
            f"the PDF could not be read within {kill_after_s:g} seconds"
        ) from None
    except OSError as exc:
        raise ExtractionError(f"the PDF reader could not be started ({exc})") from exc
    try:
        answer = json.loads(done.stdout)
    except ValueError:
        answer = None
    if done.returncode != 0 or not isinstance(answer, dict):
        raise ExtractionError(f"the PDF reader failed (exit code {done.returncode})")
    text, created = answer.get("text"), answer.get("created")
    if isinstance(text, str):
        return text, created if isinstance(created, str) and created else None
    raise ExtractionError(str(answer.get("error") or "the PDF reader gave no text"))


def pdf_to_text_apart(raw: bytes, **how: Any) -> str:
    """The text alone of what ``read_pdf_apart`` reads."""
    return read_pdf_apart(raw, **how)[0]


def read_for_parent() -> int:
    """What the reading process does: a PDF on its input, one line of JSON on its output."""
    max_pages, budget_s = int(sys.argv[1]), float(sys.argv[2])
    raw = sys.stdin.buffer.read()
    answer: dict[str, str | None]
    try:
        text = pdf_to_text(raw, max_pages=max_pages, budget_s=budget_s)
        answer = {"text": text, "created": pdf_created(raw)}
    except ExtractionError as exc:
        answer = {"error": str(exc)}
    sys.stdout.write(json.dumps(answer))
    return 0


if __name__ == "__main__":  # pragma: no cover - runs in the process that reads a PDF
    sys.exit(read_for_parent())
