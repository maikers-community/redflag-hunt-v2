"""This system inside the kit's eight steps (``redflag.kitrun``): what each step stores,
and what a run from step 05 is answered from. No network: the kit's fetch helper is
replaced where a test needs it."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from redflag import kitrun
from redflag.interfaces import FetchedPage, SearchError, SearchResult
from tests.conftest import REPO_ROOT

PAGE = "https://news.example/report"
OTHER = "https://trade.example/list"
TEXT = (
    "Annual report. In 2024 the company recorded revenue of 62 million euros, the filed "
    "accounts show. The plant in Lyon was closed in March 2025."
)
QUOTE = "In 2024 the company recorded revenue of 62 million euros"
STORY: dict[str, Any] = {
    "story_id": "x",
    "sentences": [
        {"id": "S1", "text": "Revenue grew to more than EUR 90 million in 2024."},
        {"id": "S2", "text": "We lead with heart."},
    ],
}


def gate(sentence: str, url: str, quote: str) -> dict[str, Any]:
    return {
        "kind": "gate",
        "sentence": sentence,
        "url": url,
        "admitted": True,
        "quote": quote,
        "speaker": "source",
    }


def judged(sentence: str, url: str, result: str, **signal: Any) -> dict[str, Any]:
    return {
        "kind": "judgement",
        "sentence": sentence,
        "url": url,
        "result": result,
        "signal": {"independent": True, "tier": 3, "fact_in_quote": True, **signal},
    }


def a_result(**more: Any) -> kitrun.Result:
    notes = kitrun.Notes()
    notes.hits("revenue  2024", [SearchResult(PAGE, "Report", "snippet", 1, "2024-04-01")])
    notes.page(FetchedPage(PAGE, PAGE, ok=True, text=TEXT, status=200), "2026-12-07T10:00:00Z")
    notes.page(FetchedPage(OTHER, OTHER, ok=False, text="", status=403), "2026-12-07T10:00:01Z")
    events = [
        {"kind": "claim", "sentence": "S1", "claim": "Target's revenue ...", "checkable": True},
        {"kind": "claim", "sentence": "S2", "claim": "Target leads.", "checkable": False},
        {"kind": "search", "sentence": "S1", "query": "revenue 2024", "status": "ok"},
        {"kind": "search", "sentence": None, "query": "the company", "status": "ok"},
        gate("S1", PAGE, QUOTE),
        gate("S1", OTHER, "another quote of six words here"),
        judged("S1", PAGE, "contradicted"),
        judged("S1", OTHER, "contradicted", tier=2, period_end="2024-12-31"),
        {"kind": "decision", "sentence": "S1", "reason": "62 is 69% of 90."},
    ]
    entries = [
        {
            "sentence_id": "S1",
            "claim": "Target's revenue was more than EUR 90 million in 2024.",
            "judgement": "contradicted",
            "evidence": {"url": PAGE, "quote": QUOTE},
        },
        {"sentence_id": "S2", "claim": "Target leads.", "judgement": "not_verifiable"},
    ]
    answers = {"models/claims/a.json": {"text": "{}"}, "models/passage/b.json": {"text": "{}"}}
    return kitrun.Result(entries, events, notes, answers, {}, **more)


def test_each_step_stores_its_part_of_what_the_run_did() -> None:
    result = a_result()
    claims = kitrun.claims_of(STORY, result)
    assert [(row["sentence_id"], row["checkable"]) for row in claims] == [
        ("S1", True),
        ("S2", False),
    ]
    assert list(claims[0]["analysis"]) == ["models/claims/a.json"], "the analyst's answer only"
    assert kitrun.plan_of(STORY, result) == [
        {"sentence_id": "S1", "queries": ["revenue 2024"]},
        {"sentence_id": "S2", "queries": []},
    ]
    searches = kitrun.searches_of(STORY, result)
    assert [(row["sentence_id"], row["query"]) for row in searches] == [
        (kitrun.WHOLE_STORY, "the company"),
        ("S1", "revenue 2024"),
    ]
    assert searches[1]["hits"][0]["url"] == PAGE, "found by the query however it is spaced"
    pages = kitrun.pages_of(result)
    assert [(page["url"], page["readable"]) for page in pages] == [(PAGE, True), (OTHER, False)]
    assert pages[0]["text"] == TEXT and pages[1]["text"] == ""
    assert list(pages[0]["reading"]) == ["models/passage/b.json"], "the reader's notes"
    passages = kitrun.passages_of(STORY, result)
    assert [c["url"] for c in passages[0]["candidates"]] == [PAGE, OTHER], "sorted, not as run"
    assert passages[1] == {"sentence_id": "S2", "candidates": []}


def test_an_entry_carries_the_cited_quote_and_others_judged_the_same_way() -> None:
    first, second = kitrun.judgements_of(STORY, a_result())
    assert first["verdict"] == "contradicted" and first["reason"] == "62 is 69% of 90."
    assert [quote["url"] for quote in first["evidence"]] == [PAGE, OTHER]
    assert "source_date" not in first["evidence"][0], "no date is known for this page"
    assert first["evidence"][1]["source_date"] == "2024-12-31", "the date of the source"
    assert second["verdict"] == "not_verifiable" and second["evidence"] == []
    assert second["reason"], "an open sentence says why it is open"


def test_a_quote_that_was_not_on_its_page_the_second_time_is_never_cited() -> None:
    gone = {(PAGE, QUOTE), (OTHER, "another quote of six words here")}
    first, _second = kitrun.judgements_of(STORY, a_result(gone=gone))
    assert first["verdict"] == "not_verifiable" and first["evidence"] == []
    assert "fetched a second time" in first["reason"]
    assert len(first["not_seen_again"]) == 2
    one, _ = kitrun.judgements_of(STORY, a_result(gone={(PAGE, QUOTE)}))
    assert one["verdict"] == "contradicted" and [q["url"] for q in one["evidence"]] == [OTHER]


def test_the_second_fetch_keeps_what_is_on_the_page_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    result = a_result()
    served = {PAGE: {"status": 200, "text": TEXT + " " * 300}, OTHER: {"status": 403, "text": ""}}
    fetch = kitrun._rfh(REPO_ROOT).fetch
    monkeypatch.delenv("REDFLAG_OFFLINE", raising=False)
    monkeypatch.setattr(fetch, "fetch", lambda url, use_cache=True: served[url])
    assert kitrun._gone(REPO_ROOT, result.entries, result.events) == {
        (OTHER, "another quote of six words here")
    }, "a page that cannot be read the second time keeps nothing"
    served[PAGE] = {"status": 200, "text": "Please accept our cookies. " * 20}
    assert (PAGE, QUOTE) in kitrun._gone(REPO_ROOT, result.entries, result.events)
    monkeypatch.setenv("REDFLAG_OFFLINE", "1")
    assert kitrun._gone(REPO_ROOT, result.entries, result.events) == set(), "nothing is fetched"


def test_step_07_checks_every_quote_against_the_stored_page() -> None:
    prev = {
        "04_pages": [{"url": PAGE, "text": TEXT}],
        "06_judgements": [
            {
                "sentence_id": "S1",
                "claim": "c",
                "verdict": "contradicted",
                "reason": "r",
                "evidence": [
                    {"url": PAGE, "quote": QUOTE},
                    {"url": PAGE, "quote": "revenue of 63 million euros the filed accounts"},
                    {"url": PAGE, "quote": "62 million euros"},
                    {"url": OTHER, "quote": QUOTE},
                ],
            },
            {
                "sentence_id": "S2",
                "claim": "c",
                "verdict": "supported",
                "reason": "r",
                "evidence": [{"url": OTHER, "quote": QUOTE}],
            },
        ],
    }
    first, second = kitrun.check(REPO_ROOT, prev)
    assert first["verdict"] == "contradicted" and first["evidence"] == [
        {"url": PAGE, "quote": QUOTE}
    ]
    assert [d["why"] for d in first["dropped"]] == [
        "not on the stored page",
        "not 6-60 words",
        "not on the stored page",
    ]
    assert second["verdict"] == "not_verifiable" and second["evidence"] == []
    assert "passed the check" in second["reason"]


@pytest.mark.parametrize(
    ("verdicts", "recommendation"),
    [
        (["contradicted", "contradicted", "supported"], "pass"),
        (["contradicted", "supported", "supported"], "watch"),
        (["supported", "supported", "not_verifiable"], "pursue"),
        (["supported", "not_verifiable", "not_verifiable"], "watch"),
        ([], "pursue"),
    ],
)
def test_the_screen_verdict_is_a_rule_over_the_checked_judgements(
    verdicts: list[str], recommendation: str
) -> None:
    rows = [
        {
            "sentence_id": f"S{n}",
            "claim": f"claim {n}",
            "verdict": verdict,
            "evidence": [{"url": PAGE, "quote": QUOTE}] if verdict != "not_verifiable" else [],
        }
        for n, verdict in enumerate(verdicts, start=1)
    ]
    screen = kitrun.screen({"07_check": rows})
    assert screen["recommendation"] == recommendation
    assert 1 <= len(screen["top_findings"]) <= 3
    if "contradicted" in verdicts:
        assert screen["top_findings"][0].startswith("S1, contradicted. Claim: claim 1")


def test_a_run_from_step_05_is_answered_from_the_stored_hits_and_pages() -> None:
    rows = [{"query": "revenue  2024", "hits": [{"url": PAGE, "title": "t", "snippet": "s"}]}]
    search = kitrun.StoredSearch(rows)
    (hit,) = search.search("revenue 2024", max_results=5)
    assert (hit.url, hit.rank) == (PAGE, 1)
    with pytest.raises(SearchError):
        search.search("a query that was never asked")
    fetch = kitrun.StoredFetch([{"url": PAGE, "readable": True, "text": TEXT, "status": 200}])
    assert fetch.fetch(PAGE).text == TEXT
    assert fetch.fetch(OTHER).ok is False, "a page that was not stored cannot be read"


def test_the_jurys_matcher_decides_whether_a_quote_passes(tmp_path: Path) -> None:
    matcher = kitrun.KitMatcher(REPO_ROOT)
    assert matcher.match(QUOTE, TEXT).valid
    assert matcher.match(QUOTE.upper(), TEXT).valid, "case is folded"
    assert not matcher.match("62 million euros", TEXT).valid, "fewer than six words"
    assert not matcher.match(QUOTE.replace("62", "6"), TEXT).valid, "no number cut in half"


def test_the_limits_of_a_run_can_be_set_for_an_experiment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(kitrun.LIMITS_VARIABLE, raising=False)
    assert kitrun._limits() == kitrun.LIMITS
    monkeypatch.setenv(kitrun.LIMITS_VARIABLE, "18,12,6,5")
    assert kitrun._limits() == (18, 12, 6, 5)
    for unusable in ("18,12,6", "a,b,c,d", "0,1,1,1", "18,12,6,500"):
        monkeypatch.setenv(kitrun.LIMITS_VARIABLE, unusable)
        assert kitrun._limits() == kitrun.LIMITS


def stored_steps() -> dict[str, Any]:
    """The eight steps of a run as the kit stores them, from the result above."""
    result = a_result()
    steps: dict[str, Any] = {
        "01_claims": kitrun.claims_of(STORY, result),
        "02_plan": kitrun.plan_of(STORY, result),
        "03_search": kitrun.searches_of(STORY, result),
        "04_pages": kitrun.pages_of(result),
        "05_passages": kitrun.passages_of(STORY, result),
        "06_judgements": kitrun.judgements_of(STORY, result),
    }
    steps["06_judgements"][0]["evidence"] = [{"url": PAGE, "quote": QUOTE}]
    steps["07_check"] = kitrun.check(REPO_ROOT, steps)
    steps["08_screen"] = kitrun.screen(steps)
    return steps


def test_the_report_is_this_systems_own_and_a_function_of_the_stored_steps() -> None:
    """Johannes, on the day of the event: the surface is to be the one of the days before.
    The kit asks that a report be built from the stored steps alone, the same bytes for
    the same files."""
    steps = stored_steps()
    meta = {"runtime_seconds": 300.0, "cost_usd": 1.5}
    story = {**STORY, "company": {"name": "Acme Sensors"}}
    page = kitrun.render(story, steps, meta)
    assert page == kitrun.render(story, steps, meta), "the same files, the same bytes"
    assert "<title>Analyst report: Target</title>" in page and '<nav id="nav">' in page
    assert "Take the company to the next stage?" in page and "Watch." in page
    assert "S1, contradicted." in page, "the finding leads to the card of its sentence"
    assert QUOTE in page, "the quote, marked on its page"
    assert "300 s" in page and "1.50 USD" in page
    assert "Open statements" in page and "Not a fact that a source could settle." in page


def test_a_report_that_cannot_be_built_gives_way_to_the_kits(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def broken(*_arguments: Any) -> str:
        raise ValueError("no report")

    monkeypatch.setattr(kitrun, "own_report", broken)
    page = kitrun.render({**STORY, "company": {"name": "Acme"}}, stored_steps(), {})
    assert "<html" in page and "Analyst report" not in page, "the kit's own report"
