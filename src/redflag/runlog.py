"""The run log.

The challenge asks every run for a log "with cost, runtime and the fetched text of each
cited page", produced unedited by the one command. It holds: ``cost`` (in USD, as it is
charged, and in EUR), ``calls`` (one entry per model exchange and per search),
``stages`` (timings) and ``cited_pages`` (URL, hash and fetched text).

The text of a cited page is in the log before the output names the page, so that a run
killed at any moment leaves no quote without its page. Like the output file, the log is
replaced atomically. Standard library only.
"""

from __future__ import annotations

import json
import platform
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from redflag import __version__
from redflag.output import atomic_write_text

#: A wall clock this many seconds ahead of the process's clock means: the machine slept.
SLEEP_NOTED_S = 30
MAX_WARNINGS = 200
MAX_CALLS = 5000
#: The budget of the project is in EUR, the providers charge in USD. Until a rate is
#: named, one dollar counts as one euro (decision D-043).
EUR_PER_USD = 1.0


def _utc_now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


@dataclass
class RunLog:
    path: Path
    run_id: str
    story_path: str | None
    clock: Callable[[], float] = time.monotonic
    wall: Callable[[], float] = time.time
    status: str = "running"
    story_id: str = ""
    sentences: int = 0
    kit: str = ""
    faults: str | None = None
    started_at: str = field(default_factory=_utc_now)
    #: Which providers and models the run uses, for whoever reads the log.
    providers: dict[str, str] = field(default_factory=dict)
    #: The names of the company the story is about. An audit of the finished run needs
    #: them to apply the source policy again.
    target_names: list[str] = field(default_factory=list)
    _warnings: list[str] = field(default_factory=list)
    _dropped_warnings: int = 0
    _calls: list[dict[str, object]] = field(default_factory=list)
    _dropped_calls: int = 0
    _cost_usd: dict[str, float] = field(default_factory=dict)
    _saved_usd: float = 0.0
    _stages: dict[str, float] = field(default_factory=dict)
    _pages: dict[str, dict[str, object]] = field(default_factory=dict)
    _fetched: int = 0
    _lock: threading.RLock = field(default_factory=threading.RLock)
    _write_lock: threading.Lock = field(default_factory=threading.Lock)
    _t0: float = field(init=False)
    _wall0: float = field(init=False)

    def __post_init__(self) -> None:
        self._t0 = self.clock()
        self._wall0 = self.wall()

    def runtime_s(self) -> float:
        """Seconds since the run started, on whichever clock has seen more time pass.

        The monotonic clock stands still while a laptop sleeps; the wall clock does not.
        """
        return round(max(self.clock() - self._t0, self.wall() - self._wall0), 3)

    def slept_s(self) -> int:
        """Seconds the machine was asleep during the run, as far as two clocks show it:
        what the wall clock has seen beyond the monotonic one. 0 below ``SLEEP_NOTED_S``.
        """
        ahead = (self.wall() - self._wall0) - (self.clock() - self._t0)
        return round(ahead) if ahead >= SLEEP_NOTED_S else 0

    def warn(self, message: str) -> None:
        """Record a warning once. The list is capped so that a loop cannot bloat the log."""
        with self._lock:
            if message in self._warnings:
                return
            if len(self._warnings) >= MAX_WARNINGS:
                self._dropped_warnings += 1
                return
            self._warnings.append(message)

    def warnings(self) -> list[str]:
        """The warnings recorded so far."""
        with self._lock:
            return list(self._warnings)

    def call(
        self,
        kind: str,
        provider: str,
        cost_usd: float,
        *,
        saved_usd: float = 0.0,
        **details: object,
    ) -> None:
        """Record one exchange with a provider: a model call or a search.

        ``saved_usd`` is what the exchange would have cost had a cache not answered it.
        """
        with self._lock:
            self._cost_usd[provider] = self._cost_usd.get(provider, 0.0) + cost_usd
            self._saved_usd += saved_usd
            if len(self._calls) >= MAX_CALLS:
                self._dropped_calls += 1
                return
            entry = {"kind": kind, "provider": provider, "cost_usd": round(cost_usd, 6), **details}
            if saved_usd:
                entry["saved_usd"] = round(saved_usd, 6)
            self._calls.append(entry)

    def cost_usd(self) -> float:
        """What the run has spent so far."""
        with self._lock:
            return sum(self._cost_usd.values())

    def fetched(self) -> None:
        """Count one page that was fetched."""
        with self._lock:
            self._fetched += 1

    def stage(self, name: str, seconds: float) -> None:
        """Add ``seconds`` to the time spent in the stage ``name``."""
        with self._lock:
            self._stages[name] = self._stages.get(name, 0.0) + seconds

    def cite(
        self, url: str, final_url: str, sha256: str, text: str, published: str | None = None
    ) -> None:
        """Keep the fetched text of a page that the output is about to cite.

        ``published`` is the day the page was published, where the run could tell.
        """
        with self._lock:
            self._pages[url] = {
                "url": url,
                "final_url": final_url,
                "sha256": sha256,
                "words": len(text.split()),
                "text": text,
                **({"published": published} if published else {}),
            }

    def page_text(self, url: str) -> str | None:
        """The logged text of a cited page, or ``None`` when the page is not in the log."""
        with self._lock:
            page = self._pages.get(url)
            return str(page["text"]) if page is not None else None

    def to_dict(self) -> dict[str, object]:
        with self._lock:
            warnings = list(self._warnings)
            if self._dropped_warnings:
                warnings.append(f"{self._dropped_warnings} more warnings were not recorded")
            if self._dropped_calls:
                warnings.append(f"{self._dropped_calls} more calls were counted but not listed")
            total_usd = sum(self._cost_usd.values())
            kinds = [call["kind"] for call in self._calls]
            return {
                "schema": "runlog-1",
                "run_id": self.run_id,
                "version": __version__,
                "python": platform.python_version(),
                "story_path": self.story_path,
                "story_id": self.story_id,
                "sentences": self.sentences,
                "kit": self.kit,
                "started_at": self.started_at,
                "status": self.status,
                "runtime_s": self.runtime_s(),
                "providers": dict(self.providers),
                "target_names": list(self.target_names),
                "cost": {
                    "total_usd": round(total_usd, 6),
                    "by_provider": {
                        name: round(amount, 6) for name, amount in sorted(self._cost_usd.items())
                    },
                    "eur_per_usd": EUR_PER_USD,
                    "total_eur": round(total_usd * EUR_PER_USD, 6),
                },
                "saved_by_cache_usd": round(self._saved_usd, 6),
                "counts": {
                    "model_calls": kinds.count("model"),
                    "searches": kinds.count("search"),
                    "pages_fetched": self._fetched,
                    "pages_cited": len(self._pages),
                },
                "calls": list(self._calls),
                "stages": [
                    {"name": name, "seconds": round(seconds, 3)}
                    for name, seconds in self._stages.items()
                ],
                "cited_pages": [self._pages[url] for url in sorted(self._pages)],
                "faults": self.faults,
                "warnings": warnings,
            }

    def write(self) -> None:
        """Replace the log on disk. Raises ``OSError`` when the file system refuses."""
        slept = self.slept_s()
        if slept:
            # Said in the log, so that a gap in the trace is not read as a defect.
            self.warn(
                f"THE MACHINE SLEPT for about {slept} s during this run (a closed lid?); "
                "that time counts towards the deadline, and nothing was done in it"
            )
        # One writer at a time, and each takes its snapshot only when its turn has come.
        # Otherwise a thread that took its snapshot earlier could write it over a later
        # state of the log, and a page that the output already cites would be gone from
        # the disk. Recording goes on meanwhile: this is not the lock of the entries.
        with self._write_lock:
            # ensure_ascii keeps the file writable whatever characters a warning carries.
            text = json.dumps(self.to_dict(), ensure_ascii=True, indent=2) + "\n"
            atomic_write_text(self.path, text)
