"""The story reader must turn any input into a Story without raising (invariant I2).

The real story format is unknown until the kit arrives (assumption U2), so the reader
accepts every plausible shape and the tests pin each one.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from redflag.story import (
    MAX_SENTENCE_CHARS,
    MAX_SENTENCES,
    MAX_STORY_BYTES,
    Sentence,
    load_story,
    parse_story,
    story_id_from_name,
)

THREE = (
    Sentence("S1", "Target was founded in 2015 and is based in Munich."),
    Sentence("S2", "The company serves more than 50,000 customers."),
    Sentence("S3", "Its market grows by 25% a year."),
)


def as_json(data: object) -> bytes:
    return json.dumps(data).encode()


# --- JSON shapes ---------------------------------------------------------------------------


def test_json_objects_with_id_and_text() -> None:
    story = parse_story(
        as_json({"sentences": [{"id": s.id, "text": s.text} for s in THREE]}), name="x.json"
    )
    assert story.sentences == THREE
    assert story.warnings == ()


def test_json_mapping_from_id_to_text() -> None:
    story = parse_story(as_json({"story": {s.id: s.text for s in THREE}}), name="x.json")
    assert story.sentences == THREE


def test_json_top_level_mapping_is_ordered_by_number_not_by_string() -> None:
    data = {f"S{n}": f"Sentence number {n}." for n in (10, 2, 1)}
    story = parse_story(as_json(data), name="x.json")
    assert [s.id for s in story.sentences] == ["S1", "S2", "S10"]


def test_json_top_level_list_of_objects() -> None:
    story = parse_story(as_json([{"id": s.id, "sentence": s.text} for s in THREE]), name="x.json")
    assert story.sentences == THREE


def test_json_list_of_strings_gets_sequential_ids() -> None:
    story = parse_story(as_json({"sentences": [s.text for s in THREE]}), name="x.json")
    assert story.sentences == THREE


def test_json_integer_ids_become_s_ids() -> None:
    story = parse_story(
        as_json([{"id": n, "text": s.text} for n, s in enumerate(THREE, start=1)]), name="x.json"
    )
    assert story.sentences == THREE


def test_a_truth_value_is_not_a_sentence_number() -> None:
    """To Python ``true`` is the number one; a field that says yes or no numbers nothing."""
    story = parse_story(as_json([{"id": True, "text": s.text} for s in THREE]), name="x.json")
    assert story.sentences == THREE


def test_json_unknown_key_names_still_yield_id_and_longest_text() -> None:
    items = [{"ref": s.id, "wording": s.text, "tag": "x"} for s in THREE]
    story = parse_story(as_json({"payload": {"rows": items}}), name="x.json")
    assert story.sentences == THREE


def test_json_string_field_with_inline_ids() -> None:
    blob = " ".join(f"[{s.id}] {s.text}" for s in THREE)
    story = parse_story(as_json({"story": blob}), name="x.json")
    assert story.sentences == THREE


def test_json_picks_the_sentence_list_over_a_shorter_metadata_list() -> None:
    data = {"tags": ["fintech", "b2b"], "sentences": [s.text for s in THREE]}
    story = parse_story(as_json(data), name="x.json")
    assert story.sentences == THREE


def test_json_ids_are_kept_verbatim() -> None:
    story = parse_story(as_json([{"id": "S01", "text": "A first sentence."}]), name="x.json")
    assert story.sentences == (Sentence("S01", "A first sentence."),)


def test_json_metadata_gives_story_id_and_company_hint() -> None:
    data = {"story_id": "practice-1", "company": "Example AG", "sentences": ["One sentence."]}
    story = parse_story(as_json(data), name="whatever.json")
    assert story.story_id == "practice-1"
    assert story.company_hint == "Example AG"


def test_story_id_falls_back_to_the_file_stem() -> None:
    story = parse_story(as_json(["One sentence."]), name="some dir/My Story (v2).json")
    assert story.story_id == "My_Story__v2_"
    assert story.company_hint is None


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("stories/practice.json", "practice"),
        ("a\\b.json", "a_b"),  # a backslash is an ordinary character in a POSIX file name
        ("archive.tar.gz", "archive.tar"),
        (".hidden", "story"),
        ("--help", "--help"),
        ("...", "story"),
    ],
)
def test_story_ids_from_file_names_follow_the_wrapper(name: str, expected: str) -> None:
    assert story_id_from_name(name) == expected


def test_invalid_json_is_read_as_text() -> None:
    story = parse_story(b'{"sentences": [oops\nS1: Still readable.\n', name="x.json")
    assert story.sentences == (Sentence("S1", "Still readable."),)


def test_json_with_a_lone_surrogate_yields_encodable_text() -> None:
    story = parse_story(b'["broken \\ud800 char"]', name="x.json")
    assert len(story.sentences) == 1
    story.sentences[0].text.encode("utf-8")  # must not raise


# --- Plain text shapes ---------------------------------------------------------------------


@pytest.mark.parametrize(
    "template",
    [
        "{id}: {text}",
        "{id}. {text}",
        "{id}) {text}",
        "({id}) {text}",
        "[{id}] {text}",
        "{id} - {text}",
        "{id} \N{EN DASH} {text}",
        "{id}\t{text}",
        "**{id}** {text}",
        "**{id}:** {text}",
        "- {id}: {text}",
        "| {id} | {text} |",
        "{id}\n{text}",
    ],
)
def test_text_line_markers(template: str) -> None:
    raw = "\n".join(template.format(id=s.id, text=s.text) for s in THREE)
    story = parse_story(raw.encode(), name="x.txt")
    assert story.sentences == THREE


def test_text_inline_markers_in_one_paragraph() -> None:
    raw = " ".join(f"({s.id}) {s.text}" for s in THREE)
    assert parse_story(raw.encode(), name="x.txt").sentences == THREE


def test_text_before_the_first_marker_is_not_a_sentence() -> None:
    raw = "Practice story\nNote: exercise material.\n\nS1: Only this counts.\n"
    assert parse_story(raw.encode(), name="x.txt").sentences == (
        Sentence("S1", "Only this counts."),
    )


def test_a_sentence_may_span_several_lines() -> None:
    raw = "S1: Target was founded\n   in 2015.\nS2: Second."
    assert parse_story(raw.encode(), name="x.txt").sentences == (
        Sentence("S1", "Target was founded in 2015."),
        Sentence("S2", "Second."),
    )


def test_an_id_like_token_inside_a_sentence_is_not_a_marker() -> None:
    raw = "S1: Data sits in an S3 bucket.\nS2: The S5 model sells best.\nS3: Third."
    story = parse_story(raw.encode(), name="x.txt")
    assert [s.id for s in story.sentences] == ["S1", "S2", "S3"]
    assert story.sentences[0].text == "Data sits in an S3 bucket."


def test_an_out_of_order_marker_is_treated_as_text() -> None:
    raw = "S1: First.\nS2: Second, see\nS1: again.\nS3: Third."
    story = parse_story(raw.encode(), name="x.txt")
    assert [s.id for s in story.sentences] == ["S1", "S2", "S3"]


def test_text_without_ids_uses_one_sentence_per_line() -> None:
    raw = "\n".join(s.text for s in THREE)
    story = parse_story(raw.encode(), name="x.txt")
    assert story.sentences == THREE
    assert any("no sentence IDs" in w for w in story.warnings)


def test_a_single_paragraph_without_ids_is_split_at_sentence_ends() -> None:
    raw = " ".join(s.text for s in THREE)
    assert parse_story(raw.encode(), name="x.txt").sentences == THREE


def test_a_full_stop_inside_a_sentence_does_not_split_it() -> None:
    raw = 'Revenue was approx. 5 million in 2025. "Growth" continues. Österreich follows.'
    assert [s.text for s in parse_story(raw.encode(), name="x.txt").sentences] == [
        "Revenue was approx. 5 million in 2025.",
        '"Growth" continues.',
        "Österreich follows.",
    ]


@pytest.mark.parametrize("newline", ["\r", "\r\n", "\x85", "\N{LINE SEPARATOR}"])
def test_every_kind_of_line_break_starts_a_new_line(newline: str) -> None:
    raw = f"S1: First.{newline}S2: Second."
    assert parse_story(raw.encode(), name="x.txt").sentences == (
        Sentence("S1", "First."),
        Sentence("S2", "Second."),
    )


def test_utf16_with_a_byte_order_mark_is_decoded() -> None:
    raw = "S1: Umsatz über 5 Mio.\nS2: Second.".encode("utf-16")
    story = parse_story(raw, name="x.txt")
    assert story.sentences == (Sentence("S1", "Umsatz über 5 Mio."), Sentence("S2", "Second."))
    assert story.warnings == ()


def test_a_utf16_mark_followed_by_garbage_does_not_raise() -> None:
    story = parse_story(b"\xff\xfeS1: odd", name="x.txt")
    assert story.story_id == "x"


def test_json_numeric_string_ids_become_s_ids() -> None:
    story = parse_story(as_json([{"id": "7", "text": "Seventh."}]), name="x.json")
    assert story.sentences == (Sentence("S7", "Seventh."),)


def test_a_blank_story_id_falls_through_to_the_next_metadata_key() -> None:
    data = {"story_id": "   ", "id": "real-id", "sentences": ["One sentence."]}
    assert parse_story(as_json(data), name="x.json").story_id == "real-id"


def test_utf8_bom_and_crlf_are_handled() -> None:
    raw = b"\xef\xbb\xbfS1: First.\r\nS2: Second.\r\n"
    assert parse_story(raw, name="x.txt").sentences == (
        Sentence("S1", "First."),
        Sentence("S2", "Second."),
    )


def test_non_utf8_bytes_are_decoded_with_a_warning() -> None:
    story = parse_story("S1: Umsatz über 5 Mio. €.".encode("cp1252"), name="x.txt")
    assert story.sentences == (Sentence("S1", "Umsatz über 5 Mio. €."),)
    assert any("not valid UTF-8" in w for w in story.warnings)


# --- Degenerate input ----------------------------------------------------------------------


@pytest.mark.parametrize("raw", [b"", b"   \n\t ", b"\x00\x00\x00", b"{}", b"[]", b"null", b"42"])
def test_input_without_sentences_gives_an_empty_story(raw: bytes) -> None:
    story = parse_story(raw, name="x")
    assert story.sentences == ()
    assert story.warnings


def test_an_absurdly_long_numeric_id_does_not_raise() -> None:
    # int() refuses digit strings beyond a few thousand characters.
    story = parse_story(as_json([{"id": "9" * 6000, "text": "Still a sentence."}]), name="x")
    assert story.sentences == (Sentence("S1", "Still a sentence."),)


def test_deeply_nested_json_does_not_raise() -> None:
    story = parse_story(b"[" * 5000 + b"]" * 5000, name="x")
    assert story.sentences == ()


def test_a_markdown_rule_does_not_stall_the_reader() -> None:
    raw = ("-" * 5000 + "\n" + "*-" * 3000 + "x\nS1: After the rules.\n").encode()
    assert parse_story(raw, name="x.md").sentences == (Sentence("S1", "After the rules."),)


def test_duplicate_ids_keep_the_first_and_warn() -> None:
    story = parse_story(
        as_json([{"id": "S1", "text": "First."}, {"id": "S1", "text": "Again."}]), name="x.json"
    )
    assert story.sentences == (Sentence("S1", "First."),)
    assert any("duplicate" in w for w in story.warnings)


def test_more_sentences_than_the_cap_are_dropped_with_a_warning() -> None:
    raw = "\n".join(f"S{n}: Sentence {n}." for n in range(1, MAX_SENTENCES + 50))
    story = parse_story(raw.encode(), name="x.txt")
    assert len(story.sentences) == MAX_SENTENCES
    assert any("sentences" in w for w in story.warnings)


def test_a_thirty_sentence_story_is_read_completely() -> None:
    raw = "\n".join(f"S{n}: Sentence {n}." for n in range(1, 31))
    assert len(parse_story(raw.encode(), name="x.txt").sentences) == 30


def test_an_overlong_sentence_is_truncated_with_a_warning() -> None:
    story = parse_story(b"S1: " + b"a" * (MAX_SENTENCE_CHARS + 10), name="x.txt")
    assert len(story.sentences[0].text) == MAX_SENTENCE_CHARS
    assert any("truncated" in w for w in story.warnings)


def test_load_story_reads_both_fixture_formats(fixtures: Path) -> None:
    for name in ("minimal.json", "minimal.txt"):
        story = load_story(str(fixtures / "stories" / name))
        assert story.sentences == THREE, name


def test_load_story_takes_the_story_id_from_metadata_or_stem(fixtures: Path) -> None:
    assert load_story(str(fixtures / "stories" / "minimal.json")).story_id == "fixture-minimal"
    assert load_story(str(fixtures / "stories" / "minimal.txt")).story_id == "minimal"


@pytest.mark.parametrize("path", [None, "", "/nonexistent/dir/story.json"])
def test_load_story_without_a_readable_file_gives_an_empty_story(path: str | None) -> None:
    story = load_story(path)
    assert story.sentences == ()
    assert story.warnings


def test_load_story_on_a_directory_gives_an_empty_story(tmp_path: Path) -> None:
    story = load_story(str(tmp_path))
    assert story.sentences == ()
    assert story.warnings


@pytest.mark.skipif(os.geteuid() == 0, reason="root can read any file")
def test_load_story_on_an_unreadable_file_gives_an_empty_story(tmp_path: Path) -> None:
    locked = tmp_path / "locked.txt"
    locked.write_text("S1: Secret.", encoding="utf-8")
    locked.chmod(0)
    try:
        story = load_story(str(locked))
    finally:
        locked.chmod(0o600)
    assert story.sentences == ()
    assert any("cannot read" in w for w in story.warnings)


def test_load_story_reads_at_most_the_byte_cap(tmp_path: Path) -> None:
    big = tmp_path / "big.txt"
    big.write_bytes(b"S1: start. " + b"x" * (MAX_STORY_BYTES + 1000))
    story = load_story(str(big))
    assert [s.id for s in story.sentences] == ["S1"]
    assert any("larger than" in w for w in story.warnings)


# --- Properties ----------------------------------------------------------------------------


def assert_well_formed(raw: bytes) -> None:
    story = parse_story(raw, name="fuzz")
    ids = [s.id for s in story.sentences]
    assert len(ids) == len(set(ids))
    assert len(ids) <= MAX_SENTENCES
    assert story.story_id
    for sentence in story.sentences:
        assert sentence.id
        assert len(sentence.text) <= MAX_SENTENCE_CHARS
        sentence.text.encode("utf-8")


@settings(max_examples=300)
@given(st.binary(max_size=2000))
def test_any_bytes_give_a_well_formed_story(raw: bytes) -> None:
    assert_well_formed(raw)


@settings(max_examples=300)
@given(st.text(max_size=2000))
def test_any_text_gives_a_well_formed_story(text: str) -> None:
    assert_well_formed(text.encode("utf-8", "replace"))


json_values = st.recursive(
    st.none()
    | st.booleans()
    | st.integers(-5, 500)
    | st.text(max_size=40)
    | st.sampled_from(["S1", "S2", "s3", "S10", "id", "text"]),
    lambda children: (
        st.lists(children, max_size=6)
        | st.dictionaries(
            st.sampled_from(["id", "text", "sentences", "story", "S1", "S2", "company", "n"])
            | st.text(max_size=8),
            children,
            max_size=6,
        )
    ),
    max_leaves=30,
)


@settings(max_examples=300)
@given(json_values)
def test_any_json_gives_a_well_formed_story(data: object) -> None:
    assert_well_formed(json.dumps(data).encode())


@settings(max_examples=200)
@given(
    st.lists(
        st.text(alphabet=st.characters(categories=["Ll", "Lu", "Nd"]), min_size=1, max_size=30),
        min_size=1,
        max_size=12,
    )
)
def test_marked_sentences_round_trip(texts: list[str]) -> None:
    raw = "\n".join(f"S{n}: {text}" for n, text in enumerate(texts, start=1))
    story = parse_story(raw.encode(), name="x.txt")
    assert [(s.id, s.text) for s in story.sentences] == [
        (f"S{n}", text) for n, text in enumerate(texts, start=1)
    ]


def test_a_story_with_an_empty_list_of_sentences_has_none() -> None:
    """Found by the failure-injection suite (F-119): the story's name became a sentence."""
    story = parse_story(b'{"story_id": "x", "sentences": []}', name="x.json")
    assert story.sentences == ()
    kept = parse_story(b'{"story_id": "x", "text": "S1: One. S2: Two."}', name="x.json")
    assert [s.id for s in kept.sentences] == ["S1", "S2"]
