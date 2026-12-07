"""The trace of a run: one line per thing that happened (brief 6.11).

Every query, URL, fetch status, candidate passage, judgement step and decision goes
here with its reason, so that the path from a claim to its evidence can be shown and the
benchmark can locate where points were lost. One JSON object per line; a run that is
killed loses at most its last line. Standard library only.
"""

from __future__ import annotations

import json
import os
import threading
from collections.abc import Callable
from pathlib import Path

from redflag.output import without_keys

#: The kinds of event a run records.
KINDS = (
    "target",
    "profile",
    "claim",
    "gap",
    "query",
    "search",
    "failover",
    "skipped",
    "fetch",
    "passage",
    "gate",
    "judgement",
    "policy",
    "decision",
    "problem",
)


class Trace:
    """Appends events to ``trace.jsonl``. Safe to share between threads. Never raises."""

    def __init__(self, path: Path | None, elapsed: Callable[[], float]) -> None:
        """``path`` may be ``None``: then events are dropped (a run without a directory)."""
        self.path = path
        self._elapsed = elapsed
        self._lock = threading.Lock()
        self._closed = path is None

    def event(self, kind: str, sentence: str | None = None, **details: object) -> None:
        """Record that something of ``kind`` happened, for ``sentence`` if it belongs to one."""
        if kind not in KINDS:
            raise ValueError(f"unknown kind of trace event: {kind!r}")
        record = {"t": round(self._elapsed(), 3), "kind": kind, "sentence": sentence, **details}
        line = without_keys(json.dumps(record, ensure_ascii=False, default=str)) + "\n"
        data = line.encode("utf-8", errors="replace")
        with self._lock:
            if self._closed or self.path is None:
                return
            try:
                # Opened, written with one call and closed again: nothing stays open that
                # a kill could leave half-flushed, and a line is never torn.
                descriptor = os.open(self.path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
                try:
                    os.write(descriptor, data)
                finally:
                    os.close(descriptor)
            except OSError:
                # A trace that cannot be written must not cost the run its answer.
                self._closed = True

    def close(self) -> None:
        """Stop recording. Work that finishes after the run has ended leaves no late lines."""
        with self._lock:
            self._closed = True


def read_trace(path: Path) -> list[dict[str, object]]:
    """The events of a trace file. A torn last line, as a kill leaves it, is skipped."""
    events: list[dict[str, object]] = []
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return events
    for line in lines:
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict):
            events.append(event)
    return events
