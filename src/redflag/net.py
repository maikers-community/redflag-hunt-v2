"""HTTP for the three things a run talks to: search, model providers and web pages.

Standard library only (decision D-039): ``http.client`` over a socket that this module
opens itself. Opening it here is what makes the address check binding. The host name is
resolved once, every address it resolves to must be public, and the connection goes to
one of exactly those addresses. A name that answers "public" when it is checked and
"private" when it is connected to (DNS rebinding) gets nowhere.

One call is one exchange. Redirects are not followed: the caller sees the 3xx and
decides, so that every hop passes the same checks. The whole exchange has one time
limit, from the lookup of the name to the last byte of the body (feature F-174): the
lookup is waited for no longer than that, and a guard shuts the connection down when
the time is up, whatever the exchange is waiting for then. A timeout of the socket
alone would not do: it starts anew with every byte that arrives. The body has a size
limit that also holds after decompression.
"""

from __future__ import annotations

import contextlib
import http.client
import ipaddress
import re
import socket
import ssl
import threading
import time
import zlib
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any, Protocol
from urllib.parse import quote, urlsplit

MAX_URL_CHARS = 2000
DEFAULT_PORTS = {"http": 80, "https": 443}
#: Ports a public web page is served on. Anything else is refused.
ALLOWED_PORTS = frozenset({80, 443, 8080, 8443})

_CHUNK = 65536
_CONNECT_TIMEOUT_S = 10.0
_MAX_ADDRESSES = 3
_FORBIDDEN_IN_URL = re.compile(r"[\x00-\x20\x7f]")
_HEADER_NAME = re.compile(r"[!#$%&'*+.^_`|~0-9A-Za-z-]+")
# Printable ASCII, the space and the tab. Stricter than HTTP asks: every header this
# program sends is of that kind, and anything else is a damaged value.
_HEADER_VALUE = re.compile(r"[\t\x20-\x7e]*")
# Characters that stay as they are in a request target; "%" so that an encoded URL is
# not encoded twice.
_PATH_SAFE = "/%:@!$&'()*+,;=~-._"
_QUERY_SAFE = _PATH_SAFE + "?"

type Address = tuple[socket.AddressFamily, tuple[Any, ...]]
"""An address family and the socket address to connect to."""


class TransportError(Exception):
    """No usable response: the URL was refused, or the exchange failed or ran out of time.

    ``kind`` is one of ``unsafe``, ``dns``, ``connect``, ``tls``, ``timeout``, ``protocol``.
    """

    def __init__(self, kind: str, detail: str) -> None:
        super().__init__(f"{kind}: {detail}")
        self.kind = kind
        self.detail = detail


@dataclass(frozen=True, slots=True)
class HttpRequest:
    method: str
    url: str
    #: Headers and body can hold a key. They are left out of the object's description,
    #: so that logging a request or an error about one cannot leak it.
    headers: Mapping[str, str] = field(default_factory=dict, repr=False)
    body: bytes | None = field(default=None, repr=False)
    #: Seconds for the whole exchange: resolving, connecting, sending and reading.
    timeout_s: float = 20.0
    #: The body is cut after this many bytes, counted after decompression.
    max_bytes: int = 5_000_000


@dataclass(frozen=True, slots=True)
class HttpResponse:
    status: int
    #: Header names in lower case.
    headers: Mapping[str, str]
    body: bytes
    #: True when the body is not whole: it was longer than the request allowed and has
    #: been cut, or the server stopped before the end it had announced.
    truncated: bool = False

    def header(self, name: str) -> str:
        return self.headers.get(name.lower(), "")


class Transport(Protocol):
    def send(self, request: HttpRequest) -> HttpResponse:
        """Carry out one exchange. Raises ``TransportError`` when there is no response."""
        ...


@dataclass(frozen=True, slots=True)
class HttpTarget:
    scheme: str
    #: ASCII host name (IDNA-encoded) or an address literal without brackets.
    host: str
    port: int
    #: The request target: path and query, percent-encoded.
    path: str


def is_public_address(text: str) -> bool:
    """True for an address on the public internet.

    Loopback, private, link-local, shared, reserved and multicast ranges are refused,
    and so is an IPv6 address that merely wraps such an IPv4 address.
    """
    try:
        address = ipaddress.ip_address(text)
    except ValueError:
        return False
    if isinstance(address, ipaddress.IPv6Address):
        wrapped = address.ipv4_mapped or address.sixtofour
        if wrapped is not None:
            return wrapped.is_global and not wrapped.is_multicast
    return address.is_global and not address.is_multicast


def parse_http_url(url: str, *, allowed_ports: frozenset[int] | None = ALLOWED_PORTS) -> HttpTarget:
    """Split ``url`` into what a request needs, or raise ``TransportError("unsafe", ...)``."""
    if not url or len(url) > MAX_URL_CHARS:
        raise TransportError("unsafe", "the URL is empty or too long")
    if _FORBIDDEN_IN_URL.search(url):
        raise TransportError("unsafe", "the URL contains a space or a control character")
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError as exc:
        raise TransportError("unsafe", f"the URL cannot be parsed: {exc}") from exc
    scheme = parts.scheme.lower()
    if scheme not in DEFAULT_PORTS:
        raise TransportError("unsafe", f"only http and https are requested, not {scheme!r}")
    if parts.username is not None or parts.password is not None:
        raise TransportError("unsafe", "the URL carries a user name or a password")
    host = parts.hostname or ""
    if not host:
        raise TransportError("unsafe", "the URL names no host")
    try:
        ascii_host = host if _is_address(host) else host.encode("idna").decode("ascii")
    except UnicodeError as exc:
        raise TransportError("unsafe", f"the host name is not valid: {exc}") from exc
    port = port or DEFAULT_PORTS[scheme]
    if allowed_ports is not None and port not in allowed_ports:
        raise TransportError("unsafe", f"port {port} is not one a public web page is served on")
    path = quote(parts.path or "/", safe=_PATH_SAFE)
    if parts.query:
        path += "?" + quote(parts.query, safe=_QUERY_SAFE)
    return HttpTarget(scheme, ascii_host.lower(), port, path)


def resolve_host(
    target: HttpTarget,
    *,
    public_only: bool,
    getaddrinfo: Callable[..., list[tuple[Any, ...]]] | None = None,
    deadline: float | None = None,
) -> list[Address]:
    """The addresses of the target's host. With ``public_only`` every one must be public.

    With a ``deadline`` (on the monotonic clock) the lookup is waited for until then
    and no longer.
    """
    # Looked up when called, not when this module is loaded: the test suite replaces
    # the system's function with one that refuses to leave the machine.
    lookup = socket.getaddrinfo if getaddrinfo is None else getaddrinfo
    try:
        infos = _within(deadline, target.host, lookup, target.host, target.port)
    except (OSError, UnicodeError) as exc:
        raise TransportError("dns", f"{target.host} does not resolve: {exc}") from exc
    found: list[Address] = []
    for family, _type, _protocol, _name, sockaddr in infos:
        if (family, sockaddr) not in found:
            found.append((family, sockaddr))
    if not found:
        raise TransportError("dns", f"{target.host} has no address")
    if public_only:
        for _family, sockaddr in found:
            if not is_public_address(str(sockaddr[0])):
                raise TransportError(
                    "unsafe", f"{target.host} resolves to a non-public address ({sockaddr[0]})"
                )
    return found


def _within(
    deadline: float | None,
    host: str,
    lookup: Callable[..., list[tuple[Any, ...]]],
    *arguments: object,
) -> list[tuple[Any, ...]]:
    """What ``lookup`` returns, if it returns before ``deadline``.

    The resolver of the system has no timeout that a caller can set, so the lookup runs
    on a thread of its own and is left behind when the time is up.
    """
    if deadline is None:
        return lookup(*arguments, type=socket.SOCK_STREAM)
    answer: list[list[tuple[Any, ...]]] = []
    failure: list[BaseException] = []

    def ask() -> None:
        try:
            answer.append(lookup(*arguments, type=socket.SOCK_STREAM))
        except BaseException as exc:  # noqa: BLE001 - handed to the caller's thread
            failure.append(exc)

    thread = threading.Thread(target=ask, name="redflag-lookup", daemon=True)
    thread.start()
    thread.join(max(0.0, deadline - time.monotonic()))
    if failure:
        raise failure[0]
    if not answer:
        raise TransportError("timeout", f"the lookup of {host} took too long")
    return answer[0]


class _Guard:
    """Ends an exchange when its time is up, whatever it is waiting for.

    A socket's own timeout is the time between two bytes. A server that sends one byte
    in every such interval is never late by it and can hold a connection for as long as
    it likes. The guard shuts the socket down at the deadline; the read that was
    waiting ends, and ``fired`` says why.
    """

    def __init__(self, deadline: float) -> None:
        self.fired = False
        self._sock: socket.socket | None = None
        self._lock = threading.Lock()
        self._timer = threading.Timer(max(0.0, deadline - time.monotonic()), self._fire)
        self._timer.daemon = True
        self._timer.start()

    def watch(self, sock: socket.socket) -> None:
        """Make ``sock`` the socket that is shut down at the deadline."""
        with self._lock:
            self._sock = sock
            if self.fired:
                self._shut()

    def cancel(self) -> None:
        self._timer.cancel()

    def _fire(self) -> None:
        with self._lock:
            self.fired = True
            self._shut()

    def _shut(self) -> None:
        if self._sock is not None:
            # Not connected yet, or closed already: then there is nothing to end.
            with contextlib.suppress(OSError):
                self._sock.shutdown(socket.SHUT_RDWR)


def make_tls_context() -> ssl.SSLContext:
    """A context that checks certificates against the operating system's trust store.

    Python's own list of authorities is the file the interpreter was built to look
    for, and on macOS that file lags behind. Measured on 2026-11-26 over 37 hosts that
    sources typically come from: with it four failed to verify (a central bank, a
    ministry, two EU institutions), with the system's store none (decision D-040).
    Without the ``truststore`` package the interpreter's list is used. Either way a
    certificate is always verified.
    """
    try:
        import truststore

        return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    except Exception:  # noqa: BLE001 - a missing or broken package must not stop a run
        return ssl.create_default_context()


class HttpTransport:
    """The transport of a real run. Safe to share between threads."""

    def __init__(
        self,
        *,
        public_only: bool = True,
        allowed_ports: frozenset[int] | None = ALLOWED_PORTS,
        getaddrinfo: Callable[..., list[tuple[Any, ...]]] | None = None,
        tls_context: Callable[[], ssl.SSLContext] | None = None,
    ) -> None:
        self._public_only = public_only
        self._allowed_ports = allowed_ports
        self._getaddrinfo = getaddrinfo
        self._make_tls = make_tls_context if tls_context is None else tls_context
        self._tls: ssl.SSLContext | None = None
        self._tls_lock = threading.Lock()

    def send(self, request: HttpRequest) -> HttpResponse:
        deadline = time.monotonic() + request.timeout_s
        target = parse_http_url(request.url, allowed_ports=self._allowed_ports)
        _check_headers(request.headers)
        addresses = resolve_host(
            target,
            public_only=self._public_only,
            getaddrinfo=self._getaddrinfo,
            deadline=deadline,
        )
        late = TransportError(
            "timeout", f"{target.host} did not finish within {request.timeout_s:g} seconds"
        )
        guard = _Guard(deadline)
        # http.client speaks the protocol; the socket is ours, so it connects nowhere itself.
        connection = http.client.HTTPConnection(target.host, target.port)
        try:
            sock = self._connect(target, addresses, deadline, guard)
            connection.sock = sock
            response = _exchange(connection, sock, target, request, deadline)
            if guard.fired:
                # A read that the guard ended looks like the end of the body. What came
                # until then is not the answer.
                raise late
            return response
        except TimeoutError as exc:
            raise late from exc
        except TransportError as exc:
            if guard.fired and exc.kind != "timeout":
                raise late from exc
            raise
        except (http.client.HTTPException, OSError, zlib.error) as exc:
            if guard.fired:
                # The guard shut the connection down: what failed, failed for that.
                raise late from exc
            raise TransportError("protocol", f"{target.host}: {type(exc).__name__}: {exc}") from exc
        finally:
            guard.cancel()
            connection.close()

    def _connect(
        self, target: HttpTarget, addresses: list[Address], deadline: float, guard: _Guard
    ) -> socket.socket:
        problem: OSError | None = None
        for family, sockaddr in addresses[:_MAX_ADDRESSES]:
            sock = socket.socket(family, socket.SOCK_STREAM)
            try:
                _limit(sock, deadline, at_most=_CONNECT_TIMEOUT_S)
                guard.watch(sock)
                sock.connect(sockaddr)
                if target.scheme == "https":
                    _limit(sock, deadline, at_most=_CONNECT_TIMEOUT_S)
                    # The handshake is done by hand, so that the guard knows the socket
                    # that does it: wrapping moves the connection to a new object.
                    sock = self._context().wrap_socket(
                        sock, server_hostname=target.host, do_handshake_on_connect=False
                    )
                    guard.watch(sock)
                    sock.do_handshake()
                return sock
            except (ssl.SSLError, ValueError) as exc:
                # A ValueError: a name that cannot be the name of a certificate. Either
                # way the connection is not left open for the server to wait on.
                sock.close()
                raise TransportError("tls", f"{target.host}: {exc}") from exc
            except OSError as exc:
                sock.close()
                problem = exc
        if isinstance(problem, TimeoutError):
            raise TransportError("timeout", f"connecting to {target.host} took too long")
        raise TransportError("connect", f"cannot connect to {target.host}: {problem}")

    def _context(self) -> ssl.SSLContext:
        with self._tls_lock:
            if self._tls is None:
                self._tls = self._make_tls()
            return self._tls


def _check_headers(headers: Mapping[str, str]) -> None:
    """Refuse a header that cannot be sent as it is, before anything is sent.

    The error never shows a value: the value of a header can be a key. That is also why
    this is checked here and not left to ``http.client``, whose error quotes the value.
    """
    for name, value in headers.items():
        if not _HEADER_NAME.fullmatch(name):
            raise TransportError("unsafe", "a request header has a name that cannot be sent")
        if not _HEADER_VALUE.fullmatch(value):
            raise TransportError(
                "unsafe",
                f"the request header {name!r} has a value that cannot be sent "
                "(a line break, a control character or a character outside ASCII)",
            )


def _exchange(
    connection: http.client.HTTPConnection,
    sock: socket.socket,
    target: HttpTarget,
    request: HttpRequest,
    deadline: float,
) -> HttpResponse:
    try:
        connection.putrequest(
            request.method, target.path, skip_host=True, skip_accept_encoding=True
        )
        connection.putheader("Host", _host_header(target))
        connection.putheader("Accept-Encoding", "gzip, deflate")
        connection.putheader("Connection", "close")
        for name, value in request.headers.items():
            connection.putheader(name, value)
        if request.body is not None:
            connection.putheader("Content-Length", str(len(request.body)))
    except ValueError:
        # Without the reason http.client gives, and without chaining it: it quotes what
        # it refused. The headers were checked before; this is the request line.
        raise TransportError("unsafe", "the request line or a header is not valid") from None
    _limit(sock, deadline)
    connection.endheaders(request.body)
    _limit(sock, deadline)
    response = connection.getresponse()
    try:
        headers = {name.lower(): value for name, value in response.getheaders()}
        body, truncated = _read_body(
            response, sock, headers.get("content-encoding", ""), request.max_bytes, deadline
        )
    finally:
        # After "Connection: close" the response owns the socket. A body that is not
        # read to its end (cut, timed out, not unpackable) would keep it open.
        response.close()
    return HttpResponse(response.status, headers, body, truncated)


def _read_body(
    response: http.client.HTTPResponse,
    sock: socket.socket,
    encoding: str,
    max_bytes: int,
    deadline: float,
) -> tuple[bytes, bool]:
    """Read at most ``max_bytes`` of the body, unpacked. The flag says whether it is cut:
    at the limit, or by a server that stopped before the length it announced or in the
    middle of a compressed stream. http.client reports neither of the last two for a
    read like this one, and half an answer must not pass for a whole one."""
    unpack = _Unpacker(encoding)
    chunks: list[bytes] = []
    size = 0
    while True:
        # http.client closes the socket by itself once the body is complete (the server
        # answered "Connection: close"). The socket must not be touched after that.
        # Checked before every read: a server that sends one byte at a time stays within
        # any per-read timeout, and only the limit on the whole exchange ends it.
        if not response.isclosed():
            _limit(sock, deadline)
        raw = b"" if response.isclosed() else response.read1(_CHUNK)
        if not raw:
            # ``length`` is what is still missing of the announced Content-Length.
            return b"".join(chunks), bool(response.length) or not unpack.finished()
        data = unpack.feed(raw, max_bytes - size + 1)
        chunks.append(data)
        size += len(data)
        if size > max_bytes:
            return b"".join(chunks)[:max_bytes], True


class _Unpacker:
    """Undo ``gzip`` or ``deflate``, never producing more than the caller asks for."""

    def __init__(self, encoding: str) -> None:
        self._encoding = encoding.strip().lower()
        if self._encoding not in ("", "identity", "gzip", "x-gzip", "deflate"):
            raise TransportError(
                "protocol", f"the server used a content encoding that was not asked for: {encoding}"
            )
        self._engine: Any = None

    def feed(self, raw: bytes, at_most: int) -> bytes:
        if self._encoding in ("", "identity"):
            return raw
        if self._engine is None:
            self._engine = zlib.decompressobj(self._window_bits(raw))
        return bytes(self._engine.decompress(raw, at_most))

    def finished(self) -> bool:
        """Whether a compressed stream came to its end (always true without compression)."""
        return self._engine is None or bool(self._engine.eof)

    def _window_bits(self, first: bytes) -> int:
        if self._encoding != "deflate":
            return 16 + zlib.MAX_WBITS
        # "deflate" should mean a zlib stream, but some servers send the raw one.
        wrapped = len(first) >= 2 and first[0] & 0x0F == 8 and (first[0] << 8 | first[1]) % 31 == 0
        return zlib.MAX_WBITS if wrapped else -zlib.MAX_WBITS


def _limit(sock: socket.socket, deadline: float, *, at_most: float | None = None) -> None:
    """Give the next socket operation the time that is left, or raise if none is."""
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError("the time limit of the exchange has passed")
    sock.settimeout(remaining if at_most is None else min(remaining, at_most))


def _host_header(target: HttpTarget) -> str:
    host = f"[{target.host}]" if ":" in target.host else target.host
    return host if target.port == DEFAULT_PORTS[target.scheme] else f"{host}:{target.port}"


def _is_address(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return False
    return True
