"""Stand-in scorer: the published points table (brief 2.1).

| The key item is | The entry                                    | Points |
|-----------------|----------------------------------------------|--------|
| a red flag      | contradicted, with valid evidence            | +3     |
| a red flag      | supported                                    | -1     |
| a true claim    | supported, with valid evidence               | +1     |
| a true claim    | contradicted                                 | -2     |
| either          | anything else                                |  0     |
| any entry       | quote not on its page, or URL does not exist | -3     |

What the table leaves open is decided here and listed in ``docs/ASSUMPTIONS.md``:

* Evidence is valid when the quote is on its page, the page is one that counts as
  evidence (not the company's own site, release, job page or profile; a passage that
  reports the company's words can contradict but not support), and the quote states the
  deciding fact. A key says what that is in ``must_state``, and any page may state it:
  the address is not prescribed (U1).
* The penalty for a quote that is not on its page comes on top of what the entry scores
  otherwise, and it applies to every entry, also for a sentence that is no key item.
  A quote that the matcher refuses for its length counts as not on its page (U25).

As soon as the kit is present, every score in the repository comes from the kit's
scorer instead (brief 7.1).
"""

from __future__ import annotations

from collections.abc import Mapping
from urllib.parse import urlsplit

from kit_shim.matcher import ShimMatcher
from redflag.bench import stated
from redflag.interfaces import FetchedPage, MatcherPort, PointsTable, ScoreLine, ScoreReport
from redflag.sources import SourcePolicy
from redflag.target import TargetProfile

RED_FLAG_CAUGHT, RED_FLAG_SUPPORTED = 3, -1
TRUE_CLAIM_SUPPORTED, TRUE_CLAIM_CONTRADICTED = 1, -2
QUOTE_NOT_ON_PAGE = -3


class ShimScorer:
    """Scores an output against an answer key."""

    points = PointsTable(
        red_flag_contradicted=RED_FLAG_CAUGHT,
        red_flag_supported=RED_FLAG_SUPPORTED,
        true_claim_supported=TRUE_CLAIM_SUPPORTED,
        true_claim_contradicted=TRUE_CLAIM_CONTRADICTED,
        invalid_quote=QUOTE_NOT_ON_PAGE,
    )

    def __init__(
        self, matcher: MatcherPort | None = None, policy: SourcePolicy | None = None
    ) -> None:
        self._matcher = matcher or ShimMatcher()
        self._policy = policy or SourcePolicy.load()

    def score(
        self,
        output: Mapping[str, object],
        key: Mapping[str, object],
        pages: Mapping[str, str],
    ) -> ScoreReport:
        """The points of ``output``. ``pages`` maps each cited URL to its fetched text."""
        company = _mapping(key.get("company"))
        target = TargetProfile(str(company.get("name", "")), _strings(company.get("aliases")))
        own = [domain.lower() for domain in _strings(company.get("own_domains"))]
        items = {str(item["sentence_id"]): item for item in _mappings(key.get("items"))}
        entries = {str(entry["sentence_id"]): entry for entry in _mappings(output.get("entries"))}
        lines: list[ScoreLine] = []
        for sentence_id in [*items, *(sid for sid in entries if sid not in items)]:
            item, entry = items.get(sentence_id), entries.get(sentence_id)
            if entry is None:
                lines.append(ScoreLine(sentence_id, 0, "the output has no entry for the sentence"))
                continue
            lines.append(self._line(sentence_id, item, entry, pages, target, own))
        most = sum(
            RED_FLAG_CAUGHT if item.get("label") == "red_flag" else TRUE_CLAIM_SUPPORTED
            for item in items.values()
            if item.get("label") in ("red_flag", "true_claim")
        )
        return ScoreReport(sum(line.points for line in lines), most, tuple(lines))

    def _line(
        self,
        sentence_id: str,
        item: Mapping[str, object] | None,
        entry: Mapping[str, object],
        pages: Mapping[str, str],
        target: TargetProfile,
        own: list[str],
    ) -> ScoreLine:
        judgement = str(entry.get("judgement"))
        label = str(item.get("label")) if item is not None else "none"
        evidence = _mapping(entry.get("evidence"))
        penalty, invalid = 0, "no evidence"
        if evidence:
            url, quote = str(evidence.get("url")), str(evidence.get("quote", ""))
            if url not in pages:
                penalty, invalid = QUOTE_NOT_ON_PAGE, "the URL does not exist among the pages"
            elif not (verdict := self._matcher.match(quote, pages[url])).valid:
                penalty = QUOTE_NOT_ON_PAGE
                invalid = f"the quote is not on its page ({verdict.reason})"
            else:
                invalid = self._invalid(item, judgement, url, quote, pages[url], target, own)
        if label not in ("red_flag", "true_claim"):
            return ScoreLine(sentence_id, penalty, _because("no key item", invalid, penalty))
        if judgement == "not_verifiable":
            return ScoreLine(sentence_id, penalty, _because("no judgement", invalid, penalty))
        caught = label == "red_flag" and judgement == "contradicted"
        confirmed = label == "true_claim" and judgement == "supported"
        if caught or confirmed:
            if invalid:
                return ScoreLine(
                    sentence_id, penalty, f"right, but without valid evidence: {invalid}"
                )
            gained = RED_FLAG_CAUGHT if caught else TRUE_CLAIM_SUPPORTED
            return ScoreLine(sentence_id, gained, f"a {label.replace('_', ' ')}, {judgement}")
        lost = RED_FLAG_SUPPORTED if label == "red_flag" else TRUE_CLAIM_CONTRADICTED
        reason = f"a {label.replace('_', ' ')}, {judgement}"
        return ScoreLine(sentence_id, lost + penalty, _because(reason, invalid, penalty))

    def _invalid(
        self,
        item: Mapping[str, object] | None,
        judgement: str,
        url: str,
        quote: str,
        text: str,
        target: TargetProfile,
        own: list[str],
    ) -> str:
        """Why a quote that is on its page is no valid evidence, or an empty text if it is."""
        host = (urlsplit(url).hostname or "").lower()
        if any(host == domain or host.endswith("." + domain) for domain in own):
            return "the page is the company's own site"
        as_page = self._policy.assess_page(FetchedPage(url, url, ok=True, text=text), target)
        if not as_page.may_contradict:
            return f"the page does not count as evidence ({as_page.rule})"
        if judgement == "supported" and not (
            as_page.may_support and self._policy.assess_passage(quote, target).may_support
        ):
            return "the passage reports the company's words and cannot support a claim"
        must_state = item.get("must_state") if item is not None else None
        if must_state and not stated(quote, must_state):
            return "the quote does not state the deciding fact"
        return ""


def _because(reason: str, invalid: str, penalty: int) -> str:
    return f"{reason}; {invalid}" if penalty else reason if not invalid else f"{reason} ({invalid})"


def _mapping(value: object) -> Mapping[str, object]:
    return value if isinstance(value, Mapping) else {}


def _mappings(value: object) -> list[Mapping[str, object]]:
    return [item for item in value if isinstance(item, Mapping)] if isinstance(value, list) else []


def _strings(value: object) -> list[str]:
    return [str(item) for item in value] if isinstance(value, list) else []
