"""The tools a benchmark author and a verifier work with: see a page's text, check a key."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import fetch_text
import pytest
import verify_key

from kit_shim.matcher import ShimMatcher
from redflag.evidence import Page
from redflag.interfaces import FetchedPage

NOTICE = "Exercise material with deliberately altered facts. Not a statement of the company."
REGISTRY = "https://registry.example/acme/accounts-2025"
REPORT = "https://analyst.example/sensors-2026"
PAGES = {
    REGISTRY: (
        "Acme Sensors GmbH, annual accounts 2025\n"
        "In the financial year 2025 the company employed 140 people on average and reported"
        " revenue of 12.4 million euros."
    ),
    REPORT: (
        "Market report\n"
        "The European market for industrial sensors grew by 11 percent in 2025, according to"
        " figures of the trade association."
    ),
}
MARKET_QUOTE = "The European market for industrial sensors grew by 11 percent in 2025,"
STORY = {
    "notice": NOTICE,
    "story_id": "fx-test",
    "company": "Acme Sensors GmbH",
    "sentences": [
        {"id": "S1", "text": "Target employs 140 people."},
        {"id": "S2", "text": "Its market grows by 25% a year."},
        {"id": "S3", "text": "The team loves what it does."},
    ],
}
KEY: dict[str, Any] = {
    "notice": NOTICE,
    "format": "key-0",
    "story_id": "fx-test",
    "written": "2026-11-26",
    "company": {"name": "Acme Sensors GmbH", "own_domains": ["acme-sensors.example"]},
    "items": [
        {
            "sentence_id": "S1",
            "sentence": "Target employs 140 people.",
            "label": "true_claim",
            "mechanism": None,
            "deciding_fact": "140 employees in 2025",
            "evidence": [
                {
                    "url": REGISTRY,
                    "quote": "the company employed 140 people on average and reported revenue",
                    "text_sha256": Page.of(REGISTRY, PAGES[REGISTRY]).sha256,
                    "source_type": "registry",
                    "language": "en",
                }
            ],
        },
        {
            "sentence_id": "S2",
            "sentence": "Its market grows by 25% a year.",
            "label": "red_flag",
            "mechanism": "numeric",
            "claimed": "25%",
            "true_value": "11%",
            "deciding_fact": "the market grew by 11 percent",
            "evidence": [
                {
                    "url": REPORT,
                    "quote": MARKET_QUOTE,
                    "source_type": "analyst",
                    "language": "en",
                }
            ],
        },
        {
            "sentence_id": "S3",
            "sentence": "The team loves what it does.",
            "label": "none",
            "mechanism": None,
            "evidence": [],
        },
    ],
}


#: The day of publication that the fetch helper reports for a page, where it does.
PUBLISHED = {"https://daily.example/late": "2026-12-02"}


class FakeFetch:
    def __init__(self, pages: dict[str, str]) -> None:
        self.pages = pages
        self.asked: list[str] = []

    def fetch(self, url: str) -> FetchedPage:
        self.asked.append(url)
        if url not in self.pages:
            return FetchedPage(url, url, ok=False, text="", status=404, error="HTTP 404")
        published = PUBLISHED.get(url)
        return FetchedPage(url, url, ok=True, text=self.pages[url], status=200, published=published)


def files(tmp_path: Path, story: object = STORY, key: object = KEY) -> tuple[Path, Path]:
    story_path, key_path = tmp_path / "fx.story.json", tmp_path / "fx.key.json"
    story_path.write_text(json.dumps(story), encoding="utf-8")
    key_path.write_text(json.dumps(key), encoding="utf-8")
    return story_path, key_path


def problems(
    tmp_path: Path, story: object = STORY, key: object = KEY, pages: dict[str, str] = PAGES
) -> list[str]:
    story_path, key_path = files(tmp_path, story, key)
    return verify_key.verify(story_path, key_path, FakeFetch(pages), ShimMatcher()).problems


def changed(**edits: Any) -> dict[str, Any]:
    """A copy of the key with ``items[index][field] = value`` edits, keyed ``i<index>_<field>``."""
    key = copy.deepcopy(KEY)
    for name, value in edits.items():
        index, field = name[1:].split("_", 1)
        key["items"][int(index)][field] = value
    return key


def test_a_correct_key_has_no_problems(tmp_path: Path) -> None:
    story_path, key_path = files(tmp_path)
    fetch = FakeFetch(PAGES)
    report = verify_key.verify(story_path, key_path, fetch, ShimMatcher())
    assert report.problems == []
    assert sorted(fetch.asked) == sorted([REGISTRY, REPORT]), "every page is fetched afresh"
    assert (report.red_flags, report.true_claims, report.quotes) == (1, 1, 2)


def test_a_quote_that_is_not_on_its_page_is_a_problem(tmp_path: Path) -> None:
    pages = {**PAGES, REPORT: PAGES[REPORT].replace("11 percent", "12 percent")}
    found = problems(tmp_path, pages=pages)
    assert len(found) == 1
    assert "S2" in found[0] and "does not appear" in found[0]


def test_a_quote_that_matches_only_after_normalising_is_a_problem(tmp_path: Path) -> None:
    evidence = [
        {
            **KEY["items"][1]["evidence"][0],
            "quote": "the european market for industrial sensors grew by 11 percent in 2025,",
        }
    ]
    found = problems(tmp_path, key=changed(i1_evidence=evidence))
    assert len(found) == 1
    assert "S2" in found[0] and "literally" in found[0]


def test_a_page_that_cannot_be_fetched_is_a_problem(tmp_path: Path) -> None:
    found = problems(tmp_path, pages={REGISTRY: PAGES[REGISTRY]})
    assert len(found) == 1
    assert "S2" in found[0] and "HTTP 404" in found[0]


def test_a_quote_of_the_wrong_length_is_a_problem(tmp_path: Path) -> None:
    evidence = [{**KEY["items"][0]["evidence"][0], "quote": "employed 140 people"}]
    found = problems(tmp_path, key=changed(i0_evidence=evidence))
    assert any("S1" in problem and "3 words" in problem for problem in found)


@pytest.mark.parametrize(
    "url",
    [
        "https://acme-sensors.example/about",
        "https://www.acme-sensors.example/press/2025",
        "http://ACME-sensors.example/",
    ],
)
def test_evidence_from_the_companys_own_site_is_a_problem(tmp_path: Path, url: str) -> None:
    evidence = [{**KEY["items"][0]["evidence"][0], "url": url}]
    pages = {**PAGES, url: PAGES[REGISTRY]}
    found = problems(tmp_path, key=changed(i0_evidence=evidence), pages=pages)
    assert len(found) == 1
    assert "S1" in found[0] and "own" in found[0]


def test_a_page_that_changed_since_the_key_was_written_is_noted_not_failed(tmp_path: Path) -> None:
    pages = {**PAGES, REGISTRY: PAGES[REGISTRY] + "\nA new footer."}
    story_path, key_path = files(tmp_path)
    report = verify_key.verify(story_path, key_path, FakeFetch(pages), ShimMatcher())
    assert report.problems == []
    assert any("S1" in note and "changed" in note for note in report.notes)


def test_story_and_key_have_to_fit_together(tmp_path: Path) -> None:
    key = copy.deepcopy(KEY)
    del key["items"][2]
    assert any("S3" in problem for problem in problems(tmp_path, key=key))
    key = copy.deepcopy(KEY)
    key["items"].append(
        {"sentence_id": "S9", "sentence": "x", "label": "none", "mechanism": None, "evidence": []}
    )
    assert any("S9" in problem for problem in problems(tmp_path, key=key))
    key = copy.deepcopy(KEY)
    key["story_id"] = "another-story"
    assert any("story_id" in problem for problem in problems(tmp_path, key=key))


def test_a_key_item_written_for_another_sentence_is_a_problem(tmp_path: Path) -> None:
    """Found on 2026-11-26: a sentence of a story was replaced and its key item was not."""
    story = copy.deepcopy(STORY)
    story["sentences"][0]["text"] = "Target is rated good value by half of its customers."
    found = problems(tmp_path, story=story)
    assert len(found) == 1
    assert "S1" in found[0] and "different sentence" in found[0]
    # White space does not matter, the words do.
    spaced = changed(i1_sentence="Its  market grows by\n25% a year. ")
    assert problems(tmp_path, key=spaced) == []


def test_a_key_that_breaks_its_schema_is_a_problem(tmp_path: Path) -> None:
    assert problems(tmp_path, key=changed(i1_mechanism=None))  # a red flag without a mechanism
    assert problems(tmp_path, key=changed(i2_label="maybe"))
    assert problems(tmp_path, key=changed(i0_evidence=[]))  # a true claim without evidence
    assert problems(tmp_path, key={"format": "key-0"})


def test_both_files_carry_the_exercise_material_notice(tmp_path: Path) -> None:
    story = {key: value for key, value in STORY.items() if key != "notice"}
    assert any("notice" in problem for problem in problems(tmp_path, story=story))


def test_files_that_cannot_be_read_are_a_problem_and_not_a_crash(tmp_path: Path) -> None:
    story_path, key_path = files(tmp_path)
    key_path.write_text("{ not json", encoding="utf-8")
    report = verify_key.verify(story_path, key_path, FakeFetch(PAGES), ShimMatcher())
    assert len(report.problems) == 1
    report = verify_key.verify(tmp_path / "missing.json", key_path, FakeFetch(PAGES), ShimMatcher())
    assert report.problems


def test_the_command_prints_a_report_and_says_accept_or_revise(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    story_path, key_path = files(tmp_path)
    assert verify_key.main([str(story_path), str(key_path)], FakeFetch(PAGES), ShimMatcher()) == 0
    out = capsys.readouterr().out
    assert "1 red flag, 1 true claim, 2 quotes" in out
    assert out.rstrip().endswith("accept")

    pages = {REGISTRY: PAGES[REGISTRY]}
    assert verify_key.main([str(story_path), str(key_path)], FakeFetch(pages), ShimMatcher()) == 1
    out = capsys.readouterr().out
    assert "S2" in out
    assert out.rstrip().endswith("revise")
    assert verify_key.main([], FakeFetch(PAGES), ShimMatcher()) == 2


# --- fetch_text ------------------------------------------------------------------------------


# --- The format of benchmark keys: key-1 (brief 7.2, features F-068 and F-159) ---------------


def key1(**edits: Any) -> dict[str, Any]:
    """The key above in the format of the benchmark, with ``i<index>_<field>`` edits."""
    key = copy.deepcopy(KEY)
    key["format"] = "key-1"
    key["items"][0]["must_state"] = ["140"]
    key["items"][1] |= {
        "must_state": ["11 percent", "11%"],
        "claimed_quantity": "25%",
        "source_quantity": "11%",
    }
    for name, value in edits.items():
        index, field = name[1:].split("_", 1)
        if value is None:
            key["items"][int(index)].pop(field, None)
        else:
            key["items"][int(index)][field] = value
    return key


def test_a_correct_benchmark_key_has_no_problems(tmp_path: Path) -> None:
    assert problems(tmp_path, key=key1()) == []


def test_a_key_item_of_a_benchmark_says_what_a_quote_has_to_state(tmp_path: Path) -> None:
    """The stand-in scorer counts evidence as valid when the quote states the deciding
    fact (assumption U1). A key has to say what that is, in a form a program can check."""
    found = problems(tmp_path, key=key1(i0_must_state=None))
    assert any("must_state" in problem for problem in found)
    assert problems(tmp_path, key=key1(i2_must_state=None)) == [], "not for a sentence without item"


def test_a_key_quote_that_does_not_state_the_deciding_fact_is_a_problem(tmp_path: Path) -> None:
    found = problems(tmp_path, key=key1(i1_must_state=["12 percent", "a third"]))
    assert found == ["S2: the quote states none of: 12 percent | a third (" + REPORT + ")"]
    assert problems(tmp_path, key=key1(i1_must_state=["12 percent", "11 percent"])) == []
    in_german = problems(tmp_path, key=key1(i1_must_state=["12 percent", "11 Prozent"]))
    assert in_german == [
        "S2: the quote states none of: 12 percent | 11 Prozent (" + REPORT + ")"
    ], "the word belongs to the alternative: the page says percent"


def test_an_alternative_can_ask_for_several_things_that_all_have_to_be_in_the_quote(
    tmp_path: Path,
) -> None:
    """A year or a small number alone stands on any page about a company."""
    together = [["11 percent", "industrial sensors"]]
    assert problems(tmp_path, key=key1(i1_must_state=together)) == []
    found = problems(tmp_path, key=key1(i1_must_state=[["11 percent", "valves"], "a third"]))
    assert found == ["S2: the quote states none of: 11 percent + valves | a third (" + REPORT + ")"]
    found = problems(tmp_path, key=key1(i1_must_state=[["11 percent"]]))
    assert any("must_state" in problem for problem in found), "a list of one is a mistake"


@pytest.mark.parametrize(
    ("claimed", "source", "says"),
    [
        ("25%", "21%", "84.0%"),
        ("25%", "20%", "80.0%"),
        ("25%", "11 million euros", "different units"),
        ("Q3", "11%", "no quantity"),
    ],
)
def test_a_numeric_red_flag_has_to_break_the_twenty_percent_rule(
    tmp_path: Path, claimed: str, source: str, says: str
) -> None:
    """Brief 2.3: more than 20% deviation under the same definition. An author's slip in
    arithmetic is the commonest defect of a key, and a program can find it."""
    key = key1(i1_claimed_quantity=claimed, i1_source_quantity=source)
    (found,) = problems(tmp_path, key=key)
    assert found.startswith("S2: no numeric red flag:") and says in found


def test_a_numeric_red_flag_names_both_quantities(tmp_path: Path) -> None:
    found = problems(tmp_path, key=key1(i1_source_quantity=None))
    assert any("source_quantity" in problem for problem in found)


def test_a_true_claim_must_not_break_the_rule_itself(tmp_path: Path) -> None:
    """A true claim may differ from its source by a little, and may understate."""
    for claimed, source in (("140", "140"), ("150", "140"), ("120", "140"), ("100", "140")):
        key = key1(i0_claimed_quantity=claimed, i0_source_quantity=source)
        assert problems(tmp_path, key=key) == [], (claimed, source)
    (found,) = problems(tmp_path, key=key1(i0_claimed_quantity="180", i0_source_quantity="140"))
    assert found.startswith("S1: a true claim that its own source contradicts:")


def test_where_lower_is_better_the_rule_is_turned_round(tmp_path: Path) -> None:
    key = key1(
        i1_claimed_quantity="2 days", i1_source_quantity="3 days", i1_direction="lower_is_better"
    )
    assert problems(tmp_path, key=key) == []
    key = key1(
        i1_claimed_quantity="3 days", i1_source_quantity="2 days", i1_direction="lower_is_better"
    )
    assert len(problems(tmp_path, key=key)) == 1


def with_evidence(index: int, url: str, quote: str) -> dict[str, Any]:
    key = key1()
    key["items"][index]["evidence"] = [
        {"url": url, "quote": quote, "source_type": "press", "language": "en"}
    ]
    return key


RELEASE = (
    "Press release\n"
    "In the financial year 2025 the company employed 140 people on average and reported"
    " revenue of 12.4 million euros.\n"
    "About Acme Sensors GmbH\n"
    "Acme Sensors GmbH is a maker of sensors.\n"
)
STAFF_QUOTE = "the company employed 140 people on average and reported revenue"


@pytest.mark.parametrize(
    ("url", "text", "rule"),
    [
        ("https://www.linkedin.com/company/acme-sensors/", PAGES[REGISTRY], "social_profile"),
        ("https://www.stepstone.de/stellenangebote--Ingenieur--1.html", PAGES[REGISTRY], "job_ads"),
        ("https://daily.example/business/acme", RELEASE, "press_release"),
        ("https://daily.example/late", PAGES[REGISTRY], "after_cutoff"),
    ],
)
def test_evidence_that_the_source_policy_does_not_admit_is_a_problem(
    tmp_path: Path, url: str, text: str, rule: str
) -> None:
    """Brief 6.4. The company's own domains are in the key. Its profiles, its releases
    wherever printed, job pages and pages after the cutoff are found by the policy."""
    found = problems(tmp_path, key=with_evidence(0, url, STAFF_QUOTE), pages={**PAGES, url: text})
    assert len(found) == 1 and found[0].startswith(f"S1: inadmissible ({rule})")


def test_a_true_claim_cannot_rest_on_a_passage_that_reports_the_companys_words(
    tmp_path: Path,
) -> None:
    url = "https://daily.example/business/acme-staff"
    quote = "According to the company, it employed 140 people on average in the year 2025."
    text = f"Daily News\n{quote}\n"
    found = problems(tmp_path, key=with_evidence(0, url, quote), pages={**PAGES, url: text})
    assert found == [f"S1: the passage can contradict a claim but not support one ({url})"]
    red_flag = with_evidence(1, url, quote)
    red_flag["items"][1]["must_state"] = ["140"]
    assert problems(tmp_path, key=red_flag, pages={**PAGES, url: text}) == [], "it may contradict"


def bench_story(red_flags: int = 4, true_claims: int = 2, sentences: int = 10) -> tuple[Any, Any]:
    """A story and a key of the size the specification asks for, from the two pages above."""
    mechanisms = ["numeric", "definitional", "superlative", "numeric", "numeric", "numeric"]
    story_sentences, items = [], []
    for number in range(1, sentences + 1):
        sid, text = f"S{number}", f"Sentence number {number} of the pitch."
        story_sentences.append({"id": sid, "text": text})
        item: dict[str, Any] = {"sentence_id": sid, "sentence": text}
        if number <= red_flags:
            mechanism = mechanisms[number - 1]
            item |= {
                "label": "red_flag",
                "mechanism": mechanism,
                "deciding_fact": "the market grew by 11 percent",
                "must_state": ["11 percent"],
                "evidence": [
                    {
                        "url": REPORT,
                        "quote": MARKET_QUOTE,
                        "source_type": "analyst",
                        "language": "en",
                    }
                ],
            }
            if mechanism == "numeric":
                item |= {"claimed_quantity": "25%", "source_quantity": "11%"}
        elif number <= red_flags + true_claims:
            item |= {
                "label": "true_claim",
                "mechanism": None,
                "deciding_fact": "140 employees in 2025",
                "must_state": ["140"],
                "evidence": [
                    {
                        "url": REGISTRY,
                        "quote": STAFF_QUOTE,
                        "source_type": "registry",
                        "language": "en",
                    }
                ],
            }
        else:
            item |= {"label": "none", "mechanism": None, "evidence": []}
        items.append(item)
    story = {"notice": NOTICE, "story_id": "dev-test", "sentences": story_sentences}
    key = {
        "notice": NOTICE,
        "format": "key-1",
        "story_id": "dev-test",
        "written": "2026-11-26",
        "company": {"name": "Acme Sensors GmbH", "own_domains": ["acme-sensors.example"]},
        "items": items,
    }
    return story, key


def spec_problems(tmp_path: Path, story: Any, key: Any) -> list[str]:
    story_path, key_path = files(tmp_path, story, key)
    report = verify_key.verify(story_path, key_path, FakeFetch(PAGES), ShimMatcher(), bench=True)
    return report.problems


def test_a_story_of_the_size_the_specification_asks_for_passes(tmp_path: Path) -> None:
    for shape in ((4, 2, 10), (5, 3, 12), (4, 3, 11)):
        assert spec_problems(tmp_path, *bench_story(*shape)) == [], shape


@pytest.mark.parametrize(
    ("shape", "says"),
    [
        ((4, 2, 9), "9 sentences"),
        ((4, 2, 13), "13 sentences"),
        ((3, 2, 10), "3 red flags"),
        ((6, 2, 12), "6 red flags"),
        ((4, 1, 10), "1 true claim"),
        ((4, 4, 12), "4 true claims"),
    ],
)
def test_a_story_that_misses_the_specification_is_a_problem(
    tmp_path: Path, shape: tuple[int, int, int], says: str
) -> None:
    """Brief 7.2: 10 to 12 sentences, 4 to 5 red flags, 2 to 3 true claims."""
    found = spec_problems(tmp_path, *bench_story(*shape))
    assert len(found) == 1 and says in found[0] and "specification" in found[0]


def test_the_red_flags_of_a_story_mix_the_mechanisms(tmp_path: Path) -> None:
    story, key = bench_story()
    for item in key["items"][:4]:
        item |= {"mechanism": "numeric", "claimed_quantity": "25%", "source_quantity": "11%"}
    (found,) = spec_problems(tmp_path, story, key)
    assert "one mechanism" in found


def test_the_specification_is_asked_for_only_on_request(tmp_path: Path) -> None:
    """The fixture stories of the tests are short on purpose."""
    assert problems(tmp_path, key=key1()) == []
    story_path, key_path = files(tmp_path, STORY, key1())
    code = verify_key.main(
        ["--bench", str(story_path), str(key_path)], FakeFetch(PAGES), ShimMatcher()
    )
    assert code == 1


def test_fetch_text_prints_what_a_run_would_see(capsys: pytest.CaptureFixture[str]) -> None:
    assert fetch_text.main([REGISTRY], FakeFetch(PAGES)) == 0
    out = capsys.readouterr().out
    header, _, text = out.partition("\n---\n")
    assert f"url: {REGISTRY}" in header
    assert Page.of(REGISTRY, PAGES[REGISTRY]).sha256 in header
    assert "2 lines" in header
    assert text == PAGES[REGISTRY] + "\n"


def test_fetch_text_can_number_the_lines(capsys: pytest.CaptureFixture[str]) -> None:
    assert fetch_text.main(["--lines", REGISTRY], FakeFetch(PAGES)) == 0
    text = capsys.readouterr().out.partition("\n---\n")[2]
    assert text.splitlines()[0] == "   1  Acme Sensors GmbH, annual accounts 2025"


def test_fetch_text_reports_a_page_it_cannot_read(capsys: pytest.CaptureFixture[str]) -> None:
    assert fetch_text.main(["https://nowhere.example/x"], FakeFetch(PAGES)) == 1
    assert "HTTP 404" in capsys.readouterr().out
    assert fetch_text.main([], FakeFetch(PAGES)) == 2


# --- Fetching for authoring is polite (feature F-160) ------------------------------------------


class _Fetch:
    """Remembers which pages it was asked for."""

    def __init__(self) -> None:
        self.asked: list[str] = []

    def fetch(self, url: str) -> FetchedPage:
        self.asked.append(url)
        return FetchedPage(url, url, ok=True, text=PAGES.get(url, ""), status=200)


def test_the_tools_of_an_author_fetch_with_the_projects_helper_and_nothing_else(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """An author and a verifier read pages with `fetch_text.py` and `verify_key.py`.
    Both take the fetch helper of the kit loader: there is no second way to a page."""
    fetch = _Fetch()

    def kit(_root: Path) -> SimpleNamespace:
        return SimpleNamespace(fetch=fetch, matcher=ShimMatcher())

    monkeypatch.setattr(fetch_text, "load_kit", kit)
    monkeypatch.setattr(verify_key, "load_kit", kit)
    assert fetch_text.main([REGISTRY]) == 0
    assert fetch.asked == [REGISTRY]
    story, key = tmp_path / "s.json", tmp_path / "s.key.json"
    story.write_text(json.dumps(STORY), encoding="utf-8")
    key.write_text(json.dumps(key1()), encoding="utf-8")
    verify_key.main(["--bench", str(story), str(key)])
    assert set(fetch.asked) == {REGISTRY, REPORT}
    capsys.readouterr()


def test_that_helper_names_itself_waits_between_requests_and_has_no_way_past_a_login() -> None:
    """The rate limit and the User-Agent are tested where the helper is
    (tests/test_fetch.py). Here: what the tools get is that helper with its defaults."""
    from kit_shim import fetch as helper
    from redflag.kit import load_kit

    polite = load_kit(Path(fetch_text.__file__).resolve().parents[1]).fetch
    assert isinstance(polite, helper.ShimFetch)
    assert helper.FetchLimits().host_interval_s >= 1.0, "a second between two requests to a host"
    assert "automated" in helper.USER_AGENT and "compatible" in helper.USER_AGENT
    sent = {name.lower() for name in helper._HEADERS}
    assert sent == {"user-agent", "accept"}, "no cookie, no credential, no referrer to look human"


def test_the_guide_and_the_authors_instructions_state_the_rule() -> None:
    root = Path(fetch_text.__file__).resolve().parents[1]
    guide = (root / "bench" / "AUTHORING.md").read_text(encoding="utf-8")
    author = (root / ".claude" / "agents" / "bench-author.md").read_text(encoding="utf-8")
    for text in (guide, author):
        assert "paywall" in text and "login" in text
    assert "Fetch politely" in author


# --- search_web ------------------------------------------------------------------------------


class FakeSearch:
    def __init__(self) -> None:
        self.asked: list[str] = []

    def search(self, query: str, *, max_results: int = 10) -> list[Any]:
        from redflag.interfaces import SearchError, SearchResult

        self.asked.append(query)
        if "broken" in query:
            raise SearchError("timeout", "no answer")
        return [SearchResult(REGISTRY, "Acme Sensors accounts", "140 people on average", 1, "2026")]


def test_search_web_prints_the_results_and_notes_what_the_queries_cost(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    import search_web

    search, book = FakeSearch(), tmp_path / "ledger.jsonl"
    code = search_web.main(
        ["acme sensors employees", "acme revenue"],
        search,
        name="serper",
        usd_per_query=0.001,
        ledger_path=book,
    )
    assert code == 0 and search.asked == ["acme sensors employees", "acme revenue"]
    out = capsys.readouterr().out
    assert out.count("query: ") == 2 and f" 1  {REGISTRY}  [2026]" in out
    assert "Acme Sensors accounts" in out and "140 people on average" in out
    (entry,) = [json.loads(line) for line in book.read_text(encoding="utf-8").splitlines()]
    assert entry["purpose"] == "authoring" and entry["cost_usd"] == 0.002
    assert entry["by_provider"] == {"serper": 0.002}
    assert "acme" not in book.read_text(encoding="utf-8"), "the ledger holds no query"


def test_search_web_says_when_a_search_failed_and_charges_only_what_was_answered(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    import search_web

    book = tmp_path / "ledger.jsonl"
    code = search_web.main(
        ["a broken query", "acme"], FakeSearch(), usd_per_query=0.001, ledger_path=book
    )
    assert code == 1 and "error: timeout: no answer" in capsys.readouterr().out
    assert json.loads(book.read_text(encoding="utf-8"))["cost_usd"] == 0.001
    assert search_web.main([], FakeSearch(), ledger_path=book) == 2
    assert search_web.main(["--help"], FakeSearch(), ledger_path=book) == 2
    assert "usage" in capsys.readouterr().err
    assert search_web.main(["acme"], FakeSearch(), ledger_path=tmp_path / "none.jsonl") == 0
    assert not (tmp_path / "none.jsonl").exists(), "a search that cost nothing is not noted"
