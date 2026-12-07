"""The replay cache for development (brief 7.4, feature F-072).

An evaluation runs the same stories again and again. What a search, a page and a model
answered is kept by its content, stage by stage, so that a change to one stage pays
only for that stage, and a replay of everything costs nothing and gives the same output.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from redflag.cache import Cache, Description
from redflag.interfaces import FetchedPage, FreeResults, SearchError, SearchResult
from redflag.models import ModelRequest, Models, ModelSpec, ProviderError
from tests.doubles import LabelProvider, ListSearch, MapFetch

SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["found"],
    "properties": {"found": {"type": "boolean"}},
}
PAGE = "https://registry.example/acme"
TEXT = "Register of companies\nAcme Sensors GmbH employed 140 people in the year 2025."


def request(label: str, user: str = "user text", system: str = "system text") -> ModelRequest:
    role = "analyst" if label.startswith(("judge", "claims")) else "reader"
    return ModelRequest(role, label, system, user, SCHEMA, timeout_s=30)


# --- Searches --------------------------------------------------------------------------------


def test_a_search_is_asked_once_and_answered_from_the_cache_after_that(tmp_path: Path) -> None:
    inner = ListSearch({"acme staff": [PAGE, "https://other.example/x"]})
    search = Cache(tmp_path).search(inner, "serper")
    first = search.search("acme staff", max_results=5)
    second = search.search("acme   staff", max_results=5)
    assert inner.queries == ["acme staff"], "asked once; spacing does not make a new query"
    assert [result.url for result in second] == [result.url for result in first]
    assert not isinstance(first, FreeResults), "the first answer was paid for"
    assert isinstance(second, FreeResults), "the second one was not"
    again = Cache(tmp_path).search(ListSearch({}), "serper").search("acme staff", max_results=5)
    assert [result.url for result in again] == [PAGE, "https://other.example/x"], "kept on disk"


def test_what_a_search_result_says_is_kept_whole(tmp_path: Path) -> None:
    class Dated:
        def search(self, query: str, *, max_results: int = 10) -> list[SearchResult]:
            return [SearchResult(PAGE, "Register", "140 people", 1, date="vor 3 Tagen")]

    Cache(tmp_path).search(Dated(), "serper").search("q")
    (kept,) = Cache(tmp_path).search(ListSearch({}), "serper").search("q")
    assert kept == SearchResult(PAGE, "Register", "140 people", 1, date="vor 3 Tagen")


def test_another_query_another_provider_or_another_number_of_results_is_another_search(
    tmp_path: Path,
) -> None:
    inner = ListSearch({"one": [PAGE], "two": [PAGE]})
    cache = Cache(tmp_path)
    cache.search(inner, "serper").search("one", max_results=5)
    cache.search(inner, "serper").search("two", max_results=5)
    cache.search(inner, "serper").search("one", max_results=6)
    cache.search(inner, "brave").search("one", max_results=5)
    assert inner.queries == ["one", "two", "one", "one"]


def test_a_search_that_failed_is_not_kept(tmp_path: Path) -> None:
    failing = ListSearch({"q": [SearchError("rate_limit", "429", retryable=True)]})
    search = Cache(tmp_path).search(failing, "serper")
    with pytest.raises(SearchError):
        search.search("q")
    failing.results["q"] = [PAGE]
    assert [result.url for result in search.search("q")] == [PAGE]


# --- Pages -----------------------------------------------------------------------------------


def test_a_page_is_fetched_once(tmp_path: Path) -> None:
    class Dated:
        fetched = 0

        def fetch(self, url: str) -> FetchedPage:
            Dated.fetched += 1
            return FetchedPage(
                url, url + "?final", ok=True, text=TEXT, status=200, published="2026-02-12"
            )

    fetch = Cache(tmp_path).fetch(Dated())
    first, second = fetch.fetch(PAGE), fetch.fetch(PAGE)
    assert Dated.fetched == 1
    assert second == first
    assert (first.final_url, first.published, first.text) == (PAGE + "?final", "2026-02-12", TEXT)
    assert Cache(tmp_path).fetch(MapFetch({})).fetch(PAGE) == first, "kept on disk"


def test_a_page_that_could_not_be_fetched_is_tried_again_next_time(tmp_path: Path) -> None:
    """A timeout today is not a fact about the page."""
    pages: dict[str, str] = {}
    inner = MapFetch(pages)
    fetch = Cache(tmp_path).fetch(inner)
    assert not fetch.fetch(PAGE).ok
    inner.pages[PAGE] = TEXT
    assert fetch.fetch(PAGE).ok
    assert inner.fetched == [PAGE, PAGE]


# --- Model answers ---------------------------------------------------------------------------


def test_a_model_is_asked_once_and_the_second_answer_costs_nothing(tmp_path: Path) -> None:
    inner = LabelProvider({"passage:S1:1": {"found": True}})
    provider = Cache(tmp_path).provider(inner)
    assert provider.name == "fake" and provider.spec("reader") == inner.spec("reader")
    first = provider.complete(request("passage:S1:1"), "user text", 30)
    second = provider.complete(request("passage:S1:1"), "user text", 30)
    assert inner.labels() == ["passage:S1:1"]
    assert (second.text, second.usage, second.model) == (first.text, first.usage, first.model)
    assert not first.cached and second.cached


def test_the_same_question_under_another_label_is_the_same_question(tmp_path: Path) -> None:
    """A page is the third result for one sentence and the first for another."""
    inner = LabelProvider({"passage:S1:1": {"found": True}, "passage:S2:3": {"found": False}})
    provider = Cache(tmp_path).provider(inner)
    provider.complete(request("passage:S1:1"), "user text", 30)
    second = provider.complete(request("passage:S2:3"), "user text", 30)
    assert inner.labels() == ["passage:S1:1"]
    assert json.loads(second.text) == {"found": True}


@pytest.mark.parametrize(
    "other",
    [
        {"user": "another page"},
        {"system": "another prompt"},
        {"label": "judge:S1:1"},
    ],
)
def test_another_text_another_prompt_or_another_stage_is_another_question(
    tmp_path: Path, other: dict[str, str]
) -> None:
    answers = {"passage:S1:1": {"found": True}, "judge:S1:1": {"found": True}}
    inner = LabelProvider(answers)
    provider = Cache(tmp_path).provider(inner)
    provider.complete(request("passage:S1:1"), "user text", 30)
    changed = request(other.get("label", "passage:S1:1"), system=other.get("system", "system text"))
    provider.complete(changed, other.get("user", "user text"), 30)
    assert len(inner.labels()) == 2


def test_a_model_call_that_failed_is_not_kept(tmp_path: Path) -> None:
    inner = LabelProvider({"passage:S1:1": ProviderError("overloaded", "529")})
    provider = Cache(tmp_path).provider(inner)
    with pytest.raises(ProviderError):
        provider.complete(request("passage:S1:1"), "user text", 30)
    inner.answers["passage:S1:1"] = {"found": True}
    assert not provider.complete(request("passage:S1:1"), "user text", 30).cached


def test_changing_the_key_of_one_stage_makes_only_that_stage_run_again(tmp_path: Path) -> None:
    """Feature F-072. A prompt of the judge changes: the reader's answers still stand."""
    answers = {
        "claims": {"found": True},
        "passage:S1:1": {"found": True},
        "passage:S1:2": {"found": False},
        "judge:S1:1": {"found": True},
    }
    users = {label: f"text for {label}" for label in answers}

    def run(cache: Cache) -> list[str]:
        inner = LabelProvider(answers)
        provider = cache.provider(inner)
        for label in answers:
            provider.complete(request(label), users[label], 30)
        return inner.labels()

    assert run(Cache(tmp_path)) == list(answers), "the first run asks everything"
    assert run(Cache(tmp_path)) == [], "the second run asks nothing"
    assert run(Cache(tmp_path, salts={"judge": "prompt v5"})) == ["judge:S1:1"]
    assert run(Cache(tmp_path, salts={"judge": "prompt v5"})) == []
    assert run(Cache(tmp_path, salts={"passage": "x"})) == ["passage:S1:1", "passage:S1:2"]
    assert run(Cache(tmp_path)) == [], "the first answers are still there"


def test_a_cached_answer_is_charged_nothing_and_the_log_says_what_it_would_cost(
    tmp_path: Path,
) -> None:
    calls = []
    inner = LabelProvider({"passage:S1:1": {"found": True}})
    models = Models(Cache(tmp_path).provider(inner), record=calls.append)
    first = models.ask(request("passage:S1:1"))
    second = models.ask(request("passage:S1:1"))
    assert first.data == second.data == {"found": True}
    assert first.cost_usd == pytest.approx(0.00012) and second.cost_usd == 0.0
    assert [(call.cached, call.cost_usd) for call in calls] == [
        (False, pytest.approx(0.00012)),
        (True, 0.0),
    ]
    assert [call.saved_usd for call in calls] == [0.0, pytest.approx(0.00012)]
    assert (calls[1].input_tokens, calls[1].output_tokens) == (100, 10)


# --- A cache that only answers -----------------------------------------------------------------


def test_a_frozen_cache_answers_what_it_holds_and_asks_nobody(tmp_path: Path) -> None:
    filled = Cache(tmp_path)
    filled.search(ListSearch({"q": [PAGE]}), "serper").search("q")
    filled.fetch(MapFetch({PAGE: TEXT})).fetch(PAGE)
    inner = LabelProvider({"passage:S1:1": {"found": True}})
    spec = inner.spec("reader")
    filled.provider(inner).complete(request("passage:S1:1"), "user text", 30)
    filled.describe(
        Description(models="fake", search="serper", usd_per_query=0.001, specs={"reader": spec})
    )

    frozen = Cache(tmp_path, frozen=True)
    search, fetch, provider = (
        frozen.search(None, "serper"),
        frozen.fetch(None),
        frozen.provider(None),
    )
    assert [result.url for result in search.search("q")] == [PAGE]
    assert fetch.fetch(PAGE).text == TEXT
    answer = provider.complete(request("passage:S1:1"), "user text", 30)
    assert answer.cached and json.loads(answer.text) == {"found": True}
    assert provider.spec("reader") == spec, "from the description of the cache, with its prices"
    assert provider.name == "fake"
    assert frozen.described().usd_per_query == 0.001

    with pytest.raises(SearchError) as missed:
        search.search("another query")
    assert missed.value.kind == "not_cached" and not missed.value.charged
    gone = fetch.fetch("https://elsewhere.example/")
    assert not gone.ok and "not in the cache" in str(gone.error)
    with pytest.raises(ProviderError) as unknown:
        provider.complete(request("passage:S1:1"), "another page", 30)
    assert unknown.value.kind == "not_cached" and not unknown.value.retryable


def test_a_frozen_cache_writes_nothing(tmp_path: Path) -> None:
    Cache(tmp_path).fetch(MapFetch({PAGE: TEXT})).fetch(PAGE)
    before = sorted(path.name for path in tmp_path.rglob("*") if path.is_file())
    frozen = Cache(tmp_path, frozen=True)
    frozen.fetch(None).fetch("https://elsewhere.example/")
    frozen.describe(Description(models="another"))
    assert sorted(path.name for path in tmp_path.rglob("*") if path.is_file()) == before


# --- What is on the disk -----------------------------------------------------------------------


def test_the_cache_holds_answers_and_never_what_was_sent(tmp_path: Path) -> None:
    """What is sent carries the key in a header, and the page of somebody else in its
    text. A cache entry is found by a hash of the question and holds the answer."""
    cache = Cache(tmp_path)
    inner = LabelProvider({"claims": {"found": True}})
    cache.provider(inner).complete(request("claims", system="SYSTEM-TEXT"), "USER-TEXT", 30)
    cache.search(ListSearch({"SECRET QUERY": [PAGE]}), "serper").search("SECRET QUERY")
    written = "".join(
        path.read_text(encoding="utf-8")
        for path in tmp_path.rglob("*.json")
        if "pages" not in path.parts
    )
    assert "SYSTEM-TEXT" not in written and "USER-TEXT" not in written
    (entry,) = (tmp_path / "models" / "claims").glob("*.json")
    assert set(json.loads(entry.read_text(encoding="utf-8"))) == {
        "text",
        "input_tokens",
        "output_tokens",
        "model",
    }
    assert not list(tmp_path.rglob("*.tmp")), "no half-written file is left behind"


def test_the_answers_of_each_stage_lie_in_a_directory_of_their_own(tmp_path: Path) -> None:
    cache = Cache(tmp_path)
    answers = {
        "claims": {"found": True},
        "passage:S1:1": {"found": True},
        "judge:S1:1": {"found": True},
    }
    provider = cache.provider(LabelProvider(answers))
    for label in answers:
        provider.complete(request(label), f"text for {label}", 30)
    cache.search(ListSearch({"q": [PAGE]}), "serper").search("q")
    cache.fetch(MapFetch({PAGE: TEXT})).fetch(PAGE)
    directories = sorted(
        str(path.relative_to(tmp_path)) for path in tmp_path.rglob("*") if path.is_dir()
    )
    assert directories == [
        "models",
        "models/claims",
        "models/judge",
        "models/passage",
        "pages",
        "search",
    ]


def test_a_cache_that_cannot_be_written_never_disturbs_the_run(tmp_path: Path) -> None:
    """Invariant I2, as for recordings."""
    blocked = tmp_path / "a-file-where-the-directory-should-be"
    blocked.write_text("in the way", encoding="utf-8")
    warnings: list[str] = []
    cache = Cache(blocked / "cache", warn=warnings.append)
    assert [r.url for r in cache.search(ListSearch({"q": [PAGE]}), "serper").search("q")] == [PAGE]
    assert cache.fetch(MapFetch({PAGE: TEXT})).fetch(PAGE).ok
    inner = LabelProvider({"claims": {"found": True}})
    assert cache.provider(inner).complete(request("claims"), "user text", 30).text
    assert len(warnings) == 1 and "could not write to the cache" in warnings[0]


def test_an_entry_that_is_damaged_counts_as_missing(tmp_path: Path) -> None:
    inner = MapFetch({PAGE: TEXT})
    cache = Cache(tmp_path)
    cache.fetch(inner).fetch(PAGE)
    (entry,) = (tmp_path / "pages").glob("*.json")
    entry.write_text("{ not json", encoding="utf-8")
    assert cache.fetch(inner).fetch(PAGE).text == TEXT
    assert inner.fetched == [PAGE, PAGE]


def test_another_model_or_another_schema_is_another_question(tmp_path: Path) -> None:
    """Experiment E-04 swaps the reader for a smaller model: its answers are its own."""

    class Smaller(LabelProvider):
        def spec(self, role: str) -> ModelSpec:  # type: ignore[override]
            return ModelSpec(f"small-{role}", 0.5, 1.0)

    answers = {"passage:S1:1": {"found": True}}
    cache = Cache(tmp_path)
    usual, smaller = LabelProvider(answers), Smaller(answers)
    cache.provider(usual).complete(request("passage:S1:1"), "user text", 30)
    cache.provider(smaller).complete(request("passage:S1:1"), "user text", 30)
    assert (usual.labels(), smaller.labels()) == (["passage:S1:1"], ["passage:S1:1"])
    wider = ModelRequest(
        "reader",
        "passage:S1:1",
        "system text",
        "user text",
        {**SCHEMA, "required": []},
        timeout_s=30,
    )
    cache.provider(usual).complete(wider, "user text", 30)
    assert usual.labels() == ["passage:S1:1"] * 2, "the answer was given to another schema"


def test_a_frozen_cache_asks_nobody_even_when_it_is_handed_providers(tmp_path: Path) -> None:
    """Frozen means frozen: a replay that could reach a provider would not be one."""
    search, fetch = ListSearch({"q": [PAGE]}), MapFetch({PAGE: TEXT})
    provider = LabelProvider({"claims": {"found": True}})
    frozen = Cache(tmp_path, frozen=True)
    with pytest.raises(SearchError):
        frozen.search(search, "serper").search("q")
    assert not frozen.fetch(fetch).fetch(PAGE).ok
    with pytest.raises(ProviderError):
        frozen.provider(provider).complete(request("claims"), "user text", 30)
    assert (search.queries, fetch.fetched, provider.labels()) == ([], [], [])
    frozen.write("search/x.json", [])
    assert not tmp_path.exists() or not list(tmp_path.rglob("*.json")), "and it writes nothing"


def test_another_setting_of_the_same_model_is_another_question(tmp_path: Path) -> None:
    """Experiment E-10 changes the effort of a role and nothing else."""

    class Thorough(LabelProvider):
        def spec(self, role: str) -> ModelSpec:  # type: ignore[override]
            return ModelSpec(f"fake-{role}", 1.0, 2.0, settings="effort=high")

    answers = {"passage:S1:1": {"found": True}}
    usual, thorough = LabelProvider(answers), Thorough(answers)
    cache = Cache(tmp_path)
    for provider in (usual, thorough, thorough, usual):
        cache.provider(provider).complete(request("passage:S1:1"), "user text", 30)
    assert (usual.labels(), thorough.labels()) == (["passage:S1:1"], ["passage:S1:1"])
    cache.describe(Description(models="fake", specs={"reader": thorough.spec("reader")}))
    frozen = Cache(tmp_path, frozen=True)
    assert frozen.described().specs["reader"].settings == "effort=high"
    assert frozen.provider(None).complete(request("passage:S1:1"), "user text", 30).cached


def test_an_entry_with_values_of_the_wrong_kind_counts_as_missing(tmp_path: Path) -> None:
    """A cache file that somebody edited must not end a run (invariant I2)."""
    cache = Cache(tmp_path)
    search, provider = ListSearch({"q": [PAGE]}), LabelProvider({"claims": {"found": True}})
    cache.search(search, "serper").search("q")
    cache.provider(provider).complete(request("claims"), "user text", 30)
    (entry,) = (tmp_path / "search").glob("*.json")
    entry.write_text(json.dumps([{"url": PAGE, "rank": "first"}]), encoding="utf-8")
    (answer,) = (tmp_path / "models" / "claims").glob("*.json")
    answer.write_text(json.dumps({"text": "{}", "input_tokens": "many"}), encoding="utf-8")
    assert [r.url for r in cache.search(search, "serper").search("q")] == [PAGE]
    assert not cache.provider(provider).complete(request("claims"), "user text", 30).cached
    assert (search.queries, provider.labels()) == (["q", "q"], ["claims", "claims"])
