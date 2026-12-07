"""From the bytes of a page to its text: HTML, PDF and plain text (assumption U7)."""

from __future__ import annotations

import io
import json
import os
import sys
import time
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pypdf import PdfReader, PdfWriter

from kit_shim import extract
from kit_shim.extract import (
    ExtractionError,
    html_to_text,
    pdf_to_text,
    pdf_to_text_apart,
    plain_to_text,
    read_pdf_apart,
)
from tests.doubles import make_pdf

PAGE = """<!doctype html>
<html><head><title>Not part of the text</title>
<style>p { color: red }</style>
<script>var markup = "<p>never shown</p>";</script>
</head>
<body>
<h1>Annual   report</h1>
<p>Revenue grew to <b>12.4</b> million&nbsp;euros
   in 2025.</p>
<p>H<sub>2</sub>O &amp; more</p>
<ul><li>one</li><li>two</li></ul>
<table><tr><th>Year</th><th>Staff</th></tr><tr><td>2025</td><td>140</td></tr></table>
<noscript>Please enable scripts.</noscript>
<!-- a comment -->
<div>first<br>second</div>
</body></html>
"""


def test_html_becomes_one_line_per_block_of_text() -> None:
    assert html_to_text(PAGE.encode("utf-8"), charset="utf-8").split("\n") == [
        "Annual report",
        "Revenue grew to 12.4 million euros in 2025.",
        "H2O & more",
        "one",
        "two",
        "Year Staff",
        "2025 140",
        "first",
        "second",
    ]


def test_invisible_characters_inside_words_are_dropped() -> None:
    soft_hyphen, zero_width = "\N{SOFT HYPHEN}", "\N{ZERO WIDTH SPACE}"
    html = f"<p>Jahres{soft_hyphen}abschluss und Um{zero_width}satz</p>"
    assert html_to_text(html.encode("utf-8"), charset=None) == "Jahresabschluss und Umsatz"


def test_markup_that_is_never_closed_does_not_swallow_the_page() -> None:
    assert html_to_text(b"<p>one<p>two<div>three", charset=None) == "one\ntwo\nthree"
    assert html_to_text(b"plain words, no markup", charset=None) == "plain words, no markup"
    assert html_to_text(b"", charset=None) == ""


EURO_AND_UMLAUT = b"<p>Umsatz: 5 Mio. \x80, Gr\xf6\xdfe</p>"  # Windows-1252 bytes
EXPECTED = (
    "Umsatz: 5 Mio. \N{EURO SIGN}, "
    "Gr\N{LATIN SMALL LETTER O WITH DIAERESIS}\N{LATIN SMALL LETTER SHARP S}e"
)


@pytest.mark.parametrize("label", ["windows-1252", "cp1252", "ISO-8859-1", "latin-1", "ascii"])
def test_a_declared_western_charset_is_read_as_windows_1252(label: str) -> None:
    """Pages that say Latin-1 routinely contain the Windows characters; browsers know."""
    assert html_to_text(EURO_AND_UMLAUT, charset=label) == EXPECTED


def test_the_charset_can_come_from_a_meta_tag() -> None:
    for meta in (
        b'<meta charset="windows-1252">',
        b"<meta charset=windows-1252>",
        b'<META HTTP-EQUIV="Content-Type" CONTENT="text/html; charset=ISO-8859-1">',
    ):
        page = b"<html><head>" + meta + b"</head>" + EURO_AND_UMLAUT
        assert html_to_text(page, charset=None) == EXPECTED


def test_a_charset_that_is_neither_utf_8_nor_western_needs_its_declaration() -> None:
    """In ISO-8859-15 the byte A4 is the euro sign; read as Windows-1252 it is another one."""
    body = b"<p>5 Mio. \xa4</p>"
    expected = "5 Mio. \N{EURO SIGN}"
    assert html_to_text(body, charset="ISO-8859-15") == expected
    assert html_to_text(b'<meta charset="iso-8859-15">' + body, charset=None) == expected
    assert html_to_text(body, charset=None) != expected
    # What the server declares beats what the page says about itself.
    assert html_to_text(b'<meta charset="utf-16">' + body, charset="ISO-8859-15") == expected


def test_a_byte_order_mark_beats_what_the_server_says() -> None:
    text = "<p>Gr\N{LATIN SMALL LETTER O WITH DIAERESIS}\N{LATIN SMALL LETTER SHARP S}e</p>"
    expected = "Gr\N{LATIN SMALL LETTER O WITH DIAERESIS}\N{LATIN SMALL LETTER SHARP S}e"
    assert html_to_text(b"\xef\xbb\xbf" + text.encode("utf-8"), charset="windows-1252") == expected
    assert html_to_text(text.encode("utf-16"), charset="utf-8") == expected


def test_bytes_that_are_not_what_they_claim_are_still_read() -> None:
    assert html_to_text(EURO_AND_UMLAUT, charset="utf-8") == EXPECTED
    assert html_to_text(EURO_AND_UMLAUT, charset=None) == EXPECTED
    assert html_to_text(EURO_AND_UMLAUT, charset="no-such-charset") == EXPECTED


@given(st.binary(max_size=2000))
def test_any_bytes_give_clean_lines(raw: bytes) -> None:
    _assert_clean(html_to_text(raw, charset=None))
    _assert_clean(plain_to_text(raw, charset=None))


@given(st.text(max_size=2000))
def test_any_text_gives_clean_lines(text: str) -> None:
    _assert_clean(html_to_text(text.encode("utf-8", errors="replace"), charset="utf-8"))


def _assert_clean(text: str) -> None:
    for line in text.split("\n") if text else []:
        assert line, "an empty line"
        assert line == " ".join(line.split()), "untidy spacing"
        assert all(character.isprintable() for character in line), repr(line)


def test_plain_text_keeps_its_lines() -> None:
    raw = b"first  line\r\n\r\n\tsecond line\x00\n"
    assert plain_to_text(raw, charset="utf-8") == "first line\nsecond line"


# --- PDF -------------------------------------------------------------------------------------

LINES = [
    [
        "Revenue grew to 12.4 million euros in 2025.",
        "Die Gr\N{LATIN SMALL LETTER O WITH DIAERESIS}\N{LATIN SMALL LETTER SHARP S}e des Marktes"
        " (EMEA) betr\N{LATIN SMALL LETTER A WITH DIAERESIS}gt 3,2 Mrd. Euro.",
    ],
    ["Second page, last line."],
]


def test_a_pdf_becomes_one_line_per_page() -> None:
    assert pdf_to_text(make_pdf(LINES)).split("\n") == [
        f"{LINES[0][0]} {LINES[0][1]}",
        "Second page, last line.",
    ]


def test_only_the_first_pages_of_a_long_pdf_are_read() -> None:
    document = make_pdf([[f"Page {number}."] for number in range(1, 8)])
    assert pdf_to_text(document, max_pages=3) == "Page 1.\nPage 2.\nPage 3."


def test_reading_a_pdf_stops_when_its_time_is_up() -> None:
    ticks = iter(range(0, 1000, 4))  # every look at the clock is four seconds later
    document = make_pdf([[f"Page {number}."] for number in range(1, 8)])
    text = pdf_to_text(document, budget_s=10.0, clock=lambda: float(next(ticks)))
    assert text.split("\n") == ["Page 1.", "Page 2."]


@pytest.mark.parametrize(
    "broken", [b"", b"%PDF-1.4\nthis is not a pdf", make_pdf(LINES)[:400], b"<html>no</html>"]
)
def test_a_broken_pdf_is_reported_and_nothing_else_happens(broken: bytes) -> None:
    with pytest.raises(ExtractionError):
        pdf_to_text(broken)


def test_a_pdf_that_needs_a_password_is_reported() -> None:
    writer = PdfWriter(clone_from=PdfReader(io.BytesIO(make_pdf(LINES))))
    writer.encrypt(user_password="secret", algorithm="RC4-128")
    locked = io.BytesIO()
    writer.write(locked)
    with pytest.raises(ExtractionError, match="password"):
        pdf_to_text(locked.getvalue())


def test_a_pdf_without_text_is_reported() -> None:
    with pytest.raises(ExtractionError, match="no text"):
        pdf_to_text(make_pdf([[""], [" "]]))


# --- A PDF is read in a process of its own (feature F-088) -----------------------------------


def test_a_pdf_read_in_a_process_of_its_own_gives_the_same_text() -> None:
    document = make_pdf([[f"Page {number}."] for number in range(1, 8)])
    assert pdf_to_text_apart(document, max_pages=3) == pdf_to_text(document, max_pages=3)
    assert pdf_to_text_apart(document, max_pages=3) == "Page 1.\nPage 2.\nPage 3."


def test_the_process_that_reads_a_pdf_also_says_when_it_was_made() -> None:
    writer = PdfWriter(clone_from=PdfReader(io.BytesIO(make_pdf([["One page."]]))))
    writer.add_metadata({"/CreationDate": "D:20260212093000+01'00'"})
    buffer = io.BytesIO()
    writer.write(buffer)
    assert read_pdf_apart(buffer.getvalue()) == ("One page.", "D:20260212093000+01'00'")
    assert read_pdf_apart(make_pdf([["One page."]])) == ("One page.", None)
    # What the other process says is checked like anything that comes from outside.
    for odd in ('{"text": "x", "created": 5}', '{"text": "x", "created": ""}', '{"text": "x"}'):
        command = [sys.executable, "-c", f"print({odd!r})"]
        assert read_pdf_apart(b"%PDF-1.4", command=command) == ("x", None)


def test_a_pdf_that_hangs_its_reader_is_abandoned_after_its_time_limit(tmp_path: Path) -> None:
    """The budget of ``pdf_to_text`` is looked at between two pages. A page that the
    library never finishes is beyond it; a process can be killed."""
    mark = tmp_path / "pid"
    hanging = "import os, sys, time; open(sys.argv[1], 'w').write(str(os.getpid())); time.sleep(60)"
    started = time.monotonic()
    with pytest.raises(ExtractionError, match=r"within 0\.4 seconds"):
        pdf_to_text_apart(
            b"%PDF-1.4", kill_after_s=0.4, command=[sys.executable, "-c", hanging, str(mark)]
        )
    assert time.monotonic() - started < 3.0
    reader = int(mark.read_text(encoding="utf-8"))
    with pytest.raises(ProcessLookupError):
        os.kill(reader, 0)


def test_what_is_wrong_with_a_pdf_is_said_by_the_process_that_read_it() -> None:
    with pytest.raises(ExtractionError, match="cannot be read"):
        pdf_to_text_apart(b"%PDF-1.4\nthis is not a pdf")


@pytest.mark.parametrize(
    "command",
    [
        [sys.executable, "-c", "print('not json')"],
        [sys.executable, "-c", "print('[1, 2]')"],
        [sys.executable, "-c", 'import sys; print(\'{"text": "x"}\'); sys.exit(3)'],
        [sys.executable, "-c", "print('{\"text\": 5}')"],
        ["/nonexistent/reader"],
    ],
)
def test_a_reader_that_fails_is_an_extraction_error_and_nothing_else(command: list[str]) -> None:
    with pytest.raises(ExtractionError):
        pdf_to_text_apart(b"%PDF-1.4", command=command)


def test_the_reading_process_takes_the_pdf_and_gives_its_text_or_its_error(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """What runs in the other process, run here."""

    class Stdin:
        def __init__(self, raw: bytes) -> None:
            self.buffer = io.BytesIO(raw)

    document = make_pdf([[f"Page {number}."] for number in range(1, 4)])
    monkeypatch.setattr(sys, "argv", ["extract.py", "2", "20"])
    monkeypatch.setattr(sys, "stdin", Stdin(document))
    assert extract.read_for_parent() == 0
    assert json.loads(capsys.readouterr().out) == {"text": "Page 1.\nPage 2.", "created": None}
    monkeypatch.setattr(sys, "stdin", Stdin(b"no pdf"))
    assert extract.read_for_parent() == 0
    assert "cannot be read" in json.loads(capsys.readouterr().out)["error"]
