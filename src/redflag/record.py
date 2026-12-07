"""Writing down what a run was answered, in the form that ``redflag.replay`` reads.

With ``REDFLAG_RECORD_DIR`` set, every search result, every fetched page and every
model answer of a run is kept in that directory while the run works. The run itself is
not changed by it: the wrappers here hand everything through. Played back with
``REDFLAG_REPLAY_DIR``, the same story gives the same output without a network and
without cost.

Only answers are written, never what was sent: a request carries the key in a header,
and a recording has no place for it. What failed is not recorded, except a page that
could not be fetched; on replay the missing answer fails again, which is what happened.

Every file is replaced atomically after each answer, so a run that is killed leaves
recordings that can be used. A recording that cannot be written never disturbs the run:
the run says so once and goes on. Standard library only.
"""

from __future__ import annotations

import hashlib
import json
import threading
from collections.abc import Callable, Sequence
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from redflag.interfaces import FetchedPage, FetchPort, SearchPort, SearchResult
from redflag.models import Completion, ModelProvider, ModelRequest, ModelSpec, Role
from redflag.output import atomic_write_text


class Recorder:
    """Keeps the answers of one run. Safe to share between threads."""

    def __init__(
        self, directory: Path, *, warn: Callable[[str], object] = lambda message: None
    ) -> None:
        self.directory = directory
        self._warn = warn
        self._warned = False
        self._searches: dict[str, list[dict[str, Any]]] = {}
        self._models: dict[str, dict[str, Any]] = {}
        self._lock = threading.Lock()

    def search(self, port: SearchPort) -> SearchPort:
        return _RecordingSearch(port, self)

    def fetch(self, port: FetchPort) -> FetchPort:
        return _RecordingFetch(port, self)

    def provider(self, provider: ModelProvider) -> ModelProvider:
        return _RecordingProvider(provider, self)

    def keep_search(self, query: str, results: Sequence[SearchResult]) -> None:
        with self._lock:
            self._searches[" ".join(query.split())] = [asdict(result) for result in results]
            self._write("search.json", self._searches)

    def keep_model(self, label: str, completion: Completion) -> None:
        with self._lock:
            # A call that needed a repair is asked twice under one label, and the later
            # answer replaces the earlier one. If the second exchange fails, the first
            # answer stays, and a replay fails on it as the run did.
            self._models[label] = {
                "text": completion.text,
                "input_tokens": completion.usage.input_tokens,
                "output_tokens": completion.usage.output_tokens,
                "model": completion.model,
            }
            self._write("models.json", self._models)

    def keep_page(self, page: FetchedPage) -> None:
        text_hash = hashlib.sha256(page.text.encode("utf-8", errors="replace")).hexdigest()
        document = {
            "url": page.url,
            "final_url": page.final_url,
            "ok": page.ok,
            "status": page.status,
            "content_type": page.content_type,
            "error": page.error,
            "published": page.published,
            "fetched": datetime.now(UTC).strftime("%Y-%m-%d"),
            "sha256": f"sha256:{text_hash}",
            "text": page.text,
        }
        name = hashlib.sha256(page.url.encode("utf-8", errors="replace")).hexdigest()[:12]
        with self._lock:
            self._write(f"pages/{name}.json", document)

    def _write(self, name: str, document: object) -> None:
        """Write one file. Whatever goes wrong here stays here (invariant I2)."""
        try:
            path = self.directory / name
            path.parent.mkdir(parents=True, exist_ok=True)
            atomic_write_text(path, json.dumps(document, ensure_ascii=False, indent=1) + "\n")
        except Exception as error:  # noqa: BLE001 - recording must never cost the run anything
            if not self._warned:
                self._warned = True
                self._warn(
                    f"could not write a recording ({type(error).__name__}: {error}); "
                    "the run goes on, its recordings are incomplete"
                )


class _RecordingSearch:
    def __init__(self, port: SearchPort, recorder: Recorder) -> None:
        self._port = port
        self._recorder = recorder

    def search(self, query: str, *, max_results: int = 10) -> Sequence[SearchResult]:
        results = self._port.search(query, max_results=max_results)
        self._recorder.keep_search(query, results)
        return results


class _RecordingFetch:
    def __init__(self, port: FetchPort, recorder: Recorder) -> None:
        self._port = port
        self._recorder = recorder

    def fetch(self, url: str) -> FetchedPage:
        page = self._port.fetch(url)
        self._recorder.keep_page(page)
        return page


class _RecordingProvider:
    def __init__(self, provider: ModelProvider, recorder: Recorder) -> None:
        self._provider = provider
        self._recorder = recorder
        self.name = provider.name

    def spec(self, role: Role) -> ModelSpec:
        return self._provider.spec(role)

    def complete(self, request: ModelRequest, user: str, timeout_s: float) -> Completion:
        completion = self._provider.complete(request, user, timeout_s)
        self._recorder.keep_model(request.label, completion)
        return completion
