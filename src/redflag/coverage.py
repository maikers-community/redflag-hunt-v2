"""How far a run's answer carries: what stands behind a judgement, and what is left open.

A run gives each statement one of three judgements. A reader of its report needs more
than that, and analysts' reports give more (the look at how due diligence is written
up, journal of 5 December 2026):

- how many independent sources stand behind a judgement, and whether any says otherwise;
- for a statement that stays open: why (nothing was found, only the company's own word
  was found, the pages found are about something else, the sources disagree), each
  told apart, in a sentence;
- whether a "yes" stands on a pitch that was checked, or on one that mostly could not be.

Everything here is read from what a run left behind: its entries and its trace. No
model is asked, nothing is fetched, and no judgement is changed. The output of a run is
what it was; this is for the report.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

from redflag.judge import SHORT_OF_LIMIT

_STANCE = {"supported": "supports", "contradicted": "contradicts"}

# --- What stands behind a judgement ---------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Strength:
    """The sources of a judged statement, counted by the sites they are on."""

    #: Sites whose passage was judged the way the entry is, the cited one among them.
    agree: int
    #: Sites whose passage was judged the other way.
    oppose: int
    #: The cited page is one of a service that publishes modelled estimates.
    estimate: bool = False

    def line(self) -> str:
        """In words, for a reader: "3 independent sources agree; 1 says otherwise"."""
        said = "one source" if self.agree <= 1 else f"{self.agree} independent sources agree"
        if self.oppose:
            said += f"; {self.oppose} say{'s' if self.oppose == 1 else ''} otherwise"
        if self.estimate:
            said += "; the cited figure is a modelled estimate"
        return said


def _host(url: object) -> str:
    return urlsplit(str(url or "")).netloc.removeprefix("www.")


def _speaks(signal: Mapping[str, Any]) -> bool:
    """A passage that reports the company's own word can contradict and cannot support."""
    return bool(signal.get("independent")) or signal.get("stance") == "contradicts"


def strength(entry: Mapping[str, Any], events: Sequence[Mapping[str, Any]]) -> Strength | None:
    """What stands behind a judged entry; ``None`` for one without evidence."""
    stance = _STANCE.get(str(entry.get("judgement")))
    evidence = entry.get("evidence")
    if stance is None or not isinstance(evidence, dict):
        return None
    judged = [
        e for e in events if e.get("kind") == "judgement" and isinstance(e.get("signal"), dict)
    ]
    cited = next((e for e in reversed(judged) if e.get("url") == evidence.get("url")), None)
    fact = (cited.get("answers") or {}).get("fact") if cited else None
    agree: set[str] = {_host(evidence.get("url"))}
    oppose: set[str] = set()
    for event in judged:
        signal = event["signal"]
        if (event.get("answers") or {}).get("fact") != fact or not _speaks(signal):
            continue
        (agree if signal.get("stance") == stance else oppose).add(_host(event.get("url")))
    estimate = bool(cited and cited["signal"].get("estimate"))
    return Strength(len(agree), len(oppose - agree), estimate)


# --- Why a statement is open ----------------------------------------------------------------------

NO_FACT = "no fact"
NO_TIME = "no time"
DISAGREE = "disagree"
OWN_WORD = "own word"
BESIDE = "beside the point"
SHORT_OF_LINE = "short of the line"
OWN_PAGES = "own pages"
NOTHING = "nothing"

#: A few words for the list of statements, by the kind of reason.
SHORT = {
    NO_FACT: "Not a fact that a source could settle.",
    NO_TIME: "The run's time ended before this was researched.",
    DISAGREE: "Independent sources disagree.",
    OWN_WORD: "Only the company's own statement was found, repeated by others.",
    BESIDE: "Pages on the subject were found; none settles this statement.",
    SHORT_OF_LINE: "A source gives a figure close to the claimed one, and below the line "
    "the claim draws.",
    OWN_PAGES: "Only the company's own pages state it.",
    NOTHING: "No page that speaks to it was found.",
}
_OWN_STATEMENT = "repeats the Target's own statement"
_OWN_TEXT = "the Target's own text"
_GENERIC = ("no validated evidence", "nothing to gain", "out of time")


@dataclass(frozen=True, slots=True)
class OpenPoint:
    """A statement without a judgement, and why it has none."""

    sentence_id: str
    kind: str
    #: Why it is open, in a sentence or two. May hold words of a model (a judge's reason).
    reason: str

    @property
    def short(self) -> str:
        return SHORT[self.kind]


def open_point(entry: Mapping[str, Any], events: Sequence[Mapping[str, Any]]) -> OpenPoint | None:
    """Why ``entry`` has no judgement; ``None`` if it has one."""
    if str(entry.get("judgement")) in _STANCE:
        return None
    sentence_id = str(entry.get("sentence_id"))
    claim: Mapping[str, Any] = next((e for e in events if e.get("kind") == "claim"), {})
    if claim.get("checkable") is False:
        return OpenPoint(
            sentence_id,
            NO_FACT,
            "It states an aim, an opinion or a description: nothing that a source outside the "
            "company could confirm or refute.",
        )
    searches = sum(1 for e in events if e.get("kind") == "search")
    read = sum(1 for e in events if e.get("kind") == "fetch" and e.get("ok"))
    looked = f"{searches} search{'es' if searches != 1 else ''}, {read} pages read"
    judged = [e for e in events if e.get("kind") == "judgement"]
    stances = {
        e["signal"].get("stance")
        for e in judged
        if isinstance(e.get("signal"), dict) and _speaks(e["signal"])
    }
    decision: Mapping[str, Any] = next(
        (e for e in reversed(events) if e.get("kind") == "decision"), {}
    )
    said = str(decision.get("reason") or "")
    if said == "out of time" or (not searches and not judged):
        return OpenPoint(sentence_id, NO_TIME, "It was not researched: the run's time ended.")
    if {"supports", "contradicts"} <= stances:
        return OpenPoint(
            sentence_id,
            DISAGREE,
            "Independent sources were found on both sides, and neither side outweighs the "
            f"other ({len(judged)} passages judged).",
        )
    own = sum(1 for e in judged if _OWN_STATEMENT in str(e.get("reason") or ""))
    if own and own * 2 >= len(judged):
        return OpenPoint(
            sentence_id,
            OWN_WORD,
            f"{own} page{'s' if own != 1 else ''} repeat{'s' if own == 1 else ''} what the "
            "company says about itself. A statement of the company, repeated by others, does "
            "not confirm itself; no source with data of its own was found.",
        )
    short = [
        str(e.get("reason"))
        for e in judged
        if str(e.get("reason") or "").startswith(SHORT_OF_LIMIT)
    ]
    if short:
        return OpenPoint(
            sentence_id,
            SHORT_OF_LINE,
            f"{short[0]}. It neither shows that the line was crossed nor contradicts the "
            "statement: the difference is within the tolerance of 20%.",
        )
    if judged:
        # What a judge wrote about a passage, in its own sentence. Not the short phrases
        # with which code sets a passage aside ("the passage is about another entity").
        written = [
            reason
            for reason in (said, *(str(e.get("reason") or "") for e in judged))
            if reason[:1].isupper() and not reason.startswith(_GENERIC)
        ]
        why = written[0] if written else ""
        reason = (
            f"{len(judged)} passage{'s' if len(judged) != 1 else ''} on the subject "
            f"{'were' if len(judged) != 1 else 'was'} judged, and none settles this statement."
        )
        return OpenPoint(sentence_id, BESIDE, f"{reason} {why}".strip())
    own_pages = sum(
        1 for e in events if e.get("kind") == "skipped" and _OWN_TEXT in str(e.get("reason") or "")
    )
    if own_pages:
        return OpenPoint(
            sentence_id,
            OWN_PAGES,
            f"The company's own pages state it; no independent page does ({looked}).",
        )
    return OpenPoint(sentence_id, NOTHING, f"No page that speaks to it was found ({looked}).")


# --- The verdict, qualified -----------------------------------------------------------------------


def qualifier(decision: str, *, total: int, left_open: int, supported: int, single: int) -> str:
    """A sentence that says what a "yes" stands on, where it stands on little.

    The decision is the run's and stays what it is (yes or no, as the challenge asks).
    """
    if decision != "yes" or not total:
        return ""
    if left_open * 2 > total:
        return (
            "With reservations: most of the pitch could not be checked against an independent "
            "source. Nothing was found against it, and little for it."
        )
    if supported and single * 2 > supported:
        return "With a note: most of the supported statements rest on a single source each."
    return ""
