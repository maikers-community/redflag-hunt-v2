"""The list of the sites that runs read and cite (``scripts/hosts.py``)."""

from __future__ import annotations

import json
from pathlib import Path

import hosts
import pytest


def a_run(folder: Path, fetched: list[str], cited: list[str]) -> None:
    folder.mkdir(parents=True)
    events = [{"kind": "fetch", "url": url, "ok": True} for url in fetched]
    events.append({"kind": "fetch", "url": "https://down.example/x", "ok": False})
    lines = [json.dumps(event) for event in events] + ["not a line of the trace"]
    (folder / "trace.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
    entries = [{"sentence_id": "S1", "evidence": {"url": url}} for url in cited]
    entries.append({"sentence_id": "S9", "evidence": None})
    (folder / "output.json").write_text(json.dumps({"entries": entries}), encoding="utf-8")


def test_sites_are_counted_over_runs_with_their_tier(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    wiki, blog = "https://en.wikipedia.org/wiki/A", "https://www.blog.example/post"
    a_run(tmp_path / "one", [wiki, blog, blog], [blog])
    a_run(tmp_path / "two", [wiki, "https://www.sec.gov/f"], [blog, wiki])
    (tmp_path / "three").mkdir()
    (tmp_path / "three" / "trace.jsonl").write_text("", encoding="utf-8")  # a run without output
    assert hosts.main([str(tmp_path)]) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0] == "3 runs"
    assert out[1] == "3 sites; by tier: tier 1: 1, tier 2: 1, tier 3: 1"
    assert out[2] == "citations: 3, of them 2 of sites that no list names"
    rows = [line.split() for line in out[4:]]
    assert rows == [
        ["2", "2", "3", "blog.example"],
        ["1", "2", "2", "en.wikipedia.org"],
        ["0", "1", "1", "sec.gov"],
    ], "a page that was not fetched is not counted"
    assert hosts.main([str(tmp_path), "--top", "1"]) == 0
    assert len(capsys.readouterr().out.splitlines()) == 5


@pytest.mark.parametrize("arguments", [[], ["--top"], ["x", "--top", "many"]])
def test_without_a_directory_or_with_a_wrong_number_it_says_how_it_is_used(
    arguments: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    assert hosts.main(arguments) == 2
    assert "usage: python scripts/hosts.py" in capsys.readouterr().err
