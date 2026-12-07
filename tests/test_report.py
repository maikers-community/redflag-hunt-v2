"""The analyst report (brief 6.12; features F-132, F-133 and F-137).

Each test builds the report of a run that ``./run`` played back from recordings, and
reads the HTML as a browser would: by its elements, not by its text.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import pytest

from redflag import report
from tests.conftest import FIXTURES, REPO_ROOT
from tests.helpers import assert_valid_output, read_json, run_dirs

RUN = REPO_ROOT / "run"
#: Three fixture stories and one story of the dev set, each with a recording of a live run.
NAMES = ["fx-en-1", "fx-de-1", "fx-de-2", "dev-03"]


class Page(HTMLParser):
    """The elements of a document: for each, its tag, attributes, text and place."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.elements: list[dict[str, Any]] = []
        self._open: list[dict[str, Any]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        element = {
            "tag": tag,
            "attrs": dict(attrs),
            "text": "",
            "inside": [found["attrs"].get("id") for found in self._open],
            "tags": [found["tag"] for found in self._open],
        }
        self.elements.append(element)
        if tag not in ("meta", "br", "link", "img"):
            self._open.append(element)

    def handle_endtag(self, tag: str) -> None:
        while self._open and self._open.pop()["tag"] != tag:
            pass

    def handle_data(self, data: str) -> None:
        for element in self._open:
            element["text"] += data

    def by_id(self, name: str) -> dict[str, Any]:
        (found,) = [element for element in self.elements if element["attrs"].get("id") == name]
        return found

    def all(self, tag: str, inside: str | None = None) -> list[dict[str, Any]]:
        return [
            element
            for element in self.elements
            if element["tag"] == tag and (inside is None or inside in element["inside"])
        ]


@pytest.fixture(scope="module", params=NAMES)
def made(request: pytest.FixtureRequest, tmp_path_factory: pytest.TempPathFactory) -> Any:
    """A run of one recorded story with its report: the directory, the HTML, the page."""
    name = request.param
    tmp_path = tmp_path_factory.mktemp(name)
    settings = {k: v for k, v in os.environ.items() if not k.startswith("REDFLAG_")}
    settings.update(
        REDFLAG_OUT_DIR=str(tmp_path / "out"),
        REDFLAG_OFFLINE="1",
        REDFLAG_REPLAY_DIR=str(FIXTURES / "recorded" / name),
    )
    story = FIXTURES / "stories" / f"{name}.json"
    if not story.is_file():
        story = REPO_ROOT / "bench" / "dev" / f"{name}.json"
    done = subprocess.run(
        [str(RUN), str(story)],
        env=settings,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    (run_dir,) = run_dirs(tmp_path / "out")
    path = report.build(run_dir, root=REPO_ROOT)
    text = path.read_text(encoding="utf-8")
    page = Page()
    page.feed(text)
    return run_dir, text, page


def judged(run_dir: Path) -> list[dict[str, Any]]:
    document = assert_valid_output(run_dir / "output.json")
    return [entry for entry in document["entries"] if entry["evidence"]]


# --- One file, and nothing beside it (F-132) ---------------------------------------------------


def test_the_report_is_one_file_in_the_run_directory(made: Any) -> None:
    run_dir, text, _page = made
    assert (run_dir / "report.html").is_file() and text.startswith("<!doctype html>")
    assert sorted(path.name for path in run_dir.iterdir() if path.suffix == ".html") == [
        "report.html"
    ]


def test_the_report_loads_nothing_from_anywhere(made: Any) -> None:
    """No script, no style sheet, no image, no font: it opens without a network. The
    only addresses are the links to the sources, which a reader may follow or not."""
    _run_dir, text, page = made
    for tag in ("script", "link", "img", "iframe", "object", "embed", "video", "audio", "svg"):
        assert page.all(tag) == [], tag
    assert not any("src" in element["attrs"] for element in page.elements)
    style = "".join(element["text"] for element in page.all("style"))
    assert "url(" not in style and "@import" not in style and "@font-face" not in style
    assert not re.search(r"\son[a-z]+\s*=", text.split("</style>")[1].split("<blockquote")[0])
    for anchor in page.all("a"):
        href = anchor["attrs"].get("href") or ""
        assert href.startswith(("#", "https://", "http://")), href


def test_from_each_judged_sentence_the_highlighted_quote_is_one_step_away(made: Any) -> None:
    """Feature F-132: at most two interactions. Here it is one: the sentence of the
    story is a link to its card, and the card shows the quote, marked, in its page."""
    run_dir, _text, page = made
    entries = judged(run_dir)
    assert entries, "each recorded story has judged sentences"
    for entry in entries:
        card = f"card-{entry['sentence_id']}"
        # Interaction one: the sentence in the story.
        in_story = [
            anchor
            for anchor in page.all("a")
            if anchor["attrs"].get("href") == f"#{card}"
            and "li" in anchor["tags"]
            and "div" not in anchor["tags"]  # not a finding of the verdict panel
        ]
        assert len(in_story) == 1
        # What it leads to: the card, with the quote marked inside the text around it.
        assert page.by_id(card)["tag"] == "section"
        marks = [mark for mark in page.all("mark", inside=card) if "blockquote" in mark["tags"]]
        assert [mark["text"] for mark in marks] == [entry["evidence"]["quote"]]
        (around,) = page.all("blockquote", inside=card)
        assert len(around["text"]) > len(entry["evidence"]["quote"]), "it stands in context"


def test_a_card_is_hidden_until_it_is_chosen_and_needs_no_script(made: Any) -> None:
    _run_dir, _text, page = made
    style = "".join(element["text"] for element in page.all("style"))
    assert re.search(r"section\.card\s*\{[^}]*display:\s*none", style)
    assert re.search(r"section\.card:target\s*\{[^}]*display:\s*block", style)


# --- What the report shows (F-137) -------------------------------------------------------------


def test_the_story_is_the_entry_point_and_each_sentence_carries_its_judgement(made: Any) -> None:
    run_dir, _text, page = made
    document = assert_valid_output(run_dir / "output.json")
    lines = [item for item in page.all("li") if item["attrs"].get("class") in report.JUDGEMENTS]
    assert [item["attrs"]["class"] for item in lines] == [
        entry["judgement"] for entry in document["entries"]
    ]
    log = read_json(run_dir / "run_log.json")
    story = read_json(REPO_ROOT / log["story_path"])
    for item, sentence in zip(lines, story["sentences"], strict=True):
        # The sentence as the story has it, the company called "Target" (brief 2.2).
        shown = report.without_names(sentence["text"], log["target_names"])
        assert shown in item["text"] and sentence["id"] in item["text"]


def test_a_claim_card_has_every_part_the_brief_names(made: Any) -> None:
    run_dir, _text, page = made
    for entry in judged(run_dir):
        card = f"card-{entry['sentence_id']}"
        headers = [cell["text"] for cell in page.all("th", inside=card)]
        for name in (
            "Sentence", "Claim", "Judgement", "Claimed", "Found", "Deviation", "Mechanism",
            "Why", "Source", "Why it counts",
        ):  # fmt: skip
            assert name in headers, (card, name)
        text = page.by_id(card)["text"]
        assert entry["claim"] in text or "Target" in text
        assert entry["evidence"]["url"] in text
        assert re.search(r"tier [1-4],", text), "the tier of the source and what it means"
        assert "Research trail" in text and "searched:" in text and "read," in text
        links = [a["attrs"]["href"] for a in page.all("a", inside=card)]
        assert entry["evidence"]["url"] in links and "#story" in links


def test_a_sentence_without_a_judgement_has_a_card_that_says_why(made: Any) -> None:
    run_dir, _text, page = made
    document = assert_valid_output(run_dir / "output.json")
    open_ones = [entry for entry in document["entries"] if not entry["evidence"]]
    assert open_ones
    for entry in open_ones:
        card = page.by_id(f"card-{entry['sentence_id']}")
        assert "not verifiable" in card["text"] and "Why" in card["text"]
        assert page.all("mark", inside=f"card-{entry['sentence_id']}") == []


def test_the_verdict_panel_has_the_decision_the_findings_and_the_facts_of_the_run(
    made: Any,
) -> None:
    run_dir, text, page = made
    document = assert_valid_output(run_dir / "output.json")
    log = read_json(run_dir / "run_log.json")
    (panel,) = [div for div in page.all("div") if div["attrs"].get("class") == "verdict"]
    assert document["verdict"]["decision"].capitalize() + "." in panel["text"]
    findings = [item for item in page.all("li") if "div" in item["tags"]]
    assert len(findings) == len(document["verdict"]["findings"]) <= 3
    for item, finding in zip(findings, document["verdict"]["findings"], strict=True):
        assert item["text"].split(",")[0] == finding.split(",")[0]
    facts = page.by_id("run-facts")["text"]
    assert f"{log['runtime_s']:.0f} s" in facts and "USD" in facts
    assert f"{log['counts']['pages_fetched']} pages read" in facts
    assert text.index('id="verdict"') < text.index('id="story"') < text.index('id="cards"')


# --- How it looks (brief 6.12) -----------------------------------------------------------------

NEUTRAL = {"#111", "#fff", "#eee", "#f2f2f2", "#4a4a4a"}
#: Emojis, dingbats and pictographs, written by their numbers so that this file stays ASCII.
PICTURES = re.compile(f"[{chr(0x1F000)}-{chr(0x1FAFF)}{chr(0x2600)}-{chr(0x27BF)}{chr(0xFE0F)}]")


def test_the_design_constraints_of_the_brief(made: Any) -> None:
    """System fonts, body text of at least 16 px, one colour for each judgement and no
    other accent, no gradients, no shadows, no emojis, no decorative icons."""
    _run_dir, text, page = made
    style = "".join(element["text"] for element in page.all("style"))
    families = re.findall(r"font-family:\s*([^;]+);", style)
    assert families and all(family.strip().startswith("system-ui") for family in families)
    (root_size,) = re.findall(r"html\s*\{\s*font-size:\s*(\d+)px", style)
    assert int(root_size) >= 16
    for size in re.findall(r"font-size:\s*([\d.]+)rem", style):
        assert float(size) * int(root_size) >= 16, size
    sizes = re.findall(r"font-size:\s*[\d.]+(px|pt|em|%)", style)
    assert sizes == ["px"], "one size in pixels, the root's; every other one relative to it"
    colours = set(re.findall(r"#[0-9a-fA-F]{3,8}\b", style))
    accents = colours - NEUTRAL
    assert len(accents) == 2, accents  # supported and contradicted; "open" is a grey
    assert {"--supported", "--contradicted", "--open"} <= set(re.findall(r"--[a-z]+", style))
    for banned in ("gradient", "box-shadow", "text-shadow", "border-radius", "filter:", "rgba("):
        assert banned not in style, banned
    own = re.sub(r"<blockquote>.*?</blockquote>", "", text, flags=re.DOTALL)  # not the pages
    own = re.sub(r"<li>.*?</li>", "", own, flags=re.DOTALL)  # nor findings and trails
    assert not PICTURES.search(own), "no emoji, no icon"


def test_the_colours_of_the_judgements_read_on_white() -> None:
    def luminance(colour: str) -> float:
        parts = [int(colour[index : index + 2], 16) / 255 for index in (1, 3, 5)]
        linear = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in parts]
        return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]

    for name in ("supported", "contradicted", "open"):
        (colour,) = re.findall(rf"--{name}:\s*(#[0-9a-f]{{6}})", report.STYLE)
        assert 1.05 / (luminance(colour) + 0.05) >= 7, (name, colour)


# --- "Target", never the company's name (F-133) ---------------------------------------------------


def prose_of(page: Page) -> str:
    """What the report says in its own words: without quotes, addresses and the titles
    of pages, which stay as they were written."""
    kept: list[str] = []
    for element in page.elements:
        if element["tag"] in ("td", "li", "p", "h1", "h3") and not (
            {"blockquote", "td", "li", "p"} & set(element["tags"])
        ):
            kept.append(element["text"])
    text = " ".join(kept)
    text = re.sub(r"https?://\S+", " ", text)
    for quoted in [element["text"] for element in page.all("blockquote")]:
        text = text.replace(quoted, " ")
    # The quote at the end of a finding: from the mark `, host: "` to the closing mark.
    return re.sub(r'Source, [^\s:]+: ".*?"(?=\s|$)', " ", text, flags=re.DOTALL)


def test_no_name_of_the_company_is_in_the_prose_of_a_report_or_an_output(made: Any) -> None:
    run_dir, _text, page = made
    names = read_json(run_dir / "run_log.json")["target_names"]
    assert names, "the recorded stories name their company in the metadata"
    said = prose_of(page).casefold()
    document = assert_valid_output(run_dir / "output.json")
    claims = " ".join(entry["claim"] for entry in document["entries"]).casefold()
    findings = " ".join(
        finding.partition(" Source, ")[0] for finding in document["verdict"]["findings"]
    ).casefold()
    for name in names:
        pattern = rf"(?<![^\W_]){re.escape(name.casefold())}(?![^\W_])"
        assert not re.search(pattern, said), f"{name} in the prose of the report"
        assert not re.search(pattern, claims), f"{name} in a claim"
        assert not re.search(pattern, findings), f"{name} in a finding"
    assert "target" in said


def test_names_are_replaced_whole_and_quotes_are_not_touched() -> None:
    names = ["Acme Sensors GmbH", "Acme"]
    assert report.without_names("Acme Sensors GmbH grew; ACME's plant; acme.", names) == (
        "Target grew; Target's plant; Target."
    )
    assert (
        report.without_names("Acmeology is no name of it.", names) == "Acmeology is no name of it."
    )
    assert report.without_names("Nothing here.", []) == "Nothing here."
    finding = 'S2, contradicted (market). Claim: Acme leads. Source, x.example: "Acme is third."'
    shown = report._finding(finding, names)
    assert "Claim: Target leads." in shown and "Acme is third." in shown


def test_a_directory_that_holds_no_run_is_said_plainly(tmp_path: Path) -> None:
    with pytest.raises(report.ReportError):
        report.build(tmp_path)
    assert report.main([str(tmp_path)]) == 1
    assert report.main([]) == 2


def test_text_of_a_page_cannot_become_markup(tmp_path: Path) -> None:
    """A page may hold anything. In the report it is text."""
    hostile = '<script>alert(1)</script><img src=x onerror=y> "quoted" & more words here'
    output = {
        "story_id": "x",
        "entries": [
            {
                "sentence_id": "S1",
                "claim": "Target <b>claims</b>.",
                "judgement": "contradicted",
                "evidence": {"url": 'https://a.example/?q="><script>', "quote": hostile},
            }
        ],
        "verdict": {"decision": "no", "findings": []},
    }
    log = {
        "cited_pages": [
            {"url": 'https://a.example/?q="><script>', "text": f"Before. {hostile} After."}
        ]
    }
    text = report.render(output, log, [], {"S1": "A <i>sentence</i>."})
    page = Page()
    page.feed(text)
    assert page.all("script") == [] and page.all("img") == [] and page.all("b") == []
    (mark,) = page.all("mark")
    assert mark["text"] == hostile


def test_the_verdict_says_how_much_of_the_pitch_could_be_checked(made: Any) -> None:
    """After a first look at real companies (5 December): a "yes" over five supported
    and seven open statements read like a "yes" over twelve confirmed ones."""
    run_dir, _text, page = made
    document = assert_valid_output(run_dir / "output.json")
    entries = document["entries"]
    settled = sum(1 for entry in entries if entry["evidence"])
    said = page.by_id("coverage")["text"]
    assert "div" in page.by_id("coverage")["tags"], "inside the verdict panel"
    if settled == len(entries):
        assert "Every statement" in said
    else:
        assert f"settled {settled} of {len(entries)} statements" in said
        left = len(entries) - settled
        other = "The other one rests" if left == 1 else f"The other {left} rest"
        assert f"{other} on the company's own word" in said


# --- What stands behind a judgement, and what is open (5 December) -----------------------------


def test_every_open_statement_is_listed_with_why_it_is_open(made: Any) -> None:
    """How analysts write it up: a statement that could not be checked is no gap in the
    report. It is listed, with the reason."""
    run_dir, text, page = made
    document = assert_valid_output(run_dir / "output.json")
    open_ones = [entry for entry in document["entries"] if not entry["evidence"]]
    assert text.index('id="story"') < text.index('id="open"') < text.index('id="cards"')
    table = page.by_id("open-points")
    assert table["tag"] == "table", "the recorded stories each leave a sentence open"
    rows = [row for row in page.all("tr", inside="open-points") if "td" in _cells(page, row)]
    assert len(rows) == len(open_ones)
    links = [a["attrs"]["href"] for a in page.all("a", inside="open-points")]
    assert links == [f"#card-{entry['sentence_id']}" for entry in open_ones]
    cells = [cell["text"] for cell in page.all("td", inside="open-points")]
    assert len(cells) == 2 * len(open_ones) and all(cell.strip() for cell in cells)
    for entry in open_ones:
        headers = [c["text"] for c in page.all("th", inside=f"card-{entry['sentence_id']}")]
        assert "Why it is open" in headers


def _cells(page: Any, row: dict[str, Any]) -> set[str]:
    at = page.elements.index(row)
    return {element["tag"] for element in page.elements[at + 1 : at + 4]}


def test_a_judged_statement_says_how_many_sources_stand_behind_it(made: Any) -> None:
    run_dir, _text, page = made
    lines = [item for item in page.all("li") if item["attrs"].get("class") in report.JUDGEMENTS]
    for entry in judged(run_dir):
        card = f"card-{entry['sentence_id']}"
        rows = dict(
            zip(
                [cell["text"] for cell in page.all("th", inside=card)],
                [cell["text"] for cell in page.all("td", inside=card)],
                strict=True,
            )
        )
        behind = rows["Sources behind it"]
        assert re.fullmatch(
            r"(one source|\d+ independent sources agree)(; \d+ says? otherwise)?"
            r"(; the cited figure is a modelled estimate)?",
            behind,
        ), behind
        (line,) = [item for item in lines if f"{entry['sentence_id']} " in item["text"]]
        assert behind in line["text"], "and the list of statements says it as well"


def test_a_yes_that_stands_on_little_says_so_in_the_verdict() -> None:
    cited = {"url": "https://a.example/", "quote": "q"}
    entries = [
        {"sentence_id": f"S{n}", "judgement": "supported", "claim": "c", "evidence": cited}
        for n in range(1, 6)
    ] + [
        {"sentence_id": f"S{n}", "judgement": "not_verifiable", "claim": "c", "evidence": None}
        for n in range(6, 13)
    ]
    panel = report._verdict({"decision": "yes", "findings": []}, [], entries, {})
    assert "Yes." in panel and 'id="qualifier"' in panel
    assert "With reservations: most of the pitch could not be checked" in panel
    assert "Of the 5 supported statements, 5 rest on a single source." in panel
    plain = report._verdict({"decision": "no", "findings": []}, [], entries, {})
    assert 'id="qualifier"' not in plain


def test_a_bar_that_stays_in_view_leads_to_every_part_of_the_page(made: Any) -> None:
    """Johannes, 5 December: "ein zurück knopf, eine leiste oder ähnliches, dass man besser
    zurechtfindet". Links only: the page still needs no script."""
    _run_dir, text, page = made
    links = [a["attrs"]["href"] for a in page.all("a", inside="nav") if "jump" not in a["inside"]]
    assert links == ["#verdict", "#story", "#open", "#cards"]
    for target in links:
        assert page.by_id(target[1:])["tag"] == "h2"
    style = "".join(element["text"] for element in page.all("style"))
    assert re.search(r"nav\s*\{[^}]*position:\s*sticky", style)
    assert text.index('id="nav"') < text.index("<h1>")
    # And from the end of every card there is a way back.
    for card in [e for e in page.elements if e["tag"] == "section"]:
        hrefs = [a["attrs"]["href"] for a in page.all("a", inside=card["attrs"]["id"])]
        assert hrefs.count("#story") == 2 and hrefs[-1] == "#verdict"


def test_every_cited_source_is_named_with_its_kind(made: Any) -> None:
    """A review of 5 December: of 22 sources cited for three real companies, 18 were pages
    that no list names, and the page said so only inside a card. Now beside every source,
    and counted above the list."""
    run_dir, _text, page = made
    events = [
        json.loads(line)
        for line in (run_dir / "trace.jsonl").read_text(encoding="utf-8").splitlines()
        if line.startswith("{")
    ]
    lines = [item for item in page.all("li") if item["attrs"].get("class") in report.JUDGEMENTS]
    kinds: list[str] = []
    for entry in judged(run_dir):
        url = entry["evidence"]["url"]
        (signal,) = [
            e["signal"]
            for e in events
            if e["kind"] == "judgement"
            and e["sentence"] == entry["sentence_id"]
            and e["url"] == url
            and e["signal"]
        ][-1:]
        kind = report.ESTIMATE if signal["estimate"] else report.KINDS[signal["tier"]]
        kinds.append(kind)
        (line,) = [item for item in lines if f"{entry['sentence_id']} " in item["text"]]
        host = urlsplit(url).netloc.removeprefix("www.")
        assert f"({host}, {kind})" in line["text"]
    counted = page.by_id("source-kinds")["text"] if kinds else ""
    for kind in set(kinds):
        number = kinds.count(kind)
        assert f"{number} {kind}{'s' if number != 1 else ''}" in counted
    if kinds:
        assert report.KINDS_LEGEND in counted


def test_every_statement_is_one_step_away_from_anywhere(made: Any) -> None:
    """Johannes, 7 December: "bessere Navigation". The bar that stays in view holds a mark
    for every statement, in the colour of its result; a card leads to the one before and
    to the one after it. Links only."""
    run_dir, _text, page = made
    entries = read_json(run_dir / "output.json")["entries"]
    marks = page.all("a", inside="jump")
    assert [(m["attrs"]["href"], m["attrs"]["class"]) for m in marks] == [
        (f"#card-{entry['sentence_id']}", entry["judgement"]) for entry in entries
    ]
    assert "nav" in page.by_id("jump")["inside"], "inside the bar, so that it stays in view"
    order = [entry["sentence_id"] for entry in entries]
    for place, sentence in enumerate(order):
        hrefs = [a["attrs"]["href"] for a in page.all("a", inside=f"card-{sentence}")]
        before = f"#card-{order[place - 1]}" if place else None
        after = f"#card-{order[place + 1]}" if place + 1 < len(order) else None
        assert [h for h in hrefs if h.startswith("#card-")][:2] == [h for h in (before, after) if h]
