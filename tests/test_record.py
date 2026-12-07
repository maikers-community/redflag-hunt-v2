"""Recording what a run was answered, in the form that a replay reads.

The first live run (2026-11-26) showed what real providers answer. To keep such answers,
a run can write them down while it works. What is written has to play back to the same
result, and a run that is killed has to leave recordings that can be used.
"""

from __future__ import annotations

import json
import threading
from pathlib import Path

import pytest

from redflag.interfaces import FetchedPage, SearchError
from redflag.models import ModelError, ModelRequest, Models, ProviderError
from redflag.record import Recorder
from redflag.replay import Replay
from tests.doubles import LabelProvider, ListSearch, MapFetch

SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["found"],
    "properties": {"found": {"type": "boolean"}},
}
PAGE = "https://registry.example/acme"
TEXT = "Register of companies\nAcme Sensors GmbH employed 140 people in the year 2025."


def ask(models: Models, label: str) -> dict[str, object]:
    request = ModelRequest("reader", label, "system", "user", SCHEMA, timeout_s=30)
    return dict(models.ask(request).data)


def test_what_was_recorded_plays_back_the_same(tmp_path: Path) -> None:
    recorder = Recorder(tmp_path)
    search = recorder.search(ListSearch({"acme staff": [PAGE, "https://other.example/x"]}))
    fetch = recorder.fetch(MapFetch({PAGE: TEXT}))
    provider = recorder.provider(LabelProvider({"passage:S2:1": {"found": True}}))

    live_results = search.search("acme   staff", max_results=5)
    live_page = fetch.fetch(PAGE)
    live_answer = ask(Models(provider), "passage:S2:1")

    replay = Replay(tmp_path)
    assert list(replay.search("acme staff", max_results=5)) == list(live_results)
    assert replay.fetch(PAGE) == live_page
    assert ask(Models(replay), "passage:S2:1") == live_answer == {"found": True}


def test_the_recording_wrappers_change_nothing_for_the_run(tmp_path: Path) -> None:
    recorder = Recorder(tmp_path)
    inner = LabelProvider({"claims": {"found": False}})
    provider = recorder.provider(inner)
    assert provider.name == "fake"
    assert provider.spec("analyst") == inner.spec("analyst")
    assert ask(Models(provider), "claims") == {"found": False}
    assert inner.labels() == ["claims"]


def test_a_page_that_could_not_be_fetched_is_recorded_as_such(tmp_path: Path) -> None:
    recorder = Recorder(tmp_path)
    gone = "https://gone.example/404"
    live = recorder.fetch(MapFetch({})).fetch(gone)
    assert not live.ok
    played = Replay(tmp_path).fetch(gone)
    assert (played.ok, played.text, played.error) == (False, "", live.error)


def test_failures_of_search_and_models_are_not_recorded_and_fail_again_on_replay(
    tmp_path: Path,
) -> None:
    recorder = Recorder(tmp_path)
    search = recorder.search(ListSearch({"q": SearchError("rate_limit", "429", retryable=True)}))
    with pytest.raises(SearchError):
        search.search("q")
    provider = recorder.provider(LabelProvider({"judge:S2:1": ProviderError("overloaded", "529")}))
    with pytest.raises(ModelError):
        ask(Models(provider), "judge:S2:1")

    replay = Replay(tmp_path)
    with pytest.raises(SearchError):
        replay.search("q")
    with pytest.raises(ModelError):
        ask(Models(replay), "judge:S2:1")


def test_of_an_answer_that_needed_a_repair_the_usable_one_is_kept(tmp_path: Path) -> None:
    answers = iter(['{"found": "perhaps"}', '{"found": true}'])

    class TwoTries(LabelProvider):
        def complete(self, request: ModelRequest, user: str, timeout_s: float):  # type: ignore[no-untyped-def]
            completion = super().complete(request, user, timeout_s)
            return type(completion)(next(answers), completion.usage, completion.model)

    recorder = Recorder(tmp_path)
    provider = recorder.provider(TwoTries({"passage:S1:1": {"found": True}}))
    assert ask(Models(provider), "passage:S1:1") == {"found": True}
    replay = Replay(tmp_path)
    models = Models(replay)
    assert ask(models, "passage:S1:1") == {"found": True}


def test_the_files_are_usable_after_every_single_answer(tmp_path: Path) -> None:
    """A run can be killed at any moment. What it recorded until then must play back."""
    recorder = Recorder(tmp_path)
    search = recorder.search(ListSearch({"one": [PAGE], "two": [PAGE]}))
    search.search("one")
    assert set(json.loads((tmp_path / "search.json").read_text(encoding="utf-8"))) == {"one"}
    search.search("two")
    assert set(json.loads((tmp_path / "search.json").read_text(encoding="utf-8"))) == {"one", "two"}
    recorder.fetch(MapFetch({PAGE: TEXT})).fetch(PAGE)
    (page_file,) = (tmp_path / "pages").glob("*.json")
    page = json.loads(page_file.read_text(encoding="utf-8"))
    assert page["url"] == PAGE and page["text"] == TEXT and page["ok"] is True
    assert page["sha256"].startswith("sha256:") and len(page["sha256"]) == 71
    assert not list(tmp_path.rglob("*.tmp")), "no half-written file is left behind"


def test_recordings_from_many_threads_are_all_kept(tmp_path: Path) -> None:
    recorder = Recorder(tmp_path)
    answers = {f"passage:S{n}:1": {"found": n % 2 == 0} for n in range(40)}
    models = Models(recorder.provider(LabelProvider(answers)), max_concurrency=8)
    threads = [threading.Thread(target=ask, args=(models, label)) for label in answers]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    recorded = json.loads((tmp_path / "models.json").read_text(encoding="utf-8"))
    assert set(recorded) == set(answers)
    replay = Models(Replay(tmp_path))
    assert all(ask(replay, label) == answer for label, answer in answers.items())


def test_a_recording_holds_answers_and_never_what_was_sent(tmp_path: Path) -> None:
    """What is sent carries the key in a header. A recording has no place for it."""
    recorder = Recorder(tmp_path)
    provider = recorder.provider(LabelProvider({"claims": {"found": True}}))
    request = ModelRequest("analyst", "claims", "SYSTEM-TEXT", "USER-TEXT", SCHEMA, timeout_s=30)
    Models(provider).ask(request)
    written = (tmp_path / "models.json").read_text(encoding="utf-8")
    assert "SYSTEM-TEXT" not in written and "USER-TEXT" not in written
    assert set(json.loads(written)["claims"]) == {"text", "input_tokens", "output_tokens", "model"}


def test_a_recording_that_cannot_be_written_never_disturbs_the_run(tmp_path: Path) -> None:
    """Invariant I2. Recording is a convenience: a full disk or a directory that cannot be
    used must not cost the run a search result, a page or an answer."""
    blocked = tmp_path / "a-file-where-the-directory-should-be"
    blocked.write_text("in the way", encoding="utf-8")
    warnings: list[str] = []
    recorder = Recorder(blocked / "recordings", warn=warnings.append)

    results = recorder.search(ListSearch({"q": [PAGE]})).search("q")
    page = recorder.fetch(MapFetch({PAGE: TEXT})).fetch(PAGE)
    answer = ask(Models(recorder.provider(LabelProvider({"claims": {"found": True}}))), "claims")

    assert [result.url for result in results] == [PAGE]
    assert page.ok and page.text == TEXT
    assert answer == {"found": True}
    assert len(warnings) == 1, "said once, not for every answer"
    assert "could not write a recording" in warnings[0]


def test_the_day_of_publication_is_recorded_and_played_back(tmp_path: Path) -> None:
    """The text of a page cannot always say when it was published (brief 6.4)."""

    class Dated:
        def fetch(self, url: str) -> FetchedPage:
            return FetchedPage(url, url, ok=True, text=TEXT, status=200, published="2026-12-02")

    live = Recorder(tmp_path).fetch(Dated()).fetch(PAGE)
    played = Replay(tmp_path).fetch(PAGE)
    assert played.published == live.published == "2026-12-02"
    Recorder(tmp_path / "undated").fetch(MapFetch({PAGE: TEXT})).fetch(PAGE)
    assert Replay(tmp_path / "undated").fetch(PAGE).published is None
