"""The output document and the only code that writes it (pipeline stage S10).

Three guarantees live here. The first two are part of invariant I2, the third is the
last line of invariant I1:

* What the model types can build is schema-valid by construction. A judged entry cannot
  exist without evidence, a ``not_verifiable`` entry cannot carry any.
* The file on disk is replaced atomically, and a candidate that fails validation never
  replaces a valid file. A kill at any instant leaves a complete, valid document.
* No quote reaches the file unless the writer's own check confirms it at that moment.
  The pipeline builds evidence through the gate anyway (``redflag.evidence``); this
  check does not depend on the pipeline having done so.

This module uses only the standard library so that a broken dependency cannot stop an
output from being written.
"""

from __future__ import annotations

import contextlib
import json
import os
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from redflag.interfaces import SchemaPort
from redflag.story import Story

#: Version of the stand-in schema in ``kit_shim/output.schema.json`` (assumption U3).
SCHEMA_VERSION = "shim-0"


class Judgement(StrEnum):
    SUPPORTED = "supported"
    CONTRADICTED = "contradicted"
    NOT_VERIFIABLE = "not_verifiable"


class Decision(StrEnum):
    YES = "yes"
    NO = "no"


@dataclass(frozen=True, slots=True)
class Evidence:
    """A URL and a quote from the text of that page.

    Building one does not make the quote valid. Only the evidence gate (brief 6.3,
    invariant I1) may hand an ``Evidence`` to an ``Entry`` that leaves the system.
    """

    url: str
    quote: str

    def __post_init__(self) -> None:
        if not self.url.startswith(("http://", "https://")):
            raise ValueError(f"evidence url must be http or https, got {self.url!r}")
        if not self.quote.strip():
            raise ValueError("evidence quote must not be blank")


@dataclass(frozen=True, slots=True)
class Entry:
    """The answer for one sentence ID."""

    sentence_id: str
    claim: str
    judgement: Judgement
    evidence: Evidence | None

    def __post_init__(self) -> None:
        if not self.sentence_id:
            raise ValueError("sentence_id must not be empty")
        judged = self.judgement is not Judgement.NOT_VERIFIABLE
        if judged and self.evidence is None:
            # A judgement without a validated quote can only lose points (brief 2.2).
            raise ValueError(f"a {self.judgement.value} entry needs evidence")
        if not judged and self.evidence is not None:
            raise ValueError("a not_verifiable entry carries no evidence (assumption U9)")


@dataclass(frozen=True, slots=True)
class Verdict:
    decision: Decision
    findings: tuple[str, ...]

    def __post_init__(self) -> None:
        if len(self.findings) > 3:
            raise ValueError("a verdict has at most three findings")
        if any(not finding.strip() for finding in self.findings):
            raise ValueError("a finding must not be blank")


@dataclass(frozen=True, slots=True)
class Output:
    story_id: str
    entries: tuple[Entry, ...]
    verdict: Verdict

    def __post_init__(self) -> None:
        if not self.story_id:
            raise ValueError("story_id must not be empty")
        ids = [entry.sentence_id for entry in self.entries]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate sentence_id in entries: one entry per sentence")

    def to_dict(self) -> dict[str, object]:
        return {
            "schema_version": SCHEMA_VERSION,
            "story_id": self.story_id,
            "entries": [
                {
                    "sentence_id": entry.sentence_id,
                    "claim": entry.claim,
                    "judgement": entry.judgement.value,
                    "evidence": (
                        None
                        if entry.evidence is None
                        else {"url": entry.evidence.url, "quote": entry.evidence.quote}
                    ),
                }
                for entry in self.entries
            ],
            "verdict": {
                "decision": self.verdict.decision.value,
                "findings": list(self.verdict.findings),
            },
        }


def placeholder_output(story: Story) -> Output:
    """The answer that is always safe: every sentence ``not_verifiable``, which scores 0.

    The claim is the sentence as written. The decision is "no" because nothing has been
    verified; it carries no findings.
    """
    return Output(
        story_id=story.story_id,
        entries=tuple(
            Entry(
                sentence_id=sentence.id,
                claim=sentence.text,
                judgement=Judgement.NOT_VERIFIABLE,
                evidence=None,
            )
            for sentence in story.sentences
        ),
        verdict=Verdict(decision=Decision.NO, findings=()),
    )


#: The values of the keys that are set, longest first. Never printed, never written.
_KEYS: tuple[str, ...] = ()
#: A value shorter than this is no key: cutting it out would take ordinary words along.
_SHORTEST_KEY = 12
REMOVED = "[key removed]"


def keep_out(values: Sequence[str]) -> None:
    """Note the values of keys, so that no file of a run and no printed line holds one.

    A provider's error message can echo the key it was sent (brief 6.9, feature F-131).
    Values are added, never taken away: a key that was set once stays out.
    """
    global _KEYS
    wanted = {value.strip() for value in values if len(value.strip()) >= _SHORTEST_KEY}
    _KEYS = tuple(sorted(wanted.union(_KEYS), key=len, reverse=True))


def without_keys(text: str) -> str:
    """``text`` with every key value replaced by a note that one was removed."""
    for key in _KEYS:
        if key in text:
            text = text.replace(key, REMOVED)
    return text


def atomic_write_text(path: Path, text: str) -> None:
    """Replace ``path`` with ``text`` in one step.

    The text is encoded before the disk is touched, written to a temporary file in the
    same directory and moved over the target. Readers, and a process killed at any
    moment, therefore see either the old file or the new one, never a partial file.
    """
    data = without_keys(text).encode("utf-8")
    temporary = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        with temporary.open("wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        temporary.replace(path)
    except BaseException:
        with contextlib.suppress(OSError):
            temporary.unlink()
        raise


class OutputWriter:
    """Owns the output file of one run."""

    def __init__(
        self,
        path: Path,
        schema: SchemaPort | None,
        warn: Callable[[str], None],
        confirm: Callable[[Evidence], bool] | None = None,
    ) -> None:
        """``confirm`` says whether a quote is on the logged text of its page.

        Without it nothing can be confirmed, and no judged entry is written.
        """
        self.path = path
        self._schema = schema
        self._warn = warn
        self._confirm = confirm
        self._lock = threading.Lock()
        self._validator_failed = False

    def write(self, output: Output) -> bool:
        """Replace the output file with ``output`` if it is valid.

        A judged entry whose quote is not confirmed is written as ``not_verifiable``.
        Returns ``False`` and leaves the file untouched when the candidate is rejected.
        Raises ``OSError`` when the file system refuses the write.
        """
        confirmed = self._confirmed(output)
        document = confirmed.to_dict()
        problems = self._violations(document)
        if problems and confirmed.verdict.findings:
            # The findings are for a reader; the entries are the answer. A schema that
            # refuses a finding (its length, its form) must not cost the entries.
            bare = Output(
                confirmed.story_id, confirmed.entries, Verdict(confirmed.verdict.decision, ())
            ).to_dict()
            if not self._violations(bare):
                self._warn(
                    f"the findings of the verdict are left out: {problems[0]} (the entries "
                    "are written)"
                )
                document, problems = bare, []
        if problems:
            more = f" (+{len(problems) - 1} more)" if len(problems) > 1 else ""
            self._warn(f"rejected an invalid output candidate: {problems[0]}{more}")
            return False
        text = json.dumps(document, ensure_ascii=False, indent=2) + "\n"
        try:
            with self._lock:
                atomic_write_text(self.path, text)
        except UnicodeEncodeError as exc:
            self._warn(f"rejected an output candidate that cannot be encoded as UTF-8: {exc}")
            return False
        return True

    def _confirmed(self, output: Output) -> Output:
        """``output`` without the judgements whose quote the check does not confirm."""
        withheld: list[str] = []
        entries: list[Entry] = []
        for entry in output.entries:
            if entry.evidence is None or self._is_confirmed(entry.evidence):
                entries.append(entry)
            else:
                entries.append(
                    Entry(entry.sentence_id, entry.claim, Judgement.NOT_VERIFIABLE, None)
                )
                withheld.append(entry.sentence_id)
        if not withheld:
            return output
        self._warn(
            f"withheld the judgement for {', '.join(withheld)}: the quote could not be "
            "confirmed against the logged text of its page"
        )
        # A finding may rest on an entry that was just withheld, so none is kept; and
        # a yes needs a judged entry that is still there (decision D-083, rule 1).
        left = any(entry.evidence is not None for entry in entries)
        decision = output.verdict.decision if left else Decision.NO
        return Output(output.story_id, tuple(entries), Verdict(decision, ()))

    def _is_confirmed(self, evidence: Evidence) -> bool:
        if self._confirm is None:
            return False
        try:
            return self._confirm(evidence) is True
        except Exception:  # noqa: BLE001 - a check that fails confirms nothing (I1)
            return False

    def _violations(self, document: dict[str, object]) -> Sequence[str]:
        if self._schema is None:
            return ()
        try:
            return self._schema.violations(document)
        except Exception as exc:  # noqa: BLE001 - a broken validator must not cost the output (I2)
            if not self._validator_failed:
                self._validator_failed = True
                self._warn(
                    f"the output validator failed ({type(exc).__name__}: {exc}); "
                    "writing without validation"
                )
            return ()
