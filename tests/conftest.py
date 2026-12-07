"""Shared test configuration. Unit and property tests never touch the network."""

from __future__ import annotations

import socket
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from hypothesis import HealthCheck, settings

from tests.helpers import NetworkGuard

REPO_ROOT = Path(__file__).resolve().parent.parent
FIXTURES = REPO_ROOT / "tests" / "fixtures"

# No per-example deadline: a slow CI machine must not turn a correct property into a flake.
settings.register_profile(
    "default",
    deadline=None,
    print_blob=True,
    suppress_health_check=[HealthCheck.too_slow],
)
settings.load_profile("default")


@pytest.fixture
def repo_root() -> Path:
    return REPO_ROOT


@pytest.fixture
def fixtures() -> Path:
    return FIXTURES


@pytest.fixture(autouse=True)
def _never_a_real_provider(monkeypatch: pytest.MonkeyPatch) -> None:
    """No test uses a provider, whatever keys the developer's ``.env`` or shell holds.

    A run started by a test, in this process or as ``./run``, sees ``REDFLAG_OFFLINE``
    and uses no provider at all. A test that wants the pipeline sets
    ``REDFLAG_REPLAY_DIR``, which answers from recordings.
    """
    monkeypatch.setenv("REDFLAG_OFFLINE", "1")


@pytest.fixture(autouse=True)
def network_attempts(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[str]]:
    """Unit and property tests never touch the network (brief 8). This makes it a fact:
    a connection or a datagram to anything but this machine, or the lookup of a name,
    fails the test, also when the code under test swallows the refusal. A process that a
    test starts is not covered; it runs with the offline switch (the fixture above).

    A test that provokes a refusal on purpose takes this fixture and clears the list.
    """
    guard = NetworkGuard()
    real = {name: getattr(socket.socket, name) for name in ("connect", "connect_ex", "sendto")} | {
        name: getattr(socket, name) for name in ("getaddrinfo", "gethostbyname", "gethostbyname_ex")
    }

    def connect(self: socket.socket, address: Any) -> Any:
        guard.connect(self, address)
        return real["connect"](self, address)

    def connect_ex(self: socket.socket, address: Any) -> Any:
        guard.connect(self, address)
        return real["connect_ex"](self, address)

    def sendto(self: socket.socket, data: Any, *rest: Any) -> Any:
        guard.connect(self, rest[-1])  # the address comes last, after optional flags
        return real["sendto"](self, data, *rest)

    def lookup(name: str) -> Any:
        def guarded(host: Any, *args: Any, **kwargs: Any) -> Any:
            guard.lookup(host)
            return real[name](host, *args, **kwargs)

        return guarded

    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket.socket, "connect_ex", connect_ex)
    monkeypatch.setattr(socket.socket, "sendto", sendto)
    for name in ("getaddrinfo", "gethostbyname", "gethostbyname_ex"):
        monkeypatch.setattr(socket, name, lookup(name))
    yield guard.attempts
    guard.verify()
