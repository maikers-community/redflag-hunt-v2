"""From a claim and one evidence candidate to a judgement (stage S7).

The analyst answers a fixed sequence of questions about the claim and the quoted
passage (brief 6.6), each with a short reason, and copies out what the comparison rests
on: the claimed figure, the figure of the source, the period, a competitor the source
names, the term of the source's own measure. Code then decides what the answers amount
to. These rules are not left to the model: the Target's own text is no evidence; a
passage that reports the Target's statement can contradict a claim but never support it
(challenge rules); a numeric contradiction needs the same entity, metric, period and
scope (brief 6.5); and without evidence there is no judgement at all (brief 6.1).

Whether the source value lies more than 20% below the claimed one is decided by code
where both figures can be read (``numbers.compare``): a judge whose arithmetic does not
hold is not followed. Where they cannot be read, the model's word stands and counts for
less (decision D-070).

What comes out for a candidate is a verdict and, when the candidate says something, a
``Signal``: what the decision of the sentence weighs it by (``redflag.decision``).
"""

from __future__ import annotations

import dataclasses
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date

from redflag import prompts
from redflag.claims import Claim
from redflag.decision import Signal, Stance
from redflag.evidence import is_prose, states
from redflag.folding import fold
from redflag.models import ModelRequest, Models
from redflag.numbers import (
    Comparison,
    Direction,
    Outcome,
    compare,
    date_kind,
    decimal_comma_of,
    find_quantities,
    parse_period,
    parse_quantity,
    with_digits,
)
from redflag.output import Judgement
from redflag.sources import UNLISTED_TIER
from redflag.target import TargetProfile

_CONTEXT_CHARS = 400
_SAME = ("same_entity", "same_metric", "same_period", "same_scope")
#: The questions by the names the judge doubts them by.
_QUESTIONS = {"entity": "same_entity", "metric": "same_metric", "period": "same_period",
              "scope": "same_scope"}  # fmt: skip
_TEXT = {"type": "string"}

#: The first eight fields are the answer; the others say what it rests on. Those are
#: not required: an answer without them is judged by the model's word alone, which is
#: what the recordings of earlier runs hold.
SCHEMA: dict[str, object] = {
    "type": "object",
    "additionalProperties": False,
    "required": [*_SAME, "source_says", "stance", "mechanism", "reason"],
    "properties": {
        **{question: {"type": "boolean"} for question in _SAME},
        "source_says": _TEXT,
        "stance": {"enum": ["supports", "contradicts", "neither"]},
        "mechanism": {"enum": ["numeric", "definitional", "superlative", "none"]},
        "reason": _TEXT,
        "fact": {"type": "integer"},
        "reasons": {
            "type": "object",
            "additionalProperties": False,
            "properties": dict.fromkeys(_QUESTIONS, _TEXT),
        },
        "claimed_value": _TEXT,
        "source_value": _TEXT,
        "source_period": _TEXT,
        "named": _TEXT,
        "term": _TEXT,
        "lower_is_better": {"type": "boolean"},
        "doubts": {"type": "array", "items": {"enum": list(_QUESTIONS)}},
    },
}


@dataclass(frozen=True, slots=True)
class Verdict:
    judgement: Judgement
    #: ``numeric``, ``definitional`` or ``superlative`` for a contradiction, else ``none``.
    mechanism: str
    #: Why code arrived at this judgement, in one sentence.
    reason: str
    #: What the decision of the sentence weighs the candidate by. ``None`` when the
    #: candidate settles nothing.
    signal: Signal | None = None
    #: The fact of the sentence that the judgement is about, when it is not the claim
    #: the sentence was researched for. The entry then states this fact.
    claim: str | None = None
    #: The figure, the name or the term the judgement rests on, as the judge copied it.
    deciding: str = ""
    #: The value the sentence claims and what the source has for it (a value, a name or
    #: a term), in the judge's words. For the findings of the verdict; empty when none.
    claimed: str = ""
    found: str = ""


NO_EVIDENCE = Verdict(Judgement.NOT_VERIFIABLE, "none", "no validated evidence was found")


#: What has to be the same for each kind of contradiction. A numeric one compares like
#: with like in every respect (brief 6.5). A superlative one needs the same market and
#: the same measure. A definitional one is about the measure being another.
_NEEDED = {
    "numeric": _SAME,
    "superlative": ("same_entity", "same_metric", "same_scope"),
    "definitional": ("same_entity",),
}


#: How the reason of a support begins that was set aside because its figure is short of
#: a line the claim draws. The report reads it (``redflag.coverage``).
SHORT_OF_LIMIT = (
    "The source's figure is close to the claimed one and short of the line the claim draws"
)

OTHER_UNIT = (
    "The source's figure is in another unit or currency than the claim's, so it cannot support it"
)
SUPERLATIVE_NEEDS_A_LISTED_SOURCE = (
    "A claim to be the largest, the first or the leader is supported only by a source "
    "with data of its own (a register, an authority, listed press or analysts)"
)


def decide(
    answer: Mapping[str, object],
    speaker: str,
    *,
    quote: str = "",
    claim: str = "",
    tier: int = UNLISTED_TIER,
    subjects: Sequence[str] = (),
    published: str | None = None,
    reported_supports: bool = False,
    strict_limits: bool = False,
    superlative: bool = False,
) -> Verdict:
    """What the judge's answers amount to.

    ``speaker`` is who states the fact in the passage, ``quote`` the passage as it would
    be cited, ``claim`` the sentence the claimed figure is written in, ``tier`` the
    credibility of the source and ``subjects`` the names the Target goes by.
    """

    def none(reason: str) -> Verdict:
        return Verdict(Judgement.NOT_VERIFIABLE, "none", reason)

    if speaker == "own":
        return none("the passage is the Target's own text, which is no evidence")
    if answer["same_entity"] is not True:
        return none("the passage is about another entity")
    stance = answer["stance"]
    if stance not in ("contradicts", "supports"):
        return none(str(answer["reason"]))
    like_for_like = all(answer[question] is True for question in _SAME)
    claimed = _text(answer, "claimed_value")
    compared = _compared(answer, quote, claim)
    #: The comparison of the two figures by code, where they can be compared.
    checked = compared if compared and compared.outcome is not Outcome.NO_BASIS else None
    #: A figure was named for each side and code could not compare them.
    unchecked = compared is not None and checked is None
    if stance == "contradicts":
        mechanism = str(answer["mechanism"])
        if mechanism not in _NEEDED:
            return none("a contradiction without one of the three rules")
        different = [question for question in _NEEDED[mechanism] if answer[question] is not True]
        if different:
            return none(f"a {mechanism} contradiction needs {', '.join(different)}")
        by_figures = checked if mechanism == "numeric" else None
        if by_figures is not None and by_figures.outcome is not Outcome.CONTRADICTS:
            return none(f"no numeric contradiction: {by_figures.reason}")
        reason = str(answer["reason"])
        if by_figures is not None:
            reason = f"{reason} ({by_figures.reason})"
        signal = _signal(
            answer,
            Stance.CONTRADICTS,
            mechanism,
            by_figures,
            speaker=speaker,
            quote=quote,
            tier=tier,
            subjects=subjects,
            published=published,
            unchecked=mechanism == "numeric" and unchecked,
        )
        return Verdict(
            Judgement.CONTRADICTED,
            mechanism,
            reason,
            signal,
            claimed=claimed,
            found=_found(answer, mechanism),
            deciding=_deciding(answer, mechanism),
        )
    if not like_for_like:
        different = [question for question in _SAME if answer[question] is not True]
        return none(f"not the same definition ({', '.join(different)}), so it cannot support")
    if checked is not None and checked.outcome is Outcome.CONTRADICTS:
        return none(f"the judge reads a support, and by the figures it is none: {checked.reason}")
    if compared is not None and compared.other_unit:
        # A revenue in dollars beside a claim in euros: the judge converts in its head
        # and calls it a support. Code cannot confirm it, and in the organiser's
        # practice story such a support outweighed a real contradiction.
        return none(f"{OTHER_UNIT}: {compared.reason}")
    if superlative and tier >= UNLISTED_TIER:
        # A claim to lead, affirmed by a page that no list names: a
        # review site or a directory repeats what the company says of itself. The
        # organiser's practice key (7 December) has such a claim as a red flag; a
        # claim to lead is supported by a source with data of its own or by none.
        return none(SUPERLATIVE_NEEDS_A_LISTED_SOURCE)
    if strict_limits and checked is not None and checked.short_of_limit:
        # "More than one billion" and a source that says 900 million: within the 20% of
        # the challenge, so no contradiction, and no proof that the line was crossed
        # (experiment E-39).
        return none(
            f"{SHORT_OF_LIMIT}: the claim says {claimed}, the source "
            f"{_text(answer, 'source_value')} ({checked.reason})"
        )
    if speaker != "source" and not (reported_supports and speaker == "reported"):
        # "reported", "unclear" and anything unknown: when in doubt, it is the
        # Target's statement (brief 6.4), which can contradict but never support.
        # An experiment lets a reported statement through, for the decision to
        # weigh as what it is (E-29).
        return none("the passage repeats the Target's own statement, which cannot support")
    signal = _signal(
        answer,
        Stance.SUPPORTS,
        "none",
        checked,
        speaker=speaker,
        quote=quote,
        tier=tier,
        subjects=subjects,
        published=published,
        unchecked=unchecked,
    )
    return Verdict(
        Judgement.SUPPORTED,
        "none",
        str(answer["reason"]),
        signal,
        claimed=claimed,
        found=_found(answer, "none"),
        deciding=_deciding(answer, "none"),
    )


def _found(answer: Mapping[str, object], mechanism: str) -> str:
    """What the source has, as the judge named it: the term, the name or the value."""
    first = {"definitional": "term", "superlative": "named"}.get(mechanism, "source_value")
    return _text(answer, first) or _text(answer, "source_value")


def _text(answer: Mapping[str, object], field: str) -> str:
    value = answer.get(field)
    return value.strip() if isinstance(value, str) else ""


def _compared(answer: Mapping[str, object], quote: str, claim: str) -> Comparison | None:
    """The claimed figure against the source's, by the 20% rule. ``None`` when the judge
    named no figure for one side, one of the two is no figure, or the claim is a date."""
    claimed_text, source_text = _text(answer, "claimed_value"), _text(answer, "source_value")
    if not claimed_text or not source_text:
        return None
    when = date_kind(claimed_text)
    if when == "day" or (when == "year" and date_kind(source_text) == "day"):
        return None  # a date: the day of a month is no share of a year
    claimed = parse_quantity(with_digits(claimed_text), decimal_comma=decimal_comma_of(claim))
    source = parse_quantity(with_digits(source_text), decimal_comma=decimal_comma_of(quote))
    if claimed is None or source is None:
        return None
    if not claimed.unit and source.unit:
        # The judge copied the claimed figure without its currency: the sentence
        # has it (experiment E-35). A source figure without one stays without.
        stated = find_quantities(with_digits(claim), decimal_comma=decimal_comma_of(claim))
        unit = next((q.unit for q in stated if q.value == claimed.value and q.unit), "")
        claimed = dataclasses.replace(claimed, unit=unit)
    lower = answer.get("lower_is_better") is True
    return compare(claimed, source, direction=Direction.LOWER if lower else Direction.HIGHER)


def _holds(quote: str, deciding: str, stance: Stance, mechanism: str) -> bool:
    """Whether the quote itself holds the figure, the name or the term that decides.

    A superlative is refuted by a source that names who is larger, earlier or leading
    (brief 2.3): a contradiction of that kind without a name, or with a name that is not
    in the quote, does not hold the deciding fact (experiment E-14).
    """
    if not quote:
        return True
    if stance is Stance.CONTRADICTS and mechanism == "superlative":
        return bool(deciding) and states(quote, deciding)
    return not deciding or states(quote, deciding)


def _deciding(answer: Mapping[str, object], mechanism: str) -> str:
    """The figure, the name or the term a judgement of ``mechanism`` rests on."""
    deciding = _text(answer, "named" if mechanism == "superlative" else "source_value")
    if mechanism == "definitional":
        deciding = _text(answer, "term") or deciding
    return deciding


def _signal(
    answer: Mapping[str, object],
    stance: Stance,
    mechanism: str,
    compared: Comparison | None,
    *,
    speaker: str,
    quote: str,
    tier: int,
    subjects: Sequence[str],
    unchecked: bool,
    published: str | None = None,
) -> Signal:
    """What the decision of the sentence weighs a candidate by."""
    needed = _NEEDED.get(mechanism, _SAME)
    raw = answer.get("doubts")
    doubted = {_QUESTIONS.get(str(name)) for name in raw} if isinstance(raw, list) else set()
    doubts = len(doubted.intersection(needed)) + (1 if unchecked else 0)
    # The figure, the name or the term the judgement rests on has to be in the quote.
    deciding = _deciding(answer, mechanism)
    named = _text(answer, "named")
    folded = fold(quote)
    names_subject = not quote or any(
        fold(name) in folded for name in (*subjects, named) if name.strip()
    )
    ratio: float | None = None
    if compared is not None and compared.ratio is not None and compared.ratio > 0:
        ratio = float(compared.ratio)
        if answer.get("lower_is_better") is True:
            ratio = 1 / ratio
    return Signal(
        stance=stance,
        mechanism=mechanism,
        tier=tier,
        independent=speaker == "source",
        fact_in_quote=_holds(quote, deciding, stance, mechanism),
        prose=not quote or is_prose(quote),
        names_subject=names_subject,
        ratio=ratio,
        by_limit=compared is not None and compared.by_limit,
        doubts=doubts,
        period_end=_period_end(_text(answer, "source_period")) or _day(published),
        period_stated=_period_end(_text(answer, "source_period")) is not None,
        understates=compared is not None and compared.outcome is Outcome.CLAIM_UNDERSTATES,
    )


def _day(published: str | None) -> date | None:
    """The day a page was published, which stands for how recent its data is where the
    judge names no period."""
    try:
        return date.fromisoformat(published[:10]) if published else None
    except ValueError:
        return None


def _period_end(text: str) -> date | None:
    period = parse_period(text) if text else None
    try:
        return period.as_date() if period is not None else None
    except ValueError:
        return None


def context_of(page_text: str, quote: str) -> tuple[str, str]:
    """What stands before and after ``quote`` in its paragraph, for the judge to read."""
    at = page_text.find(quote)
    if at < 0:
        return "", ""
    line_start = page_text.rfind("\n", 0, at) + 1
    line_end = page_text.find("\n", at + len(quote))
    line_end = len(page_text) if line_end < 0 else line_end
    before = page_text[line_start:at][-_CONTEXT_CHARS:]
    after = page_text[at + len(quote) : line_end][:_CONTEXT_CHARS]
    return before.strip(), after.strip()


def ask_judge(
    claim: Claim,
    target: TargetProfile,
    *,
    url: str,
    quote: str,
    page_text: str,
    speaker: str,
    models: Models,
    label: str,
    timeout_s: float,
    attempt_timeout_s: float | None = None,
    tier: int = UNLISTED_TIER,
    published: str | None = None,
    reported_supports: bool = False,
    pitch: str = "",
    strict_limits: bool = False,
) -> tuple[Verdict, Mapping[str, object]]:
    """Judge ``claim`` against one validated quote. Raises ``ModelError`` when that fails.

    ``pitch`` are the other sentences of the pitch, for a superlative claim: what a
    competitor's figure or date is measured against (experiment E-32).
    """
    prompt = prompts.load("judge")
    before, after = context_of(page_text, quote)
    yardstick = prompts.load("yardstick").render(sentences=pitch) if pitch else ""
    answer = models.ask(
        ModelRequest(
            role=prompt.model_role,
            label=label,
            system=prompt.system,
            user=prompt.render(
                claim=claim.text,
                sentence=claim.sentence,
                facts=claim.numbered_facts(),
                target=target.name,
                url=url,
                speaker=speaker,
                before=before,
                quote=quote,
                after=after,
            )
            + yardstick,
            schema=SCHEMA,
            timeout_s=timeout_s,
            attempt_timeout_s=attempt_timeout_s,
        )
    ).data
    fact = claim.fact(answer.get("fact"))
    stated = dict(answer)
    # What the claim analysis knows of the fact stands where the judge says nothing or
    # says otherwise: which direction flatters is a property of the claim.
    if fact.direction != "none":
        stated["lower_is_better"] = fact.direction == "lower"
    if fact.value and not _text(answer, "claimed_value"):
        stated["claimed_value"] = fact.value
    verdict = decide(
        stated,
        speaker,
        quote=quote,
        claim=claim.sentence,
        tier=tier,
        subjects=target.written,
        published=published,
        reported_supports=reported_supports,
        strict_limits=strict_limits,
        superlative=fact.kind == "superlative",
    )
    return verdict, answer
