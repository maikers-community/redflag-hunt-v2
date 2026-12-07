"""Recorded answers: a run that sends nothing over the network."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from redflag.interfaces import FetchPort, SearchError, SearchPort
from redflag.models import ModelRequest, Models, ProviderError
from redflag.replay import Replay

SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["found"],
    "properties": {"found": {"type": "boolean"}},
}


@pytest.fixture
def directory(tmp_path: Path) -> Path:
    (tmp_path / "pages").mkdir()
    (tmp_path / "search.json").write_text(
        json.dumps(
            {
                "sensor market growth": [
                    {"url": "https://analyst.example/a", "title": "A", "snippet": "s", "rank": 1},
                    {"url": "https://registry.example/b", "date": "Mar 10, 2026"},
                    "not a result",
                ]
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / "pages" / "a.json").write_text(
        json.dumps(
            {
                "url": "https://analyst.example/a",
                "final_url": "https://analyst.example/a?ref=1",
                "status": 200,
                "content_type": "text/html",
                "text": "The market grew by 11 percent.",
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / "pages" / "broken.json").write_text("{ not json", encoding="utf-8")
    (tmp_path / "models.json").write_text(
        json.dumps(
            {
                "passage:S1:1": {"data": {"found": True}, "input_tokens": 900, "output_tokens": 30},
                "as-text": {"text": '{"found": false}'},
            }
        ),
        encoding="utf-8",
    )
    return tmp_path


def test_it_stands_in_for_search_and_fetch(directory: Path) -> None:
    replay = Replay(directory)
    assert isinstance(replay, SearchPort)
    assert isinstance(replay, FetchPort)


def test_a_recorded_search(directory: Path) -> None:
    results = Replay(directory).search("  sensor   market growth ")
    assert [(r.url, r.rank, r.date) for r in results] == [
        ("https://analyst.example/a", 1, None),
        ("https://registry.example/b", 2, "Mar 10, 2026"),
    ]
    assert len(Replay(directory).search("sensor market growth", max_results=1)) == 1


def test_a_search_that_was_not_recorded_fails_like_a_search(directory: Path) -> None:
    with pytest.raises(SearchError) as caught:
        Replay(directory).search("something else")
    assert caught.value.kind == "replay"
    assert not caught.value.retryable


def test_a_recorded_page(directory: Path) -> None:
    page = Replay(directory).fetch("https://analyst.example/a")
    assert page.ok
    assert page.text == "The market grew by 11 percent."
    assert (page.final_url, page.status) == ("https://analyst.example/a?ref=1", 200)


def test_a_page_that_was_not_recorded_cannot_be_fetched(directory: Path) -> None:
    page = Replay(directory).fetch("https://elsewhere.example/")
    assert not page.ok
    assert page.text == ""
    assert "no recording" in (page.error or "")


def test_a_recorded_model_answer_costs_nothing_and_goes_through_the_usual_checks(
    directory: Path,
) -> None:
    replay = Replay(directory)
    answer = Models(replay).ask(ModelRequest("reader", "passage:S1:1", "s", "u", SCHEMA))
    assert answer.data == {"found": True}
    assert (answer.provider, answer.cost_usd) == ("replay", 0.0)
    assert (answer.usage.input_tokens, answer.usage.output_tokens) == (900, 30)
    assert Models(replay).ask(ModelRequest("reader", "as-text", "s", "u", SCHEMA)).data == {
        "found": False
    }


def test_a_step_that_was_not_recorded_fails_like_a_model_call(directory: Path) -> None:
    with pytest.raises(ProviderError) as caught:
        Replay(directory).complete(ModelRequest("analyst", "judge:S9:1", "s", "u", SCHEMA), "u", 5)
    assert (caught.value.kind, caught.value.retryable) == ("replay", False)


def test_a_missing_or_empty_directory_answers_nothing_and_raises_nothing(tmp_path: Path) -> None:
    replay = Replay(tmp_path / "nowhere")
    assert not replay.fetch("https://a.example/").ok
    with pytest.raises(SearchError):
        replay.search("q")


def test_answers_can_be_slowed_down(directory: Path) -> None:
    naps: list[float] = []
    replay = Replay(directory, delay_s=0.05, sleep=naps.append)
    replay.fetch("https://analyst.example/a")
    replay.search("sensor market growth")
    replay.complete(ModelRequest("reader", "as-text", "s", "u", SCHEMA), "u", 5)
    assert naps == [0.05, 0.05, 0.05]
