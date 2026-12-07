"""This system inside the organiser's pipeline of eight fixed steps (kit 261206, D-110).

The kit asks for an entry point that goes through ``rfh.pipeline.main``: eight steps in a
fixed order, each a function ``step(story, prev) -> data`` whose data the kit stores, and
outputs that the kit builds from the stored steps alone. This module provides those
eight functions.

How the system is put into them. Its research is a loop: what a first pass leaves open
is searched again with other queries. So a full run does that loop once, when step 01 is
asked, through ``redflag.cli.main`` as ``./run`` does, with two things changed: a page
is fetched by the kit's fetch helper, whose text is the only text a quote is checked
against, and a quote passes the gate only if the kit's matcher accepts it. Every search,
every page and the analyst's answers are written down while the loop runs. Each step
then returns its part of what happened: the claims, the queries, the hits, the pages,
the passages, the judgements.

A run from step 05 (``--from 05``: how the jury tests whether judgements hold on the
same pages) asks nothing of the outside world but the reader and the judge: searches,
pages and the analyst's answers come from the stored steps 01 to 04.

Steps 07 and 08 are functions of the stored steps and of nothing else: 07 checks every
quote once more against the stored page with the kit's matcher, 08 derives the screen
verdict from the checked judgements by a rule in code.

Whatever fails, a step returns data the kit accepts: a sentence then stays
``not_verifiable`` (invariant I2).
"""

from __future__ import annotations

import dataclasses
import json
import os
import sys
import tempfile
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from redflag.coverage import open_point
from redflag.interfaces import (
    FetchedPage,
    FetchPort,
    Kit,
    MatchResult,
    SearchError,
    SearchPort,
    SearchResult,
)

#: The stage whose answers a run from step 05 asks anew: the judgement of each passage.
#: Every other answer of a model belongs to steps 01 to 04 and is stored with them.
ASKED_AGAIN = ("judge",)
#: What the reader noted on the pages it read. It is stored with the pages in step 04:
#: where on a page a claim is spoken to is part of having read the page, and a run
#: from step 05 then cuts the same passages from the same pages.
READING = "passage"
#: The most quotes an entry may carry (kit README, "Output format").
MOST_QUOTES = 5
#: The name under which what belongs to the company as a whole is stored in step 03.
WHOLE_STORY = "S0"
VERDICTS = ("supported", "contradicted", "not_verifiable")
#: How far a run for the kit reads: addresses tried and pages read for a sentence, quotes
#: kept, quotes judged. Wider than `./run` (18, 12, 6, 5): which pages a run reads is
#: what two runs differ by most, and the kit allows twenty minutes (E-41).
LIMITS = (30, 24, 10, 10)
#: The queries of a sentence that are asked in a round: one built by code from the
#: sentence, the same in every run (E-19), the analyst's three, and one with the year.
QUERIES = 5
#: How many pages that other sentences fetched a sentence reads at the end (E-42).
STORE_PAGES = 6
#: For an experiment: the four numbers, separated by commas.
LIMITS_VARIABLE = "REDFLAG_KIT_LIMITS"
NOT_VERIFIABLE = "not_verifiable"

Step = Callable[[dict[str, Any], dict[str, Any]], Any]


def _rfh(root: Path) -> Any:
    """The kit's package. It is not installed: it is read from ``vendor/kit``."""
    kit_dir = str(root / "vendor" / "kit")
    if kit_dir not in sys.path:
        sys.path.insert(0, kit_dir)
    import importlib

    for part in ("fetch", "match", "search", "llm"):
        importlib.import_module(f"rfh.{part}")
    return importlib.import_module("rfh")


# --- The kit's fetch helper, matcher and search behind this system's interfaces -------------------


class KitFetch:
    """A page as the kit's fetch helper extracts it: the text quotes are checked against."""

    def __init__(self, root: Path) -> None:
        self._rfh = _rfh(root)
        self.fetched_at: dict[str, str] = {}

    def fetch(self, url: str) -> FetchedPage:
        try:
            page = self._rfh.fetch.fetch(url)
        except Exception as error:  # noqa: BLE001 - a page must never fail a run
            return FetchedPage(url, url, ok=False, text="", error=f"{type(error).__name__}")
        readable = bool(self._rfh.fetch.readable(page))
        self.fetched_at[url] = str(page.get("fetched_at") or "")
        status = page.get("status")
        return FetchedPage(
            url=url,
            final_url=str(page.get("final_url") or url),
            ok=readable,
            text=str(page.get("text") or "") if readable else "",
            status=status if isinstance(status, int) else None,
            content_type=page.get("content_type"),
            error=None if readable else str(page.get("error") or "not readable"),
        )


class KitMatcher:
    """The jury's matcher: on the page, whole words, six to sixty of them."""

    def __init__(self, root: Path) -> None:
        self._match = _rfh(root).match

    def match(self, quote: str, page_text: str) -> MatchResult:
        if not self._match.quote_length_ok(quote):
            return MatchResult(False, "the quote does not have 6 to 60 words")
        if not self._match.quote_on_page(quote, page_text):
            return MatchResult(False, "the quote is not on the page")
        return MatchResult(True, "ok")


class KitSearch:
    """The kit's search wrapper, for a run that has a key of a provider only it knows."""

    def __init__(self, root: Path, excluded: Sequence[str]) -> None:
        self._search = _rfh(root).search
        self._excluded = list(excluded)

    def search(self, query: str, *, max_results: int = 10) -> Sequence[SearchResult]:
        try:
            hits = self._search.search(query, n=max_results, exclude_domains=self._excluded)
        except Exception as error:
            raise SearchError("unavailable", type(error).__name__) from error
        return [
            SearchResult(str(h["url"]), str(h.get("title") or ""), str(h.get("snippet") or ""), n)
            for n, h in enumerate(hits, start=1)
            if isinstance(h, dict) and h.get("url")
        ]


# --- What a run asked, written down; and a run that is answered from what was written -------------


class Notes:
    """Every search and every page of a run, as steps 03 and 04 store them."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.searches: dict[str, list[dict[str, Any]]] = {}
        self.pages: dict[str, dict[str, Any]] = {}

    def hits(self, query: str, results: Sequence[SearchResult]) -> None:
        rows = [
            {
                "rank": place,
                "url": result.url,
                "title": result.title,
                "snippet": result.snippet,
                **({"date": result.date} if result.date else {}),
            }
            for place, result in enumerate(results, start=1)
        ]
        with self._lock:
            self.searches.setdefault(_asked(query), rows)

    def page(self, page: FetchedPage, fetched_at: str) -> None:
        row = {
            "url": page.url,
            "final_url": page.final_url,
            "status": page.status,
            "content_type": page.content_type,
            "fetched_at": fetched_at,
            "readable": page.ok,
            "text": page.text if page.ok else "",
            **({"published": page.published} if page.published else {}),
        }
        with self._lock:
            self.pages.setdefault(page.url, row)


def _asked(query: str) -> str:
    return " ".join(query.split())


class _NotedSearch:
    def __init__(self, port: SearchPort, notes: Notes) -> None:
        self._port = port
        self._notes = notes

    def search(self, query: str, *, max_results: int = 10) -> Sequence[SearchResult]:
        results = self._port.search(query, max_results=max_results)
        self._notes.hits(query, results)
        return results


class _NotedFetch:
    def __init__(self, port: FetchPort, notes: Notes, fetched_at: Mapping[str, str]) -> None:
        self._port = port
        self._notes = notes
        self._fetched_at = fetched_at

    def fetch(self, url: str) -> FetchedPage:
        page = self._port.fetch(url)
        stamp = self._fetched_at.get(url) or time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        self._notes.page(page, stamp)
        return page


class StoredSearch:
    """The hits of step 03. A query that was not asked then finds nothing now."""

    def __init__(self, rows: Sequence[Mapping[str, Any]]) -> None:
        self._hits = {_asked(str(row.get("query") or "")): row.get("hits") or [] for row in rows}

    def search(self, query: str, *, max_results: int = 10) -> Sequence[SearchResult]:
        hits = self._hits.get(_asked(query))
        if hits is None:
            raise SearchError("not_stored", "step 03 holds no hits for this query")
        return [
            SearchResult(
                str(hit["url"]),
                str(hit.get("title") or ""),
                str(hit.get("snippet") or ""),
                place,
                hit.get("date"),
            )
            for place, hit in enumerate(hits, start=1)
            if isinstance(hit, dict) and hit.get("url")
        ][:max_results]


class StoredFetch:
    """The pages of step 04. A page that was not fetched then cannot be read now."""

    def __init__(self, rows: Sequence[Mapping[str, Any]]) -> None:
        self._pages = {str(row.get("url")): row for row in rows}

    def fetch(self, url: str) -> FetchedPage:
        row = self._pages.get(url)
        if row is None or not row.get("readable") or not row.get("text"):
            return FetchedPage(url, url, ok=False, text="", error="not in step 04")
        status = row.get("status")
        return FetchedPage(
            url=url,
            final_url=str(row.get("final_url") or url),
            ok=True,
            text=str(row["text"]),
            status=status if isinstance(status, int) else None,
            content_type=row.get("content_type"),
            published=row.get("published"),
        )


# --- One run of the system ------------------------------------------------------------------------


@dataclasses.dataclass(slots=True)
class Result:
    """What a run of the system left: its entries, its trace and what it asked."""

    entries: list[dict[str, Any]]
    events: list[dict[str, Any]]
    notes: Notes
    #: The answers of the models that belong to steps 01 to 04, by their file in the cache.
    answers: dict[str, Any]
    log: dict[str, Any]
    problem: str = ""
    #: Quotes that were not on their page when the page was fetched a second time, as
    #: (address, quote). They are never cited.
    gone: set[tuple[str, str]] = dataclasses.field(default_factory=set)


def execute(root: Path, story: Mapping[str, Any], stored: Mapping[str, Any] | None) -> Result:
    """Run the system on ``story``. ``stored`` holds steps 01 to 04 for a run from step 05."""
    from redflag import cli
    from redflag.kit import load_kit
    from redflag.research import Engine

    notes = Notes()
    work = Path(tempfile.mkdtemp(prefix="redflag-kitrun-"))
    story_path = work / f"{story.get('story_id') or 'story'}.json"
    story_path.write_text(json.dumps(story, ensure_ascii=False), encoding="utf-8")
    cache_dir = work / "cache"
    excluded = tuple(str(domain) for domain in story.get("excluded_domains") or ())
    if stored is not None:
        first = (stored.get("01_claims") or [{}])[0]
        page = (stored.get("04_pages") or [{}])[0]
        kept = {**(first.get("analysis") or {}), **(page.get("reading") or {})}
        for name, document in kept.items():
            path = cache_dir / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")

    fetch: FetchPort
    fetched_at: Mapping[str, str] = {}
    if stored is not None:
        fetch = StoredFetch(stored.get("04_pages") or [])
    else:
        kit_fetch = KitFetch(root)
        fetch, fetched_at = kit_fetch, kit_fetch.fetched_at

    def kit_for_the_run(found_root: Path) -> Kit:
        return dataclasses.replace(
            load_kit(found_root),
            fetch=_NotedFetch(fetch, notes, fetched_at),
            matcher=KitMatcher(root),
            blocklist=excluded,
            source="kit",
        )

    assemble = getattr(cli, "assemble")  # noqa: B009 - not exported by name

    def assembled(*arguments: Any, **named: Any) -> Any:
        assembly = assemble(*arguments, **named)
        if assembly.tools is None:
            return assembly
        research = assembly.tools.research
        if stored is not None:
            engines: tuple[Engine, ...] = (
                Engine(StoredSearch(stored.get("03_search") or []), "stored", 0.0),
            )
            research._standby = []
        else:
            engines = research._engines or (Engine(KitSearch(root, excluded), "kit", 0.0),)
        research._engines = tuple(
            Engine(_NotedSearch(engine.port, notes), engine.name, engine.usd_per_query)
            for engine in engines
        )
        # Every quote that was kept is judged: the one that decides is not always among
        # the first (the practice story: the filed figure was the eighth of ten).
        return dataclasses.replace(
            assembly,
            tools=dataclasses.replace(
                assembly.tools, judged_at_most=judged, store_pages=_store_pages()
            ),
        )

    from redflag import research as research_module

    addresses, pages, candidates, judged = _limits()
    usual = (
        research_module.MAX_QUERIES,
        research_module.MAX_ADDRESSES,
        research_module.MAX_PAGES,
        research_module.MAX_CANDIDATES,
    )
    research_module.MAX_QUERIES = QUERIES
    research_module.MAX_ADDRESSES = addresses
    research_module.MAX_PAGES = pages
    research_module.MAX_CANDIDATES = candidates
    settings = {
        "REDFLAG_ROOT": str(root),
        "REDFLAG_RUN_DIR": str(work / "run"),
        "REDFLAG_CACHE_DIR": str(cache_dir),
        # Kit, CONCEPTS 4: aggregators come last. The practice story has a red flag that a
        # service's modelled estimate "supported" (E-07 is the setting).
        "REDFLAG_NO_ESTIMATES": "1",
        # The first query of a sentence is built by code: two runs then share pages
        # whatever words the analyst finds for its own queries (E-19, E-22).
        "REDFLAG_FIXED_QUERY": os.environ.get("REDFLAG_FIXED_QUERY", "1"),
    }
    before = {name: os.environ.get(name) for name in settings}
    os.environ.update(settings)
    setattr(cli, "load_kit", kit_for_the_run)  # noqa: B010
    setattr(cli, "assemble", assembled)  # noqa: B010
    problem = ""
    try:
        cli.main([str(story_path)])
    except BaseException as error:  # noqa: BLE001 - a step must return whatever happens
        problem = f"{type(error).__name__}: {error}"
    finally:
        (
            research_module.MAX_QUERIES,
            research_module.MAX_ADDRESSES,
            research_module.MAX_PAGES,
            research_module.MAX_CANDIDATES,
        ) = usual
        setattr(cli, "load_kit", load_kit)  # noqa: B010
        setattr(cli, "assemble", assemble)  # noqa: B010
        for name, value in before.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value
    run_dir = work / "run"
    output = _json(run_dir / "output.json")
    entries = output.get("entries") if isinstance(output, dict) else None
    events = []
    try:
        for line in (run_dir / "trace.jsonl").read_text(encoding="utf-8").splitlines():
            if line.startswith("{"):
                events.append(json.loads(line))
    except (OSError, ValueError):
        problem = problem or "the run left no trace"
    answers = {
        str(path.relative_to(cache_dir)): _json(path)
        for path in sorted(cache_dir.rglob("*.json"))
        if path.relative_to(cache_dir).parts[0] in ("models", "cache.json")
        and (
            len(path.relative_to(cache_dir).parts) < 2
            or path.relative_to(cache_dir).parts[1] not in ASKED_AGAIN
        )
    }
    log = _json(run_dir / "run_log.json")
    of_the_run = [e for e in entries or [] if isinstance(e, dict)]
    return Result(
        gone=_gone(root, of_the_run, events),
        entries=of_the_run,
        events=events,
        notes=notes,
        answers=answers,
        log=log if isinstance(log, dict) else {},
        problem=problem if entries else problem or "the run left no output",
    )


def _store_pages() -> int:
    wanted = os.environ.get("REDFLAG_KIT_STORE_PAGES", "")
    return int(wanted) if wanted.isdigit() and int(wanted) <= 20 else STORE_PAGES


def _limits() -> tuple[int, int, int, int]:
    """The limits of a run, or those an experiment names; anything unusable is the usual."""
    try:
        wanted = tuple(int(part) for part in os.environ.get(LIMITS_VARIABLE, "").split(","))
    except ValueError:
        return LIMITS
    if len(wanted) != len(LIMITS) or min(wanted) < 1 or max(wanted) > 60:
        return LIMITS
    return wanted[0], wanted[1], wanted[2], wanted[3]


def _gone(
    root: Path, entries: Sequence[Mapping[str, Any]], events: Sequence[Mapping[str, Any]]
) -> set[tuple[str, str]]:
    """The quotes of judged sentences that are not on their page when it is fetched anew.

    The jury fetches every cited page itself, and a quote that is not on the page it
    gets is an invented quote. Some sites give a different text from one request to the
    next (a consent page, a rotating list). So each page a quote may be cited from is
    fetched a second time, without the cache, and a quote is kept only if it is there
    again. A page that cannot be read the second time keeps nothing either.
    """
    judged = {
        str(entry.get("sentence_id"))
        for entry in entries
        if entry.get("judgement") in ("supported", "contradicted")
    }
    quotes: set[tuple[str, str]] = set()
    for entry in entries:
        cited = entry.get("evidence")
        if isinstance(cited, dict) and cited.get("url") and cited.get("quote"):
            quotes.add((str(cited["url"]), str(cited["quote"])))
    for event in events:
        if (
            event.get("kind") == "gate"
            and event.get("admitted")
            and event.get("quote")
            and event.get("sentence") in judged
        ):
            quotes.add((str(event["url"]), str(event["quote"])))
    if not quotes or os.environ.get("RFH_OFFLINE") or os.environ.get("REDFLAG_OFFLINE"):
        return set()
    rfh = _rfh(root)

    def again(url: str) -> tuple[str, str | None]:
        try:
            page = rfh.fetch.fetch(url, use_cache=False)
        except Exception:  # noqa: BLE001 - a page that fails is a page that is gone
            return url, None
        return url, str(page.get("text") or "") if rfh.fetch.readable(page) else None

    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(8) as pool:
        texts = dict(pool.map(again, sorted({url for url, _quote in quotes})))
    return {
        (url, quote)
        for url, quote in quotes
        if texts.get(url) is None or not rfh.match.quote_on_page(quote, texts[url])
    }


def _json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


# --- What a run left, as the data of the steps ----------------------------------------------------


def _ids(story: Mapping[str, Any]) -> list[str]:
    return [str(s.get("id")) for s in story.get("sentences") or [] if isinstance(s, dict)]


def _of(events: Sequence[Mapping[str, Any]], kind: str, sentence: str) -> list[Mapping[str, Any]]:
    return [e for e in events if e.get("kind") == kind and e.get("sentence") == sentence]


def claims_of(story: Mapping[str, Any], result: Result) -> list[dict[str, Any]]:
    by_id = {str(e.get("sentence_id")): e for e in result.entries}
    texts = {str(s.get("id")): str(s.get("text") or "") for s in story.get("sentences") or []}
    rows: list[dict[str, Any]] = []
    for sentence in _ids(story):
        said = _of(result.events, "claim", sentence)
        rows.append(
            {
                "sentence_id": sentence,
                "claim": str(by_id.get(sentence, {}).get("claim") or texts.get(sentence, "")),
                "checkable": bool(said[-1].get("checkable")) if said else False,
            }
        )
    if rows:
        # What the analyst answered, kept with the first row: a run from step 05 reads
        # its claims and its queries from here and not from a new answer.
        rows[0]["analysis"] = {
            name: answer for name, answer in result.answers.items() if _stage(name) != READING
        }
        # And what the report says of the run and of the company's names.
        rows[0]["target_names"] = [str(name) for name in result.log.get("target_names") or []]
        rows[0]["run"] = {
            "run_id": str(result.log.get("run_id") or ""),
            "counts": dict(result.log.get("counts") or {}),
        }
    return rows


def plan_of(story: Mapping[str, Any], result: Result) -> list[dict[str, Any]]:
    rows = []
    for sentence in _ids(story):
        queries: list[str] = []
        for event in _of(result.events, "search", sentence):
            query = str(event.get("query") or "")
            if query and query not in queries:
                queries.append(query)
        rows.append({"sentence_id": sentence, "queries": queries})
    return rows


def searches_of(story: Mapping[str, Any], result: Result) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    known = set(_ids(story))
    seen: set[tuple[str, str]] = set()
    for event in result.events:
        if event.get("kind") != "search" or not event.get("query"):
            continue
        sentence = str(event.get("sentence") or "")
        sentence = sentence if sentence in known else WHOLE_STORY
        query = str(event["query"])
        if (sentence, query) in seen:
            continue
        seen.add((sentence, query))
        rows.append(
            {
                "sentence_id": sentence,
                "query": query,
                "status": str(event.get("status") or ""),
                "hits": result.notes.searches.get(_asked(query), []),
            }
        )
    rows.sort(key=lambda row: (_order(str(row["sentence_id"])), str(row["query"])))
    return rows


def _order(sentence: str) -> tuple[int, str]:
    digits = "".join(ch for ch in sentence if ch.isdigit())
    return (int(digits) if digits else 0, sentence)


def pages_of(result: Result) -> list[dict[str, Any]]:
    rows = [dict(result.notes.pages[url]) for url in sorted(result.notes.pages)]
    if rows:
        rows[0]["reading"] = {
            name: answer for name, answer in result.answers.items() if _stage(name) == READING
        }
    return rows


def _stage(name: str) -> str:
    """The stage of a model's answer, from its file in the cache (``models/<stage>/...``)."""
    parts = Path(name).parts
    return parts[1] if len(parts) > 2 and parts[0] == "models" else ""


def passages_of(story: Mapping[str, Any], result: Result) -> list[dict[str, Any]]:
    rows = []
    for sentence in _ids(story):
        found: dict[tuple[str, str], dict[str, Any]] = {}
        for event in _of(result.events, "gate", sentence):
            if event.get("admitted") and event.get("quote") and event.get("url"):
                key = (str(event["url"]), str(event["quote"]))
                found[key] = {
                    "url": key[0],
                    "passage": key[1],
                    "speaker": str(event.get("speaker") or ""),
                }
        rows.append({"sentence_id": sentence, "candidates": [found[key] for key in sorted(found)]})
    return rows


def judgements_of(story: Mapping[str, Any], result: Result) -> list[dict[str, Any]]:
    by_id = {str(e.get("sentence_id")): e for e in result.entries}
    rows = []
    for sentence in _ids(story):
        entry = by_id.get(sentence, {})
        verdict = str(entry.get("judgement") or NOT_VERIFIABLE)
        if verdict not in VERDICTS:
            verdict = NOT_VERIFIABLE
        events = [e for e in result.events if e.get("sentence") == sentence]
        found = _quotes(entry, verdict, events) if verdict != NOT_VERIFIABLE else []
        evidence = [q for q in found if (q["url"], q["quote"]) not in result.gone][:MOST_QUOTES]
        unstable = [q for q in found if (q["url"], q["quote"]) in result.gone]
        if not evidence and verdict != NOT_VERIFIABLE:
            verdict = NOT_VERIFIABLE
            if unstable:
                entry = {**entry, "unstable": True}
        rows.append(
            {
                "sentence_id": sentence,
                "claim": str(entry.get("claim") or ""),
                "verdict": verdict,
                "evidence": evidence,
                "reason": (
                    "The quote found was not on its page when the page was fetched a second "
                    "time, so it is not cited."
                    if entry.get("unstable")
                    else _reason(entry, verdict, events, result.problem)
                ),
                **({"not_seen_again": unstable} if unstable else {}),
                # What was searched, read and judged for the sentence: the report shows it.
                "trail": events,
            }
        )
    return rows


def _quotes(
    entry: Mapping[str, Any], verdict: str, events: Sequence[Mapping[str, Any]]
) -> list[dict[str, str]]:
    """The quote the run cites, then the other quotes that were judged the same way by an
    independent source: up to five count, and one that holds the deciding fact is enough."""
    cited = entry.get("evidence")
    quotes: list[dict[str, str]] = []
    if isinstance(cited, dict) and cited.get("url") and cited.get("quote"):
        quotes.append({"url": str(cited["url"]), "quote": str(cited["quote"])})
    admitted = {
        str(e.get("url")): str(e.get("quote"))
        for e in events
        if e.get("kind") == "gate" and e.get("admitted") and e.get("quote")
    }
    more: list[tuple[tuple[int, int, int], dict[str, str]]] = []
    for place, event in enumerate(e for e in events if e.get("kind") == "judgement"):
        signal = event.get("signal")
        url = str(event.get("url") or "")
        if (
            event.get("result") != verdict
            or not isinstance(signal, dict)
            or signal.get("independent") is False
            or signal.get("estimate") is True
            or url not in admitted
        ):
            continue
        rank = (
            0 if signal.get("fact_in_quote") else 1,
            int(signal.get("tier") or 3),
            place,
        )
        more.append((rank, {"url": url, "quote": admitted[url]}))
    for _rank, quote in sorted(more, key=lambda item: item[0]):
        if all(quote["url"] != kept["url"] for kept in quotes):
            quotes.append(quote)
    # The date of each source beside its quote (kit, CONCEPTS 5): the end of the period
    # its figure is of, or the day the page was published, as the run knew it.
    dated = {
        str(e.get("url")): str(e["signal"]["period_end"])
        for e in events
        if e.get("kind") == "judgement"
        and isinstance(e.get("signal"), dict)
        and e["signal"].get("period_end")
    }
    for quote in quotes:
        if quote["url"] in dated:
            quote["source_date"] = dated[quote["url"]]
    return quotes


def _reason(
    entry: Mapping[str, Any], verdict: str, events: Sequence[Mapping[str, Any]], problem: str
) -> str:
    if verdict == NOT_VERIFIABLE:
        point = open_point({**entry, "judgement": NOT_VERIFIABLE}, events)
        if point is not None:
            return point.reason
        return f"No evidence that settles it was found. {problem}".strip()
    decision: Mapping[str, Any] = next(
        (e for e in reversed(events) if e.get("kind") == "decision"), {}
    )
    return str(decision.get("reason") or "")


# --- Steps 07 and 08: functions of the stored steps -----------------------------------------------


def check(root: Path, prev: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Every quote once more against its stored page, with the jury's matcher. A quote
    that fails is dropped; an entry that keeps none is not verifiable."""
    match = _rfh(root).match
    store = {str(page.get("url")): str(page.get("text") or "") for page in prev["04_pages"]}
    rows = []
    for row in prev["06_judgements"]:
        kept: list[dict[str, Any]] = []
        dropped: list[dict[str, Any]] = []
        for quote in row.get("evidence") or []:
            text = store.get(str(quote.get("url")), "")
            words = str(quote.get("quote") or "")
            if not match.quote_on_page(words, text):
                dropped.append({**quote, "why": "not on the stored page"})
            elif not match.quote_length_ok(words):
                dropped.append({**quote, "why": "not 6-60 words"})
            else:
                kept.append(quote)
        verdict, reason = str(row.get("verdict")), str(row.get("reason") or "")
        if verdict not in VERDICTS or (verdict != NOT_VERIFIABLE and not kept):
            verdict = NOT_VERIFIABLE
            reason = "No quote of this entry passed the check against its stored page."
        rows.append(
            {
                "sentence_id": row["sentence_id"],
                "claim": str(row.get("claim") or ""),
                "verdict": verdict,
                "evidence": kept if verdict != NOT_VERIFIABLE else [],
                "dropped": dropped,
                "reason": reason,
            }
        )
    return rows


def screen(prev: Mapping[str, Any]) -> dict[str, Any]:
    """Pass, watch or pursue, by a rule: two contradicted statements or more are a pass,
    one is a watch; without any, pursue if at least half of what was judged is supported
    by a source, else watch. The findings: the contradicted statements, then the
    supported ones, in the order of the pitch."""
    rows = list(prev["07_check"])
    against = [row for row in rows if row.get("verdict") == "contradicted"]
    for_it = [row for row in rows if row.get("verdict") == "supported"]
    if len(against) >= 2:
        recommendation = "pass"
    elif against or len(for_it) * 2 < len(rows):
        recommendation = "watch"
    else:
        recommendation = "pursue"
    findings = [_finding(row) for row in (*against, *for_it)][:3]
    if not findings:
        findings = ["No statement of the pitch could be settled by an independent source."]
    return {"recommendation": recommendation, "top_findings": findings}


def _finding(row: Mapping[str, Any]) -> str:
    quote = (row.get("evidence") or [{}])[0]
    host = (urlsplit(str(quote.get("url") or "")).hostname or "").removeprefix("www.")
    return (
        f"{row.get('sentence_id')}, {row.get('verdict')}. Claim: {row.get('claim')} "
        f'Source, {host}: "{quote.get("quote", "")}"'
    )


# --- The report -----------------------------------------------------------------------------------


def render(story: dict[str, Any], steps: dict[str, Any], meta: dict[str, Any]) -> str:
    """This system's analyst report, from the stored steps and from nothing else: the
    same bytes for the same files, as the kit's replay checks. If it cannot be built,
    the kit's own report is."""
    try:
        return own_report(story, steps, meta)
    except Exception:  # noqa: BLE001 - a report must never cost the run its outputs
        import importlib

        _rfh(Path(__file__).resolve().parents[2])
        return str(importlib.import_module("rfh.report").render(story, steps, meta))


def own_report(story: Mapping[str, Any], steps: Mapping[str, Any], meta: Mapping[str, Any]) -> str:
    """The report of ``redflag.report`` for a run through the kit's steps."""
    from redflag import report

    first = (steps.get("01_claims") or [{}])[0]
    names = [str(name) for name in first.get("target_names") or []]
    company = story.get("company")
    if isinstance(company, dict) and company.get("name") and company["name"] not in names:
        names.append(str(company["name"]))
    entries = []
    for row in steps["07_check"]:
        quotes = row.get("evidence") or []
        entries.append(
            {
                "sentence_id": row["sentence_id"],
                "claim": str(row.get("claim") or ""),
                "judgement": row["verdict"],
                "evidence": (
                    {"url": quotes[0]["url"], "quote": quotes[0]["quote"]} if quotes else None
                ),
            }
        )
    events = [event for row in steps["06_judgements"] for event in row.get("trail") or []]
    cited = {quote["url"] for row in steps["07_check"] for quote in row.get("evidence") or []}
    screen_step = steps["08_screen"]
    run = first.get("run") or {}
    log = {
        "run_id": run.get("run_id") or story.get("story_id"),
        "runtime_s": meta.get("runtime_seconds"),
        "cost": {"total_usd": meta.get("cost_usd")},
        "counts": run.get("counts") or {},
        "status": "completed",
        "target_names": names,
        "cited_pages": [
            {"url": page["url"], "text": page.get("text", ""), "published": page.get("published")}
            for page in steps["04_pages"]
            if page.get("url") in cited
        ],
    }
    output = {
        # The title of the page: the company is called Target, and the name of a story
        # file says nothing to a reader. The run is named in the line below it.
        "story_id": "Target",
        "entries": entries,
        "verdict": {
            "decision": screen_step.get("recommendation"),
            "findings": list(screen_step.get("top_findings") or []),
        },
    }
    sentences = {
        str(s.get("id")): str(s.get("text") or "")
        for s in story.get("sentences") or []
        if isinstance(s, dict)
    }
    return report.render(output, log, events, sentences)


# --- The eight steps ------------------------------------------------------------------------------


def steps(root: Path) -> dict[str, Step]:
    """The step functions for ``rfh.pipeline.main``."""
    held: dict[str, Result] = {}
    lock = threading.Lock()

    def result(story: dict[str, Any], prev: dict[str, Any], *, from_store: bool) -> Result:
        with lock:
            if "run" not in held:
                try:
                    held["run"] = execute(root, story, prev if from_store else None)
                except BaseException as error:  # noqa: BLE001 - a step returns whatever happens
                    held["run"] = Result([], [], Notes(), {}, {}, f"{type(error).__name__}")
                _say_what_it_cost(root, held["run"])
            return held["run"]

    def early(part: Callable[[dict[str, Any], Result], Any]) -> Step:
        return lambda story, prev: part(story, result(story, prev, from_store=False))

    def late(part: Callable[[dict[str, Any], Result], Any]) -> Step:
        return lambda story, prev: part(story, result(story, prev, from_store=True))

    return {
        "01_claims": early(claims_of),
        "02_plan": early(plan_of),
        "03_search": early(searches_of),
        "04_pages": early(lambda _story, found: pages_of(found)),
        "05_passages": late(passages_of),
        "06_judgements": late(judgements_of),
        "07_check": lambda _story, prev: check(root, prev),
        "08_screen": lambda _story, prev: screen(prev),
    }


def _say_what_it_cost(root: Path, found: Result) -> None:
    """The kit writes cost and model of a run from its own model wrapper, which this
    system does not use: tell that wrapper what the run asked and paid."""
    try:
        from redflag.config import load_settings

        llm = _rfh(root).llm
        cost: Any = found.log.get("cost") or {}
        calls: Any = found.log.get("calls") or []
        models = [c for c in calls if isinstance(c, dict) and c.get("kind") == "model"]
        tokens_in = sum(int(c.get("input_tokens") or 0) for c in models)
        tokens_out = sum(int(c.get("output_tokens") or 0) for c in models)
        usd = float(cost.get("total_usd") or 0.0)
        llm.USAGE.update(calls=len(models), input_tokens=tokens_in, output_tokens=tokens_out)
        names = sorted({str(c.get("model")) for c in models if c.get("model")})
        os.environ["RFH_MODEL"] = " + ".join(names) or "none"
        os.environ["RFH_PRICE_IN"] = repr(usd * 1e6 / tokens_in) if tokens_in else "0"
        os.environ["RFH_PRICE_OUT"] = "0"
        if not os.environ.get("RFH_LLM"):
            provider = str((found.log.get("providers") or {}).get("models") or "")
            secrets = load_settings().secrets
            if provider in ("anthropic", "openai") and secrets.names():
                os.environ["RFH_LLM"] = provider
    except Exception:  # noqa: BLE001 - what a run cost must never cost the run
        pass
