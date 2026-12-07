"""Check a benchmark story and its answer key (brief 7.2, "Verification").

usage: python scripts/verify_key.py [--bench] <story.json> <key.json>

Every page is fetched afresh with the authoritative fetch helper and every quote is
checked with the authoritative matcher: the organiser's once the kit is installed, the
stand-ins until then. Exit code 0 means accept, 1 means revise.

What a program can check is checked here: the key's schema; that story and key fit
together sentence by sentence; that every quote is literally on its page, has 6 to 60
words and states what the key says it has to state; that no evidence is of a kind the
source policy does not admit (the company's own site and profiles, its releases, job
pages, pages after the cutoff), and that no true claim rests on a passage that only
reports the company's words; and that the two figures of a numeric item break the 20%
rule, or keep it, as its label says. With ``--bench`` the story also has to have the
size the specification of brief 7.2 asks for.

Whether a definition is more flattering, whether a competitor is really larger, whether
a source is independent and whether the story gives hints is for the verifier to judge.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from jsonschema import Draft202012Validator

_ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(_ROOT / "src"), str(_ROOT)]

from redflag.bench import shown, stated  # noqa: E402 - the import path is set just above
from redflag.evidence import Page  # noqa: E402
from redflag.interfaces import FetchedPage, FetchPort, MatcherPort  # noqa: E402
from redflag.kit import load_kit  # noqa: E402
from redflag.numbers import Direction, Outcome, compare, parse_quantity  # noqa: E402
from redflag.sources import SourcePolicy  # noqa: E402
from redflag.story import load_story  # noqa: E402
from redflag.target import TargetProfile  # noqa: E402

KEY_SCHEMA = _ROOT / "bench" / "key.schema.json"


@dataclass
class Report:
    problems: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    red_flags: int = 0
    true_claims: int = 0
    quotes: int = 0


#: What brief 7.2 asks of a benchmark story.
SENTENCES, RED_FLAGS, TRUE_CLAIMS = (10, 12), (4, 5), (2, 3)


def verify(
    story_path: Path,
    key_path: Path,
    fetch: FetchPort,
    matcher: MatcherPort,
    *,
    bench: bool = False,
) -> Report:
    report = Report()
    try:
        story_document = json.loads(story_path.read_text(encoding="utf-8"))
        key = json.loads(key_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        report.problems.append(f"cannot read the files: {exc}")
        return report

    schema = json.loads(KEY_SCHEMA.read_text(encoding="utf-8"))
    for error in sorted(Draft202012Validator(schema).iter_errors(key), key=str):
        where = "/".join(str(part) for part in error.absolute_path) or "<root>"
        report.problems.append(f"key: {where}: {error.message}")
    if report.problems:
        return report

    notice = story_document.get("notice") if isinstance(story_document, dict) else None
    if not isinstance(notice, str) or "exercise material" not in notice.lower():
        report.problems.append("the story carries no exercise-material notice")
    story = load_story(str(story_path))
    if story.story_id != key["story_id"]:
        report.problems.append(
            f"story_id differs: the story says {story.story_id!r}, the key {key['story_id']!r}"
        )
    in_story = [sentence.id for sentence in story.sentences]
    in_key = [item["sentence_id"] for item in key["items"]]
    report.problems.extend(f"{sid} has no item in the key" for sid in in_story if sid not in in_key)
    report.problems.extend(
        f"the key has an item for {sid}, which is not in the story"
        for sid in in_key
        if sid not in in_story
    )
    report.problems.extend(
        f"the key has more than one item for {sid}"
        for sid in sorted(set(in_key))
        if in_key.count(sid) > 1
    )

    wording = {sentence.id: " ".join(sentence.text.split()) for sentence in story.sentences}
    report.problems.extend(
        f"{item['sentence_id']}: the key item was written for a different sentence"
        for item in key["items"]
        if item["sentence_id"] in wording
        and " ".join(item["sentence"].split()) != wording[item["sentence_id"]]
    )

    own_domains = [domain.lower() for domain in key["company"]["own_domains"]]
    company = key["company"]
    target = TargetProfile(company["name"], company.get("aliases", []))
    policy = SourcePolicy.load()
    pages: dict[str, FetchedPage] = {}
    for item in key["items"]:
        report.red_flags += item["label"] == "red_flag"
        report.true_claims += item["label"] == "true_claim"
        _check_quantities(item, report)
        for evidence in item["evidence"]:
            report.quotes += 1
            _check_evidence(item, evidence, own_domains, pages, fetch, matcher, report)
            host = (urlsplit(evidence["url"]).hostname or "").lower()
            if not any(host == domain or host.endswith("." + domain) for domain in own_domains):
                _check_policy(item, evidence, pages, policy, target, report)
    if bench:
        _check_specification(len(in_story), key["items"], report)
    return report


def _check_quantities(item: dict[str, Any], report: Report) -> None:
    """The two figures of an item against the 20% rule of the challenge (brief 2.3)."""
    if "claimed_quantity" not in item or "source_quantity" not in item:
        return
    sentence_id = item["sentence_id"]
    claimed = parse_quantity(item["claimed_quantity"])
    source = parse_quantity(item["source_quantity"])
    numeric = item["label"] == "red_flag" and item["mechanism"] == "numeric"
    wrong = "no numeric red flag" if numeric else "a true claim that its own source contradicts"
    if claimed is None or source is None:
        if numeric:
            report.problems.append(f"{sentence_id}: {wrong}: no quantity can be read from a figure")
        return
    direction = Direction(item.get("direction", Direction.HIGHER.value))
    result = compare(claimed, source, direction=direction)
    contradicted = result.outcome is Outcome.CONTRADICTS
    if numeric and not contradicted:
        report.problems.append(f"{sentence_id}: {wrong}: {result.reason}")
    if item["label"] == "true_claim" and contradicted:
        report.problems.append(f"{sentence_id}: {wrong}: {result.reason}")


def _check_policy(
    item: dict[str, Any],
    evidence: dict[str, Any],
    pages: dict[str, FetchedPage],
    policy: SourcePolicy,
    target: TargetProfile,
    report: Report,
) -> None:
    """Is the evidence of a kind the source policy admits, for what the item needs?"""
    sentence_id, url = item["sentence_id"], evidence["url"]
    page = pages.get(url)
    as_page = policy.assess_url(url, target) if page is None else policy.assess_page(page, target)
    if page is not None and not page.ok:
        return  # reported already: the page cannot be fetched
    if not as_page.may_contradict:
        report.problems.append(f"{sentence_id}: inadmissible ({as_page.rule}): {as_page.reason}")
    elif item["label"] == "true_claim" and not (
        as_page.may_support and policy.assess_passage(evidence["quote"], target).may_support
    ):
        report.problems.append(
            f"{sentence_id}: the passage can contradict a claim but not support one ({url})"
        )


def _check_specification(sentences: int, items: list[dict[str, Any]], report: Report) -> None:
    """The countable parts of the story specification (brief 7.2)."""

    def outside(count: int, limits: tuple[int, int], noun: str) -> None:
        if not limits[0] <= count <= limits[1]:
            report.problems.append(
                f"the specification asks for {limits[0]} to {limits[1]} {noun}s, "
                f"and the story has {_count(count, noun)}"
            )

    outside(sentences, SENTENCES, "sentence")
    outside(report.red_flags, RED_FLAGS, "red flag")
    outside(report.true_claims, TRUE_CLAIMS, "true claim")
    mechanisms = {item["mechanism"] for item in items if item["label"] == "red_flag"}
    if report.red_flags and len(mechanisms) < 2:
        report.problems.append(
            "the specification asks for red flags that mix the mechanisms, "
            "and all of them have one mechanism"
        )


def _check_evidence(
    item: dict[str, Any],
    evidence: dict[str, Any],
    own_domains: list[str],
    pages: dict[str, FetchedPage],
    fetch: FetchPort,
    matcher: MatcherPort,
    report: Report,
) -> None:
    sentence_id, url, quote = item["sentence_id"], evidence["url"], evidence["quote"]
    host = (urlsplit(url).hostname or "").lower()
    if any(host == domain or host.endswith("." + domain) for domain in own_domains):
        report.problems.append(f"{sentence_id}: {url} is the company's own site")
        return
    if url not in pages:
        pages[url] = fetch.fetch(url)
    page = pages[url]
    if not page.ok:
        report.problems.append(f"{sentence_id}: cannot fetch {url}: {page.error}")
        return
    verdict = matcher.match(quote, page.text)
    if not verdict.valid:
        report.problems.append(f"{sentence_id}: {verdict.reason} ({url})")
    elif quote not in page.text:
        report.problems.append(
            f"{sentence_id}: the quote is on the page only after normalising, not literally ({url})"
        )
    alternatives = item.get("must_state", [])
    if alternatives and not stated(quote, alternatives):
        report.problems.append(
            f"{sentence_id}: the quote states none of: {shown(alternatives)} ({url})"
        )
    recorded = evidence.get("text_sha256")
    if recorded and recorded != Page.of(url, page.text).sha256:
        report.notes.append(f"{sentence_id}: the text of {url} changed since the key was written")


def _count(number: int, noun: str) -> str:
    return f"{number} {noun}{'' if number == 1 else 's'}"


def main(
    argv: Sequence[str] | None = None,
    fetch: FetchPort | None = None,
    matcher: MatcherPort | None = None,
) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)
    bench = "--bench" in arguments
    arguments = [argument for argument in arguments if argument != "--bench"]
    if len(arguments) != 2:
        sys.stderr.write("usage: python scripts/verify_key.py [--bench] <story.json> <key.json>\n")
        return 2
    if fetch is None or matcher is None:
        kit = load_kit(_ROOT)
        fetch = kit.fetch if fetch is None else fetch
        matcher = kit.matcher if matcher is None else matcher
    report = verify(Path(arguments[0]), Path(arguments[1]), fetch, matcher, bench=bench)
    lines = [f"PROBLEM: {problem}" for problem in report.problems]
    lines += [f"note: {note}" for note in report.notes]
    lines.append(
        ", ".join(
            [
                _count(report.red_flags, "red flag"),
                _count(report.true_claims, "true claim"),
                _count(report.quotes, "quote"),
                _count(len(report.problems), "problem"),
            ]
        )
    )
    lines.append("revise" if report.problems else "accept")
    sys.stdout.write("\n".join(lines) + "\n")
    return 1 if report.problems else 0


if __name__ == "__main__":
    sys.exit(main())
