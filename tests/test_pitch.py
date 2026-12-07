"""A pitch for a company that somebody names: its own pages, read and written down."""

from __future__ import annotations

from typing import Any

import pytest

from redflag.interfaces import FetchedPage, SearchResult
from redflag.models import Models
from redflag.pitch import MAX_STATEMENTS, PitchError, collect, own_pages, slug_of, story_of
from redflag.story import load_story
from tests.doubles import LabelProvider

OWN = "https://www.acme-sensors.example/about"
PRESS = "https://press.acme-sensors.example/figures"
NEWS = "https://news.example/acme-sensors-grows"
PAGES = {
    OWN: "Acme Sensors employs 140 people. Acme Sensors was founded in 1998.",
    PRESS: "Acme Sensors is the market leader for pressure sensors in Europe.",
}
ANSWER = {
    "company": "Acme Sensors",
    "statements": [
        {"text": "Target employs 140 people.", "url": OWN},
        {"text": "Acme Sensors was founded in 1998.", "url": OWN},
        {"text": "  Target   employs 140 people. ", "url": OWN},
        {"text": "", "url": OWN},
        {"text": "Target is the market leader for pressure sensors in Europe.", "url": PRESS},
    ],
}


def search(query: str) -> list[SearchResult]:
    assert "Acme Sensors" in query
    return [
        SearchResult(NEWS, "News", "", 1),
        SearchResult(OWN, "About", "", 2),
        SearchResult(PRESS, "Press", "", 3),
        SearchResult(OWN, "About again", "", 4),
    ]


def fetch(url: str) -> FetchedPage:
    text = PAGES.get(url, "")
    return FetchedPage(url, url, ok=bool(text), text=text)


def collected(answer: Any = ANSWER, **given: Any) -> Any:
    provider = LabelProvider({"pitch": answer})
    given = {"search": search, "fetch": fetch, "models": Models(provider), **given}
    return collect("Acme Sensors", **given), provider


def test_only_the_companys_own_pages_are_read_each_once() -> None:
    assert own_pages("Acme Sensors", search) == [OWN, PRESS]
    assert own_pages("Acme Sensors", search, limit=1) == [OWN]
    assert own_pages("Acme Sensors", lambda query: []) == []


def test_the_pitch_is_what_the_pages_say_with_the_company_called_target() -> None:
    pitch, provider = collected()
    assert [statement.text for statement in pitch.statements] == [
        "Target employs 140 people.",
        "Target was founded in 1998.",
        "Target is the market leader for pressure sensors in Europe.",
    ], "no empty statement, none twice, and the name replaced where the model wrote it"
    assert pitch.pages == (OWN, PRESS) and pitch.company == "Acme Sensors"
    (request,) = provider.asked
    assert f"Page address: {OWN}\n{PAGES[OWN]}" in request.user and PAGES[PRESS] in request.user
    assert request.user.count("<page>") == request.user.count("</page>") == 1
    assert NEWS not in request.user, "a page of somebody else is no part of a pitch"


def test_a_site_that_is_given_is_read_first() -> None:
    site = "https://acme.example/company"
    pages = {**PAGES, site: "We serve 900 customers."}
    pitch, _ = collected(site=site, fetch=lambda url: FetchedPage(url, url, True, pages[url]))
    assert pitch.pages[0] == site


@pytest.mark.parametrize(
    ("given", "said"),
    [
        ({"search": lambda query: []}, "No page of Acme Sensors's own was found"),
        ({"fetch": lambda url: FetchedPage(url, url, ok=False, text="")}, "could be read"),
    ],
)
def test_without_a_page_there_is_no_pitch_and_the_reason_is_said(
    given: dict[str, Any], said: str
) -> None:
    with pytest.raises(PitchError, match=said):
        collected(**given)


def test_pages_without_a_claim_give_no_pitch() -> None:
    with pytest.raises(PitchError, match="no claim that can be checked"):
        collected({"company": "Acme Sensors", "statements": []})
    with pytest.raises(PitchError, match="No company was named"):
        collect("  ", search=search, fetch=fetch, models=Models(LabelProvider({})))


def test_a_pitch_has_at_most_twelve_statements() -> None:
    many = [{"text": f"Target has {n} plants.", "url": OWN} for n in range(20)]
    pitch, _ = collected({"company": "Acme Sensors", "statements": many})
    assert len(pitch.statements) == MAX_STATEMENTS


def test_the_pitch_is_a_story_that_a_run_reads(tmp_path: Any) -> None:
    import json

    pitch, _ = collected()
    assert slug_of("Acme Sensors GmbH & Co.") == "demo-acme-sensors-gmbh-co"
    assert slug_of("!!!") == "demo-company"
    path = tmp_path / "demo-acme-sensors.json"
    path.write_text(json.dumps(story_of(pitch, "demo-acme-sensors")), encoding="utf-8")
    story = load_story(str(path))
    assert [sentence.id for sentence in story.sentences] == ["S1", "S2", "S3"]
    assert story.company_hint == "Acme Sensors" and story.warnings == ()
