"""The stages of the pipeline one by one, with doubles for everything outside the process."""

from __future__ import annotations

import dataclasses
import threading
import time
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from kit_shim.matcher import ShimMatcher
from kit_shim.scorer import ShimScorer
from redflag import evidence
from redflag import research as research_module
from redflag.cache import Cache
from redflag.claims import Claim, Fact, extract_claims, fallback_claims
from redflag.deadline import RunClock
from redflag.decision import Signal, Stance, Weights, estimate_q
from redflag.evidence import EvidenceGate, Page
from redflag.interfaces import MatchResult, SearchError, SearchResult
from redflag.judge import NO_EVIDENCE, ask_judge, context_of, decide
from redflag.models import ModelError, Models, ProviderError
from redflag.output import Judgement
from redflag.pipeline import (
    JUDGED_AT_MOST,
    Tools,
    _in_parallel,
    _judge,
    run_pipeline,
    yardstick_for,
)
from redflag.prompts import load as load_prompt
from redflag.research import (
    MAX_ADDRESSES,
    MAX_CANDIDATES,
    MAX_PAGES,
    RESULTS_PER_QUERY,
    Candidate,
    Engine,
    Research,
    cut_quote,
    fuse,
    has_quantity,
    pick_segments,
    score_segments,
    terms_of,
)
from redflag.runlog import RunLog
from redflag.sources import SourcePolicy
from redflag.story import Sentence, Story
from redflag.target import Description, TargetProfile
from redflag.trace import Trace, read_trace
from tests.doubles import LabelProvider, ListSearch, ManualClock, MapFetch

STORY = Story(
    "s",
    (
        Sentence("S1", "Acme Sensors GmbH leads with heart."),
        Sentence("S2", "The company employs 200 people."),
        Sentence("S3", "Its market grows by 25% a year."),
    ),
    (),
    None,
)
REGISTRY = "https://registry.example/acme"
REPORT = "https://analyst.example/sensors"
PAGES = {
    REGISTRY: (
        "Register of companies\n"
        "In the financial year 2025 Acme Sensors GmbH employed 140 people on average and"
        " reported revenue of 12.4 million euros.\n"
        "Imprint"
    ),
    REPORT: (
        "Market report\n"
        "The European market for industrial sensors grew by 11 percent in 2025, according to"
        " the figures of the trade association."
    ),
}
CLAIMS_ANSWER = {
    "target": {"name": "Acme Sensors GmbH", "aliases": ["Acme"]},
    "claims": [
        {
            "sentence_id": "S1",
            "checkable": False,
            "claim": "Target leads with heart.",
            "queries": [],
        },
        {
            "sentence_id": "S2",
            "checkable": True,
            "claim": "Acme Sensors GmbH employs 200 people.",
            "queries": ["Acme Sensors employees", "Acme Sensors Mitarbeiter"],
        },
        {
            "sentence_id": "S3",
            "checkable": True,
            "claim": "Target's market grows by 25% a year.",
            "queries": ["industrial sensors market growth Europe"],
        },
    ],
}
FOUND = {
    "found": True,
    "first_segment": 2,
    "last_segment": 2,
    "anchor": "140 people",
    "fact": "Acme Sensors employed 140 people on average in 2025",
    "speaker": "source",
}
CONTRADICTS = {
    "same_entity": True,
    "same_metric": True,
    "same_period": True,
    "same_scope": True,
    "source_says": "140 people",
    "stance": "contradicts",
    "mechanism": "numeric",
    "reason": "140 is 70% of 200.",
}
SUPPORTS = {**CONTRADICTS, "stance": "supports", "mechanism": "none", "reason": "The values agree."}
NEITHER = {**CONTRADICTS, "stance": "neither", "mechanism": "none", "reason": "Another topic."}


class Bench:
    """Everything a stage needs, with doubles, in a temporary directory."""

    def __init__(
        self,
        tmp_path: Path,
        answers: dict[str, Any],
        searches: dict[str, Any],
        pages: dict[str, Any] | None = None,
        matcher: Any = None,
        more: dict[str, Any] | None = None,
        standby: dict[str, Any] | None = None,
    ) -> None:
        self.time = ManualClock()
        self.clock = RunClock(780.0, 900.0, monotonic=self.time, wall=self.time)
        self.log = RunLog(path=tmp_path / "run_log.json", run_id="r", story_path=None)
        self.trace = Trace(tmp_path / "trace.jsonl", lambda: 0.0)
        self.provider = LabelProvider(answers)
        self.search = ListSearch(searches)
        #: A second search provider, for a run that asks two.
        self.second = ListSearch(more or standby or {})
        self.fetch = MapFetch(PAGES if pages is None else pages)
        self.models = Models(self.provider, sleep=lambda _s: None)
        self.research = Research(
            search=self.search,
            search_provider="fake-search",
            usd_per_query=0.001,
            more_search=(Engine(self.second, "second-search", 0.005),) if more is not None else (),
            standby_search=(
                (Engine(self.second, "second-search", 0.005),) if standby is not None else ()
            ),
            fetch=self.fetch,
            models=self.models,
            gate=EvidenceGate(matcher or ShimMatcher()),
            policy=SourcePolicy.load(today=lambda: date(2026, 12, 6)),
            clock=self.clock,
            trace=self.trace,
            log=self.log,
        )
        self.tools = Tools(
            self.models,
            self.research,
            self.clock,
            self.trace,
            self.log,
            workers=2,
            points=ShimScorer().points,
        )
        self.tmp_path = tmp_path

    def events(self, kind: str) -> list[dict[str, object]]:
        return [e for e in read_trace(self.tmp_path / "trace.jsonl") if e["kind"] == kind]


TARGET = TargetProfile("Acme Sensors GmbH", ["Acme"])
S2 = Claim("S2", "The company employs 200 people.", "Target employs 200 people.", True,
           ("Acme Sensors employees", "Acme Sensors Mitarbeiter"))  # fmt: skip


# --- Claims ----------------------------------------------------------------------------------


def test_every_sentence_gets_one_claim_and_no_claim_names_the_company(tmp_path: Path) -> None:
    bench = Bench(tmp_path, {"claims": CLAIMS_ANSWER}, {})
    result = extract_claims(STORY, bench.models, timeout_s=30)
    assert [claim.sentence_id for claim in result.claims] == ["S1", "S2", "S3"]
    assert [claim.text for claim in result.claims] == [
        "Target leads with heart.",
        "Target employs 200 people.",  # the model named the company; code replaced the name
        "Target's market grows by 25% a year.",
    ]
    assert [claim.checkable for claim in result.claims] == [False, True, True]
    assert result.claims[1].queries == ("Acme Sensors employees", "Acme Sensors Mitarbeiter")
    assert result.claims[0].queries == ()
    assert result.target.names == ("Acme Sensors GmbH", "Acme")
    (request,) = bench.provider.asked
    assert (request.role, request.label) == ("analyst", "claims")
    assert "S2: The company employs 200 people." in request.user


def test_the_company_named_in_the_story_file_wins_over_what_the_model_reads() -> None:
    story = Story("s", STORY.sentences, (), "Acme Sensors")
    answer = {**CLAIMS_ANSWER, "target": {"name": "Someone Else AG", "aliases": []}}
    result = extract_claims(story, Models(LabelProvider({"claims": answer})), timeout_s=30)
    assert result.target.name == "Acme Sensors"
    assert "Someone Else AG" in result.target.names


def test_a_sentence_the_model_left_out_keeps_its_own_words_and_is_not_researched() -> None:
    answer = {**CLAIMS_ANSWER, "claims": CLAIMS_ANSWER["claims"][2:]}
    result = extract_claims(STORY, Models(LabelProvider({"claims": answer})), timeout_s=30)
    assert [claim.sentence_id for claim in result.claims] == ["S1", "S2", "S3"]
    assert result.claims[0].text == "Target leads with heart."
    assert result.claims[1].text == "The company employs 200 people."
    assert [claim.checkable for claim in result.claims] == [False, False, True]


def test_surplus_and_untidy_answers_are_brought_into_shape() -> None:
    answer = {
        "target": {"name": "Acme", "aliases": []},
        "claims": [
            {
                "sentence_id": "S9",
                "checkable": True,
                "claim": "Not in the story.",
                "queries": ["x"],
            },
            {
                "sentence_id": "S2",
                "checkable": True,
                "claim": "  Acme   employs\n200 people. ",
                "queries": ["", "  staff  of Acme ", "staff of Acme", "a", "b", "c"],
            },
            {"sentence_id": "S3", "checkable": True, "claim": "", "queries": []},
            {"sentence_id": "S1", "checkable": False, "claim": "Mood.", "queries": ["ignored"]},
        ],
    }
    result = extract_claims(STORY, Models(LabelProvider({"claims": answer})), timeout_s=30)
    s1, s2, s3 = result.claims
    assert s2.text == "Target employs 200 people."
    assert s2.queries == ("staff of Acme", "a", "b"), "tidied, without duplicates, at most three"
    assert s1.queries == () and not s1.checkable, "what cannot be checked is not searched for"
    assert s3.text == "Its market grows by 25% a year.", "an empty claim falls back to the sentence"
    assert s3.checkable and s3.queries == ("Its market grows by a year.",)


def test_a_claim_with_a_character_that_cannot_be_written_is_cleaned(tmp_path: Path) -> None:
    """A model can return half a surrogate pair. Left in a claim, it would make every
    later write of the output fail, and the answer would stop growing. Review, 2026-11-26."""
    answer = {
        "target": {"name": "Acme \ud800", "aliases": ["A\udc00 Sensors"]},
        "claims": [
            {"sentence_id": "S2", "checkable": True, "claim": "Target has 200 \ud800 people.",
             "queries": ["Acme staff \udc00"]},
        ],
    }  # fmt: skip
    story = Story("s", STORY.sentences, (), None)
    result = extract_claims(story, Models(LabelProvider({"claims": answer})), timeout_s=30)
    for claim in result.claims:
        claim.text.encode("utf-8")
        for query in claim.queries:
            query.encode("utf-8")
    assert result.claims[1].text.startswith("Target has 200")
    for name in result.target.names:
        name.encode("utf-8")  # the name goes into every later prompt
    assert result.target.name.startswith("Acme")


def made_up_query(claim: str, company: str = "Acme") -> tuple[str, ...]:
    """The queries code makes up for S3 when the model gave the claim but no query."""
    answer = {
        "target": {"name": company, "aliases": []},
        "claims": [{"sentence_id": "S3", "checkable": True, "claim": claim, "queries": []}],
    }
    result = extract_claims(STORY, Models(LabelProvider({"claims": answer})), timeout_s=30)
    return result.claims[2].queries


@pytest.mark.parametrize(
    ("claim", "query"),
    [
        # Brief 6.2: search for the metric, not for the number. The period stays.
        (
            "Target's market grows by 25% a year, to 3.5 billion euros in 2025.",
            "Acme's market grows by a year, to billion euros in 2025.",
        ),
        ("Target employs more than 34,000 people.", "Acme employs more than people."),
        ("Target's revenue was \N{EURO SIGN}2.9bn in 2024, up from $1,200m.",
         "Acme's revenue was in 2024, up from"),
        # A label with a digit in it is no value.
        ("Target's B2B revenue in Q3 was 12.5m euros across the EU27.",
         "Acme's B2B revenue in Q3 was euros across the EU27."),
    ],
)  # fmt: skip
def test_a_query_made_up_from_the_claim_leaves_the_claimed_value_out(
    claim: str, query: str
) -> None:
    """Review, 2026-11-26. A first version dropped every word with a digit in it: years,
    labels such as B2B, and with them part of what the search needs."""
    assert made_up_query(claim) == (query,)


def test_a_company_name_with_a_digit_in_it_survives_in_the_made_up_query() -> None:
    assert made_up_query("Target employs 34,000 people.", "3M Sensors") == (
        "3M Sensors employs people.",
    )


@pytest.mark.parametrize(
    "claim",
    [
        "Target: 25%.",
        "Target 3.5 2.9bn",
        "25%",
        "Target's 34,000 (2025)",
        "2024: 12%",
        "Target \N{EN DASH} 25% / 30%",
        "(Target) 25%",
    ],
)
def test_a_claim_that_is_nothing_but_values_gets_no_query_and_is_not_researched(
    claim: str,
) -> None:
    """Review, 2026-11-26: such a claim led to a search for the empty text."""
    answer = {
        "target": {"name": "Acme", "aliases": []},
        "claims": [{"sentence_id": "S3", "checkable": True, "claim": claim, "queries": []}],
    }
    result = extract_claims(STORY, Models(LabelProvider({"claims": answer})), timeout_s=30)
    assert result.claims[2].queries == ()
    assert result.claims[2].checkable is False


def test_without_a_model_the_sentences_stand_as_claims_and_nothing_is_researched() -> None:
    result = fallback_claims(Story("s", STORY.sentences, (), "Acme Sensors GmbH"))
    assert result.claims[0].text == "Target leads with heart."
    assert not any(claim.checkable for claim in result.claims)
    assert result.target.known
    assert not fallback_claims(STORY).target.known


def test_a_failed_claims_call_is_the_callers_to_handle() -> None:
    with pytest.raises(ModelError):
        extract_claims(STORY, Models(LabelProvider({})), timeout_s=30)


# --- Which segments a reader is shown --------------------------------------------------------


def test_words_worth_looking_for() -> None:
    assert terms_of("Target's market grows by 25% a year", "Marktwachstum der Sensoren 2025") == [
        "market",
        "grows",
        "25",
        "year",
        "marktwachstum",
        "sensoren",
        "2025",
    ]


def long_page() -> Page:
    filler = [
        f"Filler sentence number {n} talks about nothing in particular here." for n in range(200)
    ]
    filler[120] = "The European market for industrial sensors grew by 11 percent in 2025."
    filler[121] = "That figure comes from the trade association."
    return Page.of("https://long.example/", " ".join(filler))


def test_a_short_page_is_shown_whole() -> None:
    page = Page.of(REGISTRY, PAGES[REGISTRY])
    assert pick_segments(page, ["anything"]) == [1, 2, 3]


def test_of_a_long_page_the_matching_segments_and_their_neighbours_are_shown() -> None:
    page = long_page()
    shown = pick_segments(page, terms_of("market for industrial sensors grew"), limit=9)
    assert {120, 121, 122} <= set(shown), "the match (number 121) and both neighbours"
    assert shown == sorted(shown)
    assert len(shown) <= 9


def numbered_page(**lines: str) -> Page:
    """A long page of filler with the given lines at the given places (``n40="..."``)."""
    filler = [
        f"Filler sentence number {n} talks about nothing in particular here." for n in range(300)
    ]
    for place, text in lines.items():
        filler[int(place[1:])] = text
    return Page.of("https://long.example/", " ".join(filler))


def test_for_a_claim_with_a_figure_a_passage_with_a_figure_comes_before_talk_about_the_topic() -> (
    None
):
    """Feature F-086. The deciding fact of a claim about a quantity is a quantity. A
    passage that shares many words with the claim and states none cannot hold it."""
    page = numbered_page(
        n40="Acme Sensors employees talk about people and sensors at Acme in this interview.",
        n200="The company employed 140 people on average in the year 2025.",
    )
    terms = terms_of("Target employs 200 people.", "Acme Sensors employees")
    scores = score_segments(page, terms, quantity=True)
    assert scores[200] > scores[40] > 0, "one shared word and a figure beat five shared words"
    assert pick_segments(page, terms, limit=3, quantity=True) == [200, 201, 202]
    assert pick_segments(page, terms, limit=3) == [40, 41, 42], "for a claim without a figure"


def test_a_year_alone_is_no_quantity_and_a_number_word_is_one() -> None:
    page = numbered_page(
        n40="In 2025 the people of Acme Sensors met employees of other firms.",
        n200="Less than a third of the people work in Austria.",
        n250="Mittlerweile arbeitet weniger als ein Drittel der Mitarbeiter in der Schweiz.",
    )
    terms = terms_of("60 percent of Target's people work in Austria", "Acme Mitarbeiter Schweiz")
    scores = score_segments(page, terms, quantity=True)
    assert scores[200] > scores[40] and scores[250] > scores[40]
    assert has_quantity("It grew by 12.5 % in 2025.") and has_quantity("um die Hälfte gestiegen")
    assert has_quantity("USD 44 billion") and has_quantity("drei Millionen Kunden")
    assert not has_quantity("Founded in 1973 in Landsberg.") and not has_quantity("In 2025, too.")
    assert not has_quantity("Nothing of the kind.")


def test_of_two_passages_with_a_figure_the_one_about_the_company_comes_first() -> None:
    """Feature F-086: the metric and the entity above the topic."""
    page = numbered_page(
        n40="Beta Controls employed 900 people on average in the year 2025.",
        n200="Acme Sensors employed 140 people on average in the year 2025.",
    )
    terms = terms_of("Target employs 200 people.", "Acme Sensors employees")
    scores = score_segments(page, terms, quantity=True)
    assert scores[200] > scores[40] > 0
    assert pick_segments(page, terms, limit=3, quantity=True) == [200, 201, 202]


def test_without_any_match_the_start_of_the_page_is_shown() -> None:
    assert pick_segments(long_page(), ["zebra"], limit=5) == [1, 2, 3, 4, 5]


# --- Research --------------------------------------------------------------------------------


def test_the_reader_points_and_code_cuts_the_quote(tmp_path: Path) -> None:
    bench = Bench(tmp_path, {"passage:S2:1": FOUND}, {"Acme Sensors employees": [REGISTRY]})
    (candidate,) = bench.research.candidates(S2, TARGET)
    assert candidate.evidence.url == REGISTRY
    assert candidate.evidence.quote in PAGES[REGISTRY]
    assert "employed 140 people" in candidate.evidence.quote
    assert (candidate.speaker, candidate.anchor) == ("source", "140 people")
    assert candidate.fact == "Acme Sensors employed 140 people on average in 2025"
    reader = bench.provider.asked[0]
    assert reader.role == "reader"
    assert "[2] In the financial year 2025 Acme Sensors GmbH employed 140 people" in reader.user
    assert bench.log.to_dict()["counts"] == {
        "model_calls": 0,  # model calls are recorded by the session, not by the stage
        "searches": 2,
        "pages_fetched": 1,
        "pages_cited": 0,
    }
    assert bench.log.cost_usd() == pytest.approx(0.002)


def test_the_targets_own_pages_are_skipped_and_remembered(tmp_path: Path) -> None:
    own = "https://www.acme-sensors.com/about"
    bench = Bench(tmp_path, {"passage:S2:1": FOUND}, {"Acme Sensors employees": [own, REGISTRY]})
    target = TargetProfile("Acme Sensors GmbH")
    (candidate,) = bench.research.candidates(S2, target)
    assert candidate.evidence.url == REGISTRY
    assert own not in bench.fetch.fetched
    assert target.own_domains() == ["www.acme-sensors.com"]
    assert bench.events("skipped")[0]["url"] == own


def test_a_page_that_redirects_to_the_targets_own_site_is_not_cited(tmp_path: Path) -> None:
    """Found by review on 2026-11-26: a short link or an old address can lead to the
    Target's own pages. What counts is where the text came from (invariant I5)."""
    short = "https://short.example/r/abc"
    answers = {"passage:S2:1": FOUND, "passage:S2:2": FOUND}
    bench = Bench(
        tmp_path,
        answers,
        {"Acme Sensors employees": [short, REGISTRY]},
        {**PAGES, short: PAGES[REGISTRY]},
    )
    bench.fetch.redirects[short] = "https://www.acme-sensors.com/about"
    target = TargetProfile("Acme Sensors GmbH")
    (candidate,) = bench.research.candidates(S2, target)
    assert candidate.evidence.url == REGISTRY
    assert bench.provider.labels() == ["passage:S2:2"], "no reader sees the Target's own page"
    assert target.own_domains() == ["www.acme-sensors.com"]
    (skipped,) = bench.events("skipped")
    assert skipped["url"] == short and "redirects" in str(skipped["reason"])


# The source policy at work (brief 6.4, features F-059 and F-060).


def test_a_job_portal_and_the_targets_profile_are_never_fetched(tmp_path: Path) -> None:
    jobs = "https://www.stepstone.de/stellenangebote--Ingenieur-Sensorik--123.html"
    profile = "https://de.linkedin.com/company/acme-sensors"
    bench = Bench(
        tmp_path,
        {"passage:S2:1": FOUND},
        {"Acme Sensors employees": [jobs, profile, REGISTRY]},
        {**PAGES, jobs: PAGES[REGISTRY], profile: PAGES[REGISTRY]},
    )
    (candidate,) = bench.research.candidates(S2, TARGET)
    assert candidate.evidence.url == REGISTRY
    assert bench.fetch.fetched == [REGISTRY]
    skipped = {str(event["url"]): event for event in bench.events("skipped")}
    assert skipped[jobs]["rule"] == "job_ads" and skipped[profile]["rule"] == "social_profile"
    assert "win applicants" in str(skipped[jobs]["reason"]), "the rationale of the rule"


RELEASE = (
    "Daily News\n"
    "Press release\n"
    "In the financial year 2025 Acme Sensors GmbH employed 140 people on average and reported"
    " revenue of 12.4 million euros.\n"
    "About Acme Sensors GmbH\n"
    "Acme Sensors GmbH is a leading maker of industrial sensors.\n"
)


def test_a_press_release_of_the_target_is_fetched_and_then_left_alone(tmp_path: Path) -> None:
    """Wherever it is printed. No reader is asked about it, and no quote is cut from it."""
    carried = "https://daily.example/business/sensors"
    answers = {"passage:S2:1": FOUND, "passage:S2:2": FOUND}
    bench = Bench(
        tmp_path,
        answers,
        {"Acme Sensors employees": [carried, REGISTRY]},
        {**PAGES, carried: RELEASE},
    )
    (candidate,) = bench.research.candidates(S2, TARGET)
    assert candidate.evidence.url == REGISTRY
    assert bench.provider.labels() == ["passage:S2:2"]
    (skipped,) = bench.events("skipped")
    assert (skipped["url"], skipped["rule"]) == (carried, "press_release")


def test_a_page_published_after_the_cutoff_is_not_read(tmp_path: Path) -> None:
    """Feature F-060: a fixture page that is dated after the cutoff."""
    late = "https://daily.example/business/late"
    answers = {"passage:S2:1": FOUND, "passage:S2:2": FOUND}
    bench = Bench(
        tmp_path,
        answers,
        {"Acme Sensors employees": [late, REGISTRY]},
        {**PAGES, late: "Daily News\nPublished: 2 December 2026\n" + PAGES[REGISTRY]},
    )
    (candidate,) = bench.research.candidates(S2, TARGET)
    assert candidate.evidence.url == REGISTRY
    assert bench.provider.labels() == ["passage:S2:2"]
    (skipped,) = bench.events("skipped")
    assert (skipped["url"], skipped["rule"]) == (late, "after_cutoff")
    assert "2026-12-02" in str(skipped["reason"])


def test_the_date_a_search_engine_shows_also_counts(tmp_path: Path) -> None:
    bench = Bench(tmp_path, {"passage:S2:1": FOUND}, {})

    def dated(query: str, *, max_results: int = 10) -> list[SearchResult]:
        return [SearchResult(REGISTRY, "Register", "", 1, date="vor 3 Tagen")]

    bench.search.search = dated  # type: ignore[method-assign]
    assert bench.research.candidates(S2, TARGET) == []
    assert [event["rule"] for event in bench.events("skipped")] == ["after_cutoff"]


@pytest.mark.parametrize(
    ("said", "speaker", "expected"),
    [
        ("the register says", "source", "source"),
        ("according to the company", "source", "reported"),
        ("according to the company", "unclear", "unclear"),
        ("according to the company", "reported", "reported"),
        ("the register says", "reported", "reported"),
        ("Acme Sensors said", "source", "reported"),
    ],
)
def test_a_passage_that_reports_the_targets_words_cannot_support(
    tmp_path: Path, said: str, speaker: str, expected: str
) -> None:
    """The reader's word and the signals of the policy: the more cautious of the two."""
    text = (
        "Register\n"
        f"In the financial year 2025 the firm employed 140 people on average, {said}, and"
        " reported revenue of 12.4 million euros.\n"
    )
    bench, (candidate,) = read(tmp_path, text, {**FOUND, "speaker": speaker})
    assert candidate.speaker == expected
    (gate,) = bench.events("gate")
    assert gate["speaker"] == expected
    assert ("policy" in gate) == (speaker == "source" and expected == "reported")


def test_a_candidate_knows_when_its_page_was_published(tmp_path: Path) -> None:
    text = "Register\nPublished: 12 February 2026\n" + PAGES[REGISTRY].split("\n")[1] + "\n"
    answer = {**FOUND, "first_segment": 3, "last_segment": 3}
    _bench, (candidate,) = read(tmp_path, text, answer)
    assert candidate.published == "2026-02-12"
    (tmp_path / "undated").mkdir()
    _bench, (undated,) = read(tmp_path / "undated", PAGES[REGISTRY], FOUND)
    assert undated.published is None


def test_a_page_that_is_paid_content_cannot_support(tmp_path: Path) -> None:
    text = "Daily News\nSponsored Content\n" + PAGES[REGISTRY].split("\n")[1] + "\n"
    answer = {**FOUND, "first_segment": 3, "last_segment": 3}
    bench, (candidate,) = read(tmp_path, text, answer)
    assert candidate.speaker == "reported"
    (gate,) = bench.events("gate")
    assert "sponsored content" in str(gate["policy"])


def test_a_passage_that_is_the_targets_own_text_is_no_candidate(tmp_path: Path) -> None:
    """Brief 6.4: a press release is never cited, wherever it is hosted. In this milestone
    the reader's word decides that; the source policy of D2 replaces it. Review, 2026-11-26."""
    wire = "https://wire.example/releases/acme-results"
    answers = {"passage:S2:1": {**FOUND, "speaker": "own"}, "passage:S2:2": FOUND}
    bench = Bench(
        tmp_path,
        answers,
        {"Acme Sensors employees": [wire, REGISTRY]},
        {**PAGES, wire: PAGES[REGISTRY]},
    )
    (candidate,) = bench.research.candidates(S2, TARGET)
    assert candidate.evidence.url == REGISTRY
    (skipped,) = bench.events("skipped")
    assert skipped["url"] == wire and "own text" in str(skipped["reason"])
    assert [gate["url"] for gate in bench.events("gate")] == [REGISTRY], "no quote is cut from it"


NEWS = "https://daily.example/acme"
NEWS_TEXT = (
    "Daily News\n"
    "We employed 140 people on average in 2025, the chief executive of Acme Sensors GmbH said.\n"
    "The register of companies has the same figure: the firm employed 140 people on average.\n"
)


def test_a_page_whose_first_passage_is_the_companys_own_words_gets_a_second_look(
    tmp_path: Path,
) -> None:
    """A news page quotes the company's chief and states the same figure in its own
    voice a line further on. The reader points at the quotation first. In the baseline
    of D3 the page was lost for that; now the reader looks once more, without the
    passage it pointed at."""
    answers = {
        "passage:S2:1": {**FOUND, "speaker": "own"},
        "passage:S2:1:again": {**FOUND, "first_segment": 3, "last_segment": 3},
    }
    bench = Bench(tmp_path, answers, {"Acme Sensors employees": [NEWS]}, {NEWS: NEWS_TEXT})
    (candidate,) = bench.research.candidates(S2, TARGET)
    assert candidate.evidence.quote.startswith("The register of companies has the same figure")
    assert candidate.speaker == "source"
    first, second = bench.provider.asked
    assert "[2] We employed 140 people" in first.user and "[3] The register" in first.user
    assert "[2] " not in second.user and "[3] The register" in second.user
    assert bench.events("skipped") == []
    assert [event["url"] for event in bench.events("gate")] == [NEWS]


def test_a_page_that_has_nothing_but_the_companys_own_words_is_skipped_after_the_second_look(
    tmp_path: Path,
) -> None:
    for again in ({**FOUND, "speaker": "own", "first_segment": 3, "last_segment": 3},
                  {**FOUND, "found": False}):  # fmt: skip
        answers = {"passage:S2:1": {**FOUND, "speaker": "own"}, "passage:S2:1:again": again}
        bench = Bench(tmp_path, answers, {"Acme Sensors employees": [NEWS]}, {NEWS: NEWS_TEXT})
        assert bench.research.candidates(S2, TARGET) == []
        assert bench.provider.labels() == ["passage:S2:1", "passage:S2:1:again"], (
            "two looks, no third"
        )
        (skipped,) = bench.events("skipped")
        assert "own text" in str(skipped["reason"])
        assert bench.events("gate") == []
        (tmp_path / "trace.jsonl").unlink()


FILED = "https://www.sec.gov/Archives/edgar/data/1234567/000119312526000001/d1.htm"
FILED_TEXT = (
    "ANNUAL REPORT\n"
    "We employed 140 people on average in the financial year 2025.\n"
    "Our registered office is in Munich.\n"
)


def test_what_the_company_filed_with_a_register_is_a_candidate_that_can_only_contradict(
    tmp_path: Path,
) -> None:
    """The reader is right that a filing is the company's own text. On the page of a
    register it is cited all the same: as what the company states, never as support."""
    answers = {"passage:S2:1": {**FOUND, "speaker": "own"}}
    bench = Bench(tmp_path, answers, {"Acme Sensors employees": [FILED]}, {FILED: FILED_TEXT})
    (candidate,) = bench.research.candidates(S2, TARGET)
    assert candidate.speaker == "reported"
    assert candidate.evidence.quote.startswith("We employed 140 people")
    assert bench.provider.labels() == ["passage:S2:1"], "no second look: nothing was refused"
    assert bench.events("skipped") == []
    (gate,) = bench.events("gate")
    assert gate["speaker"] == "reported" and "register" in str(gate["policy"])
    # The reader's own word stays in the trace.
    assert [event["speaker"] for event in bench.events("passage")] == ["own"]


def test_on_a_register_page_a_passage_in_the_pages_own_voice_cannot_support_either(
    tmp_path: Path,
) -> None:
    bench = Bench(tmp_path, {"passage:S2:1": FOUND}, {"Acme Sensors employees": [FILED]},
                  {FILED: FILED_TEXT})  # fmt: skip
    (candidate,) = bench.research.candidates(S2, TARGET)
    assert candidate.speaker == "reported"


@pytest.mark.parametrize(("first", "last", "looks"), [(2, 5000, 2), (9000, 9001, 1), (-7, 0, 1)])
def test_segment_numbers_far_outside_the_page_cost_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, first: int, last: int, looks: int
) -> None:
    """Found by the review of D4. A page is untrusted, and so is the answer of a reader
    that read it: numbers like these, with the passage called the company's own, built a
    set as large as the numbers said, in the memory of the run."""
    left_out: list[int] = []
    real = research_module.pick_segments

    def watched(page: Page, terms: Any, **how: Any) -> list[int]:
        left_out.append(len(how.get("without", ())))
        return real(page, terms, **how)

    monkeypatch.setattr(research_module, "pick_segments", watched)
    own = {**FOUND, "speaker": "own", "first_segment": first, "last_segment": last}
    bench = Bench(
        tmp_path, {"passage:S2:1": own}, {"Acme Sensors employees": [NEWS]}, {NEWS: NEWS_TEXT}
    )
    assert bench.research.candidates(S2, TARGET) == []
    assert max(left_out) <= len(Page.of(NEWS, NEWS_TEXT).segments), "never more than the page has"
    assert len(dict.fromkeys(bench.provider.labels())) == looks
    (skipped,) = bench.events("skipped")
    assert "own text" in str(skipped["reason"])


def test_a_passage_that_runs_over_what_was_left_out_is_no_candidate(tmp_path: Path) -> None:
    """Found by the review of D4. On the second look the company's own words are not
    shown. A reader that points from the line before them to the line after them would
    bring them back into the quote."""
    answers = {
        "passage:S2:1": {**FOUND, "speaker": "own"},
        "passage:S2:1:again": {**FOUND, "first_segment": 1, "last_segment": 3},
    }
    bench = Bench(tmp_path, answers, {"Acme Sensors employees": [NEWS]}, {NEWS: NEWS_TEXT})
    assert bench.research.candidates(S2, TARGET) == []
    (gate,) = bench.events("gate")
    assert gate["admitted"] is False and "not shown" in str(gate["reason"])


def test_a_passage_over_segments_that_a_long_page_did_not_show_is_no_candidate(
    tmp_path: Path,
) -> None:
    """The same for a long page, of which a reader sees the best segments only: both ends
    of what it names were shown, and what lies between was not."""
    lines = [
        f"Filler sentence number {n} talks about nothing in particular here." for n in range(300)
    ]
    lines[40] = "Acme Sensors employees are counted once a year."
    lines[200] = "Acme Sensors employed 140 people on average in the year 2025."
    long = "https://long.example/acme"
    answers = {"passage:S2:1": {**FOUND, "first_segment": 41, "last_segment": 201}}
    bench = Bench(tmp_path, answers, {"Acme Sensors employees": [long]}, {long: " ".join(lines)})
    assert "[41] " in bench_user(bench, S2) and "[201] " in bench_user(bench, S2)
    (gate,) = bench.events("gate")
    assert gate["admitted"] is False and "not shown" in str(gate["reason"])


def bench_user(bench: Bench, claim: Claim) -> str:
    """What the reader was shown for ``claim``, asking for it once."""
    if not bench.provider.asked:
        assert bench.research.candidates(claim, TARGET) == []
    return bench.provider.asked[0].user


def test_the_trace_keeps_the_passage_that_was_cut(tmp_path: Path) -> None:
    """Brief 6.1: the path from claim to quote must be showable. Review, 2026-11-26."""
    bench = Bench(tmp_path, {"passage:S2:1": FOUND}, {"Acme Sensors employees": [REGISTRY]})
    (candidate,) = bench.research.candidates(S2, TARGET)
    (admitted,) = bench.events("gate")
    assert admitted["admitted"] is True
    assert admitted["quote"] == candidate.evidence.quote


def test_a_segment_number_written_as_a_decimal_is_still_a_number(tmp_path: Path) -> None:
    """JSON has one kind of number: a model may answer 2.0 for segment 2."""
    answer = {**FOUND, "first_segment": 2.0, "last_segment": 2.0}
    bench = Bench(tmp_path, {"passage:S2:1": answer}, {"Acme Sensors employees": [REGISTRY]})
    (candidate,) = bench.research.candidates(S2, TARGET)
    assert "employed 140 people" in candidate.evidence.quote


# The deciding fact has to be in the quote (brief 6.3, features F-054 and F-178).

FACTS = "https://facts.example/acme"
FACT_BOX = (
    "Acme Sensors GmbH\n"
    "Legal form GmbH\n"
    "Founded 2015\n"
    "Seat Munich, Germany\n"
    "Staff 140 (2025)\n"
    "Revenue 12.4 million euros\n"
)
PROSE = (
    "Acme Sensors GmbH is a maker of industrial sensors with its seat in Munich. It was"
    " founded in 2015 by two engineers who had worked for a maker of machine tools. In the"
    " financial year 2025 the company had a staff of 140 on average, as its filed accounts"
    " show. It sells its sensors to machine builders in eleven countries of Europe.\n"
)


def read(tmp_path: Path, page: str, answer: dict[str, Any]) -> tuple[Bench, list[Candidate]]:
    bench = Bench(
        tmp_path, {"passage:S2:1": answer}, {"Acme Sensors employees": [FACTS]}, {FACTS: page}
    )
    return bench, bench.research.candidates(S2, TARGET)


def test_the_quote_the_reader_pointed_at_is_used_when_it_states_the_fact(tmp_path: Path) -> None:
    answer = {**FOUND, "first_segment": 9, "last_segment": 9, "anchor": "140"}
    bench, (candidate,) = read(tmp_path, FACT_BOX + PROSE, answer)
    assert candidate.evidence.quote == (
        "In the financial year 2025 the company had a staff of 140 on average, as its filed"
        " accounts show."
    )
    (gate,) = bench.events("gate")
    assert gate["cut"] == "the segments the reader pointed at"


def test_a_quote_that_would_lack_the_fact_is_cut_around_it(tmp_path: Path) -> None:
    """The reader points one sentence too early. Twelve words are found before the figure,
    so that the old rule would have quoted a passage without it."""
    answer = {**FOUND, "first_segment": 8, "last_segment": 8, "anchor": "a staff of 140"}
    bench, (candidate,) = read(tmp_path, FACT_BOX + PROSE, answer)
    assert "a staff of 140" in candidate.evidence.quote
    assert candidate.evidence.quote.startswith("In the financial year 2025")
    (gate,) = bench.events("gate")
    assert gate["admitted"] is True and gate["cut"] == "around the deciding fact"


def test_a_figure_in_a_fact_box_is_quoted_from_the_running_text(tmp_path: Path) -> None:
    """Feature F-178. The first live runs lost two red flags to a line of three words."""
    answer = {**FOUND, "first_segment": 5, "last_segment": 5, "anchor": "140"}
    _bench, (candidate,) = read(tmp_path, FACT_BOX + PROSE, answer)
    assert candidate.evidence.quote.startswith("In the financial year 2025 the company had")
    assert "\n" not in candidate.evidence.quote
    assert candidate.evidence.quote in FACT_BOX + PROSE


def test_a_figure_that_stands_only_in_a_fact_box_has_no_quote_by_default(tmp_path: Path) -> None:
    """Brief 6.3 keeps a quote inside one paragraph (question Q-020)."""
    answer = {**FOUND, "first_segment": 5, "last_segment": 5, "anchor": "140"}
    page = FACT_BOX + "Acme Sensors GmbH is a maker of industrial sensors with its seat in Munich."
    bench, candidates = read(tmp_path, page, answer)
    assert candidates == []
    (gate,) = bench.events("gate")
    assert gate["admitted"] is False and "too short for a quote" in str(gate["reason"])


def test_with_quotes_over_rows_a_figure_in_a_fact_box_is_quoted_with_its_rows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(evidence, "QUOTE_OVER_ROWS", True)
    answer = {**FOUND, "first_segment": 5, "last_segment": 5, "anchor": "140"}
    page = FACT_BOX + "Acme Sensors GmbH is a maker of industrial sensors with its seat in Munich."
    _bench, (candidate,) = read(tmp_path, page, answer)
    assert "Staff 140 (2025)" in candidate.evidence.quote.split("\n")
    assert candidate.evidence.quote in page, "letter for letter, line breaks included"
    assert 12 <= len(candidate.evidence.quote.split()) <= 45


def test_the_figure_is_found_in_whatever_format_the_reader_wrote_it(tmp_path: Path) -> None:
    page = (
        "Register\nIm Jahr 2025 erzielte die Acme Sensors GmbH einen Umsatz von 1.430,5 Mio. Euro."
    )
    answer = {**FOUND, "anchor": "1,430.5"}
    _bench, (candidate,) = read(tmp_path, page, answer)
    assert "1.430,5 Mio. Euro" in candidate.evidence.quote


@pytest.mark.parametrize(
    ("anchor", "kind"),
    [("150 people", "number"), ("Beta Sensors", "name"), ("registered users", "defining term")],
)
def test_a_quote_that_would_lack_the_deciding_fact_is_not_given(anchor: str, kind: str) -> None:
    """Feature F-054: a quote without the deciding number, name or term is rejected. The
    segments the reader pointed at would give a quote of 20 words. It does not state the
    fact, the page states it nowhere, so there is none."""
    page = Page.of(REGISTRY, PAGES[REGISTRY])
    pointed = page.quote(2, 2)
    assert pointed is not None and len(pointed.split()) == 20 and anchor not in pointed
    quote, why = cut_quote(page, 2, 2, anchor, ())
    assert quote is None, kind
    assert why == "the deciding fact is not on the page as the reader wrote it"


def test_a_quote_is_given_as_the_reader_pointed_when_it_states_the_fact() -> None:
    page = Page.of(REGISTRY, PAGES[REGISTRY])
    for anchor in ("140 people", "Acme Sensors GmbH", "revenue"):
        quote, how = cut_quote(page, 2, 2, anchor, ())
        assert quote == page.quote(2, 2) and how == "the segments the reader pointed at"


def test_the_passage_event_keeps_the_fact_the_reader_named(tmp_path: Path) -> None:
    bench, _candidates = read(tmp_path, FACT_BOX + PROSE, {**FOUND, "anchor": " 140 "})
    (passage,) = bench.events("passage")
    assert passage["anchor"] == "140"


def test_a_page_that_cannot_be_read_is_passed_over(tmp_path: Path) -> None:
    gone = "https://gone.example/404"
    bench = Bench(tmp_path, {"passage:S2:2": FOUND}, {"Acme Sensors employees": [gone, REGISTRY]})
    (candidate,) = bench.research.candidates(S2, TARGET)
    assert candidate.evidence.url == REGISTRY
    assert bench.provider.labels() == ["passage:S2:2"], "no reader is asked about an empty page"


@pytest.mark.parametrize(
    ("answer", "reason"),
    [
        ({**FOUND, "found": False}, None),
        ({**FOUND, "first_segment": 7, "last_segment": 7}, "not shown"),
        ({**FOUND, "first_segment": 1, "last_segment": 1, "anchor": "Register"}, "too short"),
        ({**FOUND, "first_segment": 0, "last_segment": 0}, "not shown"),
        ({**FOUND, "anchor": "150 people"}, "not on the page"),
        ({**FOUND, "anchor": "  "}, "no deciding fact"),
        ({**FOUND, "anchor": "the"}, "no deciding fact"),
        ({**FOUND, "anchor": "in the and of"}, "no deciding fact"),
        ({**FOUND, "anchor": "..."}, "no deciding fact"),
        (ProviderError("overloaded", "529"), None),
        ({"found": True}, None),
        ({key: value for key, value in FOUND.items() if key != "anchor"}, None),
    ],
)
def test_a_reader_answer_that_leads_to_no_valid_quote_gives_no_candidate(
    tmp_path: Path, answer: Any, reason: str | None
) -> None:
    bench = Bench(tmp_path, {"passage:S2:1": answer}, {"Acme Sensors employees": [REGISTRY]})
    assert bench.research.candidates(S2, TARGET) == []
    if reason:
        (refusal,) = bench.events("gate")
        assert refusal["admitted"] is False and reason in str(refusal["reason"])


def test_a_quote_the_matcher_refuses_is_dropped(tmp_path: Path) -> None:
    class Refusing:
        def match(self, quote: str, page_text: str) -> MatchResult:
            return MatchResult(False, "refused for the test")

    bench = Bench(
        tmp_path,
        {"passage:S2:1": FOUND},
        {"Acme Sensors employees": [REGISTRY]},
        matcher=Refusing(),
    )
    assert bench.research.candidates(S2, TARGET) == []
    (refusal,) = bench.events("gate")
    assert refusal["admitted"] is False and refusal["reason"] == "refused for the test"


def test_every_query_is_used_and_no_more_addresses_are_tried_than_the_limit(tmp_path: Path) -> None:
    """Milestone D4: the walking skeleton used two queries and tried four addresses. A
    page that states the deciding fact was listed and never read for one key item in
    five (the ceiling analysis of D4, docs/DECISIONS.md)."""
    urls = [f"https://site{n}.example/" for n in range(30)]
    pages = dict.fromkeys(urls, PAGES[REGISTRY])
    claim = Claim("S2", S2.sentence, S2.text, True, ("q1", "q2", "q3"))
    bench = Bench(tmp_path, {}, {"q1": urls[:10], "q2": urls[10:20], "q3": urls[20:]}, pages)
    assert bench.research.candidates(claim, TARGET) == []
    assert bench.search.queries == ["q1", "q2", "q3"]
    assert bench.search.asked_for == [RESULTS_PER_QUERY] * 3
    # The best result of every query comes before the second-best of any.
    best_first = [urls[10 * query + rank] for rank in range(10) for query in range(3)]
    assert bench.fetch.fetched == best_first[:MAX_PAGES], "no reader answered: every page was read"
    assert MAX_PAGES <= MAX_ADDRESSES


def test_a_page_that_several_queries_found_is_read_before_one_that_a_single_query_found(
    tmp_path: Path,
) -> None:
    a, b, c, d, e, f, g, shared = (f"https://site{n}.example/" for n in range(8))
    pages = dict.fromkeys((a, b, c, d, e, f, g, shared), PAGES[REGISTRY])
    claim = Claim("S2", S2.sentence, S2.text, True, ("q1", "q2", "q3"))
    # The page is the fourth, the second and the third result: the first of none.
    searches = {
        "q1": [a, b, c, shared],
        "q2": [d, shared + "?utm_source=x", e],
        "q3": [f, g, shared],
    }
    bench = Bench(tmp_path, {}, searches, pages)
    bench.research.candidates(claim, TARGET)
    assert bench.fetch.fetched == [shared, a, d, f, b, g, c, e]
    # A page keeps the number of its place in the listing, whenever it is read: the
    # label of a reader call says which page it was, also in a recording.
    numbers = [label.rsplit(":", 1)[1] for label in dict.fromkeys(bench.provider.labels())]
    assert numbers == ["4", "1", "5", "7", "2", "8", "3", "6"]


def test_a_page_that_one_query_lists_twice_counts_at_its_better_place(tmp_path: Path) -> None:
    x, y, z = (f"https://site{n}.example/" for n in range(3))
    claim = Claim("S2", S2.sentence, S2.text, True, ("q1", "q2"))
    searches = {"q1": [x, y, x + "?utm_source=again"], "q2": [z]}
    bench = Bench(tmp_path, {}, searches, dict.fromkeys((x, y, z), PAGES[REGISTRY]))
    bench.research.candidates(claim, TARGET)
    assert bench.fetch.fetched == [x, z, y]


def test_the_reader_of_a_long_page_is_shown_its_figures_for_a_claim_about_a_figure(
    tmp_path: Path,
) -> None:
    """Feature F-086, where it is used: more passages talk about the topic than a reader
    is shown, and the one with the figure shares a single word with the claim."""
    lines = [
        "Acme Sensors employees talk about people and sensors at Acme in this interview."
    ] * 150
    lines[120] = "They employed 140 people on average in the year 2025."
    long = "https://long.example/acme"
    answers = {"passage:S2:1": {**FOUND, "found": False}}
    bench = Bench(tmp_path, answers, {"Acme Sensors employees": [long]}, {long: " ".join(lines)})
    assert bench.research.candidates(S2, TARGET) == []
    (asked,) = bench.provider.asked
    assert "[121] They employed 140 people" in asked.user
    assert asked.user.count("\n[") < 150, "the page is not shown whole"


def test_results_are_merged_by_their_ranks() -> None:
    assert fuse([]) == []
    assert fuse([{"a": 1, "b": 2}]) == ["a", "b"]
    assert fuse([{"a": 1, "b": 2}, {"c": 1, "d": 2}]) == ["a", "c", "b", "d"]
    # The second result of two lists counts as much as the first of one: the order of
    # listing decides. With a third list behind it, it comes first.
    assert fuse([{"a": 1, "x": 2}, {"b": 1, "x": 2}]) == ["a", "x", "b"]
    assert fuse([{"a": 1, "x": 2}, {"b": 1, "x": 2}, {"c": 1, "x": 9}]) == ["x", "a", "b", "c"]
    # Far down in two lists is not the best of one.
    assert fuse([{"a": 1, "x": 9}, {"b": 1, "x": 9}]) == ["a", "b", "x"]
    # A place that a refused result held stays empty: nothing moves up.
    assert fuse([{"late": 5}, {"early": 4}]) == ["early", "late"]


def test_a_page_that_cannot_be_read_does_not_use_up_a_place(tmp_path: Path) -> None:
    """Of four addresses the skeleton tried, a dead link and a refused page took two."""
    urls = [f"https://site{n}.example/" for n in range(MAX_ADDRESSES + 4)]
    pages: dict[str, Any] = dict.fromkeys(urls, PAGES[REGISTRY])
    del pages[urls[0]], pages[urls[2]]  # two dead links
    pages[urls[1]] = (
        "Stellenangebote bei Acme Sensors\nWir suchen Verstärkung (m/w/d) für unser Team.\n" * 3
    )
    answers = {f"passage:S2:{n}": FOUND for n in range(1, len(urls) + 1)}
    bench = Bench(tmp_path, answers, {"Acme Sensors employees": urls}, pages)
    found = bench.research.candidates(S2, TARGET)
    assert len(found) == MAX_CANDIDATES
    read = [event["url"] for event in bench.events("passage")]
    assert read[:3] == [urls[3], urls[4], urls[5]], "the places went to pages that could be read"
    assert bench.fetch.fetched[:3] == urls[:3]


def test_no_more_addresses_are_tried_than_the_limit_whatever_they_give(tmp_path: Path) -> None:
    urls = [f"https://site{n}.example/" for n in range(MAX_ADDRESSES + 10)]
    bench = Bench(tmp_path, {}, {"Acme Sensors employees": urls}, {})
    assert bench.research.candidates(S2, TARGET) == []
    assert bench.fetch.fetched == urls[:MAX_ADDRESSES], "all of them dead: the sentence gives up"


def test_one_page_under_two_addresses_is_read_once(tmp_path: Path) -> None:
    """Feature F-084. The first address a search gave is the one that is fetched and cited."""
    assert REGISTRY == "https://registry.example/acme"
    listed = [
        REGISTRY + "?utm_source=newsletter",
        "https://REGISTRY.example/acme/#staff",
        REGISTRY,
    ]
    pages = dict.fromkeys(listed, PAGES[REGISTRY])
    bench = Bench(tmp_path, {"passage:S2:1": FOUND}, {"Acme Sensors employees": listed}, pages)
    (candidate,) = bench.research.candidates(S2, TARGET)
    assert bench.fetch.fetched == [listed[0]]
    assert candidate.evidence.url == listed[0]


def test_research_stops_when_enough_candidates_are_found(tmp_path: Path) -> None:
    urls = [f"https://site{n}.example/" for n in range(MAX_CANDIDATES + 3)]
    answers = {f"passage:S2:{n}": FOUND for n in range(1, len(urls) + 1)}
    bench = Bench(
        tmp_path, answers, {"Acme Sensors employees": urls}, dict.fromkeys(urls, PAGES[REGISTRY])
    )
    assert len(bench.research.candidates(S2, TARGET)) == MAX_CANDIDATES
    assert bench.fetch.fetched == urls[:MAX_CANDIDATES]


def test_no_query_starts_after_the_research_time(tmp_path: Path) -> None:
    bench = Bench(tmp_path, {"passage:S2:1": FOUND}, {"Acme Sensors employees": [REGISTRY]})
    bench.time.advance(780.0)
    assert bench.research.candidates(S2, TARGET) == []
    assert bench.search.queries == []


def test_no_page_is_fetched_after_the_research_time(tmp_path: Path) -> None:
    class SlowSearch(ListSearch):
        def search(self, query: str, *, max_results: int = 10) -> Any:
            bench.time.advance(400.0)  # two queries: the research time is over after them
            return super().search(query, max_results=max_results)

    bench = Bench(tmp_path, {"passage:S2:1": FOUND}, {})
    slow = SlowSearch({"Acme Sensors employees": [REGISTRY]})
    bench.research._engines = (Engine(slow, "fake-search", 0.001),)
    assert bench.research.candidates(S2, TARGET) == []
    assert bench.fetch.fetched == []


def test_a_search_that_fails_is_tried_once_more_if_that_may_help(tmp_path: Path) -> None:
    flaky = [SearchError("rate_limit", "429", retryable=True), SearchError("auth", "403")]
    bench = Bench(
        tmp_path, {}, {"Acme Sensors employees": list(flaky), "Acme Sensors Mitarbeiter": []}
    )
    sleeps: list[float] = []
    original = time.sleep
    time.sleep = sleeps.append  # type: ignore[assignment]
    try:
        assert bench.research.search("Acme Sensors employees", "S2") == []
    finally:
        time.sleep = original
    assert bench.search.queries == ["Acme Sensors employees"] * 2
    calls = bench.log.to_dict()["calls"]
    assert isinstance(calls, list)
    assert [call["status"] for call in calls] == ["rate_limit", "auth"]
    assert bench.log.cost_usd() == 0.0, "a search that failed is not paid for"


def test_a_search_that_is_told_to_slow_down_waits_longer_and_asks_a_third_time(
    tmp_path: Path,
) -> None:
    """Found in the first fresh run of D4: four stories ran side by side, sixteen of
    their searches were refused for their rate, and two were refused again a second
    later, so two sentences were researched with a query less."""
    limited = SearchError("rate_limit", "429", retryable=True)
    sleeps: list[float] = []
    original = time.sleep
    time.sleep = sleeps.append  # type: ignore[assignment]
    try:
        bench = Bench(tmp_path, {}, {"q": [limited, limited, REGISTRY], "never": [limited] * 9})
        (result,) = bench.research.search("q", "S2")
        assert result.url == REGISTRY
        assert sleeps == [1.0, 3.0], "the second pause is longer"
        assert bench.research.search("never", "S2") == []
    finally:
        time.sleep = original
    assert bench.search.queries == ["q"] * 3 + ["never"] * 3, "three times, and then no more"
    calls = bench.log.to_dict()["calls"]
    assert isinstance(calls, list)
    assert [call["status"] for call in calls[:3]] == ["rate_limit", "rate_limit", "ok"]
    assert bench.log.cost_usd() == pytest.approx(0.001), "only the answer is paid for"


def test_a_search_the_service_answered_is_counted_even_if_the_answer_is_no_use(
    tmp_path: Path,
) -> None:
    """Found by review on 2026-11-26: the ledger is to hold what is charged."""
    answered = SearchError("malformed", "no result list", retryable=True, charged=True)
    bench = Bench(tmp_path, {}, {"Acme Sensors employees": [answered, answered]})
    original = time.sleep
    time.sleep = lambda _seconds: None  # type: ignore[assignment]
    try:
        assert bench.research.search("Acme Sensors employees", "S2") == []
    finally:
        time.sleep = original
    assert bench.log.cost_usd() == pytest.approx(0.002), "two queries were answered"


def test_without_a_search_provider_there_are_no_results(tmp_path: Path) -> None:
    bench = Bench(tmp_path, {}, {})
    bench.research._engines = ()
    assert bench.research.candidates(S2, TARGET) == []
    assert bench.events("search")[0]["status"] == "no search provider"


def test_a_page_is_fetched_once_however_many_sentences_want_it(tmp_path: Path) -> None:
    bench = Bench(tmp_path, {}, {})
    threads = [
        threading.Thread(target=bench.research.fetch, args=(REGISTRY, f"S{n}")) for n in range(8)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert bench.fetch.fetched == [REGISTRY]
    assert len(bench.events("fetch")) == 8
    counts = bench.log.to_dict()["counts"]
    assert isinstance(counts, dict) and counts["pages_fetched"] == 1


# --- Judgement -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("answer", "speaker", "judgement", "mechanism"),
    [
        (CONTRADICTS, "source", Judgement.CONTRADICTED, "numeric"),
        # What repeats the Target's statement can contradict a claim ...
        (CONTRADICTS, "reported", Judgement.CONTRADICTED, "numeric"),
        (CONTRADICTS, "unclear", Judgement.CONTRADICTED, "numeric"),
        # ... but the Target's own text (a release, its site, a job ad) is no evidence at all.
        (CONTRADICTS, "own", Judgement.NOT_VERIFIABLE, "none"),
        (SUPPORTS, "own", Judgement.NOT_VERIFIABLE, "none"),
        # A numeric contradiction needs the same definition in every respect (brief 6.5).
        ({**CONTRADICTS, "same_metric": False}, "source", Judgement.NOT_VERIFIABLE, "none"),
        ({**CONTRADICTS, "same_period": False}, "source", Judgement.NOT_VERIFIABLE, "none"),
        ({**CONTRADICTS, "same_scope": False}, "source", Judgement.NOT_VERIFIABLE, "none"),
        # A definitional one is about the metric being another.
        ({**CONTRADICTS, "same_metric": False, "mechanism": "definitional"}, "source",
         Judgement.CONTRADICTED, "definitional"),
        ({**CONTRADICTS, "same_period": False, "mechanism": "definitional"}, "reported",
         Judgement.CONTRADICTED, "definitional"),
        # A superlative one needs the same market and the same measure.
        ({**CONTRADICTS, "mechanism": "superlative"}, "source",
         Judgement.CONTRADICTED, "superlative"),
        ({**CONTRADICTS, "same_period": False, "mechanism": "superlative"}, "source",
         Judgement.CONTRADICTED, "superlative"),
        ({**CONTRADICTS, "same_scope": False, "mechanism": "superlative"}, "source",
         Judgement.NOT_VERIFIABLE, "none"),
        ({**CONTRADICTS, "same_metric": False, "mechanism": "superlative"}, "source",
         Judgement.NOT_VERIFIABLE, "none"),
        ({**CONTRADICTS, "mechanism": "none"}, "source", Judgement.NOT_VERIFIABLE, "none"),
        ({**CONTRADICTS, "same_entity": False}, "source", Judgement.NOT_VERIFIABLE, "none"),
        ({**CONTRADICTS, "same_entity": False, "mechanism": "definitional"}, "source",
         Judgement.NOT_VERIFIABLE, "none"),
        (SUPPORTS, "source", Judgement.SUPPORTED, "none"),
        (SUPPORTS, "reported", Judgement.NOT_VERIFIABLE, "none"),
        (SUPPORTS, "unclear", Judgement.NOT_VERIFIABLE, "none"),
        (SUPPORTS, "something else", Judgement.NOT_VERIFIABLE, "none"),
        ({**SUPPORTS, "same_entity": False}, "source", Judgement.NOT_VERIFIABLE, "none"),
        ({**SUPPORTS, "same_metric": False}, "source", Judgement.NOT_VERIFIABLE, "none"),
        ({**SUPPORTS, "same_period": False}, "source", Judgement.NOT_VERIFIABLE, "none"),
        ({**SUPPORTS, "same_scope": False}, "source", Judgement.NOT_VERIFIABLE, "none"),
        (NEITHER, "source", Judgement.NOT_VERIFIABLE, "none"),
    ],
)  # fmt: skip
def test_what_the_judges_answers_amount_to(
    answer: dict[str, object], speaker: str, judgement: Judgement, mechanism: str
) -> None:
    verdict = decide(answer, speaker)
    assert (verdict.judgement, verdict.mechanism) == (judgement, mechanism)
    assert verdict.reason


def test_without_evidence_there_is_no_judgement_and_no_model_is_asked(tmp_path: Path) -> None:
    """Brief 6.1 and 7.5: a judgement that exists without evidence comes from model memory."""
    bench = Bench(tmp_path, {"judge:S2:1": CONTRADICTS}, {})
    verdict, candidate = _judge(S2, TARGET, [], bench.tools)
    assert verdict is NO_EVIDENCE
    assert verdict.judgement is Judgement.NOT_VERIFIABLE
    assert candidate is None
    assert bench.provider.labels() == []


def test_the_judge_reads_the_quote_in_its_paragraph() -> None:
    text = "Heading\nBefore the quote. THE QUOTE ITSELF. After the quote.\nAnother paragraph."
    assert context_of(text, "THE QUOTE ITSELF.") == ("Before the quote.", "After the quote.")
    assert context_of(text, "Heading") == ("", "")
    assert context_of(text, "not on the page") == ("", "")


def test_every_model_call_of_the_pipeline_limits_one_exchange_to_less_than_the_call(
    tmp_path: Path,
) -> None:
    """A request that hangs has to leave time for another try (first live run, 2026-11-26)."""
    answers = {"claims": CLAIMS_ANSWER, "passage:S2:1": FOUND, "judge:S2:1": CONTRADICTS}
    bench = Bench(tmp_path, answers, {"Acme Sensors employees": [REGISTRY]})
    run_pipeline(STORY, bench.tools, Board())
    asked = {request.label.split(":")[0]: request for request in bench.provider.asked}
    assert set(asked) == {"claims", "passage", "judge"}
    for label, request in asked.items():
        assert request.attempt_timeout_s is not None, label
        assert request.attempt_timeout_s * 2 <= request.timeout_s, f"{label}: no room for a retry"
    assert asked["passage"].attempt_timeout_s <= 20.0, "the reader answers in seconds"


def test_what_a_model_is_sent_comes_from_the_prompt_files_alone(tmp_path: Path) -> None:
    """Brief 8 and feature F-158: no prompt text is assembled outside the prompt files.
    Found when the fixes of the review were reviewed: where a story names no company, and
    where a quote has nothing before or after it in its paragraph, code filled the gap
    with words of its own."""
    asked = LabelProvider({"claims": CLAIMS_ANSWER, "judge:S2:1": CONTRADICTS})
    models = Models(asked)
    extract_claims(Story("s", STORY.sentences, (), None), models, timeout_s=30)
    claims_message = asked.asked[0].user
    assert "Company named in the metadata: \n" in claims_message
    assert "none given" not in claims_message

    whole_paragraph = "Acme Sensors GmbH employed 140 people on average in the year 2025."
    ask_judge(
        S2,
        TARGET,
        url=REGISTRY,
        quote=whole_paragraph,
        page_text=f"Register\n{whole_paragraph}\nImprint",
        speaker="source",
        models=models,
        label="judge:S2:1",
        timeout_s=30,
    )
    judge_message = asked.asked[1].user
    assert f"<passage>\n\n>>> {whole_paragraph}\n\n</passage>" in judge_message
    assert "nothing before" not in judge_message and "nothing after" not in judge_message
    for prompt, name in ((load_prompt("claims"), "metadata"), (load_prompt("judge"), "blank")):
        assert name in prompt.system, "the instructions say what an empty place means"


# --- The pipeline ----------------------------------------------------------------------------


class Board:
    """Collects what the pipeline publishes."""

    def __init__(self) -> None:
        self.claims: dict[str, str] = {}
        self.entries: dict[str, tuple[Judgement, Candidate | None]] = {}
        self._lock = threading.Lock()

    def set_claims(self, claims: Any) -> None:
        self.claims = dict(claims)

    def publish(
        self,
        sentence_id: str,
        judgement: Judgement,
        candidate: Candidate | None,
        basis: object = None,
    ) -> None:
        with self._lock:
            self.entries[sentence_id] = (judgement, candidate)


PROFILE_ANSWER: dict[str, Any] = {
    "legal_entity": "Acme Sensors GmbH",
    "country": "DE",
    "languages": ["de", "en"],
    "sector": "industrial sensors",
    "competitors": ["Beta Sensorik"],
    "leads": [
        {
            "sentence_id": "S2",
            "kind": "quantity",
            "metric": "number of employees",
            "metric_local": "Mitarbeiterzahl",
            "own": True,
            "rivals": [],
        },
        {
            "sentence_id": "S3",
            "kind": "quantity",
            "metric": "industrial sensors market growth",
            "metric_local": "Marktwachstum Industriesensoren",
            "own": False,
            "rivals": [],
        },
    ],
}
#: What the second round asks for each sentence with that profile.
SECOND = {
    "S2": [
        "Acme Sensors GmbH Mitarbeiterzahl",
        "Acme Sensors GmbH number of employees",
        "Acme Sensors GmbH Jahresabschluss Bundesanzeiger",
    ],
    "S3": ["Marktwachstum Industriesensoren", "industrial sensors market growth"],
}
FULL = {
    "claims": CLAIMS_ANSWER,
    "profile": PROFILE_ANSWER,
    "passage:S2:1": FOUND,
    "judge:S2:1": CONTRADICTS,
    "passage:S3:1": {**FOUND, "anchor": "11 percent", "fact": "the market grew by 11 percent"},
    "judge:S3:1": {**CONTRADICTS, "reason": "11% is below 80% of 25%."},
}
SEARCHES = {
    "Acme Sensors employees": [REGISTRY],
    "Acme Sensors Mitarbeiter": [REGISTRY],
    "industrial sensors market growth Europe": [REPORT],
}


def test_a_story_goes_from_sentences_to_judged_entries(tmp_path: Path) -> None:
    bench = Bench(tmp_path, FULL, SEARCHES)
    board = Board()
    run_pipeline(STORY, bench.tools, board)
    assert board.claims == {
        "S1": "Target leads with heart.",
        "S2": "Target employs 200 people.",
        "S3": "Target's market grows by 25% a year.",
    }
    assert {sid: judgement for sid, (judgement, _c) in board.entries.items()} == {
        "S2": Judgement.CONTRADICTED,
        "S3": Judgement.CONTRADICTED,
    }
    assert "11 percent" in board.entries["S3"][1].evidence.quote  # type: ignore[union-attr]
    kinds = {event["kind"] for event in read_trace(tmp_path / "trace.jsonl")}
    assert {"target", "claim", "query", "search", "fetch", "passage", "gate"} <= kinds
    assert {"judgement", "decision"} <= kinds
    stages = bench.log.to_dict()["stages"]
    assert isinstance(stages, list)
    assert [stage["name"] for stage in stages] == ["claims", "research", "judgement"]


def test_a_sentence_that_is_not_checkable_costs_no_search_and_no_call(tmp_path: Path) -> None:
    bench = Bench(tmp_path, FULL, SEARCHES)
    run_pipeline(STORY, bench.tools, Board())
    assert not any("S1" in label for label in bench.provider.labels())
    assert not [event for event in bench.events("query") if event["sentence"] == "S1"]


def test_the_second_candidate_is_judged_when_the_first_settles_nothing(tmp_path: Path) -> None:
    other = "https://other.example/page"
    answers = {
        **FULL,
        "passage:S2:1": FOUND,
        "passage:S2:2": FOUND,
        "judge:S2:1": NEITHER,
        "judge:S2:2": CONTRADICTS,
    }
    both = [other, REGISTRY]
    searches = {**SEARCHES, "Acme Sensors employees": both, "Acme Sensors Mitarbeiter": both}
    bench = Bench(tmp_path, answers, searches, {**PAGES, other: PAGES[REGISTRY]})
    board = Board()
    run_pipeline(STORY, bench.tools, board)
    judgement, candidate = board.entries["S2"]
    assert judgement is Judgement.CONTRADICTED
    assert candidate is not None and candidate.evidence.url == REGISTRY


def test_no_more_candidates_are_judged_than_the_limit(tmp_path: Path) -> None:
    """The reader is cheap and the judge is not: of the candidates that research finds
    (up to six since milestone D4), the judge sees the first five (three until
    experiment E-12, decision D-076)."""
    urls = [f"https://site{n}.example/" for n in range(6)]
    answers = {
        **FULL,
        **{f"passage:S2:{n}": FOUND for n in range(1, 7)},
        **{f"judge:S2:{n}": NEITHER for n in range(1, 7)},
    }
    searches = {**SEARCHES, "Acme Sensors employees": urls}
    bench = Bench(tmp_path, answers, searches, {**PAGES, **dict.fromkeys(urls, PAGES[REGISTRY])})
    board = Board()
    run_pipeline(STORY, bench.tools, board)
    assert "S2" not in board.entries
    judged = [label for label in bench.provider.labels() if label.startswith("judge:S2:")]
    assert judged == [f"judge:S2:{n}" for n in range(1, JUDGED_AT_MOST + 1)]
    assert JUDGED_AT_MOST == 5
    assert len([e for e in bench.events("gate") if e["sentence"] == "S2"]) == 6


def test_a_sentence_with_nothing_decisive_is_not_published_as_judged(tmp_path: Path) -> None:
    bench = Bench(tmp_path, {**FULL, "judge:S2:1": NEITHER}, SEARCHES)
    board = Board()
    run_pipeline(STORY, bench.tools, board)
    assert "S2" not in board.entries
    assert board.entries["S3"][0] is Judgement.CONTRADICTED
    (decision,) = [event for event in bench.events("decision") if event["sentence"] == "S2"]
    assert decision["judgement"] == "not_verifiable"


def test_a_sentence_that_blows_up_leaves_the_others_intact(tmp_path: Path) -> None:
    pages = {**PAGES, REGISTRY: RuntimeError("the fetch helper fell over")}
    bench = Bench(tmp_path, FULL, SEARCHES, pages)
    board = Board()
    run_pipeline(STORY, bench.tools, board)
    assert set(board.entries) == {"S3"}
    assert any("S2 stays not_verifiable" in warning for warning in bench.log.warnings())


def test_a_judge_that_fails_leaves_the_sentence_open(tmp_path: Path) -> None:
    bench = Bench(tmp_path, {**FULL, "judge:S2:1": ProviderError("overloaded", "529")}, SEARCHES)
    board = Board()
    run_pipeline(STORY, bench.tools, board)
    assert set(board.entries) == {"S3"}


def test_the_targets_own_sites_are_found_first_and_left_out_of_every_search(tmp_path: Path) -> None:
    """Milestone D4, stage S2. In the baseline four of ten search results were pages of
    the company itself, which are never cited: they took the places of pages that are."""
    own = [
        "https://www.acme-sensors.com/",
        "https://investors.acme-sensors.com/reports",
        "https://acme-sensors.de/karriere",
    ]
    out = " -site:acme-sensors.com -site:acme-sensors.de"
    searches = {
        "Acme Sensors GmbH": [own[0], REGISTRY],
        "Acme Sensors GmbH investor relations": [own[1], own[2]],
        **{query + out: urls for query, urls in SEARCHES.items()},
    }
    bench = Bench(tmp_path, FULL, searches)
    board = Board()
    run_pipeline(STORY, bench.tools, board)
    assert bench.search.queries[:2] == ["Acme Sensors GmbH", "Acme Sensors GmbH investor relations"]
    assert sorted(bench.search.queries[2:]) == sorted(query + out for query in SEARCHES)
    assert board.entries["S2"][0] is Judgement.CONTRADICTED
    (settled,) = [event for event in bench.events("target") if "excluded" in event]
    assert settled["excluded"] == ["acme-sensors.com", "acme-sensors.de"]
    asked = {event["query"] for event in bench.events("query")}
    assert asked == {query + out for query in SEARCHES}, "the trace has the query as it was sent"
    assert own[0] not in bench.fetch.fetched


def test_a_company_whose_own_sites_no_search_shows_is_searched_for_as_before(
    tmp_path: Path,
) -> None:
    bench = Bench(tmp_path, FULL, SEARCHES)
    board = Board()
    run_pipeline(STORY, bench.tools, board)
    assert bench.search.queries[:2] == ["Acme Sensors GmbH", "Acme Sensors GmbH investor relations"]
    assert sorted(bench.search.queries[2:]) == sorted(SEARCHES)
    assert set(board.entries) == {"S2", "S3"}


# --- Two rounds (features F-083 and F-090) ----------------------------------------------------

LATER = "https://later.example/market"
FOUND_11 = {**FOUND, "anchor": "11 percent", "fact": "the market grew by 11 percent"}


def twice(bench: Bench, **changes: Any) -> Tools:
    """The tools of ``bench`` for a run with a second research round."""
    return dataclasses.replace(bench.tools, rounds=2, **changes)


def test_one_round_is_what_a_run_does_unless_it_is_told_otherwise(tmp_path: Path) -> None:
    """Experiment E-06: on dev the second round settled three more key items for one
    point in all and found no deciding passage that the first had not. So it is built
    and off, and the call that describes the company, which only it needs, is not made."""
    bench = Bench(tmp_path, {**FULL, "judge:S3:1": NEITHER}, SEARCHES)
    assert bench.tools.rounds == 1
    board = Board()
    run_pipeline(STORY, bench.tools, board)
    assert set(board.entries) == {"S2"}
    assert "profile" not in bench.provider.labels()
    assert not any(query in bench.search.queries for query in (*SECOND["S2"], *SECOND["S3"]))
    assert bench.events("gap") == []
    # What the searches tell of the company is still noted.
    (profile,) = bench.events("profile")
    assert profile["legal_entity"] == "" and profile["own_domains"] == []
    assert profile["kinds"] == {}


def test_the_second_round_is_only_for_what_the_first_left_open(tmp_path: Path) -> None:
    """Feature F-083. S2 is settled by its first page. For S3 the judge finds nothing in
    the first round, so the typed queries are asked, and a page they find settles it."""
    answers = {
        **FULL,
        "judge:S3:1": NEITHER,
        "passage:S3:2.1": FOUND_11,
        "judge:S3:2.1": {**CONTRADICTS, "reason": "11% is below 80% of 25%."},
    }
    searches = {**SEARCHES, "Marktwachstum Industriesensoren": [REPORT, LATER]}
    bench = Bench(tmp_path, answers, searches, {**PAGES, LATER: PAGES[REPORT]})
    board = Board()
    run_pipeline(STORY, twice(bench), board)
    asked = bench.search.queries
    assert [query for query in SECOND["S3"] if query in asked] == SECOND["S3"]
    assert not any(query in asked for query in SECOND["S2"]), (
        "S2 was settled: nothing more is asked"
    )
    judgement, candidate = board.entries["S3"]
    assert judgement is Judgement.CONTRADICTED
    assert candidate is not None and candidate.evidence.url == LATER
    assert bench.fetch.fetched.count(REPORT) == 1, "a page of the first round is not read again"
    described = next(request for request in bench.provider.asked if request.label == "profile")
    assert described.attempt_timeout_s is not None
    assert described.attempt_timeout_s * 2 <= described.timeout_s, "room for another try"
    stages = bench.log.to_dict()["stages"]
    assert isinstance(stages, list)
    assert [stage["name"] for stage in stages] == ["claims", "profile", "research", "judgement"]
    (gap,) = bench.events("gap")
    assert gap["open"] == ["S3"] and gap["second_round"] == ["S3"]
    rounds = [event.get("round", 1) for event in bench.events("query") if event["sentence"] == "S3"]
    assert rounds == [1, 2, 2]
    decisions = [
        event["judgement"] for event in bench.events("decision") if event["sentence"] == "S3"
    ]
    assert decisions == ["not_verifiable", "contradicted"], "the trace keeps both"


def test_a_sentence_that_no_round_settles_stays_not_verifiable(tmp_path: Path) -> None:
    bench = Bench(tmp_path, {**FULL, "judge:S3:1": NEITHER}, SEARCHES)
    board = Board()
    run_pipeline(STORY, twice(bench), board)
    assert set(board.entries) == {"S2"}
    assert [query for query in SECOND["S3"] if query in bench.search.queries] == SECOND["S3"]
    decisions = [event for event in bench.events("decision") if event["sentence"] == "S3"]
    assert [decision["judgement"] for decision in decisions] == ["not_verifiable"] * 2


def test_every_sentence_gets_its_first_round_before_any_gets_a_second(tmp_path: Path) -> None:
    """Feature F-090, and the third principle of brief 6.1: breadth before depth."""
    answers = {**FULL, "judge:S2:1": NEITHER, "judge:S3:1": NEITHER}
    bench = Bench(tmp_path, answers, SEARCHES)
    run_pipeline(STORY, twice(bench), Board())
    asked = bench.search.queries
    first = [asked.index(query) for query in SEARCHES]
    second = [asked.index(query) for query in (*SECOND["S2"], *SECOND["S3"])]
    assert max(first) < min(second)
    judged = [label for label in bench.provider.labels() if label.startswith("judge")]
    assert sorted(judged) == ["judge:S2:1", "judge:S3:1"], "the second round found no page"


def test_what_time_is_left_goes_to_the_bold_claims_first(tmp_path: Path) -> None:
    """Feature F-090. A rank is bolder than a figure, a figure bolder than anything
    else: with one worker the order of the second round shows."""
    leads = [
        {**PROFILE_ANSWER["leads"][0], "kind": "other"},
        {**PROFILE_ANSWER["leads"][1], "kind": "superlative", "rivals": ["Beta Sensorik"]},
    ]
    answers = {
        **FULL,
        "profile": {**PROFILE_ANSWER, "leads": leads},
        "judge:S2:1": NEITHER,
        "judge:S3:1": NEITHER,
    }
    bench = Bench(tmp_path, answers, SEARCHES)
    run_pipeline(STORY, twice(bench, workers=1), Board())
    asked = bench.search.queries
    rival = "Beta Sensorik industrial sensors market growth"
    assert asked.index(rival) < asked.index("Acme Sensors GmbH Mitarbeiterzahl")
    (gap,) = bench.events("gap")
    assert gap["second_round"] == ["S3", "S2"]


@pytest.mark.parametrize(
    ("first", "second", "order"),
    [
        ("quantity", "superlative", ["S3", "S2"]),
        ("other", "quantity", ["S3", "S2"]),
        ("superlative", "quantity", ["S2", "S3"]),
        ("quantity", "quantity", ["S2", "S3"]),
    ],
)
def test_the_order_of_the_second_round_by_the_kind_of_claim(
    tmp_path: Path, first: str, second: str, order: list[str]
) -> None:
    leads = [
        {**PROFILE_ANSWER["leads"][0], "kind": first, "rivals": ["Beta Sensorik"]},
        {**PROFILE_ANSWER["leads"][1], "kind": second, "rivals": ["Beta Sensorik"]},
    ]
    answers = {
        **FULL,
        "profile": {**PROFILE_ANSWER, "leads": leads},
        "judge:S2:1": NEITHER,
        "judge:S3:1": NEITHER,
    }
    bench = Bench(tmp_path, answers, SEARCHES)
    run_pipeline(STORY, twice(bench, workers=1), Board())
    (gap,) = bench.events("gap")
    assert gap["second_round"] == order


def test_a_run_that_is_short_of_time_starts_no_second_round(tmp_path: Path) -> None:
    """Feature F-090, with a clock that the test moves: the last judgement of the first
    round ends after the time for research."""
    bench = Bench(tmp_path, {}, SEARCHES)

    def late(_request: Any) -> dict[str, Any]:
        bench.time.advance(800.0)
        return NEITHER

    bench.provider.answers.update({**FULL, "judge:S2:1": NEITHER, "judge:S3:1": late})
    run_pipeline(STORY, twice(bench, workers=1), Board())
    assert not any(query in bench.search.queries for query in (*SECOND["S2"], *SECOND["S3"]))
    assert not bench.clock.may_start_research()
    out_of_time = [e for e in bench.events("decision") if e.get("reason") == "out of time"]
    assert [event["sentence"] for event in out_of_time] == ["S2", "S3"]


def test_without_a_profile_the_run_keeps_its_first_round(tmp_path: Path) -> None:
    """The profile is one call to a model. When it fails, nothing else does."""
    answers = {key: value for key, value in FULL.items() if key != "profile"}
    bench = Bench(tmp_path, {**answers, "judge:S3:1": NEITHER}, SEARCHES)
    board = Board()
    run_pipeline(STORY, twice(bench), board)
    assert set(board.entries) == {"S2"}
    assert "profile" in bench.provider.labels(), "it was asked for"
    assert set(bench.search.queries) == {
        *SEARCHES,
        "Acme Sensors GmbH",
        "Acme Sensors GmbH investor relations",
    }
    assert any("could not be described" in warning for warning in bench.log.warnings())
    assert bench.events("gap") == []


def test_the_profile_of_a_run_is_in_its_trace(tmp_path: Path) -> None:
    searches = {**SEARCHES, "Acme Sensors GmbH": ["https://www.acme-sensors.com/"]}
    bench = Bench(tmp_path, FULL, searches)
    imprint = "Acme Sensors GmbH, Amtsgericht Musterstadt HRB 123456"
    bench.search.snippets["https://www.acme-sensors.com/"] = imprint
    run_pipeline(STORY, twice(bench), Board())
    (profile,) = bench.events("profile")
    assert profile["legal_entity"] == "Acme Sensors GmbH" and profile["country"] == "DE"
    assert profile["languages"] == ["de", "en"] and profile["competitors"] == ["Beta Sensorik"]
    assert profile["sector"] == "industrial sensors"
    assert profile["identifiers"] == {"Handelsregister": "HRB 123456"}
    assert profile["own_domains"] == ["acme-sensors.com"]
    assert profile["kinds"] == {"S2": "quantity", "S3": "quantity"}


def test_in_a_research_only_run_the_second_round_is_for_sentences_without_a_candidate(
    tmp_path: Path,
) -> None:
    answers = {**FULL, "passage:S3:1": {**FOUND, "found": False}}
    bench = Bench(tmp_path, answers, SEARCHES)
    run_pipeline(STORY, twice(bench, judge=False), Board())
    asked = bench.search.queries
    assert [query for query in SECOND["S3"] if query in asked] == SECOND["S3"]
    assert not any(query in asked for query in SECOND["S2"])
    assert not any(label.startswith("judge") for label in bench.provider.labels())


def test_a_company_that_was_described_is_looked_up_in_the_register_of_its_country(
    tmp_path: Path,
) -> None:
    """Feature F-081. The number stands in a result of the search; the register's own
    page need not be read for it."""
    register = "https://register.example/acme-sensors-gmbh"
    described = TargetProfile("Acme Sensors GmbH", ["Acme"])
    described.describe(Description(legal_entity="Acme Sensors GmbH", country="DE"))
    bench = Bench(tmp_path, {}, {"Acme Sensors GmbH Handelsregister HRB": [register]})
    bench.search.snippets[register] = (
        "Acme Sensors GmbH, Musterstadt, Amtsgericht Musterstadt HRB 123456"
    )
    bench.research.profile(described)
    assert bench.search.queries == [
        "Acme Sensors GmbH",
        "Acme Sensors GmbH investor relations",
        "Acme Sensors GmbH Handelsregister HRB",
    ]
    assert described.identifiers == {"Handelsregister": "HRB 123456"}
    # A company of which no country is known is searched for as before.
    plain = Bench(tmp_path / "plain", {}, {})
    plain.research.profile(TargetProfile("Acme Sensors GmbH"))
    assert plain.search.queries == ["Acme Sensors GmbH", "Acme Sensors GmbH investor relations"]


# --- Two search providers (experiment E-01) ---------------------------------------------------


def test_the_lists_of_a_second_search_provider_are_merged_with_those_of_the_first(
    tmp_path: Path,
) -> None:
    a, b, c, d = (f"https://site{n}.example/" for n in range(4))
    pages = dict.fromkeys((a, b, c, d), PAGES[REGISTRY])
    claim = Claim("S2", S2.sentence, S2.text, True, ("q1",))
    bench = Bench(tmp_path, {}, {"q1": [a, b]}, pages, more={"q1": [c, b + "?utm_source=x", d]})
    bench.research.candidates(claim, TARGET)
    assert bench.search.queries == ["q1"] and bench.second.queries == ["q1"]
    # The second result of both providers counts as much as the first of one, and was
    # listed before the other provider's first: each provider's results are a list of
    # their own, and what both found is found twice.
    assert bench.fetch.fetched == [a, b, c, d]
    other = Bench(tmp_path / "other", {}, {"q1": [a, b]}, pages, more={"q1": [c, d]})
    other.research.candidates(claim, TARGET)
    assert other.fetch.fetched == [a, c, b, d], "the best of each, then the rest by their ranks"
    numbers = [label.rsplit(":", 1)[1] for label in dict.fromkeys(other.provider.labels())]
    assert numbers == ["1", "3", "2", "4"], "numbered as listed: the first provider's first"
    logged = bench.log.to_dict()["calls"]
    assert isinstance(logged, list)
    calls = [call for call in logged if call["kind"] == "search"]
    assert [(call["provider"], call["cost_usd"]) for call in calls] == [
        ("fake-search", 0.001),
        ("second-search", 0.005),
    ]
    assert [event["provider"] for event in bench.events("search")] == [
        "fake-search",
        "second-search",
    ]


def test_a_second_provider_that_fails_takes_nothing_from_the_first(tmp_path: Path) -> None:
    failing = SearchError("auth", "the key is not valid")
    refused = {"Acme Sensors employees": [failing], "Acme Sensors Mitarbeiter": [failing]}
    bench = Bench(
        tmp_path, {"passage:S2:1": FOUND}, {"Acme Sensors employees": [REGISTRY]}, more=refused
    )
    (candidate,) = bench.research.candidates(S2, TARGET)
    assert candidate.evidence.url == REGISTRY
    statuses = [(event["provider"], event["status"]) for event in bench.events("search")]
    assert ("second-search", "auth") in statuses and ("fake-search", "ok") in statuses


def test_a_search_provider_that_is_out_of_credit_is_replaced_by_the_one_that_stands_by(
    tmp_path: Path,
) -> None:
    """Found on 2026-11-30: the provider answered "Not enough credits", the run went on
    with the searches it had and said nothing. A provider whose key is set and that is
    not asked takes over, for the same query and for the rest of the run."""
    broke = SearchError("billing", "Not enough credits")
    refused = {"Acme Sensors employees": [broke], "Acme Sensors Mitarbeiter": [broke]}
    bench = Bench(
        tmp_path, {"passage:S2:1": FOUND}, refused, standby={"Acme Sensors employees": [REGISTRY]}
    )
    (candidate,) = bench.research.candidates(S2, TARGET)
    assert candidate.evidence.url == REGISTRY
    assert bench.search.queries == ["Acme Sensors employees"], "asked once and never again"
    assert bench.second.queries == ["Acme Sensors employees", "Acme Sensors Mitarbeiter"]
    logged = bench.log.to_dict()
    calls = [call for call in logged["calls"] if call["kind"] == "search"]
    assert [(c["provider"], c["status"], c["cost_usd"]) for c in calls] == [
        ("fake-search", "billing", 0.0),
        ("second-search", "ok", 0.005),
        ("second-search", "ok", 0.005),
    ]
    assert calls[0]["replaced_by"] == "second-search" and "replaced_by" not in calls[1]
    (warning,) = [w for w in logged["warnings"] if "SEARCH PROVIDER REPLACED" in w]
    assert "fake-search" in warning and "second-search" in warning and "Not enough" in warning
    assert [e["successor"] for e in bench.events("failover")] == ["second-search"]
    # The evaluation does not call such a run "no measurement": it did its work.
    from redflag.evaluate import refusals

    assert refusals(logged) == {}


@pytest.mark.parametrize("kind", ["billing", "auth"])
def test_without_a_provider_that_stands_by_a_refusal_stays_a_refusal(
    tmp_path: Path, kind: str
) -> None:
    broke = SearchError(kind, "refused")
    bench = Bench(tmp_path, {}, {"Acme Sensors employees": [broke]})
    assert bench.research.candidates(S2, TARGET) == []
    from redflag.evaluate import refusals

    logged = bench.log.to_dict()
    assert refusals(logged) == {kind: 1}
    assert not any("REPLACED" in w for w in logged["warnings"])


def test_a_provider_is_not_replaced_for_a_failure_that_may_pass(tmp_path: Path) -> None:
    slow = SearchError("rate_limit", "slow down", retryable=True)
    bench = Bench(
        tmp_path,
        {},
        {"Acme Sensors employees": [slow]},
        standby={"Acme Sensors employees": ["https://other.example/"]},
    )
    bench.research.candidates(S2, TARGET)
    assert bench.second.queries == [], "the provider that stands by is not asked"
    assert bench.search.queries.count("Acme Sensors employees") == 2


def test_the_companys_own_sites_are_looked_for_with_the_first_provider_only(
    tmp_path: Path,
) -> None:
    """So that a run with two providers asks the first one exactly what a run with one
    asks it: the experiment adds lists and changes none."""
    bench = Bench(tmp_path, {}, {}, more={})
    bench.research.profile(TargetProfile("Acme Sensors GmbH"))
    assert bench.search.queries == ["Acme Sensors GmbH", "Acme Sensors GmbH investor relations"]
    assert bench.second.queries == []


def test_a_run_with_one_search_provider_names_it_in_no_search_event(tmp_path: Path) -> None:
    bench = Bench(tmp_path, {}, {"Acme Sensors employees": [REGISTRY]})
    bench.research.search("Acme Sensors employees", "S2")
    (event,) = bench.events("search")
    assert "provider" not in event, "the trace of a run with one provider reads as before"


def test_a_sentence_is_never_searched_for_with_the_value_it_claims(tmp_path: Path) -> None:
    """Feature F-082, where the queries are asked: also a caller that plans nothing."""
    claim = Claim("S2", S2.sentence, S2.text, True, ("Acme Sensors 200 employees",))
    bench = Bench(tmp_path, {}, {})
    bench.research.candidates(claim, TARGET)
    assert bench.search.queries == ["Acme Sensors employees"]


def test_a_later_round_reads_no_page_of_an_earlier_one_and_says_which_round_it_is(
    tmp_path: Path,
) -> None:
    searches = {"Acme Sensors employees": [REGISTRY], "another way to ask": [REGISTRY, LATER]}
    answers = {"passage:S2:1": FOUND, "passage:S2:2.1": FOUND}
    bench = Bench(tmp_path, answers, searches, {**PAGES, LATER: PAGES[REGISTRY]})
    (first,) = bench.research.candidates(S2, TARGET)
    (second,) = bench.research.candidates(S2, TARGET, ("another way to ask",), round_no=2)
    assert (first.evidence.url, second.evidence.url) == (REGISTRY, LATER)
    assert bench.fetch.fetched == [REGISTRY, LATER]
    assert bench.provider.labels() == ["passage:S2:1", "passage:S2:2.1"]
    assert [event.get("round") for event in bench.events("query")] == [None, None, 2]


def test_without_claims_the_story_stands_as_it_is(tmp_path: Path) -> None:
    bench = Bench(tmp_path, {}, SEARCHES)
    board = Board()
    run_pipeline(STORY, bench.tools, board)
    assert board.claims["S2"] == "The company employs 200 people."
    assert board.entries == {}
    assert bench.search.queries == []
    assert any("claims could not be extracted" in warning for warning in bench.log.warnings())


def test_a_story_that_names_no_company_is_not_researched(tmp_path: Path) -> None:
    """Without a name, the Target's own pages cannot be told apart (invariant I5)."""
    anonymous = {**CLAIMS_ANSWER, "target": {"name": "", "aliases": []}}
    bench = Bench(tmp_path, {**FULL, "claims": anonymous}, SEARCHES)
    board = Board()
    run_pipeline(STORY, bench.tools, board)
    assert board.entries == {}
    assert bench.search.queries == []
    assert any("names no company" in warning for warning in bench.log.warnings())


def test_after_the_research_time_no_sentence_is_started(tmp_path: Path) -> None:
    bench = Bench(tmp_path, FULL, SEARCHES)
    original = bench.provider.complete

    def claims_take_long(request: Any, user: str, timeout_s: float) -> Any:
        bench.time.advance(800.0)
        return original(request, user, timeout_s)

    bench.provider.complete = claims_take_long  # type: ignore[method-assign]
    board = Board()
    run_pipeline(STORY, bench.tools, board)
    assert board.entries == {}
    assert bench.search.queries == []
    decisions = bench.events("decision")
    assert [event["sentence"] for event in decisions] == ["S2", "S3"] or len(decisions) == 2
    # The trace tells "ran out of time" from "found no evidence": the loss analysis needs it.
    assert {event["reason"] for event in decisions} == {"out of time"}


def test_waiting_ends_when_the_run_must_finalise() -> None:
    clock_time = ManualClock()
    clock = RunClock(780.0, 900.0, monotonic=clock_time, wall=clock_time)
    release = threading.Event()
    done: list[str] = []

    def quick() -> None:
        done.append("quick")

    def stuck() -> None:
        release.wait(10)
        done.append("stuck")

    def finalise_soon() -> None:
        time.sleep(0.05)
        clock_time.advance(900.0)

    threading.Thread(target=finalise_soon).start()
    started = time.monotonic()
    _in_parallel([quick, stuck], 2, clock)
    assert time.monotonic() - started < 5
    assert done == ["quick"], "the run did not wait for the task that hangs"
    release.set()


def test_all_tasks_run_and_no_more_than_the_workers_allow_at_once() -> None:
    clock_time = ManualClock()
    clock = RunClock(780.0, 900.0, monotonic=clock_time, wall=clock_time)
    running = most = 0
    lock = threading.Lock()
    done: list[int] = []

    def task(number: int) -> None:
        nonlocal running, most
        with lock:
            running += 1
            most = max(most, running)
        time.sleep(0.01)
        with lock:
            running -= 1
            done.append(number)

    _in_parallel([lambda n=n: task(n) for n in range(9)], 3, clock)  # type: ignore[misc]
    assert sorted(done) == list(range(9))
    assert most == 3
    _in_parallel([], 3, clock)


def test_a_search_that_a_cache_answers_costs_nothing_and_the_log_says_what_it_saved(
    tmp_path: Path,
) -> None:
    bench = Bench(tmp_path, {}, {"acme staff": [REGISTRY]})
    research = Research(
        search=Cache(tmp_path / "cache").search(bench.search, "fake-search"),
        search_provider="fake-search",
        usd_per_query=0.001,
        fetch=bench.fetch,
        models=bench.models,
        gate=EvidenceGate(ShimMatcher()),
        policy=bench.research.policy,
        clock=bench.clock,
        trace=bench.trace,
        log=bench.log,
    )
    first = research.search("acme staff", "S2")
    second = research.search("acme staff", "S2")
    assert [result.url for result in second] == [result.url for result in first] == [REGISTRY]
    assert bench.search.queries == ["acme staff"]
    log = bench.log.to_dict()
    searches = [call for call in log["calls"] if call["kind"] == "search"]
    assert [(call["cost_usd"], call.get("cached", False)) for call in searches] == [
        (0.001, False),
        (0.0, True),
    ]
    assert log["cost"]["total_usd"] == 0.001
    assert log["saved_by_cache_usd"] == 0.001


def test_the_page_of_an_estimate_aggregator_is_marked_for_the_decision() -> None:
    """Review of D6: the mark is the only link between experiment E-13 and a run."""
    from redflag.decision import Signal, Stance
    from redflag.pipeline import marked

    policy = SourcePolicy.load(today=lambda: date(2026, 12, 6))
    host = policy.rules["estimate_aggregator"].lists["hosts"][0]
    signal = Signal(Stance.CONTRADICTS)
    assert policy.counted_tier(f"https://www.{host}/companies/acme") < 4, "weighed as any site"
    broker = marked(signal, policy, f"https://www.{host}/companies/acme")
    assert broker is not None and broker.estimate
    press = marked(signal, policy, "https://www.tagblatt.example/wirtschaft/acme")
    assert press is not None and not press.estimate
    assert marked(None, policy, f"https://{host}/x") is None


def test_a_search_provider_that_is_down_is_replaced_after_three_queries_in_a_row(
    tmp_path: Path,
) -> None:
    """Features F-162 and F-125: the first provider does not answer. Three queries in a
    row fail; the third is asked again of the provider that stands by, which answers
    every search from there on, and the run log names who answered."""
    down = SearchError("unavailable", "HTTP 503")
    queries = ("q1", "q2", "q3", "q4")
    bench = Bench(tmp_path, {}, {q: [down] for q in queries}, standby={"q3": [REGISTRY]})
    found = [[r.url for r in bench.research.search(query, "S2")] for query in queries]
    assert found == [[], [], [REGISTRY], []]
    assert bench.search.queries == ["q1", "q2", "q3"], "the fourth query no longer goes there"
    assert bench.second.queries == ["q3", "q4"]
    calls = [c for c in bench.log.to_dict()["calls"] if c["kind"] == "search"]
    assert [(c["provider"], c["status"]) for c in calls] == [
        ("fake-search", "unavailable"),
        ("fake-search", "unavailable"),
        ("fake-search", "unavailable"),
        ("second-search", "ok"),
        ("second-search", "ok"),
    ]
    assert calls[2]["replaced_by"] == "second-search" and "replaced_by" not in calls[1]
    assert any("SEARCH PROVIDER REPLACED" in w for w in bench.log.to_dict()["warnings"])


def test_a_provider_that_answers_in_between_is_not_down(tmp_path: Path) -> None:
    down = SearchError("unavailable", "HTTP 503")
    searches = {"q1": [down], "q2": [down], "q3": [], "q4": [down], "q5": [down]}
    bench = Bench(tmp_path, {}, searches, standby={})
    for query in searches:
        bench.research.search(query, "S2")
    assert bench.second.queries == [], "never three in a row"
    assert len(bench.search.queries) == 5


def test_without_a_provider_that_stands_by_a_provider_that_is_down_is_asked_on(
    tmp_path: Path,
) -> None:
    down = SearchError("unavailable", "HTTP 503")
    queries = ("q1", "q2", "q3", "q4")
    bench = Bench(tmp_path, {}, {q: [down] for q in queries})
    assert [list(bench.research.search(q, "S2")) for q in queries] == [[], [], [], []]
    assert len(bench.search.queries) == 4


def test_a_search_provider_that_only_failed_to_answer_stands_by_for_its_successor(
    tmp_path: Path,
) -> None:
    """Review of D8: a lost network takes the first provider out, and the second one's
    key may be dead. The first one comes back when the second fails in its turn."""
    down = SearchError("transport", "network is unreachable", retryable=False)
    queries = ("q1", "q2", "q3", "q4", "q5", "q6", "q7")
    searches: dict[str, list[Any]] = {q: [down] for q in queries[:3]}
    searches.update({"q6": [REGISTRY], "q7": []})
    bench = Bench(tmp_path, {}, searches, standby={q: [down] for q in queries[2:5]})
    found = [[r.url for r in bench.research.search(query, "S2")] for query in queries]
    assert found[5] == [REGISTRY], "the sixth query is answered by the first provider again"
    assert bench.second.queries == ["q3", "q4", "q5"], "three in a row, and it is out in its turn"
    assert bench.search.queries[-3:] == ["q5", "q6", "q7"], "the fifth query is asked again here"


def test_a_query_that_a_provider_refuses_as_malformed_does_not_take_it_out(
    tmp_path: Path,
) -> None:
    refused = SearchError("bad_request", "HTTP 400")
    queries = ("q1", "q2", "q3", "q4")
    bench = Bench(tmp_path, {}, {q: [refused] for q in queries}, standby={})
    for query in queries:
        bench.research.search(query, "S2")
    assert bench.second.queries == [] and len(bench.search.queries) == 4


# --- A later pass with freshly worded queries (experiment E-23) -------------------------------

SECOND_CLAIMS = {
    **CLAIMS_ANSWER,
    "claims": [
        CLAIMS_ANSWER["claims"][0],
        {**CLAIMS_ANSWER["claims"][1], "queries": ["Acme Sensors headcount register"]},
        {
            **CLAIMS_ANSWER["claims"][2],
            "claim": "The market of Target grows by a quarter each year.",
            "queries": [
                "Marktwachstum Industriesensoren",
                "industrial sensors market growth Europe",
            ],
        },
    ],
}


def test_a_later_pass_researches_what_is_still_open_with_queries_worded_anew(
    tmp_path: Path,
) -> None:
    """S3 has no judgement after the first pass. The analyst is asked for the claims
    again; the query it words this time finds a page the first pass did not read, and
    that settles it. S2, which was settled, is not touched, and the entry keeps the
    claim of the first pass."""
    answers = {
        **FULL,
        "judge:S3:1": NEITHER,
        "claims2": SECOND_CLAIMS,
        "passage:S3:3.1": FOUND_11,
        "judge:S3:3.1": {**CONTRADICTS, "reason": "11% is below 80% of 25%."},
    }
    searches = {**SEARCHES, "Marktwachstum Industriesensoren": [LATER]}
    bench = Bench(tmp_path, answers, searches, {**PAGES, LATER: PAGES[REPORT]})
    board = Board()
    run_pipeline(STORY, dataclasses.replace(bench.tools, passes=2), board)
    judgement, candidate = board.entries["S3"]
    assert judgement is Judgement.CONTRADICTED
    assert candidate is not None and candidate.evidence.url == LATER
    assert board.claims["S3"] == "Target's market grows by 25% a year.", "the first pass's claim"
    asked = bench.search.queries
    assert asked.count("industrial sensors market growth Europe") == 1, "not asked twice"
    assert "Acme Sensors headcount register" not in asked, "S2 was settled"
    assert bench.fetch.fetched.count(REPORT) == 1, "a page of the first pass is not read again"
    assert [label for label in bench.provider.labels() if label.startswith("claims")] == [
        "claims",
        "claims2",
    ]
    gap = bench.events("gap")[-1]
    assert gap["open"] == ["S3"] and gap["second_round"] == ["S3"] and gap["round"] == 3


def test_one_pass_is_what_a_run_does_unless_it_is_told_otherwise(tmp_path: Path) -> None:
    bench = Bench(tmp_path, {**FULL, "judge:S3:1": NEITHER, "claims2": SECOND_CLAIMS}, SEARCHES)
    assert bench.tools.passes == 1
    run_pipeline(STORY, bench.tools, Board())
    assert [label for label in bench.provider.labels() if label.startswith("claims")] == ["claims"]


def test_without_an_open_sentence_no_further_pass_is_made(tmp_path: Path) -> None:
    bench = Bench(tmp_path, {**FULL, "claims2": SECOND_CLAIMS}, SEARCHES)
    run_pipeline(STORY, dataclasses.replace(bench.tools, passes=3), Board())
    assert [label for label in bench.provider.labels() if label.startswith("claims")] == ["claims"]


def test_a_pass_whose_claims_cannot_be_had_ends_the_passes_and_not_the_run(tmp_path: Path) -> None:
    bench = Bench(tmp_path, {**FULL, "judge:S3:1": NEITHER}, SEARCHES)  # no answer for claims2
    board = Board()
    run_pipeline(STORY, dataclasses.replace(bench.tools, passes=3), board)
    assert set(board.entries) == {"S2"}
    assert any(event.get("step") == "claims2" for event in bench.events("problem"))


# --- A second look at a page (experiment E-25) ---------------------------------------------------

TWO_PLACES = (
    "Register of companies\n"
    "In the financial year 2025 Acme Sensors GmbH employed 140 people on average and"
    " reported revenue of 12.4 million euros.\n"
    "An unrelated paragraph about the building in which the register keeps its files today.\n"
    "At the end of 2025 the headcount of Acme Sensors GmbH stood at 138 employees, the"
    " register notes in its annual overview of the sector.\n"
    "Imprint"
)
ELSEWHERE = {
    **FOUND,
    "first_segment": 5,
    "last_segment": 5,
    "anchor": "138 employees",
    "fact": "the headcount of Acme Sensors stood at 138 at the end of 2025",
}


def looking_twice(bench: Bench, judged_again: int = 3) -> Tools:
    research = bench.tools.research
    research._second_looks = True
    return dataclasses.replace(bench.tools, judged_again=judged_again)


def segment_of(text: str, words: str) -> int:
    page = Page.of("https://x.example", text)
    at = text.index(words)
    return next(s.number for s in page.segments if s.start <= at < s.end)


def test_a_page_that_gave_a_passage_is_read_once_more_without_it(tmp_path: Path) -> None:
    """The reader names one passage of a page. The fact that decides often stands in
    another place of the same page (8 of the 18 key items that were judged right on a
    quote that did not count, 3 December). A second look, without the first passage,
    gives that place, and the judge sees it besides the others."""
    number = segment_of(TWO_PLACES, "138 employees")
    other = {**ELSEWHERE, "first_segment": number, "last_segment": number}
    answers = {
        **FULL,
        "passage:S2:1:more": other,
        "judge:S2:2": {**CONTRADICTS, "source_says": "138 employees"},
    }
    bench = Bench(tmp_path, answers, SEARCHES, {**PAGES, REGISTRY: TWO_PLACES})
    claim = Claim("S2", S2.sentence, S2.text, True, ("Acme Sensors employees",))
    bench.research._second_looks = True
    first, second = bench.research.candidates(claim, TARGET)
    assert "140 people" in first.evidence.quote and not first.again
    assert "138 employees" in second.evidence.quote and second.again
    assert second.evidence.url == first.evidence.url == REGISTRY
    assert bench.fetch.fetched.count(REGISTRY) == 1, "the page is fetched once"
    labels = [label for label in bench.provider.labels() if label.startswith("passage:S2")]
    assert labels == ["passage:S2:1", "passage:S2:1:more"]
    shown_again = bench.provider.asked[-1].user
    assert "140 people" not in shown_again, "the second look does not see the first passage"


def test_the_passage_of_a_second_look_is_judged_besides_the_others(tmp_path: Path) -> None:
    number = segment_of(TWO_PLACES, "138 employees")
    other = {**ELSEWHERE, "first_segment": number, "last_segment": number}
    answers = {
        **FULL,
        "judge:S2:1": NEITHER,
        "passage:S2:1:more": other,
        "judge:S2:2": {**CONTRADICTS, "source_says": "138 employees", "reason": "138 of 200."},
    }
    bench = Bench(tmp_path, answers, SEARCHES, {**PAGES, REGISTRY: TWO_PLACES})
    board = Board()
    run_pipeline(STORY, looking_twice(bench), board)
    judgement, candidate = board.entries["S2"]
    assert judgement is Judgement.CONTRADICTED
    assert candidate is not None and "138 employees" in candidate.evidence.quote
    judged = [label for label in bench.provider.labels() if label.startswith("judge:S2")]
    assert judged == ["judge:S2:1", "judge:S2:2"]


def test_without_the_switch_a_page_is_looked_at_once(tmp_path: Path) -> None:
    bench = Bench(tmp_path, FULL, SEARCHES, {**PAGES, REGISTRY: TWO_PLACES})
    run_pipeline(STORY, bench.tools, Board())
    assert not any(label.endswith(":more") for label in bench.provider.labels())


def test_a_second_look_that_finds_nothing_or_the_same_adds_nothing(tmp_path: Path) -> None:
    nothing = {**FOUND, "found": False, "first_segment": 0, "last_segment": 0, "anchor": ""}
    bench = Bench(
        tmp_path, {**FULL, "passage:S2:1:more": nothing}, SEARCHES, {**PAGES, REGISTRY: TWO_PLACES}
    )
    claim = Claim("S2", S2.sentence, S2.text, True, ("Acme Sensors employees",))
    bench.research._second_looks = True
    (only,) = bench.research.candidates(claim, TARGET)
    assert not only.again


def test_second_looks_take_no_place_from_the_first(tmp_path: Path) -> None:
    """With no passage of a second look to be judged, the run is the run it was."""
    number = segment_of(TWO_PLACES, "138 employees")
    other = {**ELSEWHERE, "first_segment": number, "last_segment": number}
    bench = Bench(
        tmp_path, {**FULL, "passage:S2:1:more": other}, SEARCHES, {**PAGES, REGISTRY: TWO_PLACES}
    )
    board = Board()
    run_pipeline(STORY, looking_twice(bench, judged_again=0), board)
    judged = [label for label in bench.provider.labels() if label.startswith("judge:S2")]
    assert judged == ["judge:S2:1"]
    assert "140 people" in board.entries["S2"][1].evidence.quote


# --- The quote of a counterexample names it (experiment E-30) ------------------------------------

RIVAL_FIRST = (
    "Register of companies\n"
    "Beta Sensorik GmbH built the first sensor of this kind in 1998. In the financial year"
    " 2025 Acme Sensors GmbH employed 140 people on average and reported revenue of 12.4"
    " million euros.\n"
    "Imprint"
)
NAMES_A_RIVAL = {
    **CONTRADICTS,
    "mechanism": "superlative",
    "named": "Beta Sensorik",
    "reason": "Beta Sensorik built one in 1998.",
}


def _cited_for_s2(tmp_path: Path, page: str, judged: dict[str, object]) -> tuple[str, Bench]:
    number = segment_of(page, "140 people")
    found = {**FOUND, "first_segment": number, "last_segment": number}
    answers = {**FULL, "passage:S2:1": found, "judge:S2:1": judged}
    bench = Bench(tmp_path, answers, SEARCHES, {**PAGES, REGISTRY: page})
    board = Board()
    run_pipeline(STORY, bench.tools, board)
    judgement, candidate = board.entries["S2"]
    assert judgement is Judgement.CONTRADICTED and candidate is not None
    return candidate.evidence.quote, bench


def test_the_quote_of_a_counterexample_is_begun_where_its_paragraph_names_it(
    tmp_path: Path,
) -> None:
    """A superlative is contradicted by a page that names an earlier or a larger one, and
    the quote has to hold that name. The judge reads the name from the lines before the
    quote; the entry then cited a quote without it (dev, 4 December). After the
    judgement the quote is begun earlier in its paragraph, where the name stands, and
    passes the gate again."""
    quote, bench = _cited_for_s2(tmp_path, RIVAL_FIRST, NAMES_A_RIVAL)
    assert quote.startswith("Beta Sensorik GmbH built the first sensor")
    assert quote.endswith("12.4 million euros.")
    assert quote in RIVAL_FIRST and len(quote.split()) <= 55
    # The sentences of a story are worked on side by side: the gate's events of this one.
    gates = [e for e in bench.events("gate") if e.get("admitted") and e["sentence"] == "S2"]
    assert "holds what the judgement rests on" in str(gates[-1].get("cut"))
    assert gates[-1]["quote"] == quote


def test_a_quote_that_names_the_counterexample_or_cannot_stays(tmp_path: Path) -> None:
    usual = "In the financial year 2025 Acme Sensors GmbH employed 140 people"
    # The paragraph does not name it.
    quote, _ = _cited_for_s2(tmp_path / "a", PAGES[REGISTRY], NAMES_A_RIVAL)
    assert quote.startswith(usual)
    # No name from the judge.
    quote, _ = _cited_for_s2(tmp_path / "b", RIVAL_FIRST, {**NAMES_A_RIVAL, "named": ""})
    assert quote.startswith(usual)
    # A contradiction by figures rests on its figure, not on a name beside it.
    numeric = {**CONTRADICTS, "named": "Beta Sensorik"}
    quote, _ = _cited_for_s2(tmp_path / "c", RIVAL_FIRST, numeric)
    assert quote.startswith(usual)


def test_the_quote_of_any_judgement_is_widened_to_the_fact_it_rests_on(tmp_path: Path) -> None:
    """E-31: the judge reads the lines around a quote. Where the term its judgement rests
    on stands beside the quote and not in it, the entry cited a quote without the
    deciding fact."""
    page = RIVAL_FIRST.replace(
        "Beta Sensorik GmbH built the first sensor of this kind in 1998.",
        "The headcount below counts temporary staff as well.",
    )
    by_definition = {
        **CONTRADICTS,
        "mechanism": "definitional",
        "term": "temporary staff",
        "reason": "The figure counts temporary staff.",
    }
    quote, _ = _cited_for_s2(tmp_path, page, by_definition)
    assert quote.startswith("The headcount below counts temporary staff as well.")
    assert quote.endswith("12.4 million euros.") and quote in page


# --- What the pitch says of the Target, for the judge of a superlative (experiment E-32) --------

LARGEST = Claim(
    "S3",
    "Target is the largest maker of sensors in Europe.",
    "Target is the largest maker of sensors in Europe.",
    True,
    ("largest sensor makers Europe",),
    (Fact("Target is the largest maker of sensors in Europe.", kind="superlative"),),
)
PITCH = Story(
    "s",
    (
        Sentence("S1", "Target leads with heart."),
        Sentence("S2", "Target had revenue of 12 million euros in 2025."),
        Sentence("S3", "Target is the largest maker of sensors in Europe."),
    ),
    (),
    None,
)


def test_the_judge_of_a_superlative_is_given_the_other_sentences_of_the_pitch() -> None:
    """A page gives a competitor's revenue and does not mention the Target. Whether the
    competitor is the larger one is a look at the Target's own figure, which the pitch
    states in another sentence; the judge did not have it and left the sentence open
    (three red flags of dev, 4 December)."""
    assert yardstick_for(LARGEST, PITCH, on=True) == (
        "S1: Target leads with heart.\nS2: Target had revenue of 12 million euros in 2025."
    )
    assert yardstick_for(LARGEST, PITCH, on=False) == ""
    assert yardstick_for(S2, PITCH, on=True) == "", "a claim that is no superlative"
    asked = LabelProvider({"judge:S3:1": NEITHER, "judge:S3:2": NEITHER})
    models = Models(asked)
    quote = "Beta Sensorik reported revenue of 480 million euros for 2025."
    for label, pitch in (
        ("judge:S3:1", ""),
        ("judge:S3:2", yardstick_for(LARGEST, PITCH, on=True)),
    ):
        ask_judge(
            LARGEST,
            TARGET,
            url=REPORT,
            quote=quote,
            page_text=f"Market\n{quote}\nImprint",
            speaker="source",
            models=models,
            label=label,
            timeout_s=30,
            pitch=pitch,
        )
    without, with_pitch = (request.user for request in asked.asked)
    assert with_pitch.startswith(without), "the message as it was, and the pitch after it"
    added = with_pitch[len(without) :]
    assert "S2: Target had revenue of 12 million euros in 2025." in added
    assert "S3:" not in added, "not the sentence that is judged"
    assert "<pitch>" not in without


def test_a_quote_is_widened_before_the_decision_weighs_it(tmp_path: Path) -> None:
    """E-33. The decision estimates how likely a quote is to count. A quote that was
    going to be widened to its deciding fact was weighed as one without it, and a
    contradiction that stood on it alone was not worth giving (dev, 4 December)."""
    _quote, bench = _cited_for_s2(tmp_path, RIVAL_FIRST, NAMES_A_RIVAL)
    (policy,) = [e for e in bench.events("policy") if e["sentence"] == "S2"]
    held = estimate_q(Signal(Stance.CONTRADICTS, mechanism="superlative"), Weights.load())
    assert policy["q"] == pytest.approx(held, abs=1e-3), "weighed as a quote that holds the name"
    judged = [e for e in bench.events("judgement") if e["sentence"] == "S2"]
    assert judged[-1]["signal"]["fact_in_quote"] is True


# --- A sentence reads the pages that other sentences found (experiment E-42) ----------------------

BOTH = "https://trade.example/sensors-report"
BOTH_TEXT = (
    "Market report\n"
    "The European market for industrial sensors grew by 11 percent in 2025, according to"
    " the figures of the trade association.\n"
    "Acme Sensors GmbH employs 140 people in the company and its plants, the report says."
)
AGREEING = (
    "Register of companies\n"
    "In the financial year 2025 Acme Sensors GmbH employs 200 people in the company.\n"
    "Imprint"
)


def store_bench(tmp_path: Path) -> Bench:
    answers = {
        **FULL,
        "passage:S2:1": {**FOUND, "anchor": "200 people", "fact": "Acme employs 200 people"},
        "judge:S2:1": SUPPORTS,
        "passage:S2:9.s1": {**FOUND, "first_segment": 3, "last_segment": 3},
        "judge:S2:9.1": CONTRADICTS,
    }
    searches = {**SEARCHES, "industrial sensors market growth Europe": [BOTH]}
    return Bench(tmp_path, answers, searches, {REGISTRY: AGREEING, BOTH: BOTH_TEXT})


def test_a_supported_sentence_is_contradicted_by_a_page_that_another_sentence_found(
    tmp_path: Path,
) -> None:
    """Kit intake, 7 December: every page that a statement's own search found agreed
    with it; the page that contradicts it had been fetched for another statement. Pages
    that agree with a pitch are found first."""
    bench = store_bench(tmp_path)
    board = Board()
    run_pipeline(STORY, dataclasses.replace(bench.tools, store_pages=3), board)
    judgement, candidate = board.entries["S2"]
    assert judgement is Judgement.CONTRADICTED
    assert candidate is not None and candidate.evidence.url == BOTH
    assert "140 people" in candidate.evidence.quote
    assert bench.fetch.fetched.count(BOTH) == 1, "read from what the run holds, not fetched again"
    assert "passage:S2:9.s1" in bench.provider.labels()
    assert board.entries["S3"][0] is Judgement.CONTRADICTED, "S3 is settled and not touched"
    assert not any(label.startswith("passage:S3:9") for label in bench.provider.labels())


def test_without_the_setting_no_sentence_reads_the_pages_of_another(tmp_path: Path) -> None:
    bench = store_bench(tmp_path)
    board = Board()
    run_pipeline(STORY, bench.tools, board)
    assert board.entries["S2"][0] is Judgement.SUPPORTED
    assert not any(":9." in label for label in bench.provider.labels())


def test_a_supported_sentence_keeps_its_entry_when_the_other_pages_only_agree(
    tmp_path: Path,
) -> None:
    bench = store_bench(tmp_path)
    bench.provider.answers["judge:S2:9.1"] = SUPPORTS
    board = Board()
    run_pipeline(STORY, dataclasses.replace(bench.tools, store_pages=3), board)
    judgement, candidate = board.entries["S2"]
    assert judgement is Judgement.SUPPORTED
    assert candidate is not None and candidate.evidence.url == REGISTRY, "the entry it had"


def test_only_pages_whose_best_passage_shares_words_with_the_claim_are_read(
    tmp_path: Path,
) -> None:
    bench = Bench(tmp_path, {"passage:S2:9.s1": {**FOUND, "first_segment": 3, "last_segment": 3}},
                  {}, {BOTH: BOTH_TEXT, REPORT: PAGES[REPORT]})  # fmt: skip
    for url in (BOTH, REPORT):
        bench.research.fetch(url, "S3")
    (found,) = bench.research.from_store(S2, TARGET, round_no=9, most=5)
    assert found.evidence.url == BOTH
    assert bench.provider.labels() == ["passage:S2:9.s1"], "the market report was not read"
    assert bench.research.from_store(S2, TARGET, round_no=9, most=5) == [], "and not twice"
