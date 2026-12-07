"""When a page was published (brief 6.4, feature F-060).

A page published after the cutoff is not cited. The day comes from where a page states
it: its meta tags, a line near its top, the properties of a PDF, or the date a search
engine shows next to it.
"""

from __future__ import annotations

from datetime import date

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from redflag import pubdate

AE = "\N{LATIN SMALL LETTER A WITH DIAERESIS}"
OE = "\N{LATIN SMALL LETTER O WITH DIAERESIS}"
E_ACUTE = "\N{LATIN SMALL LETTER E WITH ACUTE}"
U_CIRC = "\N{LATIN SMALL LETTER U WITH CIRCUMFLEX}"
DAY = date(2026, 12, 2)

# --- Meta tags -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "head",
    [
        '<meta property="article:published_time" content="2026-12-02T08:15:00+01:00">',
        "<meta content='2026-12-02T08:15:00Z' property='article:published_time' />",
        '<meta property="og:article:published_time" content="2026-12-02">',
        '<meta name="date" content="2026-12-02">',
        '<meta name="DC.date.issued" content="2026-12-02T07:00">',
        '<meta name="dcterms.created" content="2026-12-02">',
        '<meta name="pubdate" content="20261202">',
        '<meta name="parsely-pub-date" content="2026-12-02T08:15:00Z">',
        '<meta name="sailthru.date" content="2026-12-02 08:15:00">',
        '<meta itemprop="datePublished" content="2026-12-02">',
        '<META NAME="Date" CONTENT="2026-12-02">',
        '<script type="application/ld+json">{"@type": "NewsArticle",'
        ' "dateModified": "2026-12-05T10:00:00Z", "datePublished": "2026-12-02T08:15:00+01:00"}'
        "</script>",
        '<script type="application/ld+json">{"@graph": [{"@type": "WebPage",'
        ' "datePublished" : "2026-12-02"}]}</script>',
    ],
)
def test_the_day_is_read_from_a_meta_tag(head: str) -> None:
    html = f"<html><head><title>News</title>{head}</head><body><p>Text</p></body></html>"
    assert pubdate.from_html(html) == DAY


@pytest.mark.parametrize(
    "tag",
    [
        '<time datetime="2026-12-02T08:15" pubdate>2 Dec</time>',
        '<time itemprop="datePublished" datetime="2026-12-02">2 Dec</time>',
        '<time class="entry-date published" datetime="2026-12-02T08:15:00+01:00">2 Dec</time>',
        '<TIME DATETIME="2026-12-02" PUBDATE>2 Dec</TIME>',
    ],
)
def test_a_time_element_that_says_publication_is_read_when_no_meta_tag_says_it(tag: str) -> None:
    assert pubdate.from_html(f"<html><body><article>{tag}</article></body>") == DAY


@pytest.mark.parametrize(
    "tag",
    [
        '<time datetime="2026-12-02T08:15">2 Dec</time>',
        '<time class="updated" datetime="2026-12-02">2 Dec</time>',
        '<time itemprop="dateModified" datetime="2026-12-02">2 Dec</time>',
        "<time pubdate>2 Dec</time>",
    ],
)
def test_a_time_element_that_does_not_say_publication_is_not_believed(tag: str) -> None:
    """Review of D2. A page carries many times: of a change, of a comment, of the next
    article in a list."""
    assert pubdate.from_html(f"<html><body><article>{tag}</article></body>") is None


def test_the_day_of_publication_counts_and_not_the_day_of_a_change() -> None:
    html = (
        '<head><meta property="article:modified_time" content="2026-12-05T10:00:00Z">'
        '<meta property="og:updated_time" content="2026-12-06">'
        '<meta property="article:published_time" content="2026-11-20T10:00:00Z"></head>'
    )
    assert pubdate.from_html(html) == date(2026, 11, 20)
    assert pubdate.from_html('<meta property="article:modified_time" content="2026-12-05">') is None


def test_the_tag_that_names_publication_wins_over_a_vaguer_one() -> None:
    html = (
        '<meta name="date" content="2026-12-05">'
        '<meta property="article:published_time" content="2026-12-02">'
        '<time datetime="2026-12-07">later</time>'
    )
    assert pubdate.from_html(html) == DAY


@pytest.mark.parametrize(
    "html",
    [
        "",
        "<html><head><title>No date</title></head><body>12 people</body></html>",
        '<meta property="article:published_time" content="soon">',
        '<meta property="article:published_time" content="2026-13-45">',
        '<meta property="article:published_time">',
        '<meta name="date" content="0000-00-00">',
        '<time datetime="PT2H30M">a duration</time>',
        '<script type="application/ld+json">{"datePublished": 20261202}</script>',
    ],
)
def test_a_page_without_a_readable_day_has_none(html: str) -> None:
    assert pubdate.from_html(html) is None


# --- A line of the page ----------------------------------------------------------------------


@pytest.mark.parametrize(
    "line",
    [
        "Published: 2 December 2026",
        "Published on December 2, 2026",
        "Posted Dec 2, 2026 by the newsroom",
        "2 Dec 2026",
        "December 2nd, 2026",
        "By Jane Doe | 2 December 2026 | 3 min read",
        "Ver" + "\N{LATIN SMALL LETTER O WITH DIAERESIS}" + "ffentlicht am 2. Dezember 2026",
        "Ver" + "\N{LATIN SMALL LETTER O WITH DIAERESIS}" + "ffentlicht: 02.12.2026",
        "02.12.2026, 08:15 Uhr",
        "2. Dez. 2026",
        "Mittwoch, 2. Dezember 2026",
        "Erschienen am 2.12.2026",
        f"Publi{E_ACUTE} le 2 d{E_ACUTE}cembre 2026",
        f"2 d{E_ACUTE}c. 2026",
        "2026-12-02",
        "2026-12-02T08:15:00+01:00",
    ],
)
def test_the_day_is_read_from_a_line_near_the_top(line: str) -> None:
    text = "\n".join(["Newsroom", "Home News Markets", line, "A headline about sensors", "Body."])
    assert pubdate.from_text(text) == DAY


@pytest.mark.parametrize(
    ("line", "day"),
    [
        (f"1. M{AE}rz 2026", date(2026, 3, 1)),
        (f"1 ao{U_CIRC}t 2026", date(2026, 8, 1)),
        (f"12 f{E_ACUTE}vrier 2026", date(2026, 2, 12)),
        ("Sept. 30, 2026", date(2026, 9, 30)),
        ("31. Oktober 2026", date(2026, 10, 31)),
        ("3 Mai 2026", date(2026, 5, 3)),
    ],
)
def test_the_names_of_the_months_in_three_languages(line: str, day: date) -> None:
    assert pubdate.from_text(line) == day


def test_a_date_in_a_sentence_is_not_the_day_of_publication() -> None:
    """A text says when things happened. Only a short line of its own is a byline."""
    text = (
        "Company news\n"
        "The annual meeting will take place on 2 December 2026 in Munich, the board said in"
        " its invitation to the shareholders of the company.\n"
    )
    assert pubdate.from_text(text) is None


def test_the_day_of_a_change_and_the_day_of_a_visit_are_not_the_day_of_publication() -> None:
    for line in (
        "Last updated: 2 December 2026",
        "Updated 2 December 2026",
        "Zuletzt aktualisiert am 2. Dezember 2026",
        "Diese Seite wurde zuletzt am 2. Dezember 2026 um 14:07 Uhr bearbeitet.",
        "Stand: 2. Dezember 2026",
        "Abgerufen am 2. Dezember 2026",
        "Retrieved 2 December 2026",
        "Copyright 2026",
    ):
        assert pubdate.from_text(f"Encyclopaedia\n{line}\nText") is None, line


def test_a_line_that_calls_itself_the_date_is_believed_before_a_bare_one() -> None:
    text = "Events\n2 November 2026\nPublished: 2 December 2026\nA headline\n"
    assert pubdate.from_text(text) == DAY
    assert pubdate.from_text("Events\n2 November 2026\nA headline\n") == date(2026, 11, 2)
    two = "Events\n2 November 2026\n5 November 2026\nA headline\n"
    assert pubdate.from_text(two) == date(2026, 11, 2), "of two bare dates, the first"


def test_a_year_that_no_web_page_can_be_from_is_no_date() -> None:
    assert pubdate.from_text("14 October 1066") is None
    assert pubdate.from_text("01.01.2500") is None
    assert pubdate.from_pdf("D:00010101000000") is None
    assert pubdate.from_text("31 December 1989") is None
    assert pubdate.from_text("1 January 1990") == date(1990, 1, 1)


@pytest.mark.parametrize(
    ("line", "day"),
    [
        ("Published Dec 3, 2026 | Updated Dec 4, 2026", date(2026, 12, 3)),
        (f"Ver{OE}ffentlicht: 03.12.2026, zuletzt aktualisiert: 04.12.2026", date(2026, 12, 3)),
        ("Updated: 5 December 2026 \N{EN DASH} First published: 2 December 2026", DAY),
        ("2 December 2026, updated 5 December 2026", DAY),
        ("Aktualisiert am 5.12.2026, erschienen am 2.12.2026", DAY),
    ],
)
def test_a_line_that_names_both_days_gives_the_day_of_publication(line: str, day: date) -> None:
    """Review of D2: such a line was thrown away whole, and a page published after the
    cutoff passed."""
    assert pubdate.from_text(f"Newsroom\n{line}\nA headline\n") == day


def test_a_date_that_follows_a_word_for_a_change_is_never_the_day_of_publication() -> None:
    for line in (
        "Last modified date: 2 December 2026",
        "Updated on 2 December 2026 at 10:00",
        "Zuletzt ge\N{LATIN SMALL LETTER A WITH DIAERESIS}ndert am 2. Dezember 2026",
    ):
        assert pubdate.from_text(line) is None, line


def test_a_day_that_has_not_come_is_not_a_day_of_publication() -> None:
    """Review of D2: a headline names the day of a coming event."""
    headline = "Acme to report fourth-quarter results on January 28, 2027"
    today = date(2026, 12, 6)
    assert pubdate.from_text(headline, today=today) is None
    assert pubdate.from_text(f"{headline}\n1 December 2026\n", today=today) == date(2026, 12, 1)
    assert pubdate.from_text("6 December 2026", today=today) == today, "today has come"
    meta = '<meta property="article:published_time" content="2027-01-28T08:00:00Z">'
    assert pubdate.from_html(meta, today=today) is None
    assert pubdate.from_html(meta) == date(2027, 1, 28), "without a today, nothing is ruled out"


@pytest.mark.parametrize(
    "hostile",
    [
        "a" * 300_000,
        ("a" * 190 + "\n") * 39,
        "jan" * 100_000,
        ("1 " * 6 + "\n") * 40,
        "1. " + "a" * 300_000 + " 2026",
        " " * 300_000 + "2 December 2026",
    ],
)
def test_no_line_of_a_page_stalls_the_reading_of_its_date(hostile: str) -> None:
    """Review of D2, invariant I2. A page is untrusted, and a run has a deadline: one
    pattern took 13 seconds for a single long word."""
    import time

    started = time.perf_counter()
    pubdate.from_text(hostile)
    pubdate.from_listing(hostile[:10_000], today=date(2026, 12, 6))
    assert time.perf_counter() - started < 0.5


@pytest.mark.parametrize(
    "hostile",
    [
        "<meta" * 80_000,
        "<meta " + "a=b " * 100_000,
        "<time " * 70_000,
        "<time datetime" * 30_000,
        '"datePublished"' + " " * 300_000,
        '<meta content="' + "x" * 390_000,
    ],
)
def test_no_markup_stalls_the_reading_of_its_date(hostile: str) -> None:
    import time

    started = time.perf_counter()
    pubdate.from_html(hostile)
    assert time.perf_counter() - started < 0.5


def test_a_date_line_is_short_in_letters_too() -> None:
    """Twelve words can be very long ones: a line of addresses, or of anything."""
    assert pubdate.from_text("Published: 2 December 2026 " + "x" * 170) == DAY
    assert pubdate.from_text("Published: 2 December 2026 " + "x" * 180) is None


def test_only_the_first_lines_are_looked_at() -> None:
    body = "\n".join(f"Paragraph number {n} of the text." for n in range(60))
    assert pubdate.from_text(f"2 December 2026\n{body}") == DAY
    assert pubdate.from_text(f"{body}\n2 December 2026") is None


@pytest.mark.parametrize(
    "line",
    ["", "News", "12/02/2026", "02/12/2026", "31.02.2026", "2. Dezember", "Dezember 2026", "2026"],
)
def test_a_line_that_names_no_certain_day_gives_none(line: str) -> None:
    """Month first or day first: 02/12/2026 is two different days in two countries."""
    assert pubdate.from_text(line) is None


def test_a_day_with_slashes_is_read_when_only_one_order_is_possible() -> None:
    assert pubdate.from_text("25/11/2026") == date(2026, 11, 25)
    assert pubdate.from_text("11/25/2026") == date(2026, 11, 25)


# --- The properties of a PDF -----------------------------------------------------------------


@pytest.mark.parametrize(
    "written",
    [
        "D:20261202081500+01'00'",
        "D:20261202081500Z",
        "D:20261202",
        "20261202081500",
        "D:202612020815",
    ],
)
def test_the_day_a_pdf_was_made(written: str) -> None:
    assert pubdate.from_pdf(written) == DAY


@pytest.mark.parametrize("written", ["", "D:", "D:2026", "yesterday", "D:20261345", None])
def test_a_pdf_without_a_readable_day_has_none(written: str | None) -> None:
    assert pubdate.from_pdf(written) is None


# --- What a search engine shows next to a result ---------------------------------------------

TODAY = date(2026, 12, 6)


@pytest.mark.parametrize(
    ("shown", "day"),
    [
        ("Dec 2, 2026", DAY),
        ("2 Dec 2026", DAY),
        ("02.12.2026", DAY),
        ("2. Dez. 2026", DAY),
        ("2026-12-02", DAY),
        ("4 days ago", DAY),
        ("vor 4 Tagen", DAY),
        ("1 day ago", date(2026, 12, 5)),
        ("vor 1 Tag", date(2026, 12, 5)),
        ("yesterday", date(2026, 12, 5)),
        ("gestern", date(2026, 12, 5)),
        ("3 hours ago", TODAY),
        ("vor 3 Stunden", TODAY),
        ("20 minutes ago", TODAY),
        ("vor 20 Minuten", TODAY),
        ("2 weeks ago", date(2026, 11, 22)),
        ("vor 2 Wochen", date(2026, 11, 22)),
        ("il y a 4 jours", DAY),
    ],
)
def test_the_date_a_search_engine_shows(shown: str, day: date) -> None:
    assert pubdate.from_listing(shown, today=TODAY) == day


@pytest.mark.parametrize("shown", ["", None, "recently", "2 months ago", "vor 3 Monaten", "ago"])
def test_a_listing_without_a_certain_day_gives_none(shown: str | None) -> None:
    """A month has no fixed length: "2 months ago" names no day."""
    assert pubdate.from_listing(shown, today=TODAY) is None


# --- Any day -------------------------------------------------------------------------------

EN = ["January", "February", "March", "April", "May", "June", "July", "August", "September",
      "October", "November", "December"]  # fmt: skip
DE = ["Januar", "Februar", f"M{AE}rz", "April", "Mai", "Juni", "Juli", "August", "September",
      "Oktober", "November", "Dezember"]  # fmt: skip


@settings(max_examples=300)
@given(st.dates(min_value=date(1990, 1, 1), max_value=date(2035, 12, 31)), st.integers(0, 6))
def test_any_day_written_in_any_of_the_usual_ways_reads_back(day: date, way: int) -> None:
    written = [
        day.isoformat(),
        f"{day.day}. {DE[day.month - 1]} {day.year}",
        f"{day.day:02d}.{day.month:02d}.{day.year}",
        f"{EN[day.month - 1]} {day.day}, {day.year}",
        f"{day.day} {EN[day.month - 1][:3]} {day.year}",
        f"Published: {day.day} {EN[day.month - 1]} {day.year}",
        f"{day.isoformat()}T23:59:59+00:00",
    ][way]
    assert pubdate.from_text(written) == day
    meta = f'<meta property="article:published_time" content="{day.isoformat()}T12:00:00Z">'
    assert pubdate.from_html(meta) == day
    assert pubdate.from_pdf(f"D:{day:%Y%m%d}120000Z") == day


@settings(max_examples=200)
@given(st.text(max_size=200))
def test_no_text_makes_the_readers_fail(text: str) -> None:
    for reader in (pubdate.from_html, pubdate.from_text, pubdate.from_pdf):
        result = reader(text)
        assert result is None or isinstance(result, date)
    listed = pubdate.from_listing(text, today=TODAY)
    assert listed is None or isinstance(listed, date)


def test_a_list_of_dated_headlines_is_not_the_date_of_the_page() -> None:
    """The newest articles of a site, shown above an article of the autumn: the page was
    read as published in December and refused after the cutoff (error analysis,
    2026-12-02). Three or more bare days near the top are a list, and say nothing."""
    listed = (
        "Newsroom\n2 December 2026\nA new plant opens\n30 November 2026\nResults of the "
        "quarter\n24 November 2026\nA prize\nThe article itself\nIts text begins here.\n"
    )
    assert pubdate.from_text(listed) is None
    labelled = listed + "Published: 14 September 2026\n"
    assert pubdate.from_text(labelled) == date(2026, 9, 14), "what calls itself the date stands"
    repeated = "Events\n2 November 2026\n2 November 2026\n02.11.2026\nA headline\n"
    assert pubdate.from_text(repeated) == date(2026, 11, 2), "one day written thrice is one day"
