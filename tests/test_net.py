"""The HTTP layer: which URLs may be requested at all, and what one exchange may cost.

The transport is exercised against a server on the loopback interface. Nothing here
leaves the machine.
"""

from __future__ import annotations

import contextlib
import gzip
import hashlib
import json
import shutil
import socket
import ssl
import subprocess
import sys
import threading
import time
import traceback
import zlib
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
import truststore

from redflag import net
from redflag.net import (
    HttpRequest,
    HttpTransport,
    TransportError,
    _Unpacker,
    is_public_address,
    make_tls_context,
    parse_http_url,
    resolve_host,
)

# --- Which addresses count as public --------------------------------------------------------


@pytest.mark.parametrize(
    "address",
    [
        "127.0.0.1",
        "10.0.0.1",
        "172.16.5.4",
        "192.168.1.1",
        "169.254.169.254",  # cloud metadata services live here
        "100.64.0.1",  # carrier-grade NAT
        "0.0.0.0",
        "224.0.0.1",
        "255.255.255.255",
        "::1",
        "::",
        "fe80::1",
        "fe80::1%en0",
        "fc00::1",
        "ff02::1",
        "::ffff:127.0.0.1",
        "::ffff:10.0.0.1",
        "2002:7f00:1::",  # 6to4 wrapping 127.0.0.1
        "2002:a00:1::",  # 6to4 wrapping 10.0.0.1
        "not an address",
        "",
    ],
)
def test_a_non_public_address_is_refused(address: str) -> None:
    assert not is_public_address(address)


@pytest.mark.parametrize(
    "address",
    ["93.184.216.34", "8.8.8.8", "2606:4700:4700::1111", "::ffff:8.8.8.8", "2002:808:808::"],
)
def test_a_public_address_is_allowed(address: str) -> None:
    assert is_public_address(address)


# --- Which URLs may be requested -----------------------------------------------------------


def test_an_ordinary_url_is_split_into_what_a_request_needs() -> None:
    target = parse_http_url("https://Example.org/a/b?x=1&y=2#fragment")
    assert (target.scheme, target.host, target.port) == ("https", "example.org", 443)
    assert target.path == "/a/b?x=1&y=2"
    assert parse_http_url("http://example.org").path == "/"
    assert parse_http_url("http://example.org:8080/x").port == 8080


def test_characters_outside_ascii_are_encoded() -> None:
    u_umlaut = "\N{LATIN SMALL LETTER U WITH DIAERESIS}"
    sharp_s = "\N{LATIN SMALL LETTER SHARP S}"
    e_acute = "\N{LATIN SMALL LETTER E WITH ACUTE}"
    target = parse_http_url(f"https://m{u_umlaut}nchen.example/stra{sharp_s}e?q=caf{e_acute}")
    assert target.host == "xn--mnchen-3ya.example"
    assert target.path == "/stra%C3%9Fe?q=caf%C3%A9"
    # What is already encoded stays as it is.
    assert parse_http_url("https://example.org/a%20b").path == "/a%20b"


@pytest.mark.parametrize(
    "url",
    [
        "file:///etc/passwd",
        "ftp://example.org/file",
        "gopher://example.org/",
        "javascript:alert(1)",
        "data:text/html,hello",
        "//example.org/no-scheme",
        "example.org/no-scheme",
        "https://",
        "https:///path-without-host",
        "https://user:secret@example.org/",
        "https://user@example.org/",
        "https://example.org:22/",
        "https://example.org:99999/",
        "https://example.org:port/",
        "https://exa mple.org/",
        "https://example.org/a\nb",
        "https://example.org/a\tb",
        "https://[::1/",
        "https://" + "a" * 3000 + ".example/",
        "https://" + "a" * 70 + ".example/",  # a label longer than DNS allows
        "",
    ],
)
def test_a_url_that_must_not_be_requested_is_refused(url: str) -> None:
    with pytest.raises(TransportError) as caught:
        parse_http_url(url)
    assert caught.value.kind == "unsafe"


def test_any_port_is_accepted_when_the_caller_lifts_the_limit() -> None:
    assert parse_http_url("http://example.org:54321/", allowed_ports=None).port == 54321


def fake_dns(*addresses: str) -> Any:
    def getaddrinfo(host: str, port: int, **_: object) -> list[tuple[Any, ...]]:
        return [
            (
                socket.AF_INET6 if ":" in address else socket.AF_INET,
                socket.SOCK_STREAM,
                6,
                "",
                (address, port),
            )
            for address in addresses
        ]

    return getaddrinfo


def test_a_name_that_resolves_to_a_private_address_is_refused() -> None:
    target = parse_http_url("https://intranet.example/")
    with pytest.raises(TransportError) as caught:
        resolve_host(target, public_only=True, getaddrinfo=fake_dns("10.1.2.3"))
    assert caught.value.kind == "unsafe"
    assert "10.1.2.3" in caught.value.detail


def test_one_private_address_among_public_ones_is_enough_to_refuse() -> None:
    target = parse_http_url("https://mixed.example/")
    with pytest.raises(TransportError) as caught:
        resolve_host(target, public_only=True, getaddrinfo=fake_dns("93.184.216.34", "127.0.0.1"))
    assert caught.value.kind == "unsafe"


def test_a_private_address_written_as_a_literal_is_refused() -> None:
    for url in ("http://127.0.0.1/", "http://[::1]/", "http://169.254.169.254/latest/meta-data"):
        with pytest.raises(TransportError) as caught:
            resolve_host(parse_http_url(url), public_only=True)
        assert caught.value.kind == "unsafe"


def test_a_public_name_resolves_to_its_addresses() -> None:
    target = parse_http_url("https://example.org/")
    found = resolve_host(target, public_only=True, getaddrinfo=fake_dns("93.184.216.34"))
    assert [sockaddr[0] for _family, sockaddr in found] == ["93.184.216.34"]


def test_a_name_that_does_not_resolve_is_a_dns_error() -> None:
    def failing(host: str, port: int, **_: object) -> list[tuple[Any, ...]]:
        raise socket.gaierror(8, "nodename nor servname provided, or not known")

    with pytest.raises(TransportError) as caught:
        resolve_host(
            parse_http_url("https://nowhere.example/"), public_only=True, getaddrinfo=failing
        )
    assert caught.value.kind == "dns"


# --- One exchange, against a server on the loopback interface --------------------------------

BIG = b"0123456789abcdef" * 65536  # one mebibyte
# Bytes that do not compress: half of their gzip stream unpacks to about half of them.
NOISE = b"".join(hashlib.sha256(str(n).encode()).digest() for n in range(400))


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: object) -> None:
        pass

    def _send(self, status: int, body: bytes, **headers: str) -> None:
        self.send_response(status)
        for name, value in headers.items():
            self.send_header(name.replace("_", "-"), value)
        self.send_header("Content-Length", str(len(body)))
        # What a real server answers to "Connection: close". http.client then closes
        # the socket by itself as soon as the body is complete.
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        if self.path == "/hello":
            self._send(200, b"hello", Content_Type="text/plain; charset=utf-8")
        elif self.path == "/gzip":
            self._send(200, gzip.compress(b"squeezed " * 100), Content_Encoding="gzip")
        elif self.path == "/deflate":
            self._send(200, zlib.compress(b"squeezed " * 100), Content_Encoding="deflate")
        elif self.path == "/raw-deflate":
            squeezer = zlib.compressobj(wbits=-zlib.MAX_WBITS)
            body = squeezer.compress(b"squeezed " * 100) + squeezer.flush()
            self._send(200, body, Content_Encoding="deflate")
        elif self.path == "/brotli":
            self._send(200, b"\x8b\x02\x80hello\x03", Content_Encoding="br")
        elif self.path == "/broken-gzip":
            self._send(200, b"this is not gzip at all", Content_Encoding="gzip")
        elif self.path == "/redirect":
            self._send(302, b"", Location="/hello")
        elif self.path == "/big":
            self._send(200, BIG)
        elif self.path == "/bomb":
            self._send(200, gzip.compress(b"\0" * 50_000_000), Content_Encoding="gzip")
        elif self.path == "/slow":
            time.sleep(1.5)
            self._send(200, b"too late")
        elif self.path == "/short":
            # A hundred bytes are announced, three are sent, and the connection ends.
            self.send_response(200)
            self.send_header("Content-Length", "100")
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(b"abc")
        elif self.path == "/cut-gzip":
            whole = gzip.compress(NOISE)
            self._send(200, whole[: len(whole) // 2], Content_Encoding="gzip")
        elif self.path == "/drip-headers":
            head = b"HTTP/1.1 200 OK\r\nContent-Length: 5\r\nConnection: close\r\n\r\nhello"
            try:
                for byte in head:
                    self.wfile.write(bytes([byte]))
                    self.wfile.flush()
                    time.sleep(0.05)
            except OSError:
                pass  # the client went away, which is what the test wants
        elif self.path == "/drip":
            self.send_response(200)
            self.send_header("Content-Length", "1000")
            self.end_headers()
            try:
                for _ in range(100):
                    self.wfile.write(b"x")
                    self.wfile.flush()
                    time.sleep(0.05)
            except OSError:
                pass  # the client went away, which is what the test wants
        else:
            self._send(404, b"not here")

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", "0"))
        seen = {
            "method": self.command,
            "path": self.path,
            "headers": {name.lower(): value for name, value in self.headers.items()},
            "body": self.rfile.read(length).decode("utf-8"),
        }
        self._send(200, json.dumps(seen).encode("utf-8"), Content_Type="application/json")


class QuietServer(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request: Any, client_address: Any) -> None:
        """A client that hangs up early is part of these tests, not something to report."""


@pytest.fixture(scope="module")
def server() -> Iterator[str]:
    httpd = QuietServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.01})
    thread.start()
    try:
        yield f"http://127.0.0.1:{httpd.server_address[1]}"
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join()


@pytest.fixture
def transport() -> HttpTransport:
    """A transport that may talk to the loopback interface, which a real one may not."""
    return HttpTransport(public_only=False, allowed_ports=None)


def test_a_plain_response(server: str, transport: HttpTransport) -> None:
    response = transport.send(HttpRequest("GET", f"{server}/hello"))
    assert response.status == 200
    assert response.body == b"hello"
    assert response.header("Content-Type") == "text/plain; charset=utf-8"
    assert not response.truncated


@pytest.mark.parametrize("path", ["/gzip", "/deflate", "/raw-deflate"])
def test_a_compressed_response_is_unpacked(
    server: str, transport: HttpTransport, path: str
) -> None:
    assert transport.send(HttpRequest("GET", f"{server}{path}")).body == b"squeezed " * 100


@pytest.mark.parametrize("path", ["/brotli", "/broken-gzip"])
def test_a_body_that_cannot_be_unpacked_is_an_error(
    server: str, transport: HttpTransport, path: str
) -> None:
    with pytest.raises(TransportError) as caught:
        transport.send(HttpRequest("GET", f"{server}{path}"))
    assert caught.value.kind == "protocol"


def test_a_redirect_is_returned_and_not_followed(server: str, transport: HttpTransport) -> None:
    response = transport.send(HttpRequest("GET", f"{server}/redirect"))
    assert response.status == 302
    assert response.header("location") == "/hello"


def test_an_error_status_is_a_response_and_not_an_exception(
    server: str, transport: HttpTransport
) -> None:
    response = transport.send(HttpRequest("GET", f"{server}/missing"))
    assert (response.status, response.body) == (404, b"not here")


def test_an_oversized_body_is_cut(server: str, transport: HttpTransport) -> None:
    response = transport.send(HttpRequest("GET", f"{server}/big", max_bytes=100_000))
    assert response.truncated
    assert response.body == BIG[:100_000]


def test_a_body_within_the_limit_is_complete(server: str, transport: HttpTransport) -> None:
    response = transport.send(HttpRequest("GET", f"{server}/big", max_bytes=len(BIG)))
    assert not response.truncated
    assert response.body == BIG


def test_a_compression_bomb_is_cut_at_the_limit(server: str, transport: HttpTransport) -> None:
    started = time.monotonic()
    response = transport.send(HttpRequest("GET", f"{server}/bomb", max_bytes=200_000))
    assert response.truncated
    assert response.body == b"\0" * 200_000
    assert time.monotonic() - started < 5


def test_unpacking_never_yields_more_than_asked_for() -> None:
    """The limit holds inside one call: a small packet must not unfold into gigabytes first."""
    bomb = gzip.compress(b"\0" * 20_000_000)
    assert len(bomb) < 100_000
    assert _Unpacker("gzip").feed(bomb, 1000) == b"\0" * 1000


def test_a_server_that_answers_too_late_is_a_timeout(server: str, transport: HttpTransport) -> None:
    started = time.monotonic()
    with pytest.raises(TransportError) as caught:
        transport.send(HttpRequest("GET", f"{server}/slow", timeout_s=0.3))
    assert caught.value.kind == "timeout"
    assert time.monotonic() - started < 1.2


def test_a_body_that_trickles_in_is_cut_off_at_the_time_limit(
    server: str, transport: HttpTransport
) -> None:
    """Each byte arrives well within any per-read timeout. Only a total limit ends this."""
    started = time.monotonic()
    with pytest.raises(TransportError) as caught:
        transport.send(HttpRequest("GET", f"{server}/drip", timeout_s=0.4))
    assert caught.value.kind == "timeout"
    assert time.monotonic() - started < 1.5


@pytest.mark.parametrize(("path", "start"), [("/short", b"abc"), ("/cut-gzip", NOISE[:64])])
def test_a_body_that_ends_before_its_announced_end_is_marked_as_cut(
    server: str, transport: HttpTransport, path: str, start: bytes
) -> None:
    """Found by the review of D4. A server that stops in the middle, or a compressed
    stream without its end, looked like a whole answer: a search result or a PDF then
    failed later with an error about its content, and half a page passed for the page.
    What arrived is kept and marked, as for a body that was cut at the size limit."""
    response = transport.send(HttpRequest("GET", f"{server}{path}"))
    assert response.status == 200
    assert response.body.startswith(start)
    assert response.truncated


def test_headers_that_trickle_in_are_cut_off_at_the_time_limit(
    server: str, transport: HttpTransport
) -> None:
    """Feature F-174. The response starts at once and comes one byte at a time: every
    read of the status line and the headers is answered within any per-read timeout, and
    the whole of it takes three seconds."""
    started = time.monotonic()
    with pytest.raises(TransportError) as caught:
        transport.send(HttpRequest("GET", f"{server}/drip-headers", timeout_s=0.4))
    assert caught.value.kind == "timeout"
    assert time.monotonic() - started < 1.2


def test_a_name_lookup_that_hangs_is_cut_off_at_the_time_limit() -> None:
    """Feature F-174. The lookup of a name is the one step of an exchange that has no
    timeout of its own: the system's resolver decides how long it takes."""
    release = threading.Event()

    def hanging(*_args: Any, **_kwargs: Any) -> list[tuple[Any, ...]]:
        release.wait(10.0)
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]

    transport = HttpTransport(getaddrinfo=hanging)
    started = time.monotonic()
    try:
        with pytest.raises(TransportError) as caught:
            transport.send(HttpRequest("GET", "https://slow-name.example/", timeout_s=0.3))
    finally:
        release.set()
    assert caught.value.kind == "timeout"
    assert "slow-name.example" in caught.value.detail
    assert time.monotonic() - started < 1.0


def test_a_body_that_the_guard_cut_off_is_a_timeout_and_never_a_short_answer(
    server: str, transport: HttpTransport, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Found when the test above failed once in a few runs. The guard and the timeout of
    the socket end at the same instant; when the guard is first, the read that was
    waiting ends as if the server had closed the connection, and a body that stopped
    in the middle looked like a whole one. Here only the guard can end the exchange."""

    def unlimited(sock: socket.socket, deadline: float, *, at_most: float | None = None) -> None:
        sock.settimeout(30.0)

    monkeypatch.setattr(net, "_limit", unlimited)
    started = time.monotonic()
    with pytest.raises(TransportError) as caught:
        transport.send(HttpRequest("GET", f"{server}/drip", timeout_s=0.4))
    assert caught.value.kind == "timeout"
    assert time.monotonic() - started < 1.5


def test_a_name_that_does_not_resolve_is_still_a_dns_error_under_the_time_limit() -> None:
    def failing(*_args: Any, **_kwargs: Any) -> list[tuple[Any, ...]]:
        raise socket.gaierror(8, "nodename nor servname provided, or not known")

    with pytest.raises(TransportError) as caught:
        HttpTransport(getaddrinfo=failing).send(HttpRequest("GET", "https://nowhere.example/"))
    assert caught.value.kind == "dns" and "nowhere.example" in caught.value.detail


def test_a_lookup_within_the_time_limit_leaves_the_rest_of_the_time_to_the_exchange(
    server: str,
) -> None:
    """The time a lookup took is gone: the exchange has what is left of the one limit."""
    port = int(server.rsplit(":", 1)[1])

    def slowish(*_args: Any, **_kwargs: Any) -> list[tuple[Any, ...]]:
        time.sleep(0.2)
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", port))]

    transport = HttpTransport(public_only=False, allowed_ports=None, getaddrinfo=slowish)
    assert transport.send(HttpRequest("GET", f"{server}/hello", timeout_s=5.0)).body == b"hello"
    started = time.monotonic()
    with pytest.raises(TransportError) as caught:
        transport.send(HttpRequest("GET", f"{server}/slow", timeout_s=0.5))
    assert caught.value.kind == "timeout"
    assert time.monotonic() - started < 1.0, "0.2 s of the 0.5 s went into the lookup"


def test_nobody_listening_is_a_connection_error(transport: HttpTransport) -> None:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        free_port = probe.getsockname()[1]
    with pytest.raises(TransportError) as caught:
        transport.send(HttpRequest("GET", f"http://127.0.0.1:{free_port}/", timeout_s=2))
    assert caught.value.kind == "connect"


def test_method_headers_and_body_reach_the_server(server: str, transport: HttpTransport) -> None:
    response = transport.send(
        HttpRequest(
            "POST",
            f"{server}/echo?a=1",
            headers={"Content-Type": "application/json", "X-Token": "abc"},
            body=b'{"q": "x"}',
        )
    )
    seen = json.loads(response.body)
    assert seen["method"] == "POST"
    assert seen["path"] == "/echo?a=1"
    assert seen["body"] == '{"q": "x"}'
    assert seen["headers"]["x-token"] == "abc"
    assert seen["headers"]["content-length"] == "10"
    assert seen["headers"]["host"].startswith("127.0.0.1:")
    assert seen["headers"]["accept-encoding"] == "gzip, deflate"


def test_a_header_that_would_smuggle_a_second_one_is_refused(
    server: str, transport: HttpTransport
) -> None:
    with pytest.raises(TransportError) as caught:
        transport.send(HttpRequest("GET", f"{server}/hello", headers={"X-A": "1\r\nX-B: 2"}))
    assert caught.value.kind == "unsafe"


@pytest.mark.parametrize(
    "damaged",
    [
        "canary-key-51c0de\r\nwith-a-line-break",
        "canary-key-51c0de\N{EURO SIGN}",
        "canary-key-51c0de\N{LATIN SMALL LETTER E WITH ACUTE}",
        "canary\x00key",
        "canary\x7fkey",
    ],
)
def test_a_header_that_cannot_be_sent_is_refused_without_showing_its_value(
    server: str, transport: HttpTransport, damaged: str
) -> None:
    """Found by review on 2026-11-26: the error named the value of the header, and the
    value of a header can be a key (invariant I6)."""
    request = HttpRequest("GET", server + "/plain", headers={"X-Api-Key": damaged})
    with pytest.raises(TransportError) as caught:
        transport.send(request)
    assert caught.value.kind == "unsafe"
    assert "X-Api-Key" in caught.value.detail
    shown = "".join(traceback.format_exception(caught.value)) + repr(caught.value)
    assert "canary" not in shown
    assert "\N{EURO SIGN}" not in shown, "not even the one character that cannot be encoded"


def test_a_header_name_that_cannot_be_sent_is_refused(
    server: str, transport: HttpTransport
) -> None:
    with pytest.raises(TransportError) as caught:
        transport.send(HttpRequest("GET", server + "/plain", headers={"X Api Key": "value"}))
    assert caught.value.kind == "unsafe" and "name" in caught.value.detail


def test_a_method_that_is_no_method_is_refused(server: str, transport: HttpTransport) -> None:
    with pytest.raises(TransportError) as caught:
        transport.send(HttpRequest("GET /other HTTP/1.1\r\nX-Injected: 1", server + "/plain"))
    assert caught.value.kind == "unsafe"
    assert "X-Injected" not in caught.value.detail


def test_the_default_transport_refuses_the_loopback_interface(server: str) -> None:
    with pytest.raises(TransportError) as caught:
        HttpTransport().send(HttpRequest("GET", f"{server}/hello"))
    assert caught.value.kind == "unsafe"


def test_the_default_transport_refuses_a_private_address_on_an_allowed_port() -> None:
    with pytest.raises(TransportError) as caught:
        HttpTransport().send(HttpRequest("GET", "http://127.0.0.1/"))
    assert caught.value.kind == "unsafe"
    assert "non-public" in caught.value.detail


# --- Certificates ----------------------------------------------------------------------------


def test_certificates_are_checked_against_the_trust_store_of_the_operating_system() -> None:
    """Measured on 2026-11-26: Python's own list failed 4 of 37 source hosts, this one none."""
    context = make_tls_context()
    assert isinstance(context, truststore.SSLContext)
    assert context.verify_mode == ssl.CERT_REQUIRED
    assert context.check_hostname


def test_without_the_trust_store_package_certificates_are_still_checked(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(sys.modules, "truststore", None)  # makes the import fail
    context = make_tls_context()
    assert not isinstance(context, truststore.SSLContext)
    assert context.verify_mode == ssl.CERT_REQUIRED
    assert context.check_hostname


@pytest.fixture(scope="module")
def tls_files(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, Path]:
    """A certificate for the address 127.0.0.1 that signed itself, and its key."""
    if shutil.which("openssl") is None:
        pytest.skip("the openssl command is needed to make a certificate")
    directory: Path = tmp_path_factory.mktemp("tls")
    certificate, key = directory / "cert.pem", directory / "key.pem"
    command = ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2"]
    command += ["-subj", "/CN=127.0.0.1", "-addext", "subjectAltName=IP:127.0.0.1"]
    command += ["-keyout", str(key), "-out", str(certificate)]
    subprocess.run(command, check=True, capture_output=True)
    return certificate, key


@pytest.fixture(scope="module")
def tls_server(tls_files: tuple[Path, Path]) -> Iterator[str]:
    """An https server whose certificate nobody vouches for: it signed it itself."""
    certificate, key = tls_files
    httpd = QuietServer(("127.0.0.1", 0), Handler)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(certificate, key)
    httpd.socket = context.wrap_socket(httpd.socket, server_side=True)
    thread = threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.01})
    thread.start()
    try:
        yield f"https://127.0.0.1:{httpd.server_address[1]}"
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join()


def test_a_certificate_that_no_authority_signed_is_refused(
    tls_server: str, transport: HttpTransport
) -> None:
    with pytest.raises(TransportError) as caught:
        transport.send(HttpRequest("GET", f"{tls_server}/hello", timeout_s=10))
    assert caught.value.kind == "tls"


def test_the_same_server_answers_when_its_certificate_is_trusted(tls_server: str) -> None:
    """The control: the refusal above is about the certificate, not about a broken server."""

    def trusting() -> ssl.SSLContext:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
        return context

    relaxed = HttpTransport(public_only=False, allowed_ports=None, tls_context=trusting)
    response = relaxed.send(HttpRequest("GET", f"{tls_server}/hello", timeout_s=10))
    assert (response.status, response.body) == (200, b"hello")


def test_a_certificate_for_another_name_is_refused(
    tls_server: str, tls_files: tuple[Path, Path]
) -> None:
    """Asked for by the review of D4, since the handshake is now done by hand: the
    certificate is trusted here and names the address 127.0.0.1. Reached under that
    address the server answers; reached under a name the certificate does not hold, it
    is refused, although the name leads to the same server."""
    port = int(tls_server.rsplit(":", 1)[1])

    def trusting_this_one() -> ssl.SSLContext:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.load_verify_locations(tls_files[0])
        return context

    def to_the_server(*_args: Any, **_kwargs: Any) -> list[tuple[Any, ...]]:
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", port))]

    transport = HttpTransport(
        public_only=False,
        allowed_ports=None,
        tls_context=trusting_this_one,
        getaddrinfo=to_the_server,
    )
    answer = transport.send(HttpRequest("GET", f"{tls_server}/hello", timeout_s=10))
    assert (answer.status, answer.body) == (200, b"hello")
    with pytest.raises(TransportError) as caught:
        transport.send(
            HttpRequest("GET", f"https://another-name.example:{port}/hello", timeout_s=10)
        )
    assert caught.value.kind == "tls"


def test_a_handshake_that_never_comes_is_cut_off_at_the_time_limit(
    transport: HttpTransport,
) -> None:
    """Feature F-174, asked for by the review of D4: a server that takes the connection
    and then says nothing."""
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen()
    held: list[socket.socket] = []

    def hold() -> None:
        with contextlib.suppress(OSError):
            while True:
                held.append(listener.accept()[0])

    threading.Thread(target=hold, daemon=True).start()
    started = time.monotonic()
    try:
        with pytest.raises(TransportError) as caught:
            address = f"https://127.0.0.1:{listener.getsockname()[1]}/"
            transport.send(HttpRequest("GET", address, timeout_s=0.4))
    finally:
        listener.close()
        for connection in held:
            connection.close()
    assert caught.value.kind == "timeout"
    assert time.monotonic() - started < 1.2


def test_a_connection_that_cannot_be_secured_is_closed_and_reported_as_such() -> None:
    """Found while the tests above were tried against a broken handshake: when securing
    the connection fails with anything but an error of the protocol, the connection
    stayed open, and the server at the other end waited for it."""

    class Unusable:
        def wrap_socket(self, sock: socket.socket, **_how: Any) -> ssl.SSLSocket:
            raise ValueError("this name cannot be secured")

    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen()
    listener.settimeout(5.0)
    transport = HttpTransport(
        public_only=False,
        allowed_ports=None,
        tls_context=lambda: Unusable(),  # type: ignore[arg-type,return-value]
    )
    try:
        with pytest.raises(TransportError) as caught:
            address = f"https://127.0.0.1:{listener.getsockname()[1]}/"
            transport.send(HttpRequest("GET", address, timeout_s=5.0))
        assert caught.value.kind == "tls"
        connection, _peer = listener.accept()
        connection.settimeout(5.0)
        assert connection.recv(1) == b"", "the client closed its end"
        connection.close()
    finally:
        listener.close()
