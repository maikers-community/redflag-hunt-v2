"""The Target profile, as far as a model tells it (stage S2), and the leads for searching.

One call to the analyst after the claims are known: who the company is (legal entity,
country, the languages of its likely sources, sector, competitors), and for each
checkable claim what a search has to look for (what kind of claim it is, the metric in
English and in the language of the sources, and for a superlative the rivals that could
hold the rank). The query planner makes its typed queries from that.

All of it is a lead and none of it is evidence (brief 6.1): a model's memory may be
wrong or old, and a search that follows a wrong lead finds nothing. The company's own
domains and its register numbers do not come from here: they are read off search
results (``Research.profile``).
"""

from __future__ import annotations

import re
from collections.abc import Iterable

from redflag import prompts
from redflag.claims import ClaimSet
from redflag.models import ModelRequest, Models
from redflag.planner import KINDS, Lead
from redflag.story import Story, clean_text
from redflag.target import PLACEHOLDER, Description, TargetProfile

MAX_COMPETITORS = 5
MAX_RIVALS = 3
_MAX_LANGUAGES = 3
_MAX_CHARS = 120
_TWO_LETTERS = re.compile(r"[A-Za-z]{2}")
#: Spellings of a country that are not its code in the standard.
_COUNTRY_CODES = {"UK": "GB"}
_THE_TARGET = re.compile(rf"\b{PLACEHOLDER}(?:'s)?(?!\w)")

_NAMES = {"type": "array", "items": {"type": "string"}}
SCHEMA: dict[str, object] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["legal_entity", "country", "languages", "sector", "competitors", "leads"],
    "properties": {
        "legal_entity": {"type": "string"},
        "country": {"type": "string"},
        "languages": _NAMES,
        "sector": {"type": "string"},
        "competitors": _NAMES,
        "leads": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["sentence_id", "kind", "metric", "metric_local", "own", "rivals"],
                "properties": {
                    "sentence_id": {"type": "string"},
                    "kind": {"type": "string"},
                    "metric": {"type": "string"},
                    "metric_local": {"type": "string"},
                    "own": {"type": "boolean"},
                    "rivals": _NAMES,
                },
            },
        },
    },
}


def describe(
    story: Story,
    claims: ClaimSet,
    models: Models,
    *,
    timeout_s: float,
    attempt_timeout_s: float | None = None,
) -> tuple[Description, dict[str, Lead]]:
    """Ask the analyst about the company and its checkable claims.

    Returns what is known of the company and a lead for each checkable sentence that the
    analyst gave one for. Raises ``ModelError`` when the call fails.
    """
    target = claims.target
    checkable = {claim.sentence_id: claim for claim in claims.claims if claim.checkable}
    if not checkable:
        return Description(), {}
    prompt = prompts.load("profile")
    answer = models.ask(
        ModelRequest(
            role=prompt.model_role,
            label="profile",
            system=prompt.system,
            user=prompt.render(
                name=target.name,
                sentences="\n".join(f"{s.id}: {s.text}" for s in story.sentences),
                claims="\n".join(
                    f"{claim.sentence_id}: {claim.text}" for claim in checkable.values()
                ),
            ),
            schema=SCHEMA,
            timeout_s=timeout_s,
            attempt_timeout_s=attempt_timeout_s,
        )
    ).data
    country = _text(answer["country"]).upper()
    country = _COUNTRY_CODES.get(country, country)
    languages = (_text(code).lower() for code in answer["languages"])
    description = Description(
        legal_entity=_text(answer["legal_entity"]),
        country=country if _TWO_LETTERS.fullmatch(country) else "",
        languages=tuple(dict.fromkeys(code for code in languages if _TWO_LETTERS.fullmatch(code)))[
            :_MAX_LANGUAGES
        ],
        sector=_text(answer["sector"]),
        competitors=_others(answer["competitors"], target, MAX_COMPETITORS),
    )
    leads: dict[str, Lead] = {}
    for entry in answer["leads"]:
        sentence = str(entry["sentence_id"])
        if sentence not in checkable or sentence in leads:
            continue
        kind = str(entry["kind"])
        leads[sentence] = Lead(
            kind=kind if kind in KINDS else "other",
            metric=_measure(entry["metric"], target),
            metric_local=_measure(entry["metric_local"], target),
            rivals=_others(entry["rivals"], target, MAX_RIVALS),
            own=entry["own"] is not False,
        )
    return description, leads


def _text(value: object) -> str:
    return clean_text(str(value))[:_MAX_CHARS]


def _measure(value: object, target: TargetProfile) -> str:
    """What is measured, without the company: its name goes into a query on its own."""
    return " ".join(_THE_TARGET.sub(" ", target.scrub(_text(value))).split())


def _others(names: Iterable[object], target: TargetProfile, limit: int) -> tuple[str, ...]:
    """The names of other companies: cleaned, each once, and never the Target itself."""
    cleaned = (_text(name) for name in names)
    others = (name for name in cleaned if name and target.scrub(name) != PLACEHOLDER)
    return tuple(dict.fromkeys(others))[:limit]
