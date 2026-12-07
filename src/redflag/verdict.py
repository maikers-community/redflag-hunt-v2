"""The verdict of a run (stage S9, brief 6.7): yes or no, and the three findings.

Would one take the company to the next stage? The answer follows a rule over the
entries of the output and nothing else: how many claims were contradicted, and how
much each of them matters. No model is asked. A finding is put together from the
fields of one entry, so the verdict states no fact that is not in an entry.

The rule (decision D-083), in this order:

1. No entry is supported or contradicted: **no**. Nothing was verified, and nothing is
   no basis for a next stage.
2. A claim about the core economics is contradicted (revenue, growth, customers,
   profitability): **no**.
3. Two claims about the market are contradicted (its size, its growth, the company's
   position), or three claims of any kind: **no**.
4. Otherwise **yes**.

The findings: the contradicted entries, the ones that matter most first, then the
supported ones in the same order, three at most.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import IntEnum
from urllib.parse import urlsplit

from redflag.folding import fold
from redflag.output import Decision, Entry, Judgement, Verdict

FINDINGS = 3


class Materiality(IntEnum):
    """How much a claim matters to the decision. The lower, the more."""

    CORE = 0
    MARKET = 1
    PERIPHERAL = 2


LABELS = {
    Materiality.CORE: "core economics",
    Materiality.MARKET: "market",
    Materiality.PERIPHERAL: "peripheral",
}

# Words of a pitch in English, German and French, folded (no accents, lower case). A
# list of words is a rule about language, not about any company (invariant I3).
_CORE = re.compile(
    r"\b(?:revenue|revenues|sales|turnover|umsatz\w*|erlos\w*|chiffre d'affaires|"
    r"grow|grows|grew|grown|growth|growing|wachstum\w*|wuchs|gewachsen|wachsen|wachst|"
    r"croissance|"
    r"profit\w*|gewinn\w*|ebit\w*|margin\w*|marge\w*|earnings|benefice\w*|"
    r"betriebsergebnis\w*|jahresergebnis\w*|konzernergebnis\w*|"
    r"loss\w*|verlust\w*|cash ?flow|"
    r"customer\w*|kunde\w*|client\w*|user\w*|nutzer\w*|subscriber\w*|abonnent\w*|"
    r"utilisateur\w*|orders|order (?:book|intake|backlog)|auftrag\w*|bookings|arr|mrr)\b"
)
_MARKET = re.compile(
    r"\b(?:market\w*|markt\w*|marche\w*|share|anteil\w*|largest|biggest|leading|leader\w*|"
    r"grosste\w*|fuhrend\w*|marktfuhrer\w*|numero un|number one|no\. ?1|"
    r"rank\w*|platz|competitor\w*|wettbewerb\w*|industry|branche\w*|sector\w*|segment\w*)\b"
)


@dataclass(frozen=True, slots=True)
class Basis:
    """What a judgement rests on, as the judge named it. Shown only where it is literal."""

    mechanism: str = "none"
    #: The value the sentence claims, in the words of the sentence.
    claimed: str = ""
    #: The value, the name or the term of the source, in the words of the quote.
    found: str = ""


def materiality(sentence: str, claim: str = "", mechanism: str = "") -> Materiality:
    """How much the claim of ``sentence`` matters (brief 6.7).

    A figure of the company's own business is core economics; a rank, a share or the
    size of a market is a claim about the market, and so is whatever was contradicted
    as a superlative; the rest (history, awards, places) is peripheral.
    """
    text = fold(f"{sentence} {claim}")
    if mechanism == "superlative":
        return Materiality.MARKET
    core, market = _CORE.search(text), _MARKET.search(text)
    if core is not None and market is not None:
        # Both: what the sentence names first is what it is about ("revenue of ... in a
        # market of ..." against "the market of ..., in which our revenue ...").
        return Materiality.CORE if core.start() < market.start() else Materiality.MARKET
    if core is not None:
        return Materiality.CORE
    return Materiality.MARKET if market is not None else Materiality.PERIPHERAL


def decide(ranked: Sequence[tuple[Materiality, Entry]]) -> Decision:
    """Yes or no, from the judged entries and how much each matters."""
    contradicted = [kind for kind, entry in ranked if entry.judgement is Judgement.CONTRADICTED]
    supported = [kind for kind, entry in ranked if entry.judgement is Judgement.SUPPORTED]
    if not contradicted and not supported:
        return Decision.NO
    if Materiality.CORE in contradicted:
        return Decision.NO
    if contradicted.count(Materiality.MARKET) >= 2 or len(contradicted) >= 3:
        return Decision.NO
    return Decision.YES


def conclude(
    sentences: Mapping[str, str],
    entries: Sequence[Entry],
    basis: Mapping[str, Basis] | None = None,
) -> Verdict:
    """The verdict for ``entries``. ``sentences`` are the texts of the story by their ID."""
    basis = basis or {}
    ranked: list[tuple[Materiality, Entry]] = []
    for entry in entries:
        if entry.evidence is None or entry.judgement is Judgement.NOT_VERIFIABLE:
            continue
        noted = basis.get(entry.sentence_id, Basis())
        kind = materiality(sentences.get(entry.sentence_id, ""), entry.claim, noted.mechanism)
        ranked.append((kind, entry))
    # Contradictions first, each group by what matters most; the order of the story last.
    order = sorted(
        range(len(ranked)),
        key=lambda index: (
            ranked[index][1].judgement is not Judgement.CONTRADICTED,
            ranked[index][0],
            index,
        ),
    )
    findings = tuple(
        finding(
            ranked[index][1],
            ranked[index][0],
            sentences.get(ranked[index][1].sentence_id, ""),
            basis.get(ranked[index][1].sentence_id, Basis()),
        )
        for index in order[:FINDINGS]
    )
    return Verdict(decide(ranked), findings)


def finding(entry: Entry, kind: Materiality, sentence: str, noted: Basis) -> str:
    """One finding, from the fields of ``entry`` alone.

    The claimed and the found value are named apart only where they stand literally
    in the sentence or the claim, and in the quote: a value that code cannot point at
    is not repeated. The claim and the quote, which hold both, are always there.
    """
    evidence = entry.evidence
    assert evidence is not None
    # Whole: what stands in quotation marks is the quote, never a part of it.
    quote = evidence.quote
    values = ""
    claimed, found = noted.claimed.strip(), noted.found.strip()
    if (
        claimed
        and found
        # In the claim, which calls the company Target; the sentence may name it.
        and _stands_in(claimed, entry.claim)
        and _stands_in(found, evidence.quote)
    ):
        values = f" Claimed: {claimed}; found: {found}."
    return (
        f"{entry.sentence_id}, {entry.judgement.value} ({LABELS[kind]}).{values} "
        f'Claim: {entry.claim.rstrip(".")}. Source, {host_of(evidence.url)}: "{quote}"'
    )


def _stands_in(value: str, text: str) -> bool:
    """Whether ``value`` stands in ``text`` as whole words: "5" is not in "25%"."""
    pattern = r"(?<![^\W_])" + re.escape(fold(value)) + r"(?![^\W_])"
    return re.search(pattern, fold(text)) is not None


def host_of(url: str) -> str:
    """The host of ``url`` as a reader names a source, or the address itself."""
    host = urlsplit(url).hostname or ""
    return host.removeprefix("www.") or url
