"""No key in any file of a run (feature F-131, brief 6.9).

A provider's error message can echo the key it was sent: "Incorrect API key provided:
...". Such a message goes into a warning of the run log, into the trace and, through a
reason, into the output. Whatever is written into a run directory is written without
the values of the keys that are set.
"""

from __future__ import annotations

import json
from pathlib import Path

from redflag import output
from redflag.config import Secrets
from redflag.runlog import RunLog
from redflag.trace import Trace

#: Not shaped like a real key: the secret scan of the repository flags those.
KEY = "exampletoken-0123456789-abcdefghij"
OTHER = "anothertoken-9876543210-zyxwvutsrq"


def files_with(directory: Path, needle: str) -> list[str]:
    return sorted(
        path.name
        for path in directory.rglob("*")
        if path.is_file() and needle in path.read_text(encoding="utf-8", errors="replace")
    )


def test_a_key_that_a_provider_echoes_is_in_no_file_of_the_run_directory(tmp_path: Path) -> None:
    Secrets({"ANTHROPIC_API_KEY": KEY, "SERPER_API_KEY": OTHER})
    echoed = f"401 Unauthorized: Incorrect API key provided: {KEY}. Check your key {OTHER}"
    log = RunLog(path=tmp_path / "run_log.json", run_id="r", story_path=None)
    log.warn(f"the model provider refused: {echoed}")
    log.call("search", "serper", 0.0, query=f"q {OTHER}", status="auth")
    log.write()
    trace = Trace(tmp_path / "trace.jsonl", lambda: 0.0)
    trace.event("problem", "S1", step="judge", error=echoed)
    output.atomic_write_text(tmp_path / "output.json", json.dumps({"reason": echoed}))
    assert (tmp_path / "run_log.json").is_file() and (tmp_path / "trace.jsonl").is_file()
    assert files_with(tmp_path, KEY) == [] and files_with(tmp_path, OTHER) == []
    # What stood around the key is still there, and says that something was taken out.
    written = (tmp_path / "trace.jsonl").read_text(encoding="utf-8")
    assert "Incorrect API key provided: [key removed]" in written
    assert (
        json.loads((tmp_path / "output.json").read_text(encoding="utf-8"))["reason"].count(
            "[key removed]"
        )
        == 2
    )


def test_text_without_a_key_is_written_as_it_is(tmp_path: Path) -> None:
    Secrets({"ANTHROPIC_API_KEY": KEY})
    text = '{"quote": "Die Erl\\u00f6se erreichten 4,6 Mrd. Euro."}\n'
    output.atomic_write_text(tmp_path / "a.json", text)
    assert (tmp_path / "a.json").read_text(encoding="utf-8") == text
    assert output.without_keys("nothing to hide") == "nothing to hide"


def test_a_value_too_short_to_be_a_key_is_not_cut_out_of_every_text() -> None:
    """An empty or short value of a key variable would take ordinary words with it."""
    Secrets({"ANTHROPIC_API_KEY": "abc", "SERPER_API_KEY": ""})
    assert output.without_keys("abc and the alphabet") == "abc and the alphabet"


def test_what_a_run_prints_holds_no_key() -> None:
    Secrets({"ANTHROPIC_API_KEY": KEY})
    assert KEY not in output.without_keys(f"warning: the provider said {KEY}")
