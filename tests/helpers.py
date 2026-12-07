"""Helpers shared by the tests that inspect what a run left on disk."""

from __future__ import annotations

import contextlib
import ipaddress
import json
import os
import signal
import socket
import stat
import subprocess
import threading
from pathlib import Path
from typing import Any

from kit_shim.schema import ShimSchema


class NetworkUsed(AssertionError):
    """A test tried to reach a machine other than this one (see conftest.py).

    Defined here and not in conftest.py: pytest loads that file under another module
    name than ``tests.conftest``, and a class imported twice is two classes.
    """


class NetworkGuard:
    """Refuses what would leave this machine, and remembers that it was tried.

    Refusing is not enough: code that catches every exception (the fetch helper, the
    pipeline, the run command) catches the refusal too, and the test would go on as if
    nothing had happened. So every attempt is kept, and ``verify`` at the end of the
    test reports them.
    """

    def __init__(self) -> None:
        self.attempts: list[str] = []
        self._lock = threading.Lock()

    def refuse(self, what: str) -> None:
        with self._lock:
            self.attempts.append(what)
        raise NetworkUsed(what)

    def connect(self, sock: socket.socket, address: Any) -> None:
        """Called in place of ``socket.connect``: only this machine may be reached."""
        host = address[0] if isinstance(address, tuple) else address
        if not (_is_loopback(host) or sock.family == socket.AF_UNIX):
            self.refuse(f"a test tried to connect to {address!r}")

    def lookup(self, host: object) -> None:
        """Called before ``socket.getaddrinfo``: an address or this machine needs no lookup."""
        name = host.decode("ascii", "replace") if isinstance(host, bytes) else host
        if name is None or name == "localhost" or _is_address(name):
            return
        self.refuse(f"a test tried to look up {name!r}")

    def verify(self) -> None:
        with self._lock:
            attempts = list(self.attempts)
        if attempts:
            raise NetworkUsed(
                "the code under test tried to reach the network: " + "; ".join(attempts)
            )


def _is_address(host: object) -> bool:
    try:
        ipaddress.ip_address(str(host).split("%")[0])
    except ValueError:
        return False
    return True


def _is_loopback(host: object) -> bool:
    return _is_address(host) and ipaddress.ip_address(str(host).split("%")[0]).is_loopback


def run_dirs(out_dir: Path) -> list[Path]:
    """Every run directory below ``out_dir``, oldest first.

    A run directory is a real directory. The ``latest`` link is not one, and neither is
    the temporary link that exists for an instant while ``latest`` is replaced. A listing
    can name that link and find it gone a moment later, so one ``lstat`` per candidate
    decides: a link and a name that no longer exists are both left out.
    """
    return sorted(p.parent for p in out_dir.glob("*/*/output.json") if _is_real_directory(p.parent))


def _is_real_directory(path: Path) -> bool:
    try:
        return stat.S_ISDIR(path.lstat().st_mode)
    except OSError:
        return False


def stop(process: subprocess.Popen[bytes]) -> None:
    """End a run that was started in its own process group, and wait for it.

    For the ``finally`` of a test. Without the wait Python warns when the handle of the
    killed process is collected, and with warnings as errors that fails whichever test
    happens to be running at that moment.
    """
    if process.poll() is None:
        # The group can end on its own between the two calls; then there is nothing to kill.
        with contextlib.suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)
    process.wait(timeout=20)


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def assert_valid_output(path: Path) -> dict[str, Any]:
    """The file exists, is complete JSON and satisfies the output schema."""
    assert path.is_file(), f"no output file at {path}"
    document = read_json(path)
    assert ShimSchema().violations(document) == []
    return document  # type: ignore[no-any-return]


def assert_all_not_verifiable(document: dict[str, Any], expected_ids: list[str]) -> None:
    assert [entry["sentence_id"] for entry in document["entries"]] == expected_ids
    for entry in document["entries"]:
        assert entry["judgement"] == "not_verifiable"
        assert entry["evidence"] is None
    assert document["verdict"] == {"decision": "no", "findings": []}
