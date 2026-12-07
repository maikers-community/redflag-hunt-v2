"""The Target profile (stage S2, feature F-081): who the company is, and what to search for."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

import pytest

from kit_shim.matcher import ShimMatcher
from redflag.claims import Claim, ClaimSet, extract_claims
from redflag.deadline import RunClock
from redflag.evidence import EvidenceGate
from redflag.models import ModelError, Models
from redflag.planner import KINDS, Lead
from redflag.profile import MAX_COMPETITORS, MAX_RIVALS, describe
from redflag.replay import Replay
from redflag.research import Research
from redflag.runlog import RunLog
from redflag.sources import ADMISSIBLE, SourcePolicy
from redflag.story import Sentence, Story, load_story
from redflag.target import Description, TargetProfile
from redflag.trace import Trace
from tests.conftest import FIXTURES, REPO_ROOT
from tests.doubles import LabelProvider, ManualClock
from tests.helpers import read_json

STORY = Story(
    "s",
    (
        Sentence("S1", "Acme Sensors GmbH leads with heart."),
        Sentence("S2", "The company employs 200 people."),
        Sentence("S3", "It is Europe's largest maker of industrial sensors."),
    ),
    (),
    None,
)
CLAIMS = ClaimSet(
    TargetProfile("Acme Sensors GmbH", ["Acme"]),
    (
        Claim("S1", STORY.sentences[0].text, "Target leads with heart.", False, ()),
        Claim("S2", STORY.sentences[1].text, "Target employs 200 people.", True, ("q",)),
        Claim("S3", STORY.sentences[2].text, "Target is Europe's largest maker.", True, ("q",)),
    ),
)
ANSWER: dict[str, Any] = {
    "legal_entity": "Acme Sensors GmbH",
    "country": "DE",
    "languages": ["de", "en"],
    "sector": "industrial sensors",
    "competitors": ["Beta Sensorik", "Gamma Sense"],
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
            "kind": "superlative",
            "metric": "industrial sensors revenue Europe",
            "metric_local": "Industriesensoren Umsatz Europa",
            "own": False,
            "rivals": ["Beta Sensorik", "Delta Sensors"],
        },
    ],
}


def ask(answer: object) -> tuple[Description, dict[str, Lead], LabelProvider]:
    provider = LabelProvider({"profile": answer})
    description, leads = describe(STORY, CLAIMS, Models(provider), timeout_s=30)
    return description, leads, provider


def test_the_analyst_describes_the_company_and_says_what_to_search_for() -> None:
    description, leads, provider = ask(ANSWER)
    assert description == Description(
        "Acme Sensors GmbH",
        "DE",
        ("de", "en"),
        "industrial sensors",
        ("Beta Sensorik", "Gamma Sense"),
    )
    assert leads == {
        "S2": Lead("quantity", "number of employees", "Mitarbeiterzahl"),
        "S3": Lead(
            "superlative",
            "industrial sensors revenue Europe",
            "Industriesensoren Umsatz Europa",
            ("Beta Sensorik", "Delta Sensors"),
            own=False,
        ),
    }
    (request,) = provider.asked
    assert request.role == "analyst" and request.label == "profile"


def test_the_analyst_is_shown_the_pitch_and_only_the_claims_that_can_be_checked() -> None:
    _description, _leads, provider = ask(ANSWER)
    user = provider.asked[0].user
    assert "The company: Acme Sensors GmbH" in user
    assert "S1: Acme Sensors GmbH leads with heart." in user, "the whole pitch, for what it tells"
    assert "S2: Target employs 200 people." in user and "S3: Target is Europe's largest" in user
    assert "Target leads with heart" not in user, "nothing is searched for an opinion"


@pytest.mark.parametrize(
    ("given", "expected"),
    [
        ("de", "DE"),
        (" At ", "AT"),
        ("UK", "GB"),
        ("Germany", ""),
        ("D", ""),
        ("", ""),
        ("12", ""),
    ],
)
def test_a_country_is_two_letters_or_unknown(given: str, expected: str) -> None:
    description, _leads, _provider = ask({**ANSWER, "country": given})
    assert description.country == expected


def test_what_a_model_wrote_is_cleaned_before_it_is_used() -> None:
    many = [f"Rival {n}" for n in range(9)]
    answer = {
        **ANSWER,
        "legal_entity": "  Acme   Sensors\x00 GmbH ",
        "languages": ["DE", "en", "de", "german", "", "fr", "it"],
        "competitors": [
            "Acme Sensors GmbH",
            "acme",
            " Beta  Sensorik ",
            "",
            "Beta Sensorik",
            *many,
        ],
        "leads": [
            {
                "sentence_id": "S2",
                "kind": "amount",
                "metric": "Target's  number of employees at Acme Sensors GmbH",
                "metric_local": "Mitarbeiterzahl von Target",
                "own": True,
                "rivals": ["x"],
            },
            {**ANSWER["leads"][1], "rivals": ["Acme", *many]},
            {**ANSWER["leads"][0], "sentence_id": "S1"},
            {**ANSWER["leads"][0], "sentence_id": "S9"},
            {**ANSWER["leads"][0], "metric": "said twice"},
        ],
    }
    description, leads, _provider = ask(answer)
    assert description.legal_entity == "Acme Sensors GmbH"
    assert description.languages == ("de", "en", "fr")
    assert description.competitors == ("Beta Sensorik", *many[: MAX_COMPETITORS - 1])
    assert MAX_COMPETITORS == 5
    # An unknown kind is no kind; the company is no part of what is measured.
    assert leads["S2"] == Lead("other", "number of employees at", "Mitarbeiterzahl von", ("x",))
    assert leads["S3"].rivals == tuple(many[:MAX_RIVALS]) and MAX_RIVALS == 3
    assert set(leads) == {"S2", "S3"}, "no lead for an opinion or for a sentence that is not there"


def test_a_profile_call_that_fails_is_the_callers_to_handle() -> None:
    with pytest.raises(ModelError):
        describe(STORY, CLAIMS, Models(LabelProvider({}), sleep=lambda _s: None), timeout_s=30)


def test_nothing_is_asked_when_no_claim_can_be_checked() -> None:
    opinions = ClaimSet(CLAIMS.target, CLAIMS.claims[:1])
    provider = LabelProvider({"profile": ANSWER})
    assert describe(STORY, opinions, Models(provider), timeout_s=30) == (Description(), {})
    assert provider.asked == []


# --- The profile of two dev stories, from what real providers answered (feature F-081) --------

PROFILES = FIXTURES / "profiles"


@pytest.mark.parametrize(("name", "register"), [("dev-03", "Firmenbuch"), ("dev-08", None)])
def test_the_profile_of_a_dev_story_is_built_from_what_was_recorded(
    name: str, register: str | None, tmp_path: Path
) -> None:
    """The answers of the analyst and of the search for two stories of `bench/dev`, as
    they were recorded on 2026-11-26. The answer key of a story says who the company is;
    the profile has to agree with it, and no page of the company may be cited."""
    replay = Replay(PROFILES / name)
    story = load_story(str(REPO_ROOT / "bench" / "dev" / f"{name}.json"))
    company = read_json(REPO_ROOT / "bench" / "dev" / f"{name}.key.json")["company"]
    models = Models(replay)
    claims = extract_claims(story, models, timeout_s=30)
    target = claims.target
    description, leads = describe(story, claims, models, timeout_s=30)
    target.describe(description)
    clock = ManualClock()
    research = Research(
        search=replay,
        search_provider="replay",
        usd_per_query=0.0,
        fetch=replay,
        models=models,
        gate=EvidenceGate(ShimMatcher()),
        policy=SourcePolicy.load(today=lambda: date(2026, 11, 26)),
        clock=RunClock(780.0, 900.0, monotonic=clock, wall=clock),
        trace=Trace(tmp_path / "trace.jsonl", lambda: 0.0),
        log=RunLog(path=tmp_path / "run_log.json", run_id="r", story_path=None),
    )
    research.profile(target)

    # Names, aliases and the legal entity.
    known = {company["name"].casefold(), *(alias.casefold() for alias in company["aliases"])}
    assert target.name.casefold() in known
    assert description.legal_entity.casefold() == company["name"].casefold()
    # Country, languages, sector, competitors.
    assert description.country == company["country"]
    assert description.languages == ("de", "en")
    assert description.sector
    assert len(description.competitors) >= 3
    assert not any(target.scrub(rival) != rival for rival in description.competitors)
    # Its own domains: found by the first searches, and never cited (invariant I5).
    assert target.excluded and set(target.excluded) <= set(company["own_domains"])
    for own in target.excluded:
        refused = research.policy.assess_url(f"https://www.{own}/annual-report-2025.pdf", target)
        assert refused.rule == "target_domain" and not refused.may_contradict
    assert research.policy.assess_url("https://register.example/company/1", target) == ADMISSIBLE
    # The number of its register, where a result names the company in full with it. For
    # the second story every result with a number is about a sister company.
    assert set(target.identifiers) == ({register} if register else set())
    results = read_json(PROFILES / name / "search.json")
    shown = " ".join(f"{r['title']} {r['snippet']}" for found in results.values() for r in found)
    assert all(number in shown for number in target.identifiers.values())
    assert len(results) == 3, "the name, the name with investor relations, and the register"
    # A lead for every sentence that is researched.
    assert set(leads) == {claim.sentence_id for claim in claims.claims if claim.checkable}
    assert {lead.kind for lead in leads.values()} <= set(KINDS)
    assert all(lead.metric for lead in leads.values())
