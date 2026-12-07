"""The sealed benchmark sets (brief 7.2 "Isolation", invariant I7; features F-104, F-108,
F-110 and F-111).

A sealed story lies in its set as a file that says nothing without the key of the
machine, beside an index of identifiers, tags and counts. A checkpoint opens the set
outside the repository, removes what it opened and prints aggregates. Everything here
works on a synthetic sealed set under a temporary root, made from a fixture story.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import stat
import subprocess
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from redflag import bench, sealed
from tests.conftest import FIXTURES, REPO_ROOT

STORY = "heldout-01"
BOARD = "# Leaderboard\n\n| Date | Run | Notes |\n|---|---|---|\n\nHow to read it.\n"
REPORT = "# Verification of heldout-01\n\nfound 3 of 3 key items (100%)\n\naccept\n"


def fixture_texts(story_id: str = STORY, source: str = "fx-en-1") -> tuple[str, str]:
    """A fixture story and its key under the identifier of a sealed story."""
    story = json.loads((FIXTURES / "stories" / f"{source}.json").read_text(encoding="utf-8"))
    key = json.loads((FIXTURES / "stories" / f"{source}.key.json").read_text(encoding="utf-8"))
    story["story_id"] = key["story_id"] = story_id
    key["tags"] = ["country:gb", "size:large", "names:in-text"]
    for item in key["items"]:
        item["tags"] = []  # the fixtures' own tags are plain words, older than the guide
    key["items"][0]["tags"] = ["lang:en", "format:html"]
    return json.dumps(story, ensure_ascii=False), json.dumps(key, ensure_ascii=False)


def staged(
    root: Path, story_id: str = STORY, source: str = "fx-en-1", report: str = REPORT
) -> Path:
    directory = root / sealed.STAGING / story_id
    directory.mkdir(parents=True)
    story, key = fixture_texts(story_id, source)
    (directory / f"{story_id}.json").write_text(story, encoding="utf-8")
    (directory / f"{story_id}.key.json").write_text(key, encoding="utf-8")
    (directory / sealed.REPORT).write_text(report.replace(STORY, story_id), encoding="utf-8")
    return directory


def company(source: str = "fx-en-1") -> str:
    key = json.loads((FIXTURES / "stories" / f"{source}.key.json").read_text(encoding="utf-8"))
    return str(key["company"]["name"])


@pytest.fixture
def root(tmp_path: Path) -> Path:
    home = tmp_path / "root"
    (home / "bench").mkdir(parents=True)
    shutil.copy(REPO_ROOT / "bench" / "key.schema.json", home / "bench" / "key.schema.json")
    (home / "evals").mkdir()
    (home / "evals" / "LEADERBOARD.md").write_text(BOARD, encoding="utf-8")
    (home / "docs").mkdir()
    (home / "docs" / "DECISIONS.md").write_text("# Decisions\n", encoding="utf-8")
    return home


@pytest.fixture
def one_sealed(root: Path) -> Path:
    staged(root)
    assert sealed.claim(root, STORY, company())
    sealed.seal(root, STORY)
    return root


def distinctive(source: str = "fx-en-1") -> set[str]:
    """What only the story or its key would say: the leak check's own tokens, and every
    sentence and quote."""
    story = json.loads((FIXTURES / "stories" / f"{source}.json").read_text(encoding="utf-8"))
    key = json.loads((FIXTURES / "stories" / f"{source}.key.json").read_text(encoding="utf-8"))
    tokens = set(bench.distinctive_tokens(story, key))
    tokens.update(sentence["text"] for sentence in story["sentences"])
    tokens.update(e["quote"] for item in key["items"] for e in item.get("evidence") or [])
    return {token for token in tokens if len(token) >= 4}


def said_of_the_story(text: str, source: str = "fx-en-1") -> list[str]:
    return sorted(token for token in distinctive(source) if token.casefold() in text.casefold())


# --- Encryption --------------------------------------------------------------------------------


@given(st.binary(max_size=2000), st.binary(min_size=32, max_size=32))
def test_what_is_sealed_opens_again_with_its_key(plain: bytes, key: bytes) -> None:
    assert sealed.decrypt(key, sealed.encrypt(key, plain)) == plain


def test_a_sealed_file_shows_nothing_of_what_it_holds() -> None:
    key, plain = b"k" * 32, b"The group employs more than 34,000 people worldwide. " * 20
    blob = sealed.encrypt(key, plain)
    assert plain[:12] not in blob and b"34,000" not in blob
    assert sealed.encrypt(key, plain) != blob, "the same text is sealed differently each time"


def test_another_key_or_a_changed_file_opens_nothing() -> None:
    key, blob = b"k" * 32, sealed.encrypt(b"k" * 32, b"a story")
    with pytest.raises(sealed.Refused):
        sealed.decrypt(b"x" * 32, blob)
    changed = blob[:-1] + bytes([blob[-1] ^ 1])
    with pytest.raises(sealed.Refused):
        sealed.decrypt(key, changed)
    with pytest.raises(sealed.Refused):
        sealed.decrypt(key, b"plain text that was never sealed")


def test_the_key_is_made_once_for_its_owner_only_and_is_not_made_by_a_reader(root: Path) -> None:
    with pytest.raises(sealed.Refused):
        sealed.the_key(root)
    key = sealed.the_key(root, create=True)
    path = root / sealed.KEY_FILE
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert len(key) == 32 and sealed.the_key(root) == key == sealed.the_key(root, create=True)


def test_git_and_searches_leave_the_key_and_the_staging_directory_out() -> None:
    ignored = (REPO_ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert sealed.KEY_FILE in ignored and ".staging/" in ignored
    searched = (REPO_ROOT / ".ignore").read_text(encoding="utf-8").splitlines()
    assert sealed.KEY_FILE in searched and ".staging/sealed/" in searched


# --- Sealing -----------------------------------------------------------------------------------


def test_a_verified_story_is_sealed_and_its_staging_directory_is_gone(root: Path) -> None:
    """Feature F-108: what is left in the repository is identifiers, tags and counts."""
    directory = staged(root)
    assert sealed.claim(root, STORY, company())
    entry = sealed.seal(root, STORY)
    assert not directory.exists()
    key = json.loads(fixture_texts()[1])
    assert entry["story_id"] == STORY and entry["tags"] == sorted(key["tags"])
    assert entry["sentences"] == len(key["items"])
    assert sum(entry["labels"].values()) == len(key["items"])
    assert (entry["blind_found"], entry["blind_items"]) == (3, 3)
    assert sealed.listing(root, "heldout") == [entry]
    for path in (root / "bench").rglob("*"):
        if path.is_file() and path.name != "key.schema.json":
            text = path.read_bytes().decode("utf-8", errors="replace")
            assert said_of_the_story(text) == [], path


def test_a_sealed_set_opens_to_the_story_the_key_and_a_record_that_counts(
    one_sealed: Path, tmp_path: Path
) -> None:
    directory = sealed.opened(one_sealed, "heldout", tmp_path / "open")
    story, key = fixture_texts()
    assert (directory / f"{STORY}.json").read_text(encoding="utf-8") == story
    assert (directory / f"{STORY}.key.json").read_text(encoding="utf-8") == key
    assert [s.story_id for s in bench.verified(directory)] == [STORY]


def test_a_sealed_file_that_changed_is_not_opened(one_sealed: Path, tmp_path: Path) -> None:
    path = one_sealed / "bench" / "heldout" / f"{STORY}.sealed"
    path.write_bytes(path.read_bytes() + b"x")
    with pytest.raises(sealed.Refused, match="not the one its index names"):
        sealed.opened(one_sealed, "heldout", tmp_path / "open")


@pytest.mark.parametrize(
    ("spoil", "why"),
    [
        ("report", "last word of the verifier's report is not accept"),
        ("no report", "no verification.md"),
        ("sentence", "one item per sentence"),
        ("schema", "does not fit its schema"),
        ("identifier", "do not carry the same identifier"),
        ("notice", "exercise material"),
        ("no claim", "was not claimed"),
    ],
)
def test_what_is_not_verified_or_not_in_order_is_not_sealed(
    root: Path, spoil: str, why: str
) -> None:
    directory = staged(root)
    if spoil != "no claim":
        assert sealed.claim(root, STORY, company())
    story_path, key_path = directory / f"{STORY}.json", directory / f"{STORY}.key.json"
    story, key = json.loads(story_path.read_text("utf-8")), json.loads(key_path.read_text("utf-8"))
    if spoil == "report":
        (directory / sealed.REPORT).write_text("# Verification\n\nrevise\n", encoding="utf-8")
    elif spoil == "no report":
        (directory / sealed.REPORT).unlink()
    elif spoil == "sentence":
        story["sentences"][0]["text"] += " And more."
    elif spoil == "schema":
        del key["items"][0]["label"]
    elif spoil == "identifier":
        story["story_id"] = "heldout-02"
    elif spoil == "notice":
        story["notice"] = "A story."
    story_path.write_text(json.dumps(story), encoding="utf-8")
    key_path.write_text(json.dumps(key), encoding="utf-8")
    with pytest.raises(sealed.Refused, match=why) as refusal:
        sealed.seal(root, STORY)
    assert said_of_the_story(str(refusal.value)) == [], "a refusal says nothing of the story"
    assert directory.is_dir() and sealed.listing(root, "heldout") == []


def test_a_sealed_story_is_not_replaced(one_sealed: Path) -> None:
    staged(one_sealed)
    with pytest.raises(sealed.Refused, match="sealed already"):
        sealed.seal(one_sealed, STORY)


@pytest.mark.parametrize(
    "name", ["dev-01", "heldout-1", "heldout-001", "../heldout-01", "sealed-01"]
)
def test_only_a_story_with_the_name_of_a_sealed_set_is_sealed(root: Path, name: str) -> None:
    with pytest.raises(sealed.Refused):
        sealed.seal(root, name)


# --- Companies ---------------------------------------------------------------------------------


def test_a_company_is_the_same_with_or_without_its_legal_form_case_and_accents() -> None:
    assert sealed.company_key("Wienerberger AG") == sealed.company_key("wienerberger")
    assert sealed.company_key("Lindt & Sprüngli") == sealed.company_key("LINDT UND SPRUNGLI AG")
    assert sealed.company_key("TRUMPF SE + Co. KG") == sealed.company_key("Trumpf")
    assert sealed.company_key("Acme") != sealed.company_key("Acme Sensors")
    assert sealed.company_key("Holding AG") == "holdingag", "a name of legal forms only stays"


def test_no_company_is_claimed_twice_and_the_record_names_none(root: Path) -> None:
    assert sealed.claim(root, "heldout-01", "Nordwind Sensorik GmbH")
    assert not sealed.claim(root, "heldout-02", "nordwind sensorik")
    assert not sealed.claim(root, "dev-13", "Nordwind Sensorik")
    assert sealed.claim(root, "heldout-01", "Nordwind Sensorik"), "its own company, again"
    assert sealed.claim(root, "heldout-02", "Suedwind Optik AG")
    assert sealed.claim(root, "heldout-01", "Ostwind AG"), "an author may change its mind"
    assert sealed.claim(root, "heldout-03", "Nordwind Sensorik"), "and the first one is free"
    record = (root / sealed.CLAIMS).read_text(encoding="utf-8").casefold()
    assert "wind" not in record and "optik" not in record


def test_the_company_of_an_open_story_is_taken(root: Path) -> None:
    directory = root / "bench" / "dev"
    directory.mkdir()
    for suffix in (".json", ".key.json"):
        shutil.copy(FIXTURES / "stories" / f"fx-en-1{suffix}", directory / f"fx-en-1{suffix}")
    assert not sealed.claim(root, "heldout-01", company().upper() + " plc")
    assert sealed.claim(root, "fx-en-1", company()), "but not for the story that has it"


def test_a_story_whose_company_another_story_has_is_not_sealed(one_sealed: Path) -> None:
    staged(one_sealed, "heldout-02")
    with pytest.raises(sealed.Refused, match="belongs to another story"):
        sealed.seal(one_sealed, "heldout-02")


# --- The command -------------------------------------------------------------------------------


def test_the_listing_names_identifiers_tags_and_counts_only(
    one_sealed: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert sealed.main(["list"], root=one_sealed) == 0
    shown = capsys.readouterr().out
    assert STORY in shown and "heldout: 1 sealed stories" in shown and "rehearsal: 0" in shown
    assert "blind 3 of 3" in shown
    assert said_of_the_story(shown) == []


def test_the_command_claims_seals_and_refuses_in_words(
    root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    staged(root)
    assert sealed.main(["seal", STORY], root=root) == 2
    assert "was not claimed" in capsys.readouterr().err
    assert sealed.main(["claim", STORY, company()], root=root) == 0
    assert sealed.main(["claim", "heldout-02", company()], root=root) == 0
    assert capsys.readouterr().out.split() == ["claimed", "taken"]
    assert sealed.main(["seal", STORY], root=root) == 0
    shown = capsys.readouterr().out
    assert shown.startswith(STORY) and said_of_the_story(shown) == []
    assert sealed.main(["list", "dev"], root=root) == 2
    assert sealed.main(["open", STORY], root=root) == 2
    assert "usage" in capsys.readouterr().err


# --- Coverage ----------------------------------------------------------------------------------


def test_the_coverage_table_counts_the_tags_of_open_and_sealed_sets(one_sealed: Path) -> None:
    """Feature F-111."""
    directory = one_sealed / "bench" / "dev"
    (directory / "reports").mkdir(parents=True)
    for suffix in (".json", ".key.json"):
        shutil.copy(FIXTURES / "stories" / f"fx-de-1{suffix}", directory / f"fx-de-1{suffix}")
    report = directory / "reports" / "fx-de-1.verification.md"
    report.write_text("# Verification of fx-de-1\n\naccept\n", encoding="utf-8")
    bench.record(directory, "fx-de-1", report)
    table = sealed.coverage(one_sealed)
    lines = table.splitlines()
    assert lines[0] == "| Tag | dev | heldout |" and lines[2] == "| stories | 1 | 1 |"
    key = json.loads(fixture_texts()[1])
    red_flags = sum(item["label"] == "red_flag" for item in key["items"])
    assert any(re.fullmatch(rf"\| label:red_flag \| \d+ \| {red_flags} \|", line) for line in lines)
    assert any(line.startswith("| lang:") for line in lines)
    assert said_of_the_story(table) == [] and said_of_the_story(table, "fx-de-1") == []


# --- Checkpoints -------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def cache(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A cache with every answer a run of the sealed fixture story asks for."""
    home = tmp_path_factory.mktemp("cache")
    story, _ = fixture_texts()
    (home / f"{STORY}.json").write_text(story, encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith("REDFLAG_")}
    env.update(
        REDFLAG_OFFLINE="1",
        REDFLAG_OUT_DIR=str(home / "fill"),
        REDFLAG_REPLAY_DIR=str(FIXTURES / "replay" / "fx-en-1"),
        REDFLAG_CACHE_DIR=str(home / "cache"),
    )
    subprocess.run(
        [str(REPO_ROOT / "run"), str(home / f"{STORY}.json")],
        env=env, check=True, capture_output=True, timeout=60,
    )  # fmt: skip
    return home / "cache"


def a_checkpoint(root: Path, cache: Path, **more: Any) -> tuple[int, str]:
    said: list[str] = []
    code = sealed.checkpoint(
        root, "heldout", code_root=REPO_ROOT, out=said.append, live=False, cache_dir=cache, **more
    )
    return code, "\n".join(said)


def test_a_checkpoint_says_aggregates_and_nothing_of_a_sentence(
    one_sealed: Path, cache: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Features F-105 and F-110."""
    monkeypatch.setattr(sealed.tempfile, "tempdir", str(tmp_path))
    code, shown = a_checkpoint(one_sealed, cache, note="a test")
    assert code == 0, shown
    key = json.loads(fixture_texts()[1])
    most = sum({"red_flag": 3, "true_claim": 1}.get(item["label"], 0) for item in key["items"])
    assert f"1 stories, {most} of {most} points, normalised 1.000" in shown
    assert "sealed checkpoint 1 on heldout" in shown and "error categories" in shown
    assert "loss funnel" in shown and "red-flag recall 100%" in shown
    assert said_of_the_story(shown) == []
    assert not re.search(r"\bS\d+\b|https?://|www\.", shown), "no sentence and no address"
    assert STORY not in shown, "and no line about one story"
    assert list(tmp_path.glob("redflag-sealed-*")) == [], "what was opened is removed"

    (kept,) = sealed.checkpoints(one_sealed, "heldout")
    assert kept["checkpoint"] == 1 and kept["rates"]["points"] == most
    written = (one_sealed / sealed.CHECKPOINTS).read_text(encoding="utf-8")
    assert said_of_the_story(written) == [] and STORY not in written
    board = (one_sealed / "evals" / "LEADERBOARD.md").read_text(encoding="utf-8").splitlines()
    assert "| heldout |" in board[4] and "sealed checkpoint 1: a test" in board[4]
    assert board[5:] == ["", "How to read it."]


def test_the_fourth_checkpoint_needs_a_decision_of_its_own(one_sealed: Path, cache: Path) -> None:
    """Feature F-110: the sealed set is scored at three checkpoints only."""
    for number in (1, 2, 3):
        assert a_checkpoint(one_sealed, cache)[0] == 0, number
    code, shown = a_checkpoint(one_sealed, cache)
    assert code == 2 and "3 checkpoints only" in shown
    decisions = one_sealed / "docs" / "DECISIONS.md"
    decisions.write_text(
        "# Decisions\n\n## D-101 · something else\n\nNothing about the sealed set.\n\n"
        "## D-102 · one more checkpoint\n\n`make eval-heldout` runs checkpoint 4, because.\n",
        encoding="utf-8",
    )
    for decision in ("D-101", "D-103", "D-10", "eval-heldout"):
        assert a_checkpoint(one_sealed, cache, decision=decision)[0] == 2, decision
    assert a_checkpoint(one_sealed, cache, decision="D-102")[0] == 0
    assert [c["decision"] for c in sealed.checkpoints(one_sealed, "heldout")][2:] == [None, "D-102"]
    code, shown = a_checkpoint(one_sealed, cache, decision="D-102")
    assert code == 2, "a decision allows one checkpoint"
    assert len(sealed.checkpoints(one_sealed, "heldout")) == 4


def test_a_run_that_is_no_measurement_is_no_checkpoint(
    one_sealed: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sealed.tempfile, "tempdir", str(tmp_path))
    code, shown = a_checkpoint(one_sealed, tmp_path / "an-empty-cache")
    assert code == 4 and "not a measurement" in shown
    assert sealed.checkpoints(one_sealed, "heldout") == []
    assert list(tmp_path.glob("redflag-sealed-*")) == []
    assert "sealed checkpoint" not in (one_sealed / "evals" / "LEADERBOARD.md").read_text("utf-8")


def test_nothing_is_evaluated_without_a_story_without_the_key_or_on_another_set(
    root: Path, one_sealed: Path, cache: Path
) -> None:
    said: list[str] = []
    assert sealed.checkpoint(root, "rehearsal", code_root=REPO_ROOT, out=said.append) == 2
    (one_sealed / sealed.KEY_FILE).unlink()
    code, shown = a_checkpoint(one_sealed, cache)
    assert code == 2 and "open only where they were sealed" in shown
    shutil.rmtree(one_sealed / "bench" / "heldout")
    code, shown = a_checkpoint(one_sealed, cache)
    assert code == 2 and "no sealed story" in shown


def test_the_make_target_runs_the_sealed_scorer() -> None:
    makefile = (REPO_ROOT / "Makefile").read_text(encoding="utf-8")
    assert "python -m redflag.sealed checkpoint heldout" in makefile
    assert "python -m redflag.sealed seal" in makefile


def test_the_index_holds_the_blind_count_of_the_round_that_accepted(root: Path) -> None:
    rounds = (
        "# Verification of heldout-01\n\nfound 1 of 3 key items (33%)\n\nrevise\n\n"
        "# Verification of heldout-01, round 2\n\nfound 3 of 3 key items (100%)\n\naccept\n"
    )
    staged(root, report=rounds)
    assert sealed.claim(root, STORY, company())
    entry = sealed.seal(root, STORY)
    assert (entry["blind_found"], entry["blind_items"]) == (3, 3)


# --- After the review of D6 --------------------------------------------------------------------


def test_a_checkpoint_that_is_told_to_stop_removes_what_it_opened(
    one_sealed: Path, cache: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A timeout of the shell or a closed terminal sends a signal, and ``finally`` does
    not run for one that nobody handles: while a set is open, the signals that end a
    process are turned into an exit. What an earlier checkpoint left behind after a kill
    that nothing can handle is swept at the start of the next one."""
    import signal

    from redflag import evaluate

    monkeypatch.setattr(sealed.tempfile, "tempdir", str(tmp_path))
    left_behind = tmp_path / "redflag-sealed-left"
    (left_behind / "bench").mkdir(parents=True)
    before = signal.getsignal(signal.SIGTERM)
    seen: list[Path] = []

    def stopped(set_dir: Path, **_: object) -> int:
        seen.append(set_dir)
        assert not left_behind.exists(), "swept before the set is opened"
        assert (set_dir / f"{STORY}.json").is_file()
        handler = signal.getsignal(signal.SIGTERM)
        assert callable(handler) and handler is not before
        handler(signal.SIGTERM, None)  # what the operating system would do
        raise AssertionError("the handler ends the checkpoint")

    monkeypatch.setattr(evaluate, "run_set", stopped)
    with pytest.raises(SystemExit):
        a_checkpoint(one_sealed, cache)
    assert seen and list(tmp_path.glob("redflag-sealed-*")) == []
    assert signal.getsignal(signal.SIGTERM) is before, "and the handlers are put back"
    assert sealed.checkpoints(one_sealed, "heldout") == []


def test_the_decision_that_describes_the_mechanism_allows_no_further_checkpoint() -> None:
    """D-078 names eval-heldout because it describes it. A decision allows the checkpoint
    it names by its number, and no other."""
    assert not sealed._decided(REPO_ROOT, "D-078", 4)
    assert not sealed._decided(REPO_ROOT, "D-078", 5)


@pytest.mark.parametrize("damage", ["invalid", "missing"])
def test_a_record_of_checkpoints_that_cannot_be_trusted_stops_the_next_one(
    one_sealed: Path, cache: Path, damage: str
) -> None:
    """The count is a file. If it is gone or unreadable while the leaderboard shows a
    sealed checkpoint, the next run would call itself the first and write over the rest."""
    assert a_checkpoint(one_sealed, cache)[0] == 0
    record = one_sealed / sealed.CHECKPOINTS
    if damage == "invalid":
        record.write_text("{not json", encoding="utf-8")
    else:
        record.unlink()
    code, shown = a_checkpoint(one_sealed, cache)
    assert code == 2 and "evals/checkpoints.json" in shown
    board = (one_sealed / "evals" / "LEADERBOARD.md").read_text(encoding="utf-8")
    assert board.count("sealed checkpoint") == 1, "nothing was run"


def test_a_tag_that_could_carry_content_keeps_a_story_out(root: Path) -> None:
    directory = staged(root)
    assert sealed.claim(root, STORY, company())
    key_path = directory / f"{STORY}.key.json"
    key = json.loads(key_path.read_text("utf-8"))
    key["tags"].append("sector:Greggs plc, 2,151 million")
    key_path.write_text(json.dumps(key), encoding="utf-8")
    with pytest.raises(sealed.Refused, match="tag") as refusal:
        sealed.seal(root, STORY)
    assert said_of_the_story(str(refusal.value)) == []
    key["tags"][-1] = "sector:food-retail"
    key["items"][0]["tags"] = ["lang:en", "a tag without a kind"]
    key_path.write_text(json.dumps(key), encoding="utf-8")
    with pytest.raises(sealed.Refused, match="tag"):
        sealed.seal(root, STORY)


def test_no_new_key_is_made_while_sealed_stories_wait_for_the_old_one(one_sealed: Path) -> None:
    """A second key would seal the next story so that it opens with one key and the
    stories before it with another, and the staging directory is gone by then."""
    (one_sealed / sealed.KEY_FILE).unlink()
    staged(one_sealed, "heldout-02", source="fx-de-1")
    assert sealed.claim(one_sealed, "heldout-02", company("fx-de-1"))
    with pytest.raises(sealed.Refused, match="open only where they were sealed"):
        sealed.seal(one_sealed, "heldout-02")
    assert (one_sealed / sealed.STAGING / "heldout-02").is_dir()
    assert not (one_sealed / sealed.KEY_FILE).exists()


def test_the_company_of_a_sealed_story_is_not_given_up_by_a_later_claim(one_sealed: Path) -> None:
    with pytest.raises(sealed.Refused, match="sealed"):
        sealed.claim(one_sealed, STORY, "Another Company Ltd")
    assert not sealed.claim(one_sealed, "heldout-02", company())


def test_the_cap_of_a_day_is_an_option_of_a_checkpoint_and_has_to_be_a_number(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Decisions D-080 and D-085: a lifted cap is passed on purpose, in the command."""
    assert sealed.main(["checkpoint", "heldout", "--day-cap", "much"], tmp_path) == 2
    assert sealed.main(["checkpoint", "heldout", "--other", "1"], tmp_path) == 2
