"""Benchmark stories and their answer keys, as the tools of this repository read them.

The format is described in ``bench/AUTHORING.md`` and fixed by ``bench/key.schema.json``
(brief 7.2). It is converted to the organiser's format when the kit shows it.

A story counts in an evaluation only while it is verified: a verifier that did not
write it said ``accept``, and neither the story nor its key has changed since. The
record of that is the file ``VERIFIED.json`` of a set:

    python -m redflag.bench record bench/dev dev-01 bench/dev/reports/dev-01.verification.md
    python -m redflag.bench status bench/dev
"""

from __future__ import annotations

import functools
import hashlib
import json
import re
import sys
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

from redflag.evidence import Page, fact_keys, keys_of
from redflag.output import atomic_write_text

RECORD = "VERIFIED.json"
_KEY_SUFFIX = ".key.json"
_NOTICE = (
    "Which stories of this set a verifier accepted, and the files it accepted. Written by "
    "`python -m redflag.bench record`; a story or key that changes afterwards has to be "
    "verified again."
)
_LAST_WORDS = ("accept", "revise", "drop")
BLIND = re.compile(r"(\d+) of (\d+) key items")


def stated(quote: str, must_state: object) -> bool:
    """Whether ``quote`` states what a key item asks for in ``must_state``.

    One alternative is enough. An alternative is a figure, a name or a term, or a list
    of them that all have to be in the quote: a year or a small number alone stands on
    any page about a company. Every figure and every word of an alternative has to be
    in the quote, a figure by its value and a word without case and accents: "243
    billion" is not stated by a quote with 243 million.
    """
    return _stated(keys_of(quote), must_state)


#: How many segments of a page that follow each other count as one passage.
PASSAGE_SEGMENTS = 3


def stated_in_passage(text: str, must_state: object) -> bool:
    """Whether some passage of a page states what a key item asks for.

    A long page has every word of a fact somewhere. A passage is a few segments that
    follow each other: a sentence with its neighbours, or a label of a fact box with the
    row that holds its figure.
    """
    if not _alternatives(must_state):
        return False
    per_segment = _segment_keys(text)
    return any(
        _stated(frozenset().union(*per_segment[start : start + PASSAGE_SEGMENTS]), must_state)
        for start in range(len(per_segment))
    )


@functools.lru_cache(maxsize=512)
def _segment_keys(text: str) -> tuple[frozenset[str], ...]:
    page = Page.of("", text)
    return tuple(keys_of(page.segment(number)) for number in range(1, len(page.segments) + 1))


def _stated(keys: frozenset[str], must_state: object) -> bool:
    for parts in _alternatives(must_state):
        wanted = [fact_keys(part) for part in parts]
        if wanted and all(keys_ and keys.issuperset(keys_) for keys_ in wanted):
            return True
    return False


def shown(must_state: object) -> str:
    """``must_state`` for a message: alternatives apart, what belongs together joined."""
    return " | ".join(" + ".join(parts) for parts in _alternatives(must_state))


def _alternatives(must_state: object) -> list[list[str]]:
    if not isinstance(must_state, list):
        return []
    return [
        [str(part) for part in alternative] if isinstance(alternative, list) else [str(alternative)]
        for alternative in must_state
    ]


# --- Sets ------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class BenchStory:
    story_id: str
    story_path: Path
    key_path: Path


@dataclass(frozen=True, slots=True)
class Verification:
    story_id: str
    #: ``verified``, or why the story does not count.
    status: str
    #: The report the status rests on, relative to the set.
    report: str | None = None
    #: How many key items the blind researcher found, of how many.
    found: int | None = None
    items: int | None = None


def stories(directory: Path) -> list[BenchStory]:
    """The stories of a set that have an answer key beside them, by their file names."""
    found = []
    for key_path in sorted(directory.glob("*" + _KEY_SUFFIX)):
        story_path = key_path.with_name(key_path.name.removesuffix(_KEY_SUFFIX) + ".json")
        if story_path.is_file():
            found.append(BenchStory(story_path.stem, story_path, key_path))
    return found


def verifications(directory: Path) -> dict[str, Verification]:
    """For every story of the set: whether it counts as verified, and if not, why."""
    recorded = _recorded(directory)
    result = {}
    for story in stories(directory):
        entry = recorded.get(story.story_id)
        if not isinstance(entry, dict):
            result[story.story_id] = Verification(story.story_id, "not verified")
            continue
        if entry.get("result") != "accept":
            status = f"not verified: the verifier said {entry.get('result')}"
        elif (entry.get("story_sha256"), entry.get("key_sha256")) != _hashes(story):
            status = "changed since it was verified"
        else:
            status = "verified"
        result[story.story_id] = Verification(
            story.story_id,
            status,
            _text(entry.get("report")),
            _number(entry.get("blind_found")),
            _number(entry.get("blind_items")),
        )
    return result


def verified(directory: Path) -> list[BenchStory]:
    """The stories of the set that an evaluation may use."""
    states_ = verifications(directory)
    return [story for story in stories(directory) if states_[story.story_id].status == "verified"]


def record(directory: Path, story_id: str, report: Path) -> Verification:
    """Note the last word of a verifier's report for the story as it is on disk now."""
    story = next((s for s in stories(directory) if s.story_id == story_id), None)
    if story is None:
        raise ValueError(f"there is no story {story_id!r} with a key in {directory}")
    text = report.read_text(encoding="utf-8")
    lines = [line.strip(" `*_.") for line in text.splitlines() if line.strip(" `*_.")]
    result = lines[-1].lower() if lines else ""
    if result not in _LAST_WORDS:
        raise ValueError(f"the last line of {report} is not accept, revise or drop")
    blind = BLIND.search(text)
    story_hash, key_hash = _hashes(story)
    try:
        shown_path = str(report.resolve().relative_to(directory.resolve()))
    except ValueError:
        shown_path = str(report)
    entries = _recorded(directory)
    entries[story_id] = {
        "result": result,
        "report": shown_path,
        "blind_found": int(blind.group(1)) if blind else None,
        "blind_items": int(blind.group(2)) if blind else None,
        "story_sha256": story_hash,
        "key_sha256": key_hash,
        "recorded": date.today().isoformat(),
    }
    document = {"notice": _NOTICE, "stories": dict(sorted(entries.items()))}
    atomic_write_text(directory / RECORD, json.dumps(document, indent=2) + "\n")
    return verifications(directory)[story_id]


def _recorded(directory: Path) -> dict[str, Any]:
    try:
        document = json.loads((directory / RECORD).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    found = document.get("stories") if isinstance(document, dict) else None
    return dict(found) if isinstance(found, dict) else {}


def _hashes(story: BenchStory) -> tuple[str, str]:
    return file_hash(story.story_path), file_hash(story.key_path)


def file_hash(path: Path) -> str:
    """The SHA-256 of a file, as the verification record writes it."""
    return "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()


def _text(value: object) -> str | None:
    return value if isinstance(value, str) else None


def _number(value: object) -> int | None:
    return value if isinstance(value, int) else None


# --- Leak check (invariant I3) -----------------------------------------------------------------

_FIGURE = re.compile(r"\d[\d.,]*\d")
_TEXT_FILES = frozenset(
    {".py", ".md", ".toml", ".json", ".txt", ".cfg", ".ini", ".yaml", ".yml", ".sh"}
)


def distinctive_tokens(story: Mapping[str, Any], key: Mapping[str, Any]) -> set[str]:
    """What only this story or its key would say.

    The company's names and domains, the addresses of the evidence, and every figure
    with four or more significant digits in the sentences and the key. A year, a round
    figure and an ordinary word are on any page, so they are no sign of a leak.
    """
    company = key.get("company") or {}
    names = [company.get("name"), story.get("company"), *(company.get("aliases") or [])]
    tokens = {str(name) for name in names if name}
    tokens.update(str(domain) for domain in company.get("own_domains") or [])
    texts = [str(sentence.get("text", "")) for sentence in story.get("sentences") or []]
    for item in key.get("items") or []:
        texts += [str(item.get(name) or "") for name in ("claimed_quantity", "source_quantity")]
        texts += [part for parts in _alternatives(item.get("must_state")) for part in parts]
        tokens.update(str(e["url"]) for e in item.get("evidence") or [] if e.get("url"))
    for text in texts:
        tokens.update(figure for figure in _FIGURE.findall(text) if _distinctive(figure))
    return tokens


def _distinctive(figure: str) -> bool:
    digits = re.sub(r"\D", "", figure)
    if figure.isdigit() and len(digits) == 4 and 1900 <= int(digits) <= 2100:
        return False
    return len(digits.strip("0")) >= 4


def leaks(tokens: Iterable[str], places: Iterable[Path]) -> list[str]:
    """Where a token stands in ``places``, as ``'token' in file:line``.

    A token counts as a whole word, in any case. A domain or an address also counts
    inside a longer address. Of a directory the text files are searched; a file that is
    named is searched whatever it is called.
    """
    patterns = []
    for token in sorted(set(tokens)):
        address = "." in token and any(character.isalpha() for character in token)
        end = "" if address else r"(?![A-Za-z0-9])"
        pattern = r"(?<![A-Za-z0-9])" + re.escape(token) + end
        patterns.append((token, token.casefold(), re.compile(pattern, re.IGNORECASE)))
    found = []
    for place in places:
        files = sorted(place.rglob("*")) if place.is_dir() else [place]
        for path in files:
            inside = place.is_dir() and path.suffix not in _TEXT_FILES
            if inside or "__pycache__" in path.parts or not path.is_file():
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
            folded = text.casefold()
            # Most tokens are in no file at all: look for the plain text first, and
            # for the word only where that is found.
            present = [(token, pattern) for token, plain, pattern in patterns if plain in folded]
            if not present:
                continue
            found += [
                f"{token!r} in {path}:{number}"
                for number, line in enumerate(text.splitlines(), start=1)
                for token, pattern in present
                if pattern.search(line)
            ]
    return sorted(found)


# --- Command ---------------------------------------------------------------------------------


def main(argv: Sequence[str] | None = None) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)
    if len(arguments) == 4 and arguments[0] == "record":
        try:
            done = record(Path(arguments[1]), arguments[2], Path(arguments[3]))
        except (OSError, ValueError) as error:
            sys.stderr.write(f"{error}\n")
            return 2
        sys.stdout.write(_line(done) + "\n")
        return 0
    if len(arguments) == 2 and arguments[0] == "status":
        states_ = verifications(Path(arguments[1]))
        for state in states_.values():
            sys.stdout.write(_line(state) + "\n")
        good = sum(1 for state in states_.values() if state.status == "verified")
        sys.stdout.write(f"{good} of {len(states_)} stories verified\n")
        return 0 if states_ and good == len(states_) else 1
    sys.stderr.write(
        "usage: python -m redflag.bench status <set> | record <set> <story_id> <report>\n"
    )
    return 2


def _line(state: Verification) -> str:
    blind = f"  blind {state.found} of {state.items}" if state.found is not None else ""
    report = f"  {state.report}" if state.report else ""
    return f"{state.story_id}  {state.status}{blind}{report}"


if __name__ == "__main__":
    sys.exit(main())
