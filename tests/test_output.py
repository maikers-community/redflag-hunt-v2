"""Output model and writer: what leaves the system is valid, and the file on disk is
valid at every instant (invariant I2)."""

from __future__ import annotations

import json
import threading
from collections.abc import Mapping, Sequence
from pathlib import Path

import pytest
from hypothesis import given, settings

from kit_shim.schema import ShimSchema
from redflag.output import (
    SCHEMA_VERSION,
    Decision,
    Entry,
    Evidence,
    Judgement,
    Output,
    OutputWriter,
    Verdict,
    atomic_write_text,
    placeholder_output,
)
from redflag.story import Sentence, Story, parse_story
from tests.strategies import outputs

EVIDENCE = Evidence(url="https://example.org/report", quote="the market grew by 11% in 2025")
NO_VERDICT = Verdict(decision=Decision.NO, findings=())


def story_of(*sentences: Sentence) -> Story:
    return Story(story_id="t", sentences=sentences, warnings=(), company_hint=None)


# --- Model invariants ----------------------------------------------------------------------


@pytest.mark.parametrize("judgement", [Judgement.SUPPORTED, Judgement.CONTRADICTED])
def test_a_judged_entry_without_evidence_cannot_be_built(judgement: Judgement) -> None:
    with pytest.raises(ValueError, match="evidence"):
        Entry(sentence_id="S1", claim="c", judgement=judgement, evidence=None)


def test_a_not_verifiable_entry_carries_no_evidence() -> None:
    with pytest.raises(ValueError, match="evidence"):
        Entry(sentence_id="S1", claim="c", judgement=Judgement.NOT_VERIFIABLE, evidence=EVIDENCE)


@pytest.mark.parametrize("url", ["", "ftp://example.org/x", "example.org", "file:///etc/passwd"])
def test_evidence_needs_an_http_url(url: str) -> None:
    with pytest.raises(ValueError, match="url"):
        Evidence(url=url, quote="some quoted words")


@pytest.mark.parametrize("quote", ["", "   ", "\n"])
def test_evidence_needs_a_quote(quote: str) -> None:
    with pytest.raises(ValueError, match="quote"):
        Evidence(url="https://example.org", quote=quote)


def test_an_entry_needs_a_sentence_id() -> None:
    with pytest.raises(ValueError, match="sentence_id"):
        Entry(sentence_id="", claim="c", judgement=Judgement.NOT_VERIFIABLE, evidence=None)


def test_sentence_ids_are_unique_within_an_output() -> None:
    entry = Entry(sentence_id="S1", claim="c", judgement=Judgement.NOT_VERIFIABLE, evidence=None)
    with pytest.raises(ValueError, match="duplicate"):
        Output(story_id="t", entries=(entry, entry), verdict=NO_VERDICT)


def test_an_output_needs_a_story_id() -> None:
    with pytest.raises(ValueError, match="story_id"):
        Output(story_id="", entries=(), verdict=NO_VERDICT)


def test_a_verdict_has_at_most_three_findings() -> None:
    with pytest.raises(ValueError, match="three"):
        Verdict(decision=Decision.NO, findings=("a", "b", "c", "d"))


def test_a_finding_is_not_blank() -> None:
    with pytest.raises(ValueError, match="finding"):
        Verdict(decision=Decision.YES, findings=("a", " "))


# --- Placeholder ---------------------------------------------------------------------------


def test_placeholder_has_one_not_verifiable_entry_per_sentence() -> None:
    story = story_of(Sentence("S1", "First."), Sentence("S2", "Second."))
    output = placeholder_output(story)
    assert [e.sentence_id for e in output.entries] == ["S1", "S2"]
    assert all(e.judgement is Judgement.NOT_VERIFIABLE for e in output.entries)
    assert all(e.evidence is None for e in output.entries)
    assert [e.claim for e in output.entries] == ["First.", "Second."]
    assert output.verdict == Verdict(decision=Decision.NO, findings=())
    assert output.story_id == "t"


def test_placeholder_of_an_empty_story_is_valid() -> None:
    document = placeholder_output(story_of()).to_dict()
    assert document["entries"] == []
    assert ShimSchema().violations(document) == []


def test_to_dict_has_the_assumed_shape() -> None:
    output = Output(
        story_id="t",
        entries=(
            Entry("S1", "claim one", Judgement.CONTRADICTED, EVIDENCE),
            Entry("S2", "claim two", Judgement.NOT_VERIFIABLE, None),
        ),
        verdict=Verdict(Decision.NO, ("S1: claimed 25%, source says 11%",)),
    )
    assert output.to_dict() == {
        "schema_version": SCHEMA_VERSION,
        "story_id": "t",
        "entries": [
            {
                "sentence_id": "S1",
                "claim": "claim one",
                "judgement": "contradicted",
                "evidence": {"url": EVIDENCE.url, "quote": EVIDENCE.quote},
            },
            {
                "sentence_id": "S2",
                "claim": "claim two",
                "judgement": "not_verifiable",
                "evidence": None,
            },
        ],
        "verdict": {"decision": "no", "findings": ["S1: claimed 25%, source says 11%"]},
    }


@settings(max_examples=300)
@given(outputs)
def test_every_output_the_model_can_build_is_schema_valid(output: Output) -> None:
    assert ShimSchema().violations(output.to_dict()) == []


@settings(max_examples=100)
@given(outputs)
def test_every_output_survives_a_json_round_trip(output: Output) -> None:
    document = output.to_dict()
    assert json.loads(json.dumps(document, ensure_ascii=False)) == document


# --- Atomic writing ------------------------------------------------------------------------


def test_atomic_write_creates_and_replaces(tmp_path: Path) -> None:
    target = tmp_path / "f.json"
    atomic_write_text(target, "one")
    atomic_write_text(target, "two")
    assert target.read_text(encoding="utf-8") == "two"
    assert [p.name for p in tmp_path.iterdir()] == ["f.json"]


def test_atomic_write_failure_leaves_the_old_file_intact(tmp_path: Path) -> None:
    target = tmp_path / "f.json"
    atomic_write_text(target, "old")
    with pytest.raises(UnicodeEncodeError):
        atomic_write_text(target, "bad \ud800 surrogate")
    assert target.read_text(encoding="utf-8") == "old"
    assert [p.name for p in tmp_path.iterdir()] == ["f.json"]


def test_atomic_write_removes_its_temporary_file_when_the_move_fails(tmp_path: Path) -> None:
    in_the_way = tmp_path / "f.json"
    in_the_way.mkdir()  # a file cannot be moved over a directory
    with pytest.raises(OSError):
        atomic_write_text(in_the_way, "x")
    assert [p.name for p in tmp_path.iterdir()] == ["f.json"]


def test_a_sentence_without_text_still_gives_a_valid_placeholder() -> None:
    story = parse_story(b"S1:\nS2: Something.", name="x.txt")
    assert [s.text for s in story.sentences] == ["", "Something."]
    assert ShimSchema().violations(placeholder_output(story).to_dict()) == []


def test_atomic_write_into_a_missing_directory_raises(tmp_path: Path) -> None:
    with pytest.raises(OSError):
        atomic_write_text(tmp_path / "missing" / "f.json", "x")


# --- OutputWriter --------------------------------------------------------------------------


class RejectAll:
    def violations(self, output: Mapping[str, object]) -> Sequence[str]:
        return ["first problem", "second problem"]


class Exploding:
    def violations(self, output: Mapping[str, object]) -> Sequence[str]:
        raise RuntimeError("validator broke")


def test_writer_writes_the_document(tmp_path: Path) -> None:
    warnings: list[str] = []
    writer = OutputWriter(tmp_path / "output.json", ShimSchema(), warnings.append)
    output = placeholder_output(story_of(Sentence("S1", "Größe: 5 Mio. €")))
    assert writer.write(output) is True
    on_disk = (tmp_path / "output.json").read_text(encoding="utf-8")
    assert json.loads(on_disk) == output.to_dict()
    assert "Größe" in on_disk  # readable, not \\u-escaped
    assert on_disk.endswith("\n")
    assert warnings == []


def test_writer_never_replaces_a_valid_file_with_an_invalid_candidate(tmp_path: Path) -> None:
    path = tmp_path / "output.json"
    good = placeholder_output(story_of(Sentence("S1", "First.")))
    assert OutputWriter(path, ShimSchema(), lambda _w: None).write(good) is True
    before = path.read_bytes()

    warnings: list[str] = []
    rejecting = OutputWriter(path, RejectAll(), warnings.append)
    assert rejecting.write(placeholder_output(story_of(Sentence("S9", "Other.")))) is False
    assert path.read_bytes() == before
    assert len(warnings) == 1
    assert "first problem" in warnings[0]
    assert "1 more" in warnings[0]


def test_writer_still_writes_when_the_validator_itself_fails(tmp_path: Path) -> None:
    warnings: list[str] = []
    writer = OutputWriter(tmp_path / "output.json", Exploding(), warnings.append)
    output = placeholder_output(story_of(Sentence("S1", "First.")))
    assert writer.write(output) is True
    assert json.loads((tmp_path / "output.json").read_text(encoding="utf-8")) == output.to_dict()
    assert any("validator" in w for w in warnings)


def test_a_failing_validator_is_reported_once(tmp_path: Path) -> None:
    warnings: list[str] = []
    writer = OutputWriter(tmp_path / "output.json", Exploding(), warnings.append)
    output = placeholder_output(story_of(Sentence("S1", "First.")))
    assert writer.write(output) is True
    assert writer.write(output) is True
    assert len(warnings) == 1


def test_writer_rejects_a_document_that_cannot_be_encoded(tmp_path: Path) -> None:
    path = tmp_path / "output.json"
    warnings: list[str] = []
    writer = OutputWriter(path, ShimSchema(), warnings.append)
    assert writer.write(placeholder_output(story_of(Sentence("S1", "First.")))) is True
    before = path.read_bytes()

    unencodable = Output(
        story_id="t",
        entries=(Entry("S1", "lone surrogate \ud800", Judgement.NOT_VERIFIABLE, None),),
        verdict=NO_VERDICT,
    )
    assert writer.write(unencodable) is False
    assert path.read_bytes() == before
    assert any("encoded" in w for w in warnings)


def test_writer_without_a_schema_writes(tmp_path: Path) -> None:
    writer = OutputWriter(tmp_path / "output.json", None, lambda _w: None)
    assert writer.write(placeholder_output(story_of())) is True


def test_concurrent_writers_never_leave_a_torn_file(tmp_path: Path) -> None:
    path = tmp_path / "output.json"
    writer = OutputWriter(path, ShimSchema(), lambda _w: None)
    candidates = [
        placeholder_output(story_of(*(Sentence(f"S{i}", "x" * 500) for i in range(1, n + 1))))
        for n in range(1, 9)
    ]
    assert writer.write(candidates[0])
    stop = threading.Event()
    seen_invalid: list[str] = []

    def read_loop() -> None:
        while not stop.is_set():
            try:
                document = json.loads(path.read_text(encoding="utf-8"))
            except ValueError as exc:  # a torn or half-written file
                seen_invalid.append(str(exc))
                return
            if ShimSchema().violations(document):
                seen_invalid.append("schema")
                return

    def write_loop(output: Output) -> None:
        for _ in range(40):
            writer.write(output)

    reader = threading.Thread(target=read_loop)
    writers = [threading.Thread(target=write_loop, args=(c,)) for c in candidates]
    reader.start()
    for thread in writers:
        thread.start()
    for thread in writers:
        thread.join()
    stop.set()
    reader.join()
    assert seen_invalid == []
    assert sorted(p.name for p in tmp_path.iterdir()) == ["output.json"]


# --- No quote leaves without confirmation (invariant I1) ---------------------------------------

OTHER_EVIDENCE = Evidence(
    url="https://example.org/other", quote="staff rose to 140 at the end of 2025"
)


def judged_output() -> Output:
    return Output(
        story_id="t",
        entries=(
            Entry("S1", "The market grows by 25% a year.", Judgement.CONTRADICTED, EVIDENCE),
            Entry("S2", "The company has 140 employees.", Judgement.SUPPORTED, OTHER_EVIDENCE),
            Entry("S3", "It is a great place to work.", Judgement.NOT_VERIFIABLE, None),
        ),
        verdict=Verdict(Decision.NO, ("S1: the market grows by 11%, not 25%.",)),
    )


def written(path: Path) -> dict[str, object]:
    document: dict[str, object] = json.loads(path.read_text(encoding="utf-8"))
    return document


def test_a_writer_without_a_check_lets_no_quote_out(tmp_path: Path) -> None:
    warnings: list[str] = []
    path = tmp_path / "output.json"
    assert OutputWriter(path, ShimSchema(), warnings.append).write(judged_output()) is True
    document = written(path)
    assert document["entries"] == [
        {
            "sentence_id": "S1",
            "claim": "The market grows by 25% a year.",
            "judgement": "not_verifiable",
            "evidence": None,
        },
        {
            "sentence_id": "S2",
            "claim": "The company has 140 employees.",
            "judgement": "not_verifiable",
            "evidence": None,
        },
        {
            "sentence_id": "S3",
            "claim": "It is a great place to work.",
            "judgement": "not_verifiable",
            "evidence": None,
        },
    ]
    assert len(warnings) == 1
    assert "S1, S2" in warnings[0]


def test_a_quote_that_the_check_confirms_is_written(tmp_path: Path) -> None:
    asked: list[Evidence] = []

    def confirm(evidence: Evidence) -> bool:
        asked.append(evidence)
        return True

    warnings: list[str] = []
    path = tmp_path / "output.json"
    output = judged_output()
    assert OutputWriter(path, ShimSchema(), warnings.append, confirm).write(output) is True
    assert written(path) == output.to_dict()
    assert asked == [EVIDENCE, OTHER_EVIDENCE]
    assert warnings == []


def test_only_the_entry_whose_quote_fails_the_check_is_withheld(tmp_path: Path) -> None:
    warnings: list[str] = []
    path = tmp_path / "output.json"
    writer = OutputWriter(
        path, ShimSchema(), warnings.append, lambda evidence: evidence is OTHER_EVIDENCE
    )
    assert writer.write(judged_output()) is True
    entries = written(path)["entries"]
    assert isinstance(entries, list)
    assert [entry["judgement"] for entry in entries] == [
        "not_verifiable",
        "supported",
        "not_verifiable",
    ]
    assert entries[0]["evidence"] is None
    assert entries[0]["claim"] == "The market grows by 25% a year."
    assert entries[1]["evidence"] == {"url": OTHER_EVIDENCE.url, "quote": OTHER_EVIDENCE.quote}
    assert "S1" in warnings[0]
    assert "S2" not in warnings[0]


def test_findings_go_when_a_judgement_is_withheld(tmp_path: Path) -> None:
    """A finding may rest on the entry that was just withheld, so none is kept."""
    path = tmp_path / "output.json"
    OutputWriter(path, ShimSchema(), lambda _w: None, lambda _e: False).write(judged_output())
    assert written(path)["verdict"] == {"decision": "no", "findings": []}


def test_a_check_that_fails_confirms_nothing(tmp_path: Path) -> None:
    def broken(evidence: Evidence) -> bool:
        raise RuntimeError("the check fell over")

    path = tmp_path / "output.json"
    assert OutputWriter(path, ShimSchema(), lambda _w: None, broken).write(judged_output())
    entries = written(path)["entries"]
    assert isinstance(entries, list)
    assert {entry["judgement"] for entry in entries} == {"not_verifiable"}


# --- The verdict must never cost the entries (review of D9) -------------------------------------


def _judged_output(findings: tuple[str, ...], decision: Decision = Decision.YES) -> Output:
    evidence = Evidence("https://a.example/1", "The register lists a revenue of 3.9 billion.")
    entry = Entry("S1", "Target states a figure.", Judgement.SUPPORTED, evidence)
    return Output("x", (entry,), Verdict(decision, findings))


class _NoLongFindings:
    """A schema like the stand-in's that also limits the length of a finding."""

    def violations(self, document: object) -> list[str]:
        problems = list(ShimSchema().violations(document))
        assert isinstance(document, dict)
        for finding in document["verdict"]["findings"]:
            if len(finding) > 20:
                problems.append("verdict.findings: longer than 20 characters")
        return problems


def test_findings_that_a_schema_refuses_are_left_out_and_the_entries_are_written(
    tmp_path: Path,
) -> None:
    warnings: list[str] = []
    writer = OutputWriter(
        tmp_path / "output.json", _NoLongFindings(), warnings.append, lambda _e: True
    )
    assert writer.write(
        _judged_output(("S1, supported: a finding of more than twenty characters",))
    )
    document = json.loads((tmp_path / "output.json").read_text(encoding="utf-8"))
    assert document["entries"][0]["judgement"] == "supported"
    assert document["verdict"] == {"decision": "yes", "findings": []}
    assert len(warnings) == 1 and "findings of the verdict are left out" in warnings[0]


def test_a_withheld_judgement_takes_a_yes_that_rested_on_it_along(tmp_path: Path) -> None:
    """Decision D-083, rule 1: without a judged entry the answer is no."""
    warnings: list[str] = []
    writer = OutputWriter(tmp_path / "output.json", ShimSchema(), warnings.append, lambda _e: False)
    assert writer.write(_judged_output(("S1, supported.",)))
    document = json.loads((tmp_path / "output.json").read_text(encoding="utf-8"))
    assert document["entries"][0]["judgement"] == "not_verifiable"
    assert document["verdict"] == {"decision": "no", "findings": []}
