"""From the judged candidates of a sentence to its entry (stage S8, brief 6.6).

Two estimates and one rule. p is the probability that the sentence is a red flag, given
everything the judged candidates say. q is the probability that a quote is accepted as
valid evidence. The rule is the expected value of each judgement under the scorer's
points table (brief 2.2); the judgement with the highest value is given, and none when
nothing is to be gained. There is no fixed threshold, and the points are not written
down here: they are read from the scorer.

p is a sum of log-odds. Every candidate that contradicts adds, every candidate that
supports subtracts, each by what it is worth: the tier of its source, the margin of a
numeric contradiction, the judge's doubts. The Target's own word never speaks for its
claim, and an estimate aggregator says nothing (brief 6.4). When candidates disagree,
the higher tier counts in full and the other side for little, within a tier the more
recent period, and after that the number of sources on each side decides (brief 6.4).

The weights are data (``decision.toml``), so that they can be set from a run on dev.
"""

from __future__ import annotations

import math
import tomllib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from enum import StrEnum
from pathlib import Path

from redflag.interfaces import PointsTable
from redflag.output import Judgement

#: The tier of estimate aggregators and data brokers (brief 6.4). Never cited.
ESTIMATES_TIER = 4


class Stance(StrEnum):
    CONTRADICTS = "contradicts"
    SUPPORTS = "supports"


@dataclass(frozen=True, slots=True)
class Signal:
    """One judged candidate, as the decision sees it."""

    stance: Stance
    #: ``numeric``, ``definitional`` or ``superlative`` for a contradiction, else ``none``.
    mechanism: str = "none"
    #: The credibility tier of the source, 1 (primary) to 4 (modelled estimates).
    tier: int = 3
    #: False when the passage is the Target's statement, reported or filed.
    independent: bool = True
    #: Whether the quote itself holds the figure, the name or the term that decides.
    fact_in_quote: bool = True
    #: Whether the quote is running text and not rows of a table.
    prose: bool = True
    #: Whether the quote names the company or the competitor it is about.
    names_subject: bool = True
    #: A numeric comparison: the source value over the claimed one, turned so that a
    #: value below 1 is worse than the claim.
    ratio: float | None = None
    #: The contradiction reads a limit ("over 70") as a value just beyond it.
    by_limit: bool = False
    #: How many of the judge's questions were answered with a doubt.
    doubts: int = 0
    #: The last day of the period the source's data refers to, if it says.
    period_end: date | None = None
    #: False when the source does not say which period its figure or statement is
    #: of, and ``period_end`` is only the day the page was published.
    period_stated: bool = True
    #: The source shows that the claim understates.
    understates: bool = False
    #: The page is an estimate aggregator's, whatever tier it is weighed as (Q-026).
    estimate: bool = False


@dataclass(frozen=True, slots=True)
class Weights:
    """The numbers of ``decision.toml``."""

    prior: float
    contradicts: float
    supports: float
    tiers: Mapping[int, float]
    definitional: float
    superlative: float
    margin: float
    margin_full: float
    margin_none: float
    #: The share of the claimed value from which a support by a figure counts in full.
    support_full: float
    understates: float
    by_limit: float
    doubt: float
    repeat: float
    overruled: float
    period_gap_days: int
    #: Whether, within a tier, supports that state no period give way to a
    #: contradiction that states one.
    dated_first: bool
    #: Whether a contradiction that states when it was true, and is later than every
    #: support that states that, overrules the supports whatever their tier (E-41).
    later_first: bool
    #: Whether a sentence with a citable contradiction is never given as supported:
    #: it is contradicted if the contradictions alone carry that, else left open (E-41).
    conflict_is_no_support: bool
    #: The share of an independent support that one is worth which reports the
    #: Target's own statement; 0: it says nothing (the challenge's rule).
    reported: float
    #: Whether, within a tier, the contradiction of a superlative overrules what
    #: affirms it: a counterexample.
    counterexample: bool
    borderline_ratio: float
    q_base: float
    q_fact_missing: float
    q_not_prose: float
    q_subject_missing: float
    #: Where the numbers are from, in a sentence.
    source: str = ""

    @staticmethod
    def path() -> Path:
        return Path(__file__).with_name("decision.toml")

    @classmethod
    def load(cls, path: Path | None = None) -> Weights:
        document = tomllib.loads((path or cls.path()).read_text(encoding="utf-8"))
        p, q = document["p"], document["q"]
        tiers = {
            int(name.removeprefix("tier_")): float(value)
            for name, value in p.items()
            if name.startswith("tier_")
        }
        return cls(
            prior=float(p["prior"]),
            contradicts=float(p["contradicts"]),
            supports=float(p["supports"]),
            tiers=tiers,
            definitional=float(p["definitional"]),
            superlative=float(p["superlative"]),
            margin=float(p["margin"]),
            margin_full=float(p["margin_full"]),
            margin_none=float(p["margin_none"]),
            support_full=float(p["support_full"]),
            understates=float(p["understates"]),
            by_limit=float(p["by_limit"]),
            doubt=float(p["doubt"]),
            repeat=float(p["repeat"]),
            overruled=float(p["overruled"]),
            period_gap_days=int(p["period_gap_days"]),
            counterexample=p["counterexample"] is True,
            dated_first=p["dated_first"] is True,
            later_first=p.get("later_first") is True,
            conflict_is_no_support=p.get("conflict_is_no_support") is True,
            reported=float(p["reported"]),
            borderline_ratio=float(p["borderline_ratio"]),
            q_base=float(q["base"]),
            q_fact_missing=float(q["fact_missing"]),
            q_not_prose=float(q["not_prose"]),
            q_subject_missing=float(q["subject_missing"]),
            source=str(document.get("source", "")),
        )


@dataclass(frozen=True, slots=True)
class Choice:
    judgement: Judgement
    #: Which candidate is cited, by its place among the signals. ``None``: no judgement.
    index: int | None
    p: float
    #: The estimate for the cited quote, or 0 without one.
    q: float
    #: The expected points of the judgement.
    value: float
    reason: str


# --- The rule ---------------------------------------------------------------------------------


def expected(
    p: float, q_contradicting: float, q_supporting: float, table: PointsTable
) -> dict[Judgement, float]:
    """The expected points of each judgement (brief 2.2)."""
    flag, true = p, 1 - p
    return {
        Judgement.CONTRADICTED: (
            table.red_flag_contradicted * q_contradicting * flag
            + table.true_claim_contradicted * true
        ),
        Judgement.SUPPORTED: (
            table.true_claim_supported * q_supporting * true + table.red_flag_supported * flag
        ),
        Judgement.NOT_VERIFIABLE: 0,
    }


def best_of(values: Mapping[Judgement, float]) -> Judgement:
    """The judgement with the most to gain; none when nothing is to be gained."""
    best = max(
        (Judgement.CONTRADICTED, Judgement.SUPPORTED), key=lambda judgement: values[judgement]
    )
    return best if values[best] > 0 else Judgement.NOT_VERIFIABLE


# --- The estimates ----------------------------------------------------------------------------


def _logit(probability: float) -> float:
    return math.log(probability / (1 - probability))


def _probability(log_odds: float) -> float:
    return 1 / (1 + math.exp(-log_odds))


def _speaks(signal: Signal, weights: Weights | None = None) -> bool:
    """Whether a candidate says anything about the sentence at all.

    A support that reports the Target's own statement does only where the weights
    give it a share (experiment E-29).
    """
    if signal.tier >= ESTIMATES_TIER:
        return False
    if signal.independent or signal.stance is Stance.CONTRADICTS:
        return True
    return weights is not None and weights.reported > 0


def weight_of(signal: Signal, weights: Weights) -> float:
    """What one candidate is worth, in log-odds, before it is set against the others."""
    if not _speaks(signal, weights):
        return 0
    tier = weights.tiers.get(signal.tier, 0)
    if signal.stance is Stance.CONTRADICTS:
        worth = weights.contradicts + tier
        if signal.mechanism == "definitional":
            worth += weights.definitional
        elif signal.mechanism == "superlative":
            worth += weights.superlative
        if signal.ratio is not None:
            span = weights.margin_none - weights.margin_full
            below = weights.margin_none - signal.ratio
            worth += weights.margin * min(max(below / span, 0), 1)
        if signal.by_limit:
            worth *= weights.by_limit
    else:
        worth = weights.supports + tier
        if signal.understates:
            worth += weights.understates
        span = weights.support_full - weights.margin_none
        if signal.ratio is not None and span > 0 and signal.ratio < weights.support_full:
            # The source value is below the claimed one and near the limit of the 20%
            # rule: by the letter an agreement, and a rounded figure there may as
            # well lie beyond it. Nothing at the limit, in full from `support_full`.
            worth *= min(max((signal.ratio - weights.margin_none) / span, 0), 1)
        if not signal.independent:
            worth *= weights.reported
    return max(worth, 0) * weights.doubt**signal.doubts


def _side(worths: Sequence[float], weights: Weights) -> float:
    """Several sources that say the same: each further one adds less."""
    return sum(
        worth * weights.repeat**place for place, worth in enumerate(sorted(worths, reverse=True))
    )


def estimate_p(signals: Sequence[Signal], weights: Weights) -> float:
    """The probability that the sentence is a red flag, given every judged candidate."""
    speaking = [signal for signal in signals if weight_of(signal, weights) > 0]
    against = [signal for signal in speaking if signal.stance is Stance.CONTRADICTS]
    in_favour = [signal for signal in speaking if signal.stance is Stance.SUPPORTS]
    up = _side([weight_of(signal, weights) for signal in against], weights)
    down = _side([weight_of(signal, weights) for signal in in_favour], weights)
    if against and in_favour:
        # A conflict: the higher tier, then the more recent period (brief 6.4). What is
        # left after that is the number of sources on each side, which the sums hold.
        overruled = _overruled(against, in_favour, weights)
        if overruled is Stance.CONTRADICTS:
            up *= weights.overruled
        elif overruled is Stance.SUPPORTS:
            down *= weights.overruled
    return _probability(_logit(weights.prior) + up - down)


def _overruled(
    against: Sequence[Signal], in_favour: Sequence[Signal], weights: Weights
) -> Stance | None:
    """Which side of a conflict counts for little, if either."""
    if weights.later_first:
        # What is true on the reference date counts. A page that says when it speaks
        # of, and speaks of a later time than every support that says so, is not
        # outweighed by pages of a higher tier that are older or give no date (a
        # primary source aside: a register is not outdated by a report): a listing
        # that still names something does not refute a later report that it ended
        # (experiment E-41).
        stated = [s.period_end for s in against if s.period_stated and s.period_end]
        known = [s.period_end for s in in_favour if s.period_stated and s.period_end]
        primary = any(s.tier <= 1 for s in in_favour)
        later = (
            (max(stated) - max(known)).days > weights.period_gap_days
            if stated and known
            # No support says when it was true: as within a tier (E-36), across tiers.
            else bool(stated) and weights.dated_first
        )
        if later and not primary:
            return Stance.SUPPORTS
    best_against = min(signal.tier for signal in against)
    best_in_favour = min(signal.tier for signal in in_favour)
    if best_against != best_in_favour:
        return Stance.SUPPORTS if best_against < best_in_favour else Stance.CONTRADICTS
    if weights.counterexample and any(s.mechanism == "superlative" for s in against):
        # A page that names an earlier or a larger one refutes a superlative; pages
        # that repeat the claim do not confirm it. The counterexample's period is
        # what it says ("before 1976"), not a reason to count it for less.
        return Stance.SUPPORTS
    if (
        weights.dated_first
        and any(s.period_stated for s in against)
        and not any(s.period_stated for s in in_favour)
    ):
        # Figures refer to the latest data: pages that give a figure and not when
        # it was true do not outweigh a page that dates its own (E-36). Not the
        # other way round: an undated contradiction is weighed as it always was.
        return Stance.SUPPORTS
    latest_against = max((s.period_end for s in against if s.period_end), default=None)
    latest_in_favour = max((s.period_end for s in in_favour if s.period_end), default=None)
    if latest_against is None or latest_in_favour is None:
        return None
    gap = (latest_against - latest_in_favour).days
    if abs(gap) <= weights.period_gap_days:
        return None
    return Stance.SUPPORTS if gap > 0 else Stance.CONTRADICTS


def estimate_q(signal: Signal, weights: Weights) -> float:
    """The probability that the quote of a candidate is accepted for its stance."""
    if not _speaks(signal, weights):
        return 0
    log_odds = weights.q_base
    if not signal.fact_in_quote:
        log_odds += weights.q_fact_missing
    if not signal.prose:
        log_odds += weights.q_not_prose
    if not signal.names_subject:
        log_odds += weights.q_subject_missing
    return _probability(log_odds)


# --- The choice -------------------------------------------------------------------------------


def borderline(signals: Sequence[Signal], cited: int, weights: Weights) -> bool:
    """Whether the judgement that cites ``signals[cited]`` is one to look at twice.

    It is when the judge had a doubt, when the contradiction reads a limit as a value or
    lies close to the limit of the 20% rule, when the quote does not hold the deciding
    fact, or when another candidate of the sentence says the opposite (brief 6.6).
    """
    signal = signals[cited]
    close = signal.ratio is not None and signal.ratio > weights.borderline_ratio
    numeric = signal.stance is Stance.CONTRADICTS and signal.mechanism == "numeric"
    opposed = any(
        other.stance is not signal.stance and _speaks(other, weights) for other in signals
    )
    return (
        signal.doubts > 0
        or signal.by_limit
        or (numeric and close)
        or not signal.fact_in_quote
        or opposed
    )


def choose_among_facts(choices: Mapping[int, Choice], boldness: Mapping[int, int]) -> int | None:
    """Which fact of a sentence its entry reports, by the number of the fact.

    A sentence has one entry (brief 2.2, item 8): the contradicted fact if there is
    one, the one with the most to gain if there are several; or else the boldest fact
    that is supported. ``None`` when no fact has a judgement.
    """
    contradicted = [
        n for n, choice in choices.items() if choice.judgement is Judgement.CONTRADICTED
    ]
    if contradicted:
        return min(contradicted, key=lambda n: (-choices[n].value, n))
    supported = [n for n, choice in choices.items() if choice.judgement is Judgement.SUPPORTED]
    if supported:
        return min(supported, key=lambda n: (-boldness.get(n, 0), -choices[n].value, n))
    return None


def _best(signals: Sequence[Signal], stance: Stance, weights: Weights) -> tuple[int | None, float]:
    """The candidate of ``stance`` whose quote is the likeliest to count, with its q.

    An estimate aggregator's page is the last choice, and a quote that gives a bound
    ("more than 70") comes after one that states the figure from data at least as recent
    (experiment E-13). Between equal quotes the higher tier, then the later period, then
    the earlier candidate: the order of research stands. Before the tier: the quote
    that left the judge fewer doubts (experiment E-38).
    """
    speaking = [
        (index, signal)
        for index, signal in enumerate(signals)
        if signal.stance is stance and _speaks(signal, weights)
    ]
    if not speaking:
        return None, 0
    latest_exact = max(
        (
            _year(signal)
            for _, signal in speaking
            if not signal.by_limit and not signal.estimate and signal.fact_in_quote
        ),
        default=None,
    )

    def rank(
        place: tuple[int, Signal],
    ) -> tuple[bool, bool, bool, float, int, int, int, float, date, int]:
        index, signal = place
        outdone = signal.by_limit and latest_exact is not None and latest_exact >= _year(signal)
        # Between figures of one year, the one nearer the claim: a far smaller figure
        # is more often a part than the whole (experiment E-14).
        near = signal.ratio if signal.ratio is not None and stance is Stance.CONTRADICTS else 0.0
        return (
            # A support in an independent voice before one that reports the Target's.
            signal.independent or stance is Stance.CONTRADICTS,
            not signal.estimate,
            not outdone,
            estimate_q(signal, weights),
            # The quote the judge was surer of, before the better page (E-38).
            -signal.doubts,
            -signal.tier,
            _year(signal),
            near,
            signal.period_end or date.min,
            -index,
        )

    index, signal = max(speaking, key=rank)
    return index, estimate_q(signal, weights)


def _year(signal: Signal) -> int:
    """The year a candidate's data is from; 0 when it does not say."""
    return signal.period_end.year if signal.period_end else 0


def _cited(
    signals: Sequence[Signal], stance: Stance, p: float, table: PointsTable, weights: Weights
) -> tuple[int | None, float]:
    """The candidate of ``stance`` to cite, and its q.

    The preferred one (``_best``: a reported figure before an estimate, an exact one
    before a bound that is no newer), unless its quote is so much weaker than the
    likeliest quote of the stance that the judgement would no longer be worth giving:
    which page is cited must not turn a judgement into none (review of D6).
    """
    preferred, q_preferred = _best(signals, stance, weights)
    speaking = [
        (estimate_q(signal, weights), -index)
        for index, signal in enumerate(signals)
        if signal.stance is stance and _speaks(signal, weights)
    ]
    if preferred is None or not speaking:
        return preferred, q_preferred
    q_likeliest, negative_index = max(speaking)
    judgement = Judgement.CONTRADICTED if stance is Stance.CONTRADICTS else Judgement.SUPPORTED
    worth = expected(p, q_preferred, q_preferred, table)[judgement]
    if worth > 0 or expected(p, q_likeliest, q_likeliest, table)[judgement] <= 0:
        return preferred, q_preferred
    return -negative_index, q_likeliest


def _stands(signals: Sequence[Signal], cited: int, weights: Weights) -> bool:
    """Whether the contradiction to cite holds against the supports of its sentence: not
    where a primary source supports, not where it reads a limit as a value, and not where
    its data is older than that of the supports."""
    against = [s for s in signals if s.stance is Stance.CONTRADICTS]
    in_favour = [s for s in signals if s.stance is Stance.SUPPORTS]
    if signals[cited].by_limit:
        return False
    if any(s.tier <= 1 for s in in_favour) and not any(s.tier <= 1 for s in against):
        return False
    latest_against = max((s.period_end for s in against if s.period_end), default=None)
    latest_in_favour = max((s.period_end for s in in_favour if s.period_end), default=None)
    if latest_against is None or latest_in_favour is None:
        return True
    return (latest_in_favour - latest_against).days <= weights.period_gap_days


def choose(signals: Sequence[Signal], table: PointsTable, weights: Weights) -> Choice:
    """The entry for a sentence: the judgement with the highest expected value."""
    p = estimate_p(signals, weights)
    contradicting, q_contradicting = _cited(signals, Stance.CONTRADICTS, p, table, weights)
    supporting, q_supporting = _cited(signals, Stance.SUPPORTS, p, table, weights)
    values = expected(p, q_contradicting, q_supporting, table)
    judgement = best_of(values)
    if (
        weights.conflict_is_no_support
        and judgement is Judgement.SUPPORTED
        and contradicting is not None
        and q_contradicting > 0
        and _stands(signals, contradicting, weights)
    ):
        # Sources on both sides. In every such case of sixteen stories with keys and of
        # the organiser's practice story the sentence was a red flag: an independent
        # page with a lower figure, or with the end of what the pitch describes, is
        # rarely wrong, and pages that agree with a pitch are easy to find. So the
        # supports do not count here: contradicted if the contradictions alone carry
        # it, else no judgement.
        against = [s for s in signals if s.stance is Stance.CONTRADICTS]
        p = estimate_p(against, weights)
        values = expected(p, q_contradicting, 0.0, table)
        values[Judgement.SUPPORTED] = 0.0
        judgement = best_of(values)
    stated = (
        f"p={p:.2f}; contradicted is worth {values[Judgement.CONTRADICTED]:+.2f} "
        f"(q={q_contradicting:.2f}), supported {values[Judgement.SUPPORTED]:+.2f} "
        f"(q={q_supporting:.2f})"
    )
    if judgement is Judgement.CONTRADICTED and contradicting is not None:
        return Choice(judgement, contradicting, p, q_contradicting, values[judgement], stated)
    if judgement is Judgement.SUPPORTED and supporting is not None:
        return Choice(judgement, supporting, p, q_supporting, values[judgement], stated)
    return Choice(Judgement.NOT_VERIFIABLE, None, p, 0, 0, stated)
