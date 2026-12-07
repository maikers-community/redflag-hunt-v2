"""Story reader (pipeline stage S1).

The organiser's story format is unknown until the kit arrives (assumption U2), so this
reader accepts every plausible shape: JSON in several layouts, and plain text or Markdown
with sentence IDs such as ``S1:``, ``[S1]`` or a table row.

It never raises. Any input, including a missing file, random bytes or broken JSON,
becomes a ``Story``; what went wrong is reported in ``Story.warnings`` (invariant I2).
Standard library only.
"""

from __future__ import annotations

import codecs
import json
import re
from bisect import bisect_left
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

MAX_STORY_BYTES = 2 * 1024 * 1024
MAX_SENTENCES = 200
MAX_SENTENCE_CHARS = 5000
_MAX_JSON_DEPTH = 6

_ID = r"[Ss][0-9]{1,3}"
_ID_FULL = re.compile(_ID)

# An ID at the start of a line, optionally after list, quote, table, heading or emphasis
# markup, followed by a separator. The markup prefix is one flat character class on
# purpose: a nested quantifier here would backtrack exponentially on a Markdown rule.
_LINE_MARKER = re.compile(
    rf"""^[ \t\-*+\N{{BULLET}}>|#]*   # indentation and markup
         (?:[0-9]{{1,3}}[.)][ \t]+)?    # an ordered-list number
         [*_]{{0,3}}[\[(]?
         (?P<id>{_ID})
         [\])]?[:.]?[*_]{{0,3}}
         (?:[ \t]*[:.)|\-\N{{EN DASH}}\N{{EM DASH}}][ \t]*|[ \t]+|[ \t]*(?:\n|\Z))""",
    re.MULTILINE | re.VERBOSE,
)
# An ID inside running text counts only when it is bracketed or followed by a colon.
_INLINE_MARKER = re.compile(
    rf"(?:\[(?P<b>{_ID})\]|\((?P<p>{_ID})\)|(?<![\w/.\-])(?P<c>{_ID}):)[ \t]*"
)
_SENTENCE_BREAK = re.compile(r"(?<=[.!?])\s+")
_SENTENCE_OPENERS = "\"'([\N{LEFT DOUBLE QUOTATION MARK}\N{LEFT SINGLE QUOTATION MARK}"
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]")
_NEWLINES = re.compile(r"\r\n|[\r\x85\N{LINE SEPARATOR}\N{PARAGRAPH SEPARATOR}]")
_UNSAFE_IN_ID = re.compile(r"[^A-Za-z0-9._-]")

_ID_KEYS = ("id", "sentence_id", "sid", "key", "label", "no", "nr", "number", "index", "idx")
_TEXT_KEYS = ("text", "sentence", "content", "claim", "statement", "value", "body")
_STORY_ID_KEYS = ("story_id", "id")
_COMPANY_KEYS = (
    "company",
    "target",
    "company_name",
    "target_name",
    "organisation",
    "organization",
)

type _Pair = tuple[str | None, str]
"""A sentence before clean-up: its ID as written (or ``None``) and its raw text."""


@dataclass(frozen=True, slots=True)
class Sentence:
    id: str
    text: str


@dataclass(frozen=True, slots=True)
class Story:
    story_id: str
    sentences: tuple[Sentence, ...]
    warnings: tuple[str, ...]
    #: The company name when the file carries it as metadata (assumption U2), else None.
    company_hint: str | None


def load_story(path: str | None) -> Story:
    """Read the story at ``path``. A missing or unreadable file gives an empty story."""
    if not path:
        return _empty("story", "no story path was given")
    story_id = story_id_from_name(path)
    try:
        file = Path(path)
        if not file.is_file():
            return _empty(story_id, f"the story path is not a readable file: {path}")
        with file.open("rb") as handle:
            raw = handle.read(MAX_STORY_BYTES + 1)
    except (OSError, ValueError) as exc:
        return _empty(story_id, f"cannot read the story file: {exc}")
    too_large = len(raw) > MAX_STORY_BYTES
    story = parse_story(raw[:MAX_STORY_BYTES], name=path)
    if not too_large:
        return story
    warning = f"the story file is larger than {MAX_STORY_BYTES} bytes; the rest was ignored"
    return Story(story.story_id, story.sentences, (warning, *story.warnings), story.company_hint)


def parse_story(raw: bytes, *, name: str) -> Story:
    """Turn the bytes of a story file into a ``Story``. ``name`` supplies the fallback ID."""
    warnings: list[str] = []
    text = _NEWLINES.sub("\n", _decode(raw, warnings))
    story_id = story_id_from_name(name)
    company_hint: str | None = None

    is_json, data = _try_json(text)
    if is_json:
        pairs = _pairs_from_json(data, warnings)
        metadata_id, company_hint = _metadata(data)
        story_id = metadata_id or story_id
    else:
        pairs = _pairs_from_text(text, warnings)

    sentences = _finish(pairs, warnings)
    if not sentences:
        warnings.append("the story contains no sentences")
    return Story(story_id, tuple(sentences), tuple(warnings), company_hint)


def story_id_from_name(name: str) -> str:
    """A file-system-safe label from a path: base name without its last extension.

    The ``run`` wrapper derives the run directory with the same rule in shell.
    """
    base = name.rstrip("/").rsplit("/", 1)[-1]
    stem = base.rsplit(".", 1)[0] if "." in base else base
    return _safe_id(stem) or "story"


def _safe_id(value: str) -> str:
    safe = _UNSAFE_IN_ID.sub("_", value)[:80]
    return safe if safe.strip("._-") else ""


def _empty(story_id: str, warning: str) -> Story:
    return Story(story_id, (), (warning, "the story contains no sentences"), None)


def _decode(raw: bytes, warnings: list[str]) -> str:
    if raw.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        try:
            return raw.decode("utf-16")
        except UnicodeDecodeError:
            pass
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        warnings.append("the story file is not valid UTF-8; it was read as Windows-1252")
        return raw.decode("cp1252", errors="replace")


def clean_text(text: str) -> str:
    """Make text safe to emit: encodable, free of control characters, single-spaced.

    Text from outside (a story file, a model) can hold half of a surrogate pair. Such a
    character cannot be written as UTF-8, and one of them in an entry would make every
    write of the output fail.
    """
    encodable = text.encode("utf-8", errors="replace").decode("utf-8")
    return " ".join(_CONTROL.sub(" ", encodable).split())


def _try_json(text: str) -> tuple[bool, object]:
    try:
        return True, json.loads(text)
    except (ValueError, RecursionError):
        return False, None


# --- JSON ----------------------------------------------------------------------------------


#: The names under which a story file lists its sentences.
_LIST_KEYS = ("sentences", "entries", "claims")


def _pairs_from_json(data: object, warnings: list[str]) -> list[_Pair]:
    """The largest group of sentence-like items anywhere in the document."""
    best: list[_Pair] = []
    for candidate in _json_candidates(data, 0):
        if len(candidate) > len(best):
            best = candidate
    if best:
        return best
    if isinstance(data, dict) and any(data.get(key) == [] for key in _LIST_KEYS):
        # A story that says it has no sentences has none: its name is not its text.
        return []
    longest = max(_json_strings(data, 0), key=len, default="")
    return _pairs_from_text(longest, warnings) if longest.strip() else []


def _json_candidates(node: object, depth: int) -> Iterator[list[_Pair]]:
    if depth > _MAX_JSON_DEPTH:
        return
    if isinstance(node, dict):
        keyed = [
            (key, _text_of(value, exclude=None))
            for key, value in node.items()
            if _ID_FULL.fullmatch(key)
        ]
        keyed_pairs: list[_Pair] = [(key, text) for key, text in keyed if text is not None]
        if keyed_pairs:
            yield sorted(keyed_pairs, key=lambda pair: int((pair[0] or "S0")[1:]))
        for value in node.values():
            yield from _json_candidates(value, depth + 1)
    elif isinstance(node, list):
        pairs = [pair for item in node if (pair := _pair_from_item(item)) is not None]
        if pairs:
            yield pairs
        for item in node:
            yield from _json_candidates(item, depth + 1)
    elif isinstance(node, str):
        marked = _pairs_from_markers(node)
        if len(marked) >= 2:
            yield marked


def _json_strings(node: object, depth: int) -> Iterator[str]:
    if depth > _MAX_JSON_DEPTH:
        return
    if isinstance(node, str):
        yield node
    elif isinstance(node, dict):
        for value in node.values():
            yield from _json_strings(value, depth + 1)
    elif isinstance(node, list):
        for item in node:
            yield from _json_strings(item, depth + 1)


def _pair_from_item(item: object) -> _Pair | None:
    if isinstance(item, str):
        return (None, item) if item.strip() else None
    if not isinstance(item, dict):
        return None
    sentence_id = _id_of(item)
    text = _text_of(item, exclude=sentence_id)
    return None if text is None else (sentence_id, text)


def _id_of(item: dict[str, object]) -> str | None:
    for key in _ID_KEYS:
        value = item.get(key)
        if isinstance(value, bool):
            continue
        if isinstance(value, int) and 0 < value < 1000:
            return f"S{value}"
        if isinstance(value, str):
            stripped = value.strip()
            if _ID_FULL.fullmatch(stripped):
                return stripped
            # The length check comes first: int() refuses very long digit strings.
            if len(stripped) <= 3 and stripped.isascii() and stripped.isdigit() and int(stripped):
                return f"S{int(stripped)}"
    for value in item.values():
        if isinstance(value, str) and _ID_FULL.fullmatch(value.strip()):
            return value.strip()
    return None


def _text_of(value: object, *, exclude: str | None) -> str | None:
    """The sentence text of a JSON value: the string itself, or a dict's text field."""
    if isinstance(value, str):
        return value
    if not isinstance(value, dict):
        return None
    for key in _TEXT_KEYS:
        candidate = value.get(key)
        if isinstance(candidate, str) and candidate.strip():
            return candidate
    strings = [
        candidate
        for candidate in value.values()
        if isinstance(candidate, str)
        and candidate.strip()
        and candidate.strip() != exclude
        and not _ID_FULL.fullmatch(candidate.strip())
    ]
    return max(strings, key=len, default=None)


def _metadata(data: object) -> tuple[str | None, str | None]:
    if not isinstance(data, dict):
        return None, None
    story_id: str | None = None
    for key in _STORY_ID_KEYS:
        value = data.get(key)
        if isinstance(value, str) and not _ID_FULL.fullmatch(value.strip()):
            story_id = _safe_id(value.strip()) or None
            if story_id:
                break
    company: str | None = None
    for key in _COMPANY_KEYS:
        value = data.get(key)
        if isinstance(value, dict):
            value = value.get("name")
        if isinstance(value, str) and value.strip():
            company = clean_text(value)
            break
    return story_id, company


# --- Text ----------------------------------------------------------------------------------


def _pairs_from_text(text: str, warnings: list[str]) -> list[_Pair]:
    marked = _pairs_from_markers(text)
    if marked:
        return marked
    collapsed = clean_text(text)
    if not collapsed:
        return []
    warnings.append("the story has no sentence IDs; sentences were numbered in order")
    return [(None, part) for part in _split_sentences(collapsed)]


def _split_sentences(text: str) -> list[str]:
    """Split single-spaced text after ``.``, ``!`` or ``?`` where a new sentence starts.

    A piece that does not start with a capital letter (after an opening quote or
    bracket) belongs to the sentence before it, as in "approx. 5 million".
    """
    parts: list[str] = []
    for piece in _SENTENCE_BREAK.split(text):
        starts_sentence = piece.lstrip(_SENTENCE_OPENERS)[:1].isupper()
        if parts and not starts_sentence:
            parts[-1] = f"{parts[-1]} {piece}"
        else:
            parts.append(piece)
    return parts


def _pairs_from_markers(text: str) -> list[_Pair]:
    """Cut ``text`` at its sentence-ID markers. Empty when it has none."""
    found: dict[int, tuple[int, int, str]] = {}  # ID position -> (match start, end, ID)
    for match in _LINE_MARKER.finditer(text):
        found[match.start("id")] = (match.start(), match.end(), match.group("id"))
    for match in _INLINE_MARKER.finditer(text):
        group = match.lastgroup or "c"
        # A line marker at the same ID wins: it also swallows the markup before the ID.
        found.setdefault(match.start(group), (match.start(), match.end(), match.group(group)))
    markers = [found[position] for position in sorted(found)]
    # IDs count upwards through a story. A marker that breaks the order is ordinary text,
    # for example a product called "S3" at the start of a wrapped line.
    kept = [markers[i] for i in _longest_increasing([int(m[2][1:]) for m in markers])]
    pairs: list[_Pair] = []
    for index, (_start, end, sentence_id) in enumerate(kept):
        stop = kept[index + 1][0] if index + 1 < len(kept) else len(text)
        pairs.append((sentence_id, text[end:stop]))
    return pairs


def _longest_increasing(values: list[int]) -> list[int]:
    """Indices of a longest strictly increasing subsequence, in O(n log n)."""
    tail_values: list[int] = []
    tail_indices: list[int] = []
    previous = [-1] * len(values)
    for index, value in enumerate(values):
        slot = bisect_left(tail_values, value)
        if slot == len(tail_values):
            tail_values.append(value)
            tail_indices.append(index)
        else:
            tail_values[slot] = value
            tail_indices[slot] = index
        previous[index] = tail_indices[slot - 1] if slot else -1
    chain: list[int] = []
    index = tail_indices[-1] if tail_indices else -1
    while index != -1:
        chain.append(index)
        index = previous[index]
    return chain[::-1]


# --- Clean-up ------------------------------------------------------------------------------


def _finish(pairs: list[_Pair], warnings: list[str]) -> list[Sentence]:
    sentences: list[Sentence] = []
    seen: set[str] = set()
    duplicates = truncated = 0
    for position, (raw_id, raw_text) in enumerate(pairs, start=1):
        if len(sentences) == MAX_SENTENCES:
            warnings.append(
                f"the story has more than {MAX_SENTENCES} sentences; the rest were ignored"
            )
            break
        sentence_id = raw_id or f"S{position}"
        if sentence_id in seen:
            duplicates += 1
            continue
        text = clean_text(raw_text).strip("|").strip()
        if len(text) > MAX_SENTENCE_CHARS:
            text = text[:MAX_SENTENCE_CHARS]
            truncated += 1
        seen.add(sentence_id)
        sentences.append(Sentence(sentence_id, text))
    if duplicates:
        warnings.append(f"{duplicates} duplicate sentence ID(s) were ignored; the first one counts")
    if truncated:
        warnings.append(
            f"{truncated} sentence(s) were truncated to {MAX_SENTENCE_CHARS} characters"
        )
    return sentences
