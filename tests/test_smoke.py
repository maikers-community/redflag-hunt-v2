"""`make smoke`: one dev story end to end from recorded answers (feature F-074)."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

from redflag.audit import audit_run, tools
from tests.conftest import FIXTURES, REPO_ROOT
from tests.helpers import assert_valid_output, read_json, run_dirs

STORY = "dev-03"


def test_the_smoke_story_plays_back_without_a_network_and_ends_with_evidence(
    tmp_path: Path,
) -> None:
    """What `make smoke` runs. The recording has to answer the pipeline as it is now:
    a playback that cites nothing means that it has to be recorded again."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("REDFLAG_")}
    env.update(
        REDFLAG_OFFLINE="1",
        REDFLAG_REPLAY_DIR=str(FIXTURES / "recorded" / STORY),
        REDFLAG_OUT_DIR=str(tmp_path / "out"),
    )
    result = subprocess.run(
        [str(REPO_ROOT / "run"), str(REPO_ROOT / "bench" / "dev" / f"{STORY}.json")],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert result.returncode == 0
    (run_dir,) = run_dirs(tmp_path / "out")
    document = assert_valid_output(run_dir / "output.json")
    story = read_json(REPO_ROOT / "bench" / "dev" / f"{STORY}.json")
    assert [entry["sentence_id"] for entry in document["entries"]] == [
        sentence["id"] for sentence in story["sentences"]
    ]
    cited = [entry for entry in document["entries"] if entry["evidence"]]
    assert len(cited) >= 3, "the recording no longer answers this pipeline: record it again"
    log = read_json(run_dir / "run_log.json")
    assert log["status"] == "completed" and log["cost"]["total_usd"] == 0
    audit = audit_run(run_dir, *tools())
    assert audit.cited == len(cited)
    assert audit.auditable and audit.clean, audit


def test_the_make_target_runs_that_story_from_that_recording() -> None:
    makefile = (REPO_ROOT / "Makefile").read_text(encoding="utf-8")
    assert f"SMOKE := {STORY}" in makefile
    recipe = "REDFLAG_REPLAY_DIR=tests/fixtures/recorded/$(SMOKE) ./run bench/dev/$(SMOKE).json"
    assert recipe in makefile
