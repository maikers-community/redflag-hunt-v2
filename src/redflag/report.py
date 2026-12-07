"""The analyst report of a run (stage S10, brief 6.12): one HTML file, nothing beside it.

Built from what a run leaves in its directory: the output, the run log (with the text
of every cited page) and the trace. No model is asked and nothing is fetched.

The story is the entry point. Each sentence is a link to its claim card, and the card
shows the quote, highlighted, inside a few lines of its page: one step from the story
to the quote. Cards are shown and hidden by the address of the page (``:target``), so
the file needs no script and opens offline.

What a model wrote (claims, reasons, what a passage says) is shown with every name of
the company replaced by "Target"; quotes and addresses stay as they are (brief 2.2).
"""

from __future__ import annotations

import html
import json
import re
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from redflag.coverage import open_point, qualifier, strength
from redflag.folding import fold
from redflag.output import atomic_write_text
from redflag.story import load_story

REPORT_NAME = "report.html"
#: How much of a page is shown on each side of a quote.
CONTEXT_CHARS = 420
#: What a tier of brief 6.4 is, and why a page of it may be cited.
TIERS = {
    1: "tier 1, a primary source: a register, filed accounts, a statistics office or a regulator",
    2: "tier 2, an independent source with data or reporting of its own",
    3: "tier 3, an independent page that no list names: trade press, local press, a specialist",
    4: "tier 4, a service that publishes modelled estimates",
}
SPEAKERS = {
    "source": "the page states the fact in its own voice or from a third party's data",
    "reported": "the page reports what the company says about itself: it can contradict, "
    "it cannot support",
    "unclear": "who states the fact is unclear: treated as the company's statement, which can "
    "contradict and cannot support",
}
JUDGEMENTS = {
    "supported": "supported",
    "contradicted": "contradicted",
    "not_verifiable": "not verifiable",
}

# One colour for each judgement and no other accent (brief 6.12). Dark enough on white
# for a projector: each has a contrast of more than 7 to 1.
STYLE = """
:root { --supported: #0b5d1e; --contradicted: #8f1010; --open: #4a4a4a; }
* { box-sizing: border-box; }
html { font-size: 18px; }
body { margin: 0; padding: 1.5rem 2rem 4rem; color: #111; background: #fff;
  font-family: system-ui, -apple-system, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
  line-height: 1.5; }
main { max-width: 68rem; margin: 0 auto; }
h1 { font-size: 1.5rem; margin: 0 0 0.25rem; }
h2 { font-size: 1.15rem; margin: 2rem 0 0.5rem; border-bottom: 2px solid #111; }
h3 { font-size: 1rem; margin: 1.25rem 0 0.25rem; }
p { margin: 0.4rem 0; }
a { color: inherit; }
.facts, .small { font-size: 0.9rem; }
.lead { font-size: 1rem; margin: 0 0 0.75rem; }
nav { position: sticky; top: 0; background: #fff; border-bottom: 2px solid #111;
  padding: 0.5rem 0; margin: 0 0 1rem; font-weight: 600; }
nav a { margin-right: 1.5rem; }
.jump { margin-top: 0.4rem; font-size: 0.9rem; }
.jump a { display: inline-block; margin: 0 0.3rem 0.2rem 0; padding: 0 0.45rem;
  border: 2px solid var(--open); color: var(--open); text-decoration: none;
  font-weight: 700; }
.jump a.supported { border-color: var(--supported); color: var(--supported); }
.jump a.contradicted { border-color: var(--contradicted); color: var(--contradicted); }
.jump a:hover, .jump a:focus { background: #eee; }
.step { display: flex; justify-content: space-between; gap: 1rem; }
h2, section.card { scroll-margin-top: 6rem; }
ol.story { list-style: none; margin: 0; padding: 0; border-top: 1px solid #111; }
ol.story li { margin: 0; border-left: 0.5rem solid var(--open); border-bottom: 1px solid #111; }
ol.story li.supported { border-left-color: var(--supported); }
ol.story li.contradicted { border-left-color: var(--contradicted); }
ol.story a { display: grid; grid-template-columns: 11rem 1fr; column-gap: 1rem;
  padding: 0.6rem 0.75rem; text-decoration: none; }
ol.story a:hover, ol.story a:focus { background: #eee; }
ol.story .mark { text-transform: uppercase; letter-spacing: 0.03em; }
ol.story .said { display: block; font-size: 1.05rem; }
ol.story .answer { display: block; font-size: 0.9rem; margin-top: 0.15rem; }
.mark { font-weight: 700; }
.big { font-size: 1.6rem; font-weight: 700; margin: 0.25rem 0 0.5rem; }
.counts span { margin-right: 1.25rem; }
.verdict ol { list-style: none; margin: 0.5rem 0 0; padding: 0; }
.verdict li { border-top: 1px solid #111; padding: 0.5rem 0; }
.verdict li a { text-decoration: none; display: block; }
.verdict li a:hover, .verdict li a:focus { background: #eee; }
.verdict li span { display: block; }
.verdict li .quiet { font-size: 0.9rem; }
.statement { font-size: 1.25rem; margin: 0.25rem 0 0.75rem; }
.compare { display: grid; grid-template-columns: 1fr 1fr; column-gap: 1rem; margin: 0.5rem 0 1rem; }
.compare div { border: 2px solid #111; padding: 0.5rem 0.9rem; }
.compare .label { font-size: 0.9rem; text-transform: uppercase; letter-spacing: 0.03em; }
.compare .value { font-size: 1.3rem; font-weight: 700; overflow-wrap: anywhere; }
summary { cursor: pointer; font-weight: 600; margin: 1rem 0 0.25rem; }
table.open th { width: auto; }
table.open td:first-child { width: 42%; }
.qualifier { font-size: 1.1rem; font-weight: 600; margin: 0 0 0.75rem; }
.supported .mark, .mark.supported { color: var(--supported); }
.contradicted .mark, .mark.contradicted { color: var(--contradicted); }
.not_verifiable .mark, .mark.not_verifiable { color: var(--open); }
section.card { display: none; border: 2px solid #111; padding: 0.75rem 1.25rem 1.25rem;
  margin: 1.5rem 0; }
section.card:target { display: block; }
table { border-collapse: collapse; width: 100%; margin: 0.5rem 0; }
th, td { border: 1px solid #111; padding: 0.35rem 0.6rem; text-align: left;
  vertical-align: top; }
th { width: 12rem; font-weight: 600; background: #f2f2f2; }
blockquote { margin: 0.5rem 0; padding: 0.6rem 0.9rem; border: 1px solid #111;
  white-space: pre-wrap; overflow-wrap: anywhere; }
mark { background: #fff; color: #111; font-weight: 700; text-decoration: underline;
  text-decoration-thickness: 0.2em; }
.contradicted mark { text-decoration-color: var(--contradicted); }
.supported mark { text-decoration-color: var(--supported); }
ul.trail { margin: 0.25rem 0; padding-left: 1.2rem; }
ul.trail li { overflow-wrap: anywhere; }
.verdict { border: 2px solid #111; padding: 0.5rem 1.25rem 1rem; }
"""


#: Stays at the top of the window while the page is scrolled: where one is, and the
#: way back, from anywhere on the page. Links only, so that it needs no script.
NAV = (
    '<nav id="nav"><a href="#verdict">1. Verdict</a><a href="#story">2. Statements</a>'
    '<a href="#open">3. Open statements</a><a href="#cards">4. Evidence</a></nav>'
)


class ReportError(Exception):
    """The directory holds no run a report can be built from."""


def build(
    run_dir: Path, *, root: Path | None = None, sentences: Mapping[str, str] | None = None
) -> Path:
    """Write the report of the run in ``run_dir`` into it. Returns the file.

    ``sentences`` are the texts of the story by their ID; without them the story is
    read again from where the run log says it was, relative to ``root``.
    """
    try:
        output = json.loads((run_dir / "output.json").read_text(encoding="utf-8"))
        log = json.loads((run_dir / "run_log.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise ReportError(f"{run_dir} holds no output and run log: {error}") from error
    events = _events(run_dir / "trace.jsonl")
    if sentences is None:
        sentences = _sentences(log, root or Path.cwd())
    path = run_dir / REPORT_NAME
    atomic_write_text(path, render(output, log, events, sentences))
    return path


def render(
    output: Mapping[str, Any],
    log: Mapping[str, Any],
    events: Sequence[Mapping[str, Any]],
    sentences: Mapping[str, str],
) -> str:
    """The report as one HTML document."""
    names = [str(name) for name in log.get("target_names") or [] if str(name).strip()]
    pages = {page["url"]: page for page in log.get("cited_pages") or [] if "url" in page}
    by_sentence: dict[str, list[Mapping[str, Any]]] = {}
    for event in events:
        if isinstance(event.get("sentence"), str):
            by_sentence.setdefault(event["sentence"], []).append(event)
    entries = [entry for entry in output.get("entries") or [] if isinstance(entry, dict)]
    story = "\n".join(
        _line(entry, sentences, by_sentence.get(entry["sentence_id"], []), names)
        for entry in entries
    )
    order = [str(entry["sentence_id"]) for entry in entries]
    cards = "\n".join(
        _card(
            entry,
            sentences,
            by_sentence.get(entry["sentence_id"], []),
            pages,
            names,
            before=order[place - 1] if place else "",
            after=order[place + 1] if place + 1 < len(order) else "",
        )
        for place, entry in enumerate(entries)
    )
    story_id = _text(str(output.get("story_id") or "story"))
    title = f"Analyst report: {story_id}"
    return (
        "<!doctype html>\n"
        f'<html lang="en"><head><meta charset="utf-8"><title>{title}</title>\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"<style>{STYLE}</style></head>\n<body><main>\n"
        f"{_bar(entries)}\n"
        f"<h1>{title}</h1>\n"
        '<p class="lead">A pitch, checked statement by statement against independent sources. '
        "The company is called Target throughout, as the rules of the challenge ask.</p>\n"
        f"{_facts(log, entries)}\n"
        f'<h2 id="verdict">1. The verdict</h2>\n'
        f"{_verdict(output.get('verdict') or {}, names, entries, by_sentence)}\n"
        '<h2 id="story">2. The pitch, statement by statement</h2>\n'
        '<p class="small">On the left the result of the check, on the right the statement '
        "of the pitch and, below it, what the source says. Choose a statement to see its "
        "evidence.</p>\n"
        f"{_kinds(entries, by_sentence)}"
        f'<ol class="story">\n{story}\n</ol>\n'
        '<h2 id="open">3. Open statements</h2>\n'
        f"{_open_points(entries, sentences, by_sentence, names)}\n"
        '<h2 id="cards">4. The evidence for a statement</h2>\n'
        '<p class="small">Choose a statement above: its evidence opens here, with the quote '
        "marked on its page.</p>\n"
        f"{cards}\n</main></body></html>\n"
    )


# --- Parts ----------------------------------------------------------------------------------------


def _bar(entries: Sequence[Mapping[str, Any]]) -> str:
    """The bar that stays in view: the parts of the page, and below them one mark
    for every statement, in the colour of its result, that opens its evidence. From
    anywhere on the page every statement is one step away."""
    marks = "".join(
        f'<a class="{_judgement(entry)}" href="#card-{_text(str(entry["sentence_id"]))}" '
        f'title="{JUDGEMENTS[_judgement(entry)]}">{_text(str(entry["sentence_id"]))}</a>'
        for entry in entries
    )
    jump = f'<div class="jump" id="jump">{marks}</div>' if marks else ""
    return NAV.replace("</nav>", f"{jump}</nav>")


def _judgement(entry: Mapping[str, Any]) -> str:
    judgement = str(entry.get("judgement", "not_verifiable"))
    return judgement if judgement in JUDGEMENTS else "not_verifiable"


def _dict(value: object) -> Mapping[str, Any]:
    return value if isinstance(value, dict) else {}


def _legend() -> str:
    return " ".join(f'<span class="mark {key}">{label}</span>' for key, label in JUDGEMENTS.items())


def _facts(log: Mapping[str, Any], entries: Sequence[Mapping[str, Any]]) -> str:
    counts = _dict(log.get("counts"))
    cost = _dict(log.get("cost"))
    judged = {
        key: sum(1 for entry in entries if entry.get("judgement") == key) for key in JUDGEMENTS
    }
    parts = [
        f"run {_text(str(log.get('run_id', '')))}",
        f"{_number(log.get('runtime_s'))} s",
        f"{_number(cost.get('total_usd'), 2)} USD",
        f"{counts.get('pages_fetched', 0)} pages read",
        f"{counts.get('searches', 0)} searches",
        f"{counts.get('model_calls', 0)} model calls",
        f"{len(entries)} sentences: {judged['contradicted']} contradicted, "
        f"{judged['supported']} supported, {judged['not_verifiable']} not verifiable",
    ]
    status = str(log.get("status", ""))
    if status and status != "completed":
        parts.append(f"status: {_text(status)}")
    return f'<p class="facts" id="run-facts">{" · ".join(parts)}</p>'


def _verdict(
    verdict: Mapping[str, Any],
    names: Sequence[str],
    entries: Sequence[Mapping[str, Any]] = (),
    by_sentence: Mapping[str, Sequence[Mapping[str, Any]]] | None = None,
) -> str:
    decision = str(verdict.get("decision", "no"))
    by_sentence = by_sentence or {}
    behind = [
        found
        for entry in entries
        if entry.get("judgement") == "supported"
        and (found := strength(entry, by_sentence.get(str(entry.get("sentence_id")), [])))
    ]
    single = sum(1 for found in behind if found.agree <= 1)
    said = qualifier(
        decision,
        total=len(entries),
        left_open=sum(1 for entry in entries if entry.get("judgement") not in _SETTLED),
        supported=len(behind),
        single=single,
    )
    qualified = f'<p class="qualifier" id="qualifier">{_text(said)}</p>\n' if said else ""
    findings = [str(finding) for finding in verdict.get("findings") or []]
    items = "\n".join(f"<li>{_finding(finding, names)}</li>" for finding in findings)
    listed = (
        f'<p class="small">The three findings that matter most:</p>\n<ol>\n{items}\n</ol>'
        if items
        else "<p>No finding: nothing was verified.</p>"
    )
    counts = " ".join(
        f'<span class="mark {key}">'
        f"{sum(1 for entry in entries if entry.get('judgement') == key)} {label}</span>"
        for key, label in JUDGEMENTS.items()
    )
    return (
        '<div class="verdict">\n'
        "<p>Take the company to the next stage?</p>\n"
        f'<p class="big">{_text(decision.capitalize())}.</p>\n'
        f"{qualified}"
        f'<p class="counts">Of {len(entries)} statements: {counts}</p>\n'
        f"{_coverage(entries, len(behind), single)}\n"
        f"{listed}\n</div>"
    )


_SETTLED = ("supported", "contradicted")


def _coverage(entries: Sequence[Mapping[str, Any]], supported: int = 0, single: int = 0) -> str:
    """How much of the pitch an independent source settled, in a sentence.

    A verdict of "yes" with nothing contradicted reads the same whether every statement
    was confirmed or hardly any could be checked. This line says which.
    """
    settled = sum(1 for entry in entries if entry.get("judgement") in ("supported", "contradicted"))
    left = len(entries) - settled
    if not entries:
        return ""
    thin = (
        f" Of the {supported} supported statements, {single} rest{'s' if single == 1 else ''} "
        "on a single source."
        if single and supported
        else ""
    )
    if not left:
        return f'<p id="coverage">Every statement was settled by an independent source.{thin}</p>'
    return (
        f'<p id="coverage">An independent source settled {settled} of {len(entries)} statements. '
        + (
            "The other one rests on the company's own word: no independent source that "
            "confirms or refutes it was found."
            if left == 1
            else f"The other {left} rest on the company's own word: no independent source "
            "that confirms or refutes them was found."
        )
        + f"{thin} Section 3 says why each is open.</p>"
    )


def _open_points(
    entries: Sequence[Mapping[str, Any]],
    sentences: Mapping[str, str],
    by_sentence: Mapping[str, Sequence[Mapping[str, Any]]],
    names: Sequence[str],
) -> str:
    """The statements without a judgement, each with why it is open. A table, so that
    its links are no entries of the story."""
    points = [
        (entry, found)
        for entry in entries
        if (found := open_point(entry, by_sentence.get(str(entry.get("sentence_id")), [])))
        is not None
    ]
    if not points:
        return '<p id="open-points">Nothing is open: every statement has a judgement.</p>'
    rows = "\n".join(
        "<tr>"
        f'<td><a href="#card-{_text(point.sentence_id)}">{_text(point.sentence_id)}</a> '
        f"{_prose(sentences.get(point.sentence_id) or str(entry.get('claim', '')), names)}</td>"
        f"<td>{_prose(point.reason, names)}</td>"
        "</tr>"
        for entry, point in points
    )
    return (
        '<p class="small">A statement that stays open is not refuted: nothing outside the '
        "company confirms it, and nothing contradicts it.</p>\n"
        '<table class="open" id="open-points">\n'
        "<tr><th>Statement</th><th>Why it is open</th></tr>\n"
        f"{rows}\n</table>"
    )


#: The parts of a finding as ``redflag.verdict`` writes it, in its order.
_FINDING = re.compile(
    r"^(?P<head>[^.]*\.)(?P<values> Claimed: .*?)?(?P<claim> Claim: .*?)?(?P<source> Source, .*)?$",
    re.DOTALL,
)


def _finding(finding: str, names: Sequence[str]) -> str:
    """A finding with a link to its card, each of its parts on a line of its own. Its
    claim is prose that a model wrote; the values, the host of the source and the quote
    are left as they are."""
    parts = _FINDING.match(finding)
    sentence_id = finding.split(",", 1)[0].strip()
    judgement = next((key for key in JUDGEMENTS if f", {key}" in finding.split(".", 1)[0]), "")
    if parts is None or not parts["head"].strip():
        head, mark, rest = finding.partition(" Source, ")
        before, claim_mark, claim = head.partition(" Claim: ")
        shown = _text(before + claim_mark) + _prose(claim, names) + _text(mark + rest)
    else:
        claim = (parts["claim"] or "").strip()
        shown = f'<span class="mark {judgement}">{_text(parts["head"])}</span>'
        if parts["values"]:
            shown += f"<span>{_text(parts['values'])}</span>"
        if claim:
            shown += (
                f"<span>{_text(' Claim: ')}{_prose(claim.removeprefix('Claim: '), names)}</span>"
            )
        if parts["source"]:
            shown += f'<span class="quiet">{_text(parts["source"])}</span>'
    if re.fullmatch(r"[A-Za-z0-9_-]{1,12}", sentence_id):
        return f'<a href="#card-{sentence_id}">{shown}</a>'
    return shown


def _line(
    entry: Mapping[str, Any],
    sentences: Mapping[str, str],
    events: Sequence[Mapping[str, Any]],
    names: Sequence[str],
) -> str:
    sentence_id = str(entry["sentence_id"])
    judgement = str(entry.get("judgement", "not_verifiable"))
    if judgement not in JUDGEMENTS:
        judgement = "not_verifiable"
    text = sentences.get(sentence_id) or str(entry.get("claim", ""))
    return (
        f'<li class="{judgement}"><a href="#card-{_text(sentence_id)}">'
        f'<span class="mark">{_text(sentence_id)} · {JUDGEMENTS.get(judgement, judgement)}</span> '
        f'<span><span class="said">{_prose(text, names)}</span>'
        f'<span class="answer">{_answer(entry, events, names)}</span></span></a></li>'
    )


def _judged(entry: Mapping[str, Any], events: Sequence[Mapping[str, Any]]) -> Mapping[str, Any]:
    """The judgement of the quote an entry cites, as the trace has it; empty without one."""
    url = _dict(entry.get("evidence")).get("url")
    if not url:
        return {}
    return next(
        (e for e in reversed(events) if e.get("kind") == "judgement" and e.get("url") == url), {}
    )


#: What kind of source a tier is, in two words: said beside every source, so that a
#: reader sees at a glance what an answer rests on.
KINDS = {1: "primary source", 2: "established source", 3: "unlisted site"}
ESTIMATE = "modelled estimate"
KINDS_LEGEND = (
    "A primary source is a register, a filing, an authority or a statistics office. An "
    "established source is on the list of press, analysts and encyclopaedias with "
    "reporting or data of their own. An unlisted site is any other independent page: "
    "trade press, a portal, a blog. A modelled estimate is a service's guess."
)


def _kind(judged: Mapping[str, Any]) -> str:
    """The kind of the source of a judged quote, from what the run weighed it as."""
    signal = _dict(judged.get("signal"))
    if signal.get("estimate") is True:
        return ESTIMATE
    tier = signal.get("tier")
    return KINDS.get(tier if isinstance(tier, int) else 3, KINDS[3])


def _kinds(entries: Sequence[Mapping[str, Any]], by_sentence: Mapping[str, Any]) -> str:
    """How many of the cited sources are of each kind, and what the kinds are."""
    counts: dict[str, int] = {}
    for entry in entries:
        if _dict(entry.get("evidence")):
            events = by_sentence.get(str(entry.get("sentence_id")), [])
            kind = _kind(_judged(entry, events))
            counts[kind] = counts.get(kind, 0) + 1
    if not counts:
        return ""
    said = ", ".join(
        f"{counts[kind]} {kind}{'s' if counts[kind] != 1 else ''}"
        for kind in (*KINDS.values(), ESTIMATE)
        if kind in counts
    )
    return (
        f'<p class="small" id="source-kinds">The sources cited: {_text(said)}. '
        f"{_text(KINDS_LEGEND)}</p>\n"
    )


def _host(url: str) -> str:
    return urlsplit(url).netloc.removeprefix("www.")


def _answer(
    entry: Mapping[str, Any], events: Sequence[Mapping[str, Any]], names: Sequence[str]
) -> str:
    """What was found for a statement, in one line: the source's figure or what the source
    says, and whose page it is."""
    evidence = _dict(entry.get("evidence"))
    if not evidence:
        point = open_point(entry, events)
        return f"Open. {_text(point.short)}" if point else "No evidence that settles it was found."
    judged = _judged(entry, events)
    answers = _dict(judged.get("answers"))
    found = str(answers.get("source_value") or answers.get("named") or "")
    says = _prose(str(answers.get("source_says") or ""), names)
    host = f"{_text(_host(str(evidence.get('url', ''))))}, {_text(_kind(judged))}"
    behind = strength(entry, events)
    weight = f" · {_text(behind.line())}" if behind else ""
    if found:
        return f"The source says: {_prose(found, names)} ({host}){weight}"
    return f"{says} ({host}){weight}" if says else f"See the quote ({host}){weight}"


def _card(
    entry: Mapping[str, Any],
    sentences: Mapping[str, str],
    events: Sequence[Mapping[str, Any]],
    pages: Mapping[str, Mapping[str, Any]],
    names: Sequence[str],
    *,
    before: str = "",
    after: str = "",
) -> str:
    sentence_id = str(entry["sentence_id"])
    judgement = str(entry.get("judgement", "not_verifiable"))
    if judgement not in JUDGEMENTS:
        judgement = "not_verifiable"
    evidence = _dict(entry.get("evidence")) or None
    decision: Mapping[str, Any] = next(
        (e for e in reversed(events) if e.get("kind") == "decision"), {}
    )
    rows = [
        ("Sentence", _prose(sentences.get(sentence_id, ""), names)),
        ("Claim", _prose(str(entry.get("claim", "")), names)),
        (
            "Judgement",
            f'<span class="mark {judgement}">{JUDGEMENTS.get(judgement, judgement)}</span>',
        ),
    ]
    quote_block = ""
    compare = ""
    if evidence is not None:
        url, quote = str(evidence.get("url", "")), str(evidence.get("quote", ""))
        judged: Mapping[str, Any] = next(
            (e for e in reversed(events) if e.get("kind") == "judgement" and e.get("url") == url),
            {},
        )
        answers = _dict(judged.get("answers"))
        signal = _dict(judged.get("signal"))
        claimed, found = (
            str(answers.get("claimed_value") or ""),
            str(answers.get("source_value") or ""),
        )
        rows.append(("Claimed", _prose(claimed, names) or "not stated as a value"))
        rows.append(("Found", _prose(found or str(answers.get("source_says") or ""), names)))
        rows.append(("Deviation", _deviation(signal.get("ratio"))))
        mechanism = str(decision.get("mechanism") or judged.get("mechanism") or "none")
        rows.append(("Mechanism", _text(mechanism)))
        rows.append(
            ("Why", _prose(str(decision.get("reason") or judged.get("reason") or ""), names))
        )
        rows.append(("Source", f'<a href="{_text(url)}">{_text(url)}</a>'))
        behind = strength(entry, events)
        if behind is not None:
            rows.append(("Sources behind it", _text(behind.line())))
        rows.append(("Why it counts", _why(signal, str(judged.get("speaker") or ""), url, pages)))
        compare = (
            '<div class="compare">\n'
            '<div><p class="label">The pitch says</p>'
            f'<p class="value">{_prose(claimed, names) or "no figure"}</p></div>\n'
            f'<div><p class="label">The source says ({_text(_host(url))})</p>'
            f'<p class="value">'
            f"{_prose(found or str(answers.get('named') or ''), names) or 'see the quote'}</p>"
            f"<p>{_deviation(signal.get('ratio')) if signal.get('ratio') else ''}</p></div>\n"
            "</div>\n"
        )
        quote_block = (
            f'<h3 id="quote-{_text(sentence_id)}">The quote, marked on its page</h3>\n'
            f"<blockquote>{_in_context(quote, pages.get(url, {}).get('text', ''))}</blockquote>"
        )
    else:
        rows.append(("Why", _prose(str(decision.get("reason") or "no validated evidence"), names)))
        point = open_point(entry, events)
        if point is not None:
            rows.append(("Why it is open", _prose(point.reason, names)))
    table = "\n".join(f"<tr><th>{name}</th><td>{value}</td></tr>" for name, value in rows)
    label = f"{_text(sentence_id)} · {JUDGEMENTS.get(judgement, judgement)}"
    return (
        f'<section class="card {judgement}" id="card-{_text(sentence_id)}">\n'
        f'<p class="small step">{_step(before, "Previous")}'
        f'<a href="#story">Back to the statements</a>{_step(after, "Next")}</p>\n'
        f'<h3><span class="mark {judgement}">{label}</span></h3>\n'
        f'<p class="statement">{_prose(sentences.get(sentence_id, ""), names)}</p>\n'
        f"{compare}{quote_block}\n"
        f"<h3>The details</h3>\n<table>\n{table}\n</table>\n"
        f"<details><summary>Research trail: what was searched, read and judged</summary>\n"
        f"{_trail(events, names)}\n</details>\n"
        '<p class="small"><a href="#story">Back to the statements</a> · '
        '<a href="#verdict">Back to the verdict</a></p>\n'
        "</section>"
    )


def _step(sentence_id: str, word: str) -> str:
    """The link from a card to the one before or after it; a blank where there is none."""
    if not sentence_id:
        return "<span></span>"
    name = _text(sentence_id)
    return f'<a href="#card-{name}">{word}: {name}</a>'


def _why(
    signal: Mapping[str, Any], speaker: str, url: str, pages: Mapping[str, Mapping[str, Any]]
) -> str:
    tier = signal.get("tier")
    parts = [TIERS.get(tier if isinstance(tier, int) else 3, TIERS[3])]
    if speaker in SPEAKERS:
        parts.append(SPEAKERS[speaker])
    published = pages.get(url, {}).get("published")
    if published:
        parts.append(f"published on {_text(str(published))}")
    parts.append("not a page of the company, not a press release, not blocked")
    return _text("; ".join(parts))


def _deviation(ratio: object) -> str:
    if not isinstance(ratio, int | float) or isinstance(ratio, bool) or ratio <= 0:
        return "not a comparison of two figures"
    percent = (ratio - 1) * 100
    word = "below" if percent < 0 else "above"
    return f"the source's figure is {abs(percent):.0f}% {word} the claimed one"


def _in_context(quote: str, text: str) -> str:
    """``quote`` marked inside the lines of ``text`` around it; alone when it is not found."""
    start = text.find(quote)
    if not quote or start < 0:
        return f"<mark>{_text(quote)}</mark>"
    end = start + len(quote)
    before = text[max(0, start - CONTEXT_CHARS) : start]
    after = text[end : end + CONTEXT_CHARS]
    if start > CONTEXT_CHARS:
        before = "... " + before.split(" ", 1)[-1]
    if end + CONTEXT_CHARS < len(text):
        after = after.rsplit(" ", 1)[0] + " ..."
    return f"{_text(before)}<mark>{_text(quote)}</mark>{_text(after)}"


def _trail(events: Sequence[Mapping[str, Any]], names: Sequence[str]) -> str:
    """What was searched, read, found and judged for a sentence, in the order it happened."""
    items: list[str] = []
    for event in events:
        kind = event.get("kind")
        url = _text(str(event.get("url") or ""))
        if kind == "query":
            items.append(f"searched: {_prose(str(event.get('query', '')), names)}")
        elif kind == "skipped":
            items.append(f"not read, {_text(str(event.get('rule', '')))}: {url}")
        elif kind == "fetch":
            state = f"{event.get('words', 0)} words" if event.get("ok") else "could not be read"
            items.append(f"read, {state}: {url}")
        elif kind == "passage" and event.get("found"):
            items.append(f"passage found: {_prose(str(event.get('fact', '')), names)} ({url})")
        elif kind == "gate" and event.get("admitted") is False:
            items.append(
                f"quote not admitted, {_prose(str(event.get('reason', '')), names)}: {url}"
            )
        elif kind == "judgement":
            said = _prose(str(event.get("reason", "")), names)
            items.append(f"judged {_text(str(event.get('result', '')))}: {said} ({url})")
        elif kind == "policy":
            items.append(f"decided: {_text(str(event.get('reason', '')))}")
        elif kind == "problem":
            items.append(f"problem: {_prose(str(event.get('error', '')), names)}")
    if not items:
        return "<p>Nothing was researched for this sentence.</p>"
    listed = "\n".join(f"<li>{item}</li>" for item in items)
    return f'<ul class="trail">\n{listed}\n</ul>'


# --- Text -----------------------------------------------------------------------------------------


def _text(text: str) -> str:
    return html.escape(text, quote=True)


def without_names(text: str, names: Sequence[str]) -> str:
    """``text`` with every name of the company replaced by "Target" (brief 2.2).

    The longest name first, whole words only, whatever the case or the accents; a
    possessive keeps its ending. For prose that a model wrote, never for a quote.
    """
    for name in sorted({name.strip() for name in names if name.strip()}, key=len, reverse=True):
        pattern = (
            r"(?<![^\W_])" + r"\s+".join(re.escape(word) for word in name.split()) + r"(?![^\W_])"
        )
        text = re.sub(pattern, "Target", text, flags=re.IGNORECASE)
        folded = fold(name)
        if folded != name.casefold():
            text = re.sub(
                r"(?<![^\W_])" + re.escape(folded) + r"(?![^\W_])",
                "Target",
                text,
                flags=re.IGNORECASE,
            )
    return text


def _prose(text: str, names: Sequence[str]) -> str:
    return _text(without_names(text, names))


def _number(value: object, digits: int = 0) -> str:
    if not isinstance(value, int | float) or isinstance(value, bool):
        return "?"
    return f"{value:.{digits}f}"


def _events(path: Path) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return events
    for line in lines:
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict):
            events.append(event)
    return events


def _sentences(log: Mapping[str, Any], root: Path) -> dict[str, str]:
    """The sentences of the story the run was about, by their ID; none if it is gone."""
    named = log.get("story_path")
    if not isinstance(named, str) or not named:
        return {}
    path = Path(named)
    story = load_story(str(path if path.is_absolute() else root / path))
    return {sentence.id: sentence.text for sentence in story.sentences}


def main(argv: Sequence[str] | None = None) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)
    if len(arguments) != 1:
        sys.stderr.write("usage: python -m redflag.report <run directory, or out/<story>>\n")
        return 2
    run_dir = Path(arguments[0])
    if not (run_dir / "output.json").is_file() and (run_dir / "latest").exists():
        run_dir = run_dir / "latest"
    try:
        path = build(run_dir)
    except ReportError as error:
        sys.stderr.write(f"report: {error}\n")
        return 1
    sys.stdout.write(f"report: {path}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
