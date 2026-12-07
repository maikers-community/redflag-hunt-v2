"""The claims of a story (stage S3), and the name of the company.

One call to the analyst covers the whole story: for every sentence ID it returns the
claim, whether it can be checked at all, search queries that are not anchored on the
claimed value, and the atomic facts the sentence holds, each typed: what is measured,
the value, the unit, the period, the scope, the definition, which direction flatters the
company, and how bold it is. Code then makes sure that every sentence of the story has
exactly one claim, whatever the model returned, that no claim names the company, and
that only facts that can be verified are kept.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from redflag import prompts
from redflag.models import ModelRequest, Models
from redflag.story import Story, clean_text
from redflag.target import PLACEHOLDER, TargetProfile

MAX_QUERIES = 3
#: A sentence of a pitch holds a few facts; what a model lists beyond that is noise.
MAX_FACTS = 4
KINDS = ("quantity", "superlative", "definition", "event", "other")
DIRECTIONS = ("higher", "lower", "none")
BOLDEST = 3
_MAX_FIELD_CHARS = 160
_MAX_CLAIM_CHARS = 600
_MAX_QUERY_CHARS = 200
# A word that is a number, with whatever stands around it: 25%, 34,000, 3.5, 2.9bn, 12.5m.
_NUMBER = re.compile(r"\W*[0-9][0-9.,]*(?:k|m|mn|bn|mio|mrd|tsd)?\W*", re.IGNORECASE)
_YEAR = re.compile(r"\W*(?:19|20)[0-9]{2}\W*")
_ONLY_THE_TARGET = re.compile(rf"\W*{PLACEHOLDER}(?:'s)?\W*")

SCHEMA: dict[str, object] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["target", "claims"],
    "properties": {
        "target": {
            "type": "object",
            "additionalProperties": False,
            "required": ["name", "aliases"],
            "properties": {
                "name": {"type": "string"},
                "aliases": {"type": "array", "items": {"type": "string"}},
            },
        },
        "claims": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["sentence_id", "checkable", "claim", "queries"],
                "properties": {
                    "sentence_id": {"type": "string"},
                    "checkable": {"type": "boolean"},
                    "claim": {"type": "string"},
                    "queries": {"type": "array", "items": {"type": "string"}},
                    # Not required: an answer without it has one fact, the claim itself.
                    "facts": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "additionalProperties": False,
                            "required": ["fact", "kind", "verifiable"],
                            "properties": {
                                "fact": {"type": "string"},
                                "kind": {"type": "string"},
                                "verifiable": {"type": "boolean"},
                                "metric": {"type": "string"},
                                "value": {"type": "string"},
                                "unit": {"type": "string"},
                                "period": {"type": "string"},
                                "scope": {"type": "string"},
                                "definition": {"type": "string"},
                                "direction": {"type": "string"},
                                "boldness": {"type": "integer"},
                                "ambiguity": {"type": "string"},
                            },
                        },
                    },
                },
            },
        },
    },
}


@dataclass(frozen=True, slots=True)
class Fact:
    """One atomic fact of a sentence, typed (brief 6.2, stage S3)."""

    #: The fact, understandable on its own. It says "Target", never the company's name.
    text: str
    #: One of ``KINDS``.
    kind: str = "other"
    #: What is measured ("employees", "revenue"), and its value as the sentence writes it,
    #: with its approximator ("more than 1,250"). Empty where the fact has none.
    metric: str = ""
    value: str = ""
    unit: str = ""
    period: str = ""
    #: The geography or the part of the company the fact is about.
    scope: str = ""
    #: The definition the sentence uses or implies ("paying customers", "group revenue").
    definition: str = ""
    #: Which direction flatters the company: ``higher``, ``lower`` (churn, costs,
    #: delivery times) or ``none``.
    direction: str = "none"
    #: 1 (modest) to 3 (bold): how much the fact would impress if it were true.
    boldness: int = 1
    #: What can be read in two ways, in a few words. Empty when nothing can.
    ambiguity: str = ""

    def described(self) -> str:
        """The fact with what is known of it, for a judge to read."""
        known = {
            "claimed value": self.value,
            "period": self.period,
            "scope": self.scope,
            "definition": self.definition,
            "a lower value flatters": "yes" if self.direction == "lower" else "",
            "can be read in two ways": self.ambiguity,
        }
        details = "; ".join(f"{name}: {value}" for name, value in known.items() if value)
        return f"{self.text} ({details})" if details else self.text


@dataclass(frozen=True, slots=True)
class Claim:
    sentence_id: str
    #: The sentence as the story has it.
    sentence: str
    #: The claim, understandable on its own. It says "Target", never the company's name.
    text: str
    #: False for opinion, plans and mood: nothing to research.
    checkable: bool
    queries: tuple[str, ...]
    #: The atomic facts of the sentence that can be verified. Empty when the analyst
    #: named none: then the claim is the one fact.
    facts: tuple[Fact, ...] = ()

    def fact_number(self, named: object) -> int:
        """The number (from 1) of the fact a judge names; 1 when it names none that
        there is."""
        return named if type(named) is int and 1 <= named <= len(self.facts) else 1

    def fact(self, named: object) -> Fact:
        """The fact a judge names by its number; the claim itself when the sentence has
        no typed facts."""
        facts = self.facts or (Fact(self.text),)
        return facts[self.fact_number(named) - 1]

    def numbered_facts(self) -> str:
        """The facts as a numbered list, one per line."""
        facts = self.facts or (Fact(self.text),)
        return "\n".join(f"{n}. {fact.described()}" for n, fact in enumerate(facts, start=1))


@dataclass(frozen=True, slots=True)
class ClaimSet:
    target: TargetProfile
    #: One claim per sentence, in the order of the story.
    claims: tuple[Claim, ...]


def fallback_claims(story: Story) -> ClaimSet:
    """What is known without a model: the sentences as they are, none of them researched."""
    target = TargetProfile(story.company_hint or "")
    return ClaimSet(
        target,
        tuple(
            Claim(sentence.id, sentence.text, target.scrub(sentence.text), False, ())
            for sentence in story.sentences
        ),
    )


def extract_claims(
    story: Story,
    models: Models,
    *,
    timeout_s: float,
    attempt_timeout_s: float | None = None,
    label: str = "claims",
) -> ClaimSet:
    """Ask the analyst for the claims of ``story``. Raises ``ModelError`` when that fails.

    ``label`` names the call. A later pass of a run asks the same question under
    another label (``claims2``): the answer is worded anew, and a cache keeps the two
    apart.
    """
    prompt = prompts.load("claims")
    answer = models.ask(
        ModelRequest(
            role=prompt.model_role,
            label=label,
            system=prompt.system,
            user=prompt.render(
                company_hint=story.company_hint or "",
                sentences="\n".join(f"{s.id}: {s.text}" for s in story.sentences),
            ),
            schema=SCHEMA,
            timeout_s=timeout_s,
            attempt_timeout_s=attempt_timeout_s,
        )
    ).data
    # What a model wrote is cleaned before it is used: the name goes into every later
    # prompt and query, the claims go into the output.
    name = clean_text(str(answer["target"]["name"]))
    aliases = [clean_text(str(alias)) for alias in answer["target"]["aliases"]]
    # Metadata of the story file wins over what the model reads out of the text.
    target = TargetProfile(story.company_hint or name, [name, *aliases])
    returned = {entry["sentence_id"]: entry for entry in reversed(answer["claims"])}
    claims: list[Claim] = []
    for sentence in story.sentences:
        entry = returned.get(sentence.id)
        text = clean_text(str(entry["claim"])) if entry else ""
        text = target.scrub(text or sentence.text)[:_MAX_CLAIM_CHARS]
        checkable = bool(entry and entry["checkable"])
        queries = _queries(entry["queries"] if entry and checkable else [])
        if checkable and not queries and target.known:
            queries = _made_up_query(text, target.name)
        researched = checkable and bool(queries)
        facts = _facts(entry.get("facts") if entry else None, target) if researched else ()
        claims.append(Claim(sentence.id, sentence.text, text, researched, queries, facts))
    return ClaimSet(target, tuple(claims))


def _facts(raw: object, target: TargetProfile) -> tuple[Fact, ...]:
    """The typed facts of a sentence as code accepts them: verifiable ones only, cleaned,
    without the company's name, each field in its range."""
    facts: list[Fact] = []
    for entry in raw if isinstance(raw, list) else []:
        if not isinstance(entry, dict) or entry.get("verifiable") is not True:
            continue  # opinion, intention and mood are dropped (brief 6.2)

        def field(name: str, entry: dict[str, object] = entry) -> str:
            value = entry.get(name)
            cleaned = clean_text(value) if isinstance(value, str) else ""
            return target.scrub(cleaned)[:_MAX_FIELD_CHARS]

        text = target.scrub(clean_text(str(entry.get("fact", ""))))[:_MAX_CLAIM_CHARS]
        if not text:
            continue
        kind, direction, boldness = field("kind"), field("direction"), entry.get("boldness")
        facts.append(
            Fact(
                text=text,
                kind=kind if kind in KINDS else "other",
                metric=field("metric"),
                value=field("value"),
                unit=field("unit"),
                period=field("period"),
                scope=field("scope"),
                definition=field("definition"),
                direction=direction if direction in DIRECTIONS else "none",
                boldness=min(max(boldness, 1), BOLDEST) if type(boldness) is int else 1,
                ambiguity=field("ambiguity"),
            )
        )
    return tuple(facts[:MAX_FACTS])


def _made_up_query(claim: str, name: str) -> tuple[str, ...]:
    """A query from the claim itself, for a claim the model gave no query for.

    Search for the metric, not for the number (brief 6.2): the values go, the period
    stays. A claim of which nothing but values is left gets no query.
    """
    kept = [word for word in claim.split() if _YEAR.fullmatch(word) or not _NUMBER.fullmatch(word)]
    # The company, a year and punctuation alone say nothing that could be searched for.
    says_something = any(
        any(character.isalpha() for character in word) and not _ONLY_THE_TARGET.fullmatch(word)
        for word in kept
    )
    if not says_something:
        return ()
    # The name goes in afterwards: a digit in it is no value.
    return (" ".join(kept).replace(PLACEHOLDER, name)[:_MAX_QUERY_CHARS],)


def _queries(raw: list[object]) -> tuple[str, ...]:
    cleaned = (clean_text(str(query))[:_MAX_QUERY_CHARS] for query in raw)
    return tuple(dict.fromkeys(query for query in cleaned if query))[:MAX_QUERIES]
