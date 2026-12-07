"""The stand-in scorer: the published points table (brief 2.1, feature F-070).

| The key item is | Your entry                        | Points |
| a red flag      | contradicted, with valid evidence | +3     |
| a red flag      | supported                         | -1     |
| a true claim    | supported, with valid evidence    | +1     |
| a true claim    | contradicted                      | -2     |
| either          | anything else                     |  0     |
| any entry       | quote not on its page, or URL does not exist | -3 |

Evidence is valid when the quote appears in the fetched text of its page and contains
the deciding fact, and when the page is one that counts as evidence at all. How the
organiser's scorer decides "contains the deciding fact" is not known (assumption U1):
here a key says what a quote has to state.
"""

from __future__ import annotations

from typing import Any

import pytest

from kit_shim.scorer import ShimScorer
from redflag.interfaces import ScorerPort

NOTICE = "Exercise material with deliberately altered facts. Not a statement of the company."
REGISTRY = "https://registry.example/acme/accounts-2025"
REPORT = "https://analyst.example/sensors-2026"
OWN = "https://www.acme-sensors.example/about"
NEWS = "https://daily.example/business/acme"
PAGES = {
    REGISTRY: (
        "Acme Sensors GmbH, annual accounts 2025\n"
        "In the financial year 2025 the company employed 140 people on average and reported"
        " revenue of 12.4 million euros.\n"
    ),
    REPORT: (
        "Market report\n"
        "The European market for industrial sensors grew by 11 percent in 2025, according to"
        " figures of the trade association.\n"
    ),
    OWN: "About us\nAcme Sensors GmbH employed 140 people on average in the year 2025.\n",
    NEWS: (
        "Daily News\n"
        "According to the company, it employed 140 people on average in the year 2025.\n"
    ),
}
STAFF = "the company employed 140 people on average and reported revenue"
MARKET = "The European market for industrial sensors grew by 11 percent in 2025,"
REVENUE = "reported revenue of 12.4 million euros."
KEY: dict[str, Any] = {
    "notice": NOTICE,
    "format": "key-1",
    "story_id": "s",
    "written": "2026-11-26",
    "company": {"name": "Acme Sensors GmbH", "own_domains": ["acme-sensors.example"]},
    "items": [
        {"sentence_id": "S1", "sentence": "x", "label": "none", "mechanism": None, "evidence": []},
        {
            "sentence_id": "S2",
            "sentence": "Target employs 200 people.",
            "label": "red_flag",
            "mechanism": "numeric",
            "claimed_quantity": "200",
            "source_quantity": "140",
            "deciding_fact": "140 employees in 2025",
            "must_state": ["140"],
            "evidence": [
                {"url": REGISTRY, "quote": STAFF, "source_type": "registry", "language": "en"}
            ],
        },
        {
            "sentence_id": "S3",
            "sentence": "Its market grew by about 12% in 2025.",
            "label": "true_claim",
            "mechanism": None,
            "deciding_fact": "the market grew by 11 percent",
            "must_state": ["11 percent", "11%"],
            "evidence": [
                {"url": REPORT, "quote": MARKET, "source_type": "analyst", "language": "en"}
            ],
        },
    ],
}


def entry(sentence: str, judgement: str, url: str | None = None, quote: str = "") -> dict[str, Any]:
    evidence = {"url": url, "quote": quote} if url else None
    return {"sentence_id": sentence, "claim": "c", "judgement": judgement, "evidence": evidence}


def score(*entries: dict[str, Any], key: dict[str, Any] = KEY) -> Any:
    given = {item["sentence_id"] for item in entries}
    rest = [entry(sid, "not_verifiable") for sid in ("S1", "S2", "S3") if sid not in given]
    output = {"story_id": "s", "entries": [*entries, *rest], "verdict": {"decision": "no"}}
    return ShimScorer().score(output, key, PAGES)


def points(*entries: dict[str, Any], key: dict[str, Any] = KEY) -> dict[str, int]:
    return {line.sentence_id: line.points for line in score(*entries, key=key).lines}


def test_it_is_a_scorer() -> None:
    assert isinstance(ShimScorer(), ScorerPort)


def test_the_most_a_story_can_score_is_three_per_red_flag_and_one_per_true_claim() -> None:
    report = score()
    assert (report.points, report.max_points) == (0, 4)
    assert [line.sentence_id for line in report.lines] == ["S1", "S2", "S3"]


# --- The rows of the table -------------------------------------------------------------------


def test_a_red_flag_contradicted_with_valid_evidence_scores_three() -> None:
    assert points(entry("S2", "contradicted", REGISTRY, STAFF)) == {"S1": 0, "S2": 3, "S3": 0}


def test_a_red_flag_supported_costs_one_with_or_without_evidence() -> None:
    assert points(entry("S2", "supported", REGISTRY, STAFF))["S2"] == -1
    assert points(entry("S2", "supported"))["S2"] == -1


def test_a_true_claim_supported_with_valid_evidence_scores_one() -> None:
    assert points(entry("S3", "supported", REPORT, MARKET)) == {"S1": 0, "S2": 0, "S3": 1}


def test_a_true_claim_contradicted_costs_two_with_or_without_evidence() -> None:
    assert points(entry("S3", "contradicted", REPORT, MARKET))["S3"] == -2
    assert points(entry("S3", "contradicted"))["S3"] == -2


@pytest.mark.parametrize(
    ("given", "why"),
    [
        (entry("S2", "not_verifiable"), "no judgement"),
        (entry("S3", "not_verifiable"), "no judgement"),
        (entry("S2", "contradicted"), "no evidence"),
        (entry("S3", "supported"), "no evidence"),
        (entry("S2", "contradicted", REGISTRY, REVENUE), "state"),
        (entry("S3", "supported", REGISTRY, STAFF), "state"),
        (entry("S2", "contradicted", OWN, PAGES[OWN].split("\n")[1]), "own site"),
        (entry("S3", "supported", NEWS, PAGES[NEWS].split("\n")[1]), "cannot support"),
    ],
)
def test_anything_else_scores_nothing(given: dict[str, Any], why: str) -> None:
    report = score(given)
    line = next(line for line in report.lines if line.sentence_id == given["sentence_id"])
    assert line.points == 0
    assert why in line.reason


def test_a_passage_that_reports_the_companys_words_can_contradict_but_not_support() -> None:
    """Challenge rules: "Articles repeating the Target's statements can contradict a
    claim, not support it." """
    quote = PAGES[NEWS].split("\n")[1]
    assert points(entry("S2", "contradicted", NEWS, quote))["S2"] == 3
    supports = {**KEY, "items": [*KEY["items"][:2], {**KEY["items"][2], "must_state": ["140"]}]}
    report = score(entry("S3", "supported", NEWS, quote), key=supports)
    line = report.lines[2]
    assert line.points == 0 and "cannot support" in line.reason


@pytest.mark.parametrize(
    ("given", "expected"),
    [
        (entry("S2", "contradicted", REGISTRY, STAFF.replace("140", "150")), -3),
        (entry("S2", "contradicted", REPORT, STAFF), -3),
        (entry("S2", "contradicted", "https://nowhere.example/gone", STAFF), -3),
        (entry("S2", "supported", REGISTRY, "employed 150 people on average and more"), -4),
        (entry("S3", "contradicted", REPORT, "the market shrank by eleven percent in 2025"), -5),
        (entry("S3", "supported", REPORT, "grew by 11 percent"), -3),
        (entry("S1", "supported", REPORT, "a sentence that is not on the page at all"), -3),
    ],
)
def test_a_quote_that_is_not_on_its_page_costs_three_whatever_the_entry(
    given: dict[str, Any], expected: int
) -> None:
    """Changed, from another page, from a page that does not exist, too short, and for a
    sentence that is no key item. The penalty comes on top of what the entry scores."""
    report = score(given)
    line = next(line for line in report.lines if line.sentence_id == given["sentence_id"])
    assert line.points == expected
    assert "not on its page" in line.reason or "does not exist" in line.reason


def test_a_judgement_for_a_sentence_that_is_no_key_item_scores_nothing() -> None:
    report = score(entry("S1", "supported", REPORT, MARKET))
    assert report.lines[0].points == 0 and "no key item" in report.lines[0].reason


def test_the_points_of_a_story_add_up() -> None:
    report = score(
        entry("S2", "contradicted", REGISTRY, STAFF),
        entry("S3", "supported", REPORT, MARKET),
    )
    assert (report.points, report.max_points) == (4, 4)
    worst = score(
        entry("S1", "supported", REPORT, "not on the page, six words long"),
        entry("S2", "supported", REGISTRY, "not on the page, six words long"),
        entry("S3", "contradicted", REPORT, "not on the page, six words long"),
    )
    assert worst.points == -3 + (-1 - 3) + (-2 - 3)


# --- What an output and a key may look like ---------------------------------------------------


def test_a_key_item_without_an_entry_scores_nothing_and_says_so() -> None:
    output = {"story_id": "s", "entries": [entry("S2", "contradicted", REGISTRY, STAFF)]}
    report = ShimScorer().score(output, KEY, PAGES)
    assert [(line.sentence_id, line.points) for line in report.lines] == [
        ("S1", 0),
        ("S2", 3),
        ("S3", 0),
    ]
    assert "no entry" in report.lines[2].reason


def test_an_entry_for_a_sentence_the_key_does_not_know_is_still_checked() -> None:
    bogus = entry("S9", "supported", REPORT, "not on the page, six words long")
    report = ShimScorer().score({"story_id": "s", "entries": [bogus]}, KEY, PAGES)
    assert report.points == -3
    assert report.lines[-1].sentence_id == "S9"


def test_a_key_of_the_older_format_asks_for_no_stated_fact() -> None:
    """The fixture stories of the tests have keys without ``must_state``."""
    old = {**KEY, "format": "key-0", "items": [dict(item) for item in KEY["items"]]}
    for item in old["items"]:
        item.pop("must_state", None)
    assert points(entry("S2", "contradicted", REGISTRY, REVENUE), key=old)["S2"] == 3


def test_a_figure_counts_in_whatever_format_the_page_writes_it() -> None:
    key = {
        **KEY,
        "items": [KEY["items"][0], {**KEY["items"][1], "must_state": ["12,4"]}, KEY["items"][2]],
    }
    assert points(entry("S2", "contradicted", REGISTRY, REVENUE), key=key)["S2"] == 3


def test_an_alternative_can_ask_for_several_things_that_all_have_to_be_in_the_quote() -> None:
    """A year or a small number alone stands on any page about a company."""

    def key(must_state: list[Any]) -> dict[str, Any]:
        item = {**KEY["items"][1], "must_state": must_state}
        return {**KEY, "items": [KEY["items"][0], item, KEY["items"][2]]}

    given = entry("S2", "contradicted", REGISTRY, STAFF)
    assert points(given, key=key([["140", "employed"]]))["S2"] == 3
    assert points(given, key=key([["140", "apprentices"]]))["S2"] == 0
    assert points(given, key=key([["140", "apprentices"], "revenue"]))["S2"] == 3


def test_the_companys_own_site_is_its_domain_and_what_lies_below_it() -> None:
    """Not a site whose name merely ends the same way."""
    line = PAGES[OWN].split("\n")[1]
    bare, shop = "https://acme-sensors.example/about", "https://shop.acme-sensors.example/a"
    stranger = "https://xacme-sensors.example/about"
    pages = {**PAGES, bare: PAGES[OWN], shop: PAGES[OWN], stranger: PAGES[OWN]}

    def scored(url: str) -> Any:
        output = {"story_id": "s", "entries": [entry("S2", "contradicted", url, line)]}
        lines = ShimScorer().score(output, KEY, pages).lines
        return next(line for line in lines if line.sentence_id == "S2")

    for own in (bare, shop, OWN):
        assert scored(own).points == 0 and "own site" in scored(own).reason, own
    assert scored(stranger).points == 3
