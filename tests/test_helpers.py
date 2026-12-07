"""The helpers the run tests rely on must not race the run they watch.

Found on 2026-11-26: one run of `make check` failed two tests although nothing was wrong
with the run command. The helper that lists run directories had picked up the temporary
link that exists for an instant while `latest` is replaced, and a test then waited 20
seconds for a directory that was gone. The same test killed its process without waiting
for it, and the warning about that was blamed on an unrelated test.
"""

from __future__ import annotations

import contextlib
import os
import socket
import subprocess
import threading
from pathlib import Path

import pytest

from redflag.cli import _point_latest_at
from redflag.config import load_settings
from redflag.net import HttpRequest, HttpTransport
from tests.helpers import NetworkGuard, NetworkUsed, run_dirs, stop


def test_run_dirs_lists_run_directories_and_not_the_latest_link(tmp_path: Path) -> None:
    out_dir = tmp_path / "out"
    first = out_dir / "story" / "20261126T000000Z-1"
    second = out_dir / "story" / "20261126T000001Z-2"
    for run_dir in (first, second):
        run_dir.mkdir(parents=True)
        (run_dir / "output.json").write_text("{}", encoding="utf-8")
        _point_latest_at(run_dir)
    assert run_dirs(out_dir) == [first, second]


def test_run_dirs_never_reports_the_latest_link_while_it_is_replaced(tmp_path: Path) -> None:
    out_dir = tmp_path / "out"
    run_dir = out_dir / "story" / "20261126T000000Z-1"
    run_dir.mkdir(parents=True)
    (run_dir / "output.json").write_text("{}", encoding="utf-8")
    stop_replacing = threading.Event()

    def replace_the_link_again_and_again() -> None:
        while not stop_replacing.is_set():
            _point_latest_at(run_dir)

    replacer = threading.Thread(target=replace_the_link_again_and_again)
    replacer.start()
    try:
        seen = {tuple(run_dirs(out_dir)) for _ in range(3000)}
    finally:
        stop_replacing.set()
        replacer.join()
    assert seen == {(run_dir,)}


def test_stopping_a_run_reaps_its_process() -> None:
    process = subprocess.Popen(["sleep", "60"], start_new_session=True)
    stop(process)
    assert process.returncode is not None


def test_stopping_a_run_that_has_ended_is_harmless() -> None:
    process = subprocess.Popen(["true"], start_new_session=True)
    assert process.wait(timeout=20) == 0
    stop(process)
    assert process.returncode == 0


# --- The test suite stays on this machine ------------------------------------------------------


def test_a_test_that_connects_beyond_this_machine_fails(network_attempts: list[str]) -> None:
    """The guard in conftest.py: unit tests never touch the network (brief 8)."""
    for address in (
        ("93.184.216.34", 80),
        ("2606:4700:4700::1111", 443, 0, 0),
        ("example.org", 80),
    ):
        family = socket.AF_INET6 if len(address) == 4 else socket.AF_INET
        with socket.socket(family, socket.SOCK_STREAM) as sock, pytest.raises(NetworkUsed):
            sock.connect(address)
    assert len(network_attempts) == 3
    network_attempts.clear()  # they were the point of this test


def test_looking_up_a_name_beyond_this_machine_fails_too(network_attempts: list[str]) -> None:
    """Found by review on 2026-11-26: a name lookup leaves the machine as well."""
    with pytest.raises(NetworkUsed):
        socket.getaddrinfo("example.org", 443)
    assert network_attempts == ["a test tried to look up 'example.org'"]
    network_attempts.clear()
    for local in ("127.0.0.1", "::1", "localhost", "93.184.216.34", None):
        socket.getaddrinfo(local, 80, type=socket.SOCK_STREAM)  # an address needs no lookup
    assert network_attempts == []


def test_the_other_ways_out_of_the_machine_are_closed_as_well(network_attempts: list[str]) -> None:
    """Found when the fixes of the review were reviewed: a connection can also be made
    with connect_ex, a datagram needs no connection, and a name has older lookups."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock, pytest.raises(NetworkUsed):
        sock.connect_ex(("93.184.216.34", 80))
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock, pytest.raises(NetworkUsed):
        sock.sendto(b"x", ("93.184.216.34", 53))
    with pytest.raises(NetworkUsed):
        socket.gethostbyname("example.org")
    with pytest.raises(NetworkUsed):
        socket.gethostbyname_ex("example.org")
    assert len(network_attempts) == 4
    network_attempts.clear()
    assert socket.gethostbyname("127.0.0.1") == "127.0.0.1"
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as receiver:
        receiver.bind(("127.0.0.1", 0))
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sender:
            assert sender.sendto(b"x", receiver.getsockname()) == 1
            assert sender.connect_ex(receiver.getsockname()) == 0
    assert network_attempts == []


def test_the_real_transport_looks_names_up_through_the_guarded_function(
    network_attempts: list[str],
) -> None:
    """Otherwise the guard would not see what the code under test resolves."""
    with pytest.raises(NetworkUsed):
        HttpTransport().send(HttpRequest("GET", "https://example.org/"))
    assert network_attempts == ["a test tried to look up 'example.org'"]
    network_attempts.clear()


def test_an_attempt_whose_error_was_swallowed_still_fails_the_test() -> None:
    """Found by review on 2026-11-26. Code that catches every exception (the fetch helper,
    the pipeline, the run command) also caught the guard's, and the test went on."""
    guard = NetworkGuard()
    with contextlib.suppress(Exception):
        guard.refuse("a test tried to connect to ('93.184.216.34', 80)")
    with pytest.raises(NetworkUsed) as caught:
        guard.verify()
    assert "93.184.216.34" in str(caught.value)
    NetworkGuard().verify()  # nothing was tried: nothing to report


def test_the_loopback_interface_stays_open_for_tests(network_attempts: list[str]) -> None:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        with socket.socket() as client:
            client.connect(listener.getsockname())
    assert network_attempts == []


def test_every_test_runs_with_the_offline_switch_set() -> None:
    assert os.environ.get("REDFLAG_OFFLINE") == "1"
    assert load_settings().offline is True
