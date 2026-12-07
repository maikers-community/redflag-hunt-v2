"""The stand-in fetch helper: a URL in, the text of the page out, and never an exception."""

from __future__ import annotations

import io
from datetime import date

import pytest
from pypdf import PdfReader, PdfWriter

from kit_shim import extract
from kit_shim.fetch import USER_AGENT, FetchLimits, ShimFetch
from redflag.interfaces import FetchPort
from redflag.net import HttpRequest, HttpResponse, TransportError
from tests.doubles import FakeTransport, make_pdf, response

URL = "https://news.example/article"
HTML = "<html><body><h1>Headline</h1><p>The market grew by 11% in 2025.</p></body></html>"


class FakeTime:
    """A clock that only moves when somebody sleeps."""

    def __init__(self) -> None:
        self.now = 1000.0
        self.slept: list[float] = []

    def clock(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.slept.append(round(seconds, 6))
        self.now += seconds


def fetcher(transport: FakeTransport, **limits: float) -> ShimFetch:
    fake = FakeTime()
    return ShimFetch(transport, limits=FetchLimits(**limits), clock=fake.clock, sleep=fake.sleep)


def test_it_is_a_fetch_helper() -> None:
    assert isinstance(ShimFetch(FakeTransport()), FetchPort)


def test_an_html_page() -> None:
    transport = FakeTransport({URL: response(HTML)})
    page = fetcher(transport).fetch(URL)
    assert page.ok
    assert page.text == "Headline\nThe market grew by 11% in 2025."
    assert (page.url, page.final_url, page.status) == (URL, URL, 200)
    assert page.content_type == "text/html"
    assert page.error is None


def test_the_text_of_a_pdf_is_read_in_another_process(monkeypatch: pytest.MonkeyPatch) -> None:
    """Feature F-088. In this process the reading of PDFs is broken; the page has its
    text all the same, so it was not read here."""

    def broken(*_args: object, **_kwargs: object) -> str:
        raise AssertionError("a PDF was read inside the process of the run")

    # Neither its text nor the day it was made: the library is not used here at all.
    monkeypatch.setattr(extract, "pdf_to_text", broken)
    monkeypatch.setattr(extract, "pdf_created", broken)
    monkeypatch.setattr(extract, "PdfReader", broken)
    writer = PdfWriter(
        clone_from=PdfReader(io.BytesIO(make_pdf([["Filed accounts 2025.", "Staff: 140."]])))
    )
    writer.add_metadata({"/CreationDate": "D:20260212093000+01'00'"})
    buffer = io.BytesIO()
    writer.write(buffer)
    transport = FakeTransport({URL: response(buffer.getvalue(), content_type="application/pdf")})
    page = fetcher(transport).fetch(URL)
    assert page.ok and page.text == "Filed accounts 2025. Staff: 140."
    assert page.published == "2026-02-12", "the day the PDF was made comes from that process too"


def test_a_pdf_is_recognised_by_its_type_or_by_its_first_bytes() -> None:
    document = make_pdf([["Filed accounts 2025.", "Staff: 140."]])
    for content_type in ("application/pdf", "application/octet-stream", None):
        transport = FakeTransport({URL: response(document, content_type=content_type)})
        page = fetcher(transport).fetch(URL)
        assert page.ok, page.error
        assert page.text == "Filed accounts 2025. Staff: 140."
        assert page.content_type == "application/pdf"


def test_plain_text() -> None:
    transport = FakeTransport({URL: response("line one\n\nline two\n", content_type="text/plain")})
    assert fetcher(transport).fetch(URL).text == "line one\nline two"


def test_html_without_a_content_type_is_recognised() -> None:
    for content_type in (None, "application/octet-stream"):
        transport = FakeTransport(
            {URL: response("<!DOCTYPE html>" + HTML, content_type=content_type)}
        )
        assert fetcher(transport).fetch(URL).ok


def test_the_request_identifies_an_automated_client_and_nobody_in_particular() -> None:
    transport = FakeTransport({URL: response(HTML)})
    fetcher(transport).fetch(URL)
    (request,) = transport.requests
    assert request.method == "GET"
    assert request.headers["User-Agent"] == USER_AGENT
    assert "automated" in USER_AGENT
    assert "redflag" not in USER_AGENT.lower()
    assert "@" not in USER_AGENT


def test_a_fragment_is_not_part_of_the_request() -> None:
    transport = FakeTransport({URL: response(HTML)})
    page = fetcher(transport).fetch(URL + "#:~:text=market")
    assert page.ok
    assert transport.urls() == [URL]
    assert page.url == URL + "#:~:text=market"


def test_redirects_are_followed_hop_by_hop() -> None:
    transport = FakeTransport(
        {
            "http://news.example/a": response(status=301, location="https://news.example/a"),
            "https://news.example/a": response(status=302, location="/final?x=1#top"),
            "https://news.example/final?x=1": response(HTML),
        }
    )
    page = fetcher(transport).fetch("http://news.example/a")
    assert page.ok
    assert page.url == "http://news.example/a"
    assert page.final_url == "https://news.example/final?x=1"
    assert transport.urls() == [
        "http://news.example/a",
        "https://news.example/a",
        "https://news.example/final?x=1",
    ]


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1:8080/admin",
        "http://10.0.0.5/",
        "http://192.168.1.1/router",
        "http://169.254.169.254/latest/meta-data/",
        "http://[::1]/",
        "http://localhost/",
    ],
)
def test_the_helper_as_a_run_builds_it_refuses_what_is_not_public(url: str) -> None:
    """Found by review on 2026-11-26: every other test here hands the helper a scripted
    transport, so none showed that the one it builds for itself checks the address."""
    page = ShimFetch(sleep=lambda _seconds: None).fetch(url)
    assert not page.ok and page.text == ""
    assert "unsafe" in (page.error or ""), page.error


def test_a_redirect_into_a_private_network_ends_the_fetch() -> None:
    transport = FakeTransport(
        {
            URL: response(status=302, location="http://intranet.example/admin"),
            "http://intranet.example/admin": TransportError(
                "unsafe", "intranet.example resolves to a non-public address (10.0.0.5)"
            ),
        }
    )
    page = fetcher(transport).fetch(URL)
    assert not page.ok
    assert page.text == ""
    assert "unsafe" in (page.error or "")


@pytest.mark.parametrize(
    "location", ["file:///etc/passwd", "ftp://files.example/x", "https://user:pw@other.example/"]
)
def test_a_redirect_to_something_that_is_not_a_web_page_is_never_requested(location: str) -> None:
    transport = FakeTransport({URL: response(status=302, location=location)})
    page = fetcher(transport).fetch(URL)
    assert not page.ok
    assert "unsafe" in (page.error or "")
    assert transport.urls() == [URL]


def test_a_redirect_loop_ends() -> None:
    transport = FakeTransport(
        {
            URL: response(status=302, location="https://news.example/b"),
            "https://news.example/b": response(status=302, location=URL),
        }
    )
    page = fetcher(transport).fetch(URL)
    assert not page.ok
    assert "loop" in (page.error or "")


def test_a_long_chain_of_redirects_ends() -> None:
    routes = {
        f"https://news.example/{n}": response(status=302, location=f"https://news.example/{n + 1}")
        for n in range(20)
    }
    transport = FakeTransport(routes)
    page = fetcher(transport, max_redirects=5).fetch("https://news.example/0")
    assert not page.ok
    assert "too many redirects" in (page.error or "")
    assert len(transport.requests) == 6


def test_a_redirect_without_a_destination_is_an_error() -> None:
    page = fetcher(FakeTransport({URL: response(status=302)})).fetch(URL)
    assert not page.ok
    assert page.status == 302


@pytest.mark.parametrize("status", [204, 403, 404, 429, 500, 503])
def test_anything_but_success_is_not_a_page(status: int) -> None:
    page = fetcher(FakeTransport({URL: response("<p>Access denied</p>", status=status)})).fetch(URL)
    assert not page.ok
    assert page.text == ""
    assert page.status == status
    assert f"HTTP {status}" in (page.error or "")


def test_a_timeout_is_reported_and_not_raised() -> None:
    transport = FakeTransport({URL: TransportError("timeout", "news.example did not finish")})
    page = fetcher(transport).fetch(URL)
    assert not page.ok
    assert "timeout" in (page.error or "")


def test_whatever_goes_wrong_no_exception_leaves_the_helper() -> None:
    def explode(request: HttpRequest) -> HttpResponse:
        raise RuntimeError("something nobody thought of")

    page = fetcher(FakeTransport({URL: explode})).fetch(URL)
    assert not page.ok
    assert "RuntimeError" in (page.error or "")
    for strange in ("", "not a url", "ftp://example.org/x", "https://", "http://127.0.0.1:22/"):
        assert not fetcher(FakeTransport()).fetch(strange).ok


def test_a_url_that_is_not_http_is_refused_before_any_request() -> None:
    transport = FakeTransport()
    page = fetcher(transport).fetch("file:///etc/passwd")
    assert not page.ok
    assert "unsafe" in (page.error or "")
    assert transport.requests == []


def test_only_the_start_of_a_huge_html_page_is_read() -> None:
    body = "<p>start</p>" + "<p>filler words</p>" * 2000 + "<p>the very end</p>"
    transport = FakeTransport({URL: response(body)})
    page = fetcher(transport, max_html_bytes=1000).fetch(URL)
    assert page.ok
    assert page.text.startswith("start\nfiller words")
    assert "the very end" not in page.text


def test_the_download_limit_is_handed_to_the_transport() -> None:
    transport = FakeTransport({URL: response(HTML)})
    fetcher(transport, max_bytes=123_456).fetch(URL)
    assert transport.requests[0].max_bytes == 123_456


def test_a_pdf_that_was_cut_off_is_not_read() -> None:
    document = make_pdf([["Filed accounts 2025."]])
    transport = FakeTransport(
        {URL: response(document, content_type="application/pdf", truncated=True)}
    )
    page = fetcher(transport).fetch(URL)
    assert not page.ok
    assert "did not arrive whole" in (page.error or "")


def test_a_pdf_that_is_larger_than_the_limit_says_so() -> None:
    document = make_pdf([["Filed accounts 2025."]])
    cut = response(document[:600], content_type="application/pdf", truncated=True)
    page = ShimFetch(FakeTransport({URL: cut}), limits=FetchLimits(max_bytes=600)).fetch(URL)
    assert not page.ok
    assert "larger than 600 bytes" in (page.error or "")


def test_a_broken_pdf_is_reported() -> None:
    transport = FakeTransport({URL: response(b"%PDF-1.4 garbage", content_type="application/pdf")})
    page = fetcher(transport).fetch(URL)
    assert not page.ok
    assert "PDF" in (page.error or "")


@pytest.mark.parametrize("content_type", ["image/png", "application/zip", "video/mp4", "text/css"])
def test_what_is_not_a_document_is_not_read(content_type: str) -> None:
    transport = FakeTransport({URL: response(b"\x89PNG\r\n", content_type=content_type)})
    page = fetcher(transport).fetch(URL)
    assert not page.ok
    assert content_type in (page.error or "")


def test_a_page_without_text_is_not_a_page() -> None:
    body = "<html><body><script>render()</script><div id='app'></div></body></html>"
    page = fetcher(FakeTransport({URL: response(body)})).fetch(URL)
    assert not page.ok
    assert "no text" in (page.error or "")


def test_the_text_of_a_page_has_an_upper_limit_and_ends_at_a_line() -> None:
    body = "".join(f"<p>paragraph number {n}</p>" for n in range(1000))
    page = fetcher(FakeTransport({URL: response(body)}), max_text_chars=500).fetch(URL)
    assert page.ok
    assert len(page.text) <= 500
    assert page.text.split("\n")[-1].startswith("paragraph number ")
    assert page.text.split("\n")[-1] in [f"paragraph number {n}" for n in range(1000)]


def test_requests_to_one_host_are_spaced_out() -> None:
    fake = FakeTime()
    transport = FakeTransport(
        {
            "https://a.example/1": response(HTML),
            "https://a.example/2": response(HTML),
            "https://a.example/3": response(HTML),
            "https://b.example/1": response(HTML),
        }
    )
    fetch = ShimFetch(
        transport, limits=FetchLimits(host_interval_s=1.0), clock=fake.clock, sleep=fake.sleep
    )
    fetch.fetch("https://a.example/1")
    fetch.fetch("https://b.example/1")
    assert fake.slept == []
    fetch.fetch("https://a.example/2")
    fetch.fetch("https://a.example/3")
    assert fake.slept == [1.0, 1.0]


def test_the_time_limit_covers_all_hops_together() -> None:
    fake = FakeTime()

    def slow_redirect(request: HttpRequest) -> HttpResponse:
        fake.now += 15.0
        return response(status=302, location="https://news.example/next")

    def second(request: HttpRequest) -> HttpResponse:
        assert request.timeout_s == pytest.approx(5.0)
        fake.now += 6.0
        return response(status=302, location="https://news.example/last")

    transport = FakeTransport(
        {
            URL: slow_redirect,
            "https://news.example/next": second,
            "https://news.example/last": response(HTML),
        }
    )
    fetch = ShimFetch(
        transport, limits=FetchLimits(timeout_s=20.0), clock=fake.clock, sleep=fake.sleep
    )
    page = fetch.fetch(URL)
    assert not page.ok
    assert "timeout" in (page.error or "")
    assert transport.urls() == [URL, "https://news.example/next"]


# --- The day of publication (brief 6.4, feature F-060) ---------------------------------------


def test_the_day_of_publication_is_read_from_the_markup() -> None:
    dated = (
        '<html><head><meta property="article:published_time" content="2026-02-12T08:00:00Z">'
        "</head><body><p>The market grew by 11% in 2025.</p></body></html>"
    )
    transport = FakeTransport({URL: response(dated)})
    page = fetcher(transport).fetch(URL)
    assert page.ok and page.published == "2026-02-12"
    assert "2026-02-12" not in page.text, "the text of the page cannot say it"


def test_a_page_that_states_no_day_has_none() -> None:
    assert fetcher(FakeTransport({URL: response(HTML)})).fetch(URL).published is None
    plain = FakeTransport({URL: response("2026-02-12 report", content_type="text/plain")})
    assert fetcher(plain).fetch(URL).published is None


def test_the_day_a_pdf_was_made_is_read_from_its_properties() -> None:
    writer = PdfWriter(clone_from=PdfReader(io.BytesIO(make_pdf([["Filed accounts 2025."]]))))
    writer.add_metadata({"/CreationDate": "D:20260212093000+01'00'"})
    buffer = io.BytesIO()
    writer.write(buffer)
    transport = FakeTransport({URL: response(buffer.getvalue(), content_type="application/pdf")})
    page = fetcher(transport).fetch(URL)
    assert page.ok and page.published == "2026-02-12"
    bare = FakeTransport({URL: response(make_pdf([["Filed accounts 2025."]]))})
    assert fetcher(bare).fetch(URL).published is None


def _dated_pdf(stamp: str) -> bytes:
    writer = PdfWriter(clone_from=PdfReader(io.BytesIO(make_pdf([["A release.", "Fine: 2 m."]]))))
    writer.add_metadata({"/CreationDate": stamp})
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


@pytest.mark.parametrize(
    ("stamp", "published"),
    [
        ("D:20261203101500+01'00'", None),  # made as it was asked for: the day of the fetch
        ("D:20261202235900+01'00'", None),  # the same moment in a zone a day behind
        ("D:20261201090000+01'00'", "2026-12-01"),
        ("D:20260915090000+01'00'", "2026-09-15"),
    ],
)
def test_a_pdf_made_on_the_day_it_is_fetched_says_nothing_about_its_publication(
    stamp: str, published: str | None
) -> None:
    """A register or a regulator prints a release into a PDF when it is asked for one.
    The file is then of today, the release is not; such a page was refused as published
    after the cutoff (error analysis, 2026-12-02)."""
    transport = FakeTransport({URL: response(_dated_pdf(stamp), content_type="application/pdf")})
    fake = FakeTime()
    fetch = ShimFetch(
        transport,
        limits=FetchLimits(),
        clock=fake.clock,
        sleep=fake.sleep,
        today=lambda: date(2026, 12, 3),
    )
    page = fetch.fetch(URL)
    assert page.ok and page.published == published


def test_a_pdf_that_is_encrypted_without_a_password_is_read() -> None:
    """Annual reports and filings are often protected against printing or copying: they
    are encrypted with an empty password, and any reader opens them. Half of the PDFs
    that the fresh runs of 3 December could not read failed for this alone (E-09)."""
    writer = PdfWriter(
        clone_from=PdfReader(io.BytesIO(make_pdf([["Filed accounts.", "Staff: 140."]])))
    )
    writer.encrypt(user_password="", owner_password="owner-only", algorithm="AES-256")
    buffer = io.BytesIO()
    writer.write(buffer)
    transport = FakeTransport({URL: response(buffer.getvalue(), content_type="application/pdf")})
    page = fetcher(transport).fetch(URL)
    assert page.ok, page.error
    assert page.text == "Filed accounts. Staff: 140."


def test_a_pdf_that_needs_a_password_is_not_read() -> None:
    writer = PdfWriter(clone_from=PdfReader(io.BytesIO(make_pdf([["Secret."]]))))
    writer.encrypt(user_password="needed", owner_password="owner-only", algorithm="AES-256")
    buffer = io.BytesIO()
    writer.write(buffer)
    transport = FakeTransport({URL: response(buffer.getvalue(), content_type="application/pdf")})
    page = fetcher(transport).fetch(URL)
    assert not page.ok and "password" in (page.error or "")
