"""A replay cache for development (brief 7.4).

An evaluation runs the same stories again and again. With a cache, what a search, a
page and a model answered is kept by its content: a search by its query, a page by its
address, a model answer by its stage, its model and the exact text it was asked. A run
that asks the same again is answered from the cache and pays nothing. A change to one
stage (a new prompt, another model, or a new salt for that stage) changes the keys of
that stage only, so only that stage is paid for again.

A frozen cache only answers. It asks nobody, writes nothing, and what it does not hold
fails the way a provider fails: that is a replay, the same output every time.

Only answers are kept, never what was sent. An entry is found by a hash of the
question. A cache that cannot be written never disturbs a run. Standard library only.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from redflag.interfaces import (
    FetchedPage,
    FetchPort,
    FreeResults,
    SearchError,
    SearchPort,
    SearchResult,
)
from redflag.models import (
    Completion,
    ModelProvider,
    ModelRequest,
    ModelSpec,
    ProviderError,
    Role,
    Usage,
)
from redflag.output import atomic_write_text

NAME = "cache"
_DESCRIPTION = "cache.json"


@dataclass(frozen=True, slots=True)
class Description:
    """Which providers and models filled a cache, and what they charge."""

    models: str = NAME
    search: str = ""
    usd_per_query: float = 0.0
    specs: Mapping[str, ModelSpec] = field(default_factory=dict)


class Cache:
    """Answers kept by their question. Safe to share between threads."""

    def __init__(
        self,
        directory: Path,
        *,
        salts: Mapping[str, str] | None = None,
        frozen: bool = False,
        warn: Callable[[str], object] = lambda message: None,
    ) -> None:
        self.directory = directory
        self.frozen = frozen
        #: Per stage (``search``, ``fetch``, ``claims``, ``passage``, ``judge``): a word
        #: that is part of the key. Changing it makes that stage ask again.
        self._salts = dict(salts or {})
        self._warn = warn
        self._warned = False

    def search(self, port: SearchPort | None, provider: str) -> SearchPort:
        return _CachedSearch(None if self.frozen else port, provider, self)

    def fetch(self, port: FetchPort | None) -> FetchPort:
        return _CachedFetch(None if self.frozen else port, self)

    def provider(self, provider: ModelProvider | None) -> ModelProvider:
        return _CachedProvider(None if self.frozen else provider, self)

    def describe(self, description: Description) -> None:
        """Note which providers and models fill the cache, for a later replay.

        A frozen cache answers for these models and says what they would have charged.
        """
        if self.frozen:
            return
        self.write(
            _DESCRIPTION,
            {
                "models": description.models,
                "search": description.search,
                "usd_per_query": description.usd_per_query,
                "roles": {
                    role: {
                        "model": spec.model,
                        "usd_per_mtok_in": spec.usd_per_mtok_in,
                        "usd_per_mtok_out": spec.usd_per_mtok_out,
                        "settings": spec.settings,
                    }
                    for role, spec in description.specs.items()
                },
            },
        )

    def described(self) -> Description:
        """What ``describe`` noted. A cache without a note is described by nothing."""
        found = self.read(_DESCRIPTION)
        if not isinstance(found, dict):
            return Description()
        try:
            roles = found.get("roles")
            return Description(
                models=str(found.get("models") or NAME),
                search=str(found.get("search") or ""),
                usd_per_query=float(found.get("usd_per_query") or 0.0),
                specs={
                    str(role): ModelSpec(
                        str(spec["model"]),
                        float(spec["usd_per_mtok_in"]),
                        float(spec["usd_per_mtok_out"]),
                        str(spec.get("settings") or ""),
                    )
                    for role, spec in (roles.items() if isinstance(roles, dict) else ())
                },
            )
        except (AttributeError, KeyError, TypeError, ValueError):
            return Description()

    # --- Keys and files ------------------------------------------------------------------

    def key(self, stage: str, *parts: object) -> str:
        question = json.dumps(
            [stage, self._salts.get(stage, ""), *parts], ensure_ascii=False, sort_keys=True
        )
        return hashlib.sha256(question.encode("utf-8", errors="replace")).hexdigest()[:32]

    def read(self, name: str) -> Any:
        """What the file ``name`` holds, or ``None`` when it is missing or damaged."""
        try:
            return json.loads((self.directory / name).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def write(self, name: str, document: object) -> None:
        """Write one entry. Whatever goes wrong here stays here (invariant I2)."""
        if self.frozen:
            return
        try:
            path = self.directory / name
            path.parent.mkdir(parents=True, exist_ok=True)
            atomic_write_text(path, json.dumps(document, ensure_ascii=False, indent=1) + "\n")
        except Exception as error:  # noqa: BLE001 - a cache must never cost the run anything
            if not self._warned:
                self._warned = True
                self._warn(
                    f"could not write to the cache ({type(error).__name__}: {error}); "
                    "the run goes on, and asks again next time"
                )


def _results(kept: object) -> FreeResults | None:
    """The search results of a cache entry, or ``None`` when it is missing or damaged."""
    if not isinstance(kept, list):
        return None
    try:
        return FreeResults(
            SearchResult(
                url=str(item["url"]),
                title=str(item.get("title", "")),
                snippet=str(item.get("snippet", "")),
                rank=int(item.get("rank", index)),
                date=item.get("date"),
            )
            for index, item in enumerate(kept, start=1)
            if isinstance(item, dict) and "url" in item
        )
    except (TypeError, ValueError):
        return None


def _completion(kept: object, model: str) -> Completion | None:
    """The model answer of a cache entry, or ``None`` when it is missing or damaged."""
    if not isinstance(kept, dict) or not isinstance(kept.get("text"), str):
        return None
    try:
        usage = Usage(int(kept.get("input_tokens", 0)), int(kept.get("output_tokens", 0)))
    except (TypeError, ValueError):
        return None
    return Completion(kept["text"], usage, str(kept.get("model") or model), cached=True)


class _CachedSearch:
    def __init__(self, port: SearchPort | None, provider: str, cache: Cache) -> None:
        self._port = port
        self._provider = provider
        self._cache = cache

    def search(self, query: str, *, max_results: int = 10) -> Sequence[SearchResult]:
        asked = " ".join(query.split())
        name = f"search/{self._cache.key('search', self._provider, asked, max_results)}.json"
        kept = _results(self._cache.read(name))
        if kept is not None:
            return kept
        if self._port is None:
            raise SearchError("not_cached", f"the cache holds no answer for the query {asked!r}")
        results = self._port.search(query, max_results=max_results)
        self._cache.write(name, [asdict(result) for result in results])
        return results


class _CachedFetch:
    def __init__(self, port: FetchPort | None, cache: Cache) -> None:
        self._port = port
        self._cache = cache

    def fetch(self, url: str) -> FetchedPage:
        name = f"pages/{self._cache.key('fetch', url)}.json"
        kept = self._cache.read(name)
        if isinstance(kept, dict) and isinstance(kept.get("text"), str):
            return FetchedPage(
                url=url,
                final_url=str(kept.get("final_url") or url),
                ok=True,
                text=kept["text"],
                status=kept.get("status"),
                content_type=kept.get("content_type"),
                published=kept.get("published"),
            )
        if self._port is None:
            return FetchedPage(url, url, ok=False, text="", error="the page is not in the cache")
        page = self._port.fetch(url)
        if page.ok:
            # A page that could not be fetched is tried again next time: a timeout
            # today is not a fact about the page.
            self._cache.write(
                name,
                {
                    "url": page.url,
                    "final_url": page.final_url,
                    "status": page.status,
                    "content_type": page.content_type,
                    "published": page.published,
                    "text": page.text,
                },
            )
        return page


class _CachedProvider:
    def __init__(self, provider: ModelProvider | None, cache: Cache) -> None:
        self._provider = provider
        self._cache = cache
        self._described = cache.described() if provider is None else Description()
        self.name = provider.name if provider is not None else self._described.models

    def spec(self, role: Role) -> ModelSpec:
        if self._provider is not None:
            return self._provider.spec(role)
        # The model's name is part of the key of its answers. Its prices say what an
        # answer would have cost; an answer from the cache is charged nothing.
        return self._described.specs.get(role, ModelSpec(NAME, 0.0, 0.0))

    def complete(self, request: ModelRequest, user: str, timeout_s: float) -> Completion:
        stage = request.label.split(":", 1)[0]
        spec = self.spec(request.role)
        # Everything an answer depends on: who was asked, with which settings, and what.
        # An effort of the request's own is part of what the answer depends on; a
        # request without one has the key it always had.
        settings = spec.settings
        if request.effort is not None:
            settings = f"{settings} step_effort={request.effort}"
        key = self._cache.key(
            stage, self.name, spec.model, settings, request.system, user, request.schema
        )
        name = f"models/{stage}/{key}.json"
        kept = _completion(self._cache.read(name), spec.model)
        if kept is not None:
            return kept
        if self._provider is None:
            raise ProviderError("not_cached", f"the cache holds no answer for {request.label!r}")
        completion = self._provider.complete(request, user, timeout_s)
        self._cache.write(
            name,
            {
                "text": completion.text,
                "input_tokens": completion.usage.input_tokens,
                "output_tokens": completion.usage.output_tokens,
                "model": completion.model,
            },
        )
        return completion
