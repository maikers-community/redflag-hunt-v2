"""How a run is put together from the settings and the keys that are present (I9).

Building providers sends nothing: the objects are made, no call goes out. The test
suite's guard would fail any test that connects beyond this machine.
"""

from __future__ import annotations

import contextlib
import dataclasses
import json
from pathlib import Path
from typing import Any

import pytest

from redflag import assemble as assemble_module
from redflag import cli
from redflag.assemble import assemble
from redflag.config import ENV_VARS, load_settings
from redflag.deadline import RunClock
from redflag.kit import load_kit
from redflag.models import ModelRequest
from redflag.runlog import RunLog
from redflag.trace import Trace
from tests.conftest import FIXTURES
from tests.helpers import assert_all_not_verifiable, assert_valid_output, read_json, run_dirs

CANARY = "canary-assemble-key-51c0de"


def put_together(tmp_path: Path, **environ: str) -> assemble_module.Assembly:
    settings = load_settings({"REDFLAG_ROOT": str(tmp_path), **environ})
    log = RunLog(path=tmp_path / "run_log.json", run_id="r", story_path=None)
    return assemble(
        settings,
        load_kit(tmp_path),
        log=log,
        trace=Trace(None, lambda: 0.0),
        clock=RunClock(settings.research_stop_s, settings.finalise_s),
    )


def test_with_both_keys_the_configured_providers_and_models_are_used(tmp_path: Path) -> None:
    assembly = put_together(tmp_path, ANTHROPIC_API_KEY=CANARY, SERPER_API_KEY=CANARY)
    assert assembly.tools is not None
    assert assembly.notes == ()
    assert assembly.providers == {
        "models": "anthropic",
        "reader": "claude-haiku-5-5",
        "analyst": "claude-opus-5-5",
        "search": "serper",
        "fetch": "shim",
    }
    assert assembly.tools.models.provider == "anthropic"
    assert assembly.tools.workers == 4
    assert CANARY not in repr(assembly)


def test_without_a_model_key_there_is_nothing_to_run(tmp_path: Path) -> None:
    for environ in ({}, {"SERPER_API_KEY": CANARY}, {"EXA_API_KEY": CANARY}):
        assembly = put_together(tmp_path, **environ)
        assert assembly.tools is None
        assert any("ANTHROPIC_API_KEY" in note for note in assembly.notes)
        assert assembly.providers == {}


def test_without_a_search_key_the_run_goes_on_and_says_what_is_missing(tmp_path: Path) -> None:
    assembly = put_together(tmp_path, ANTHROPIC_API_KEY=CANARY)
    assert assembly.tools is not None
    assert "search" not in assembly.providers
    assert any("SERPER_API_KEY" in note and "researched" in note for note in assembly.notes)


def test_a_key_that_no_adapter_uses_is_mentioned(tmp_path: Path) -> None:
    assembly = put_together(
        tmp_path, ANTHROPIC_API_KEY=CANARY, SERPER_API_KEY=CANARY, TAVILY_API_KEY=CANARY
    )
    assert assembly.notes == ("TAVILY_API_KEY is set, but no adapter uses it yet",)


def test_the_second_search_provider_answers_when_only_its_key_is_there(tmp_path: Path) -> None:
    assembly = put_together(tmp_path, ANTHROPIC_API_KEY=CANARY, BRAVE_API_KEY=CANARY)
    assert assembly.tools is not None
    assert assembly.providers["search"] == "brave"
    assert assembly.notes == ()


BOTH = {"ANTHROPIC_API_KEY": CANARY, "SERPER_API_KEY": CANARY, "BRAVE_API_KEY": CANARY}


def test_with_two_search_keys_the_provider_file_says_who_is_asked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Experiment E-01. The file that ships says which of the two it is."""
    shipped = assemble_module.load_config()
    for ask_all, named in ((False, "serper"), (True, "serper+brave")):
        config = dataclasses.replace(shipped, ask_all_search=ask_all)
        monkeypatch.setattr(assemble_module, "load_config", lambda config=config: config)
        assembly = put_together(tmp_path / named, **BOTH)
        assert assembly.tools is not None
        assert assembly.providers["search"] == named
        engines = assembly.tools.research._engines
        assert [engine.name for engine in engines] == named.split("+")
        assert [engine.usd_per_query for engine in engines] == [0.001, 0.005][: len(engines)]
        if ask_all:
            assert assembly.notes == ()
        else:
            assert assembly.notes == (
                "BRAVE_API_KEY is set, but serper answers every search (providers.toml); "
                "brave takes over if a provider refuses for its key or its credit",
            )
            assert [e.name for e in assembly.tools.research._standby] == ["brave"]


def test_a_run_that_is_recorded_asks_the_first_search_provider_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A recording holds one list of results for a query."""
    config = dataclasses.replace(assemble_module.load_config(), ask_all_search=True)
    monkeypatch.setattr(assemble_module, "load_config", lambda: config)
    assembly = put_together(tmp_path, **BOTH, REDFLAG_RECORD_DIR=str(tmp_path / "recording"))
    assert assembly.tools is not None
    assert assembly.providers["search"] == "serper"
    assert [engine.name for engine in assembly.tools.research._engines] == ["serper"]
    assert any("brave is not asked while a run is recorded" in note for note in assembly.notes)


def test_offline_uses_nothing_and_says_so(tmp_path: Path) -> None:
    """Found by review on 2026-11-26: a switch left over from a test session turned a real
    run into an empty one without a word. (This test used to demand the silence.)"""
    assembly = put_together(
        tmp_path, ANTHROPIC_API_KEY=CANARY, SERPER_API_KEY=CANARY, REDFLAG_OFFLINE="1"
    )
    assert assembly.tools is None
    (note,) = assembly.notes
    assert note.startswith("OFFLINE: REDFLAG_OFFLINE is set")
    assert "not a real run" in note


def test_recordings_take_the_place_of_every_provider_even_when_keys_are_set(
    tmp_path: Path,
) -> None:
    assembly = put_together(
        tmp_path,
        ANTHROPIC_API_KEY=CANARY,
        SERPER_API_KEY=CANARY,
        REDFLAG_OFFLINE="1",
        REDFLAG_REPLAY_DIR=str(tmp_path / "recordings"),
        REDFLAG_WORKERS="2",
    )
    assert assembly.tools is not None
    assert assembly.providers == {"models": "replay", "search": "replay", "fetch": "replay"}
    assert assembly.tools.models.provider == "replay"
    assert assembly.tools.workers == 2
    assert len(assembly.notes) == 1 and assembly.notes[0].startswith("REPLAY:")


def test_a_provider_named_in_the_file_without_an_adapter_is_reported(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(assemble_module, "MODEL_PROVIDERS", {})
    assembly = put_together(tmp_path, ANTHROPIC_API_KEY=CANARY, SERPER_API_KEY=CANARY)
    assert assembly.tools is None
    assert any("no adapter for the model provider 'anthropic'" in note for note in assembly.notes)


def test_a_provider_file_that_cannot_be_used_stops_nothing_but_the_pipeline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken() -> object:
        raise assemble_module.ConfigError("providers.toml: models.priority must be a list of names")

    monkeypatch.setattr(assemble_module, "load_config", broken)
    assembly = put_together(tmp_path, ANTHROPIC_API_KEY=CANARY)
    assert assembly.tools is None
    assert "provider file cannot be used" in assembly.notes[0]


def test_the_run_stops_asking_models_when_its_cost_limit_is_reached(tmp_path: Path) -> None:
    settings = load_settings(
        {
            "REDFLAG_ROOT": str(tmp_path),
            "ANTHROPIC_API_KEY": CANARY,
            "REDFLAG_MAX_RUN_COST_USD": "1",
        }
    )
    log = RunLog(path=tmp_path / "run_log.json", run_id="r", story_path=None)
    assembly = assemble(
        settings,
        load_kit(tmp_path),
        log=log,
        trace=Trace(None, lambda: 0.0),
        clock=RunClock(780.0, 900.0),
    )
    assert assembly.tools is not None
    models = assembly.tools.models
    assert models._may_spend() is True
    log.call("model", "anthropic", 0.99, status="ok")
    assert models._may_spend() is True
    log.call("search", "serper", 0.01, status="ok")
    assert models._may_spend() is False, "one dollar is spent: no further model call"


def test_with_no_key_at_all_a_run_still_ends_with_a_valid_placeholder(
    tmp_path: Path, fixtures: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Feature F-040. Nothing is switched off here: there simply is no key anywhere."""
    for variable in ENV_VARS:
        monkeypatch.delenv(variable.name, raising=False)
    monkeypatch.setenv("REDFLAG_ROOT", str(tmp_path))  # a root without a .env
    monkeypatch.setenv("REDFLAG_OUT_DIR", str(tmp_path / "out"))
    assert cli.main([str(fixtures / "stories" / "fx-de-1.json")]) == 0
    (run_dir,) = run_dirs(tmp_path / "out")
    document = assert_valid_output(run_dir / "output.json")
    assert_all_not_verifiable(document, ["S1", "S2", "S3", "S4", "S5", "S6"])
    log = read_json(run_dir / "run_log.json")
    assert log["status"] == "completed"
    assert log["cost"]["total_usd"] == 0.0
    assert any("ANTHROPIC_API_KEY" in warning for warning in log["warnings"])
    assert any("SERPER_API_KEY" in warning for warning in log["warnings"])


def test_with_the_fetch_timeout_fault_no_page_is_fetched_for_real(tmp_path: Path) -> None:
    """Failure injection (brief 7.5): whatever would fetch pages, it now only times out."""
    assembly = put_together(
        tmp_path,
        REDFLAG_REPLAY_DIR=str(FIXTURES / "replay" / "fx-en-1"),
        REDFLAG_FAULTS="fetch_timeout=0.01",
    )
    assert assembly.tools is not None
    recorded = read_json(next((FIXTURES / "replay" / "fx-en-1" / "pages").glob("*.json")))["url"]
    page = assembly.tools.research.fetch(recorded, None)
    assert not page.ok and str(page.error).startswith("timeout")


def test_a_run_never_records_into_the_directory_it_plays_back_from(tmp_path: Path) -> None:
    """Found in review on 2026-11-26: the recorder starts empty and writes its files anew
    after the first answer, so it would replace the recording with a part of itself."""
    recording = tmp_path / "recording"
    (recording / "pages").mkdir(parents=True)
    (recording / "models.json").write_text('{"claims": {"data": {}}}', encoding="utf-8")
    before = (recording / "models.json").read_text(encoding="utf-8")
    assembly = put_together(
        tmp_path,
        REDFLAG_REPLAY_DIR=str(recording),
        REDFLAG_RECORD_DIR=str(recording / "." / "pages" / ".."),
    )
    assert assembly.tools is not None
    assert not any(note.startswith("RECORDING:") for note in assembly.notes)
    assert any("not recorded" in note and "played back" in note for note in assembly.notes)
    with contextlib.suppress(Exception):
        assembly.tools.models.ask(
            ModelRequest("analyst", "claims", "s", "u", {"type": "object"}, timeout_s=5)
        )
    assert (recording / "models.json").read_text(encoding="utf-8") == before


def test_the_blocklist_of_the_kit_reaches_the_source_policy(tmp_path: Path) -> None:
    """The hook for the organiser's list (brief 6.4): the kit names it, research obeys."""
    import dataclasses

    from redflag.target import TargetProfile

    settings = load_settings(
        {"REDFLAG_ROOT": str(tmp_path), "REDFLAG_REPLAY_DIR": str(FIXTURES / "replay" / "fx-en-1")}
    )
    kit = dataclasses.replace(load_kit(tmp_path), blocklist=("blocked.example",))
    log = RunLog(path=tmp_path / "run_log.json", run_id="r", story_path=None)
    assembly = assemble(
        settings,
        kit,
        log=log,
        trace=Trace(None, lambda: 0.0),
        clock=RunClock(settings.research_stop_s, settings.finalise_s),
    )
    assert assembly.tools is not None
    policy = assembly.tools.research.policy
    nobody = TargetProfile("Acme Sensors GmbH")
    assert policy.assess_url("https://www.blocked.example/page", nobody).rule == "blocklist"
    assert policy.assess_url("https://open.example/page", nobody).may_support
    assert load_kit(tmp_path).blocklist == ()


def test_the_switch_for_estimate_aggregators_reaches_the_source_policy(tmp_path: Path) -> None:
    """Experiment E-07: off unless a run is told otherwise."""
    replay = {"REDFLAG_REPLAY_DIR": str(FIXTURES / "replay" / "fx-en-1")}
    usual = put_together(tmp_path, **replay)
    strict = put_together(tmp_path, REDFLAG_NO_ESTIMATES="1", **replay)
    assert usual.tools is not None and strict.tools is not None
    assert usual.tools.research.policy.cite_estimates
    assert not strict.tools.research.policy.cite_estimates


def test_the_switch_for_a_second_judgement_reaches_the_pipeline(tmp_path: Path) -> None:
    """Experiment E-08: off unless a run is told otherwise."""
    replay = {"REDFLAG_REPLAY_DIR": str(FIXTURES / "replay" / "fx-en-1")}
    usual = put_together(tmp_path, **replay)
    twice = put_together(tmp_path, REDFLAG_SECOND_JUDGEMENT="1", **replay)
    assert usual.tools is not None and twice.tools is not None
    assert not usual.tools.second_judgement
    assert twice.tools.second_judgement


def test_how_many_candidates_the_judge_sees_reaches_the_pipeline(tmp_path: Path) -> None:
    """Experiment E-12, decision D-076: five unless a run is told otherwise."""
    from redflag.config import DEFAULT_JUDGED_AT_MOST
    from redflag.pipeline import JUDGED_AT_MOST

    replay = {"REDFLAG_REPLAY_DIR": str(FIXTURES / "replay" / "fx-en-1")}
    usual = put_together(tmp_path, **replay)
    fewer = put_together(tmp_path, REDFLAG_JUDGED_AT_MOST="3", **replay)
    assert usual.tools is not None and fewer.tools is not None
    assert usual.tools.judged_at_most == JUDGED_AT_MOST == DEFAULT_JUDGED_AT_MOST == 5
    assert fewer.tools.judged_at_most == 3


def test_a_run_that_is_an_experiment_says_so(tmp_path: Path) -> None:
    replay = {"REDFLAG_REPLAY_DIR": str(FIXTURES / "replay" / "fx-en-1")}
    assert not [note for note in put_together(tmp_path, **replay).notes if "EXPERIMENT" in note]
    switched = put_together(
        tmp_path,
        REDFLAG_NO_ESTIMATES="1",
        REDFLAG_SECOND_JUDGEMENT="1",
        REDFLAG_JUDGED_AT_MOST="3",
        **replay,
    )
    said = [note for note in switched.notes if note.startswith("EXPERIMENT: ")]
    assert len(said) == 3
    assert ["E-07" in said[0], "E-08" in said[1], "up to 3" in said[2]] == [True] * 3
    # The usual number of candidates is no experiment.
    usual = put_together(tmp_path, REDFLAG_JUDGED_AT_MOST="5", **replay)
    assert not [note for note in usual.notes if "EXPERIMENT" in note]


def test_a_run_whose_provider_refuses_says_so_once_and_in_plain_words(tmp_path: Path) -> None:
    """A key that is not accepted or an account at its limit: every later call gets the
    same answer, and the run ends with next to nothing. The log says why, once."""
    from redflag.models import ModelError, ProviderError

    class Refusing:
        name = "anthropic"

        def spec(self, role: Any) -> Any:
            from redflag.models import ModelSpec

            return ModelSpec("some-model", 0.0, 0.0)

        def complete(self, request: Any, user: str, timeout_s: float) -> Any:
            raise ProviderError("bad_request", "You have reached your specified API usage limits.")

    monkeypatch_target = assemble_module.MODEL_PROVIDERS
    original = dict(monkeypatch_target)
    monkeypatch_target["anthropic"] = lambda key, transport, config: Refusing()
    try:
        settings = load_settings(
            {"REDFLAG_ROOT": str(tmp_path), "ANTHROPIC_API_KEY": CANARY, "SERPER_API_KEY": CANARY}
        )
        log = RunLog(path=tmp_path / "run_log.json", run_id="r", story_path=None)
        assembly = assemble(
            settings,
            load_kit(tmp_path),
            log=log,
            trace=Trace(None, lambda: 0.0),
            clock=RunClock(settings.research_stop_s, settings.finalise_s),
        )
        assert assembly.tools is not None
        for label in ("claims", "judge:S1:1", "judge:S1:2"):
            with pytest.raises(ModelError):
                assembly.tools.models.ask(
                    ModelRequest("analyst", label, "s", "u", {"type": "object"}, timeout_s=5)
                )
    finally:
        monkeypatch_target.clear()
        monkeypatch_target.update(original)
    warnings = [w for w in log.to_dict()["warnings"] if "REFUSED" in w]  # type: ignore[union-attr]
    assert len(warnings) == 1, "said once, however many calls are refused"
    assert warnings[0].startswith("REFUSED: anthropic does not accept the calls of this run")
    assert "bad_request" in warnings[0] and "claims" in warnings[0]
    assert "this is not a complete run" in warnings[0]
    assert CANARY not in warnings[0]


def test_with_a_cache_every_provider_is_wrapped_and_the_run_says_so(tmp_path: Path) -> None:
    """Feature F-072. The cache notes which providers and models fill it, with their
    prices, so that a later replay can say what its answers would have cost."""
    cache = tmp_path / "cache"
    assembly = put_together(
        tmp_path, ANTHROPIC_API_KEY=CANARY, SERPER_API_KEY=CANARY, REDFLAG_CACHE_DIR=str(cache)
    )
    assert assembly.tools is not None
    assert assembly.providers["cache"] == "read and write"
    assert assembly.providers["models"] == "anthropic"
    assert [note for note in assembly.notes if note.startswith("CACHE:")]
    described = json.loads((cache / "cache.json").read_text(encoding="utf-8"))
    assert (described["models"], described["search"]) == ("anthropic", "serper")
    assert described["roles"]["reader"]["model"] == "claude-haiku-5-5"
    assert described["roles"]["analyst"]["usd_per_mtok_out"] > 0
    assert described["usd_per_query"] > 0
    assert CANARY not in (cache / "cache.json").read_text(encoding="utf-8")


def test_a_frozen_cache_needs_no_key_and_stands_in_for_every_provider(tmp_path: Path) -> None:
    cache = tmp_path / "cache"
    put_together(
        tmp_path, ANTHROPIC_API_KEY=CANARY, SERPER_API_KEY=CANARY, REDFLAG_CACHE_DIR=str(cache)
    )
    assembly = put_together(
        tmp_path, REDFLAG_OFFLINE="1", REDFLAG_CACHE_DIR=str(cache), REDFLAG_CACHE_FROZEN="1"
    )
    assert assembly.tools is not None
    assert assembly.providers == {
        "models": "anthropic",
        "reader": "claude-haiku-5-5",
        "analyst": "claude-opus-5-5",
        "search": "serper",
        "fetch": "cache",
        "cache": "frozen",
    }
    assert assembly.tools.models.provider == "anthropic"
    (note,) = assembly.notes
    assert note.startswith("CACHE REPLAY:") and "not a real run" in note


def test_a_frozen_cache_that_was_never_filled_says_so(tmp_path: Path) -> None:
    assembly = put_together(
        tmp_path, REDFLAG_CACHE_DIR=str(tmp_path / "nothing"), REDFLAG_CACHE_FROZEN="1"
    )
    assert assembly.tools is not None, "the run goes on and answers not_verifiable (I2)"
    assert any("no description" in note for note in assembly.notes)


def test_frozen_without_a_cache_directory_uses_no_provider_and_spends_nothing(
    tmp_path: Path,
) -> None:
    """Whoever sets the switch wants no call to be paid for. Without a directory there
    is nothing to answer from, and a live run would be the opposite of what was asked."""
    assembly = put_together(
        tmp_path, ANTHROPIC_API_KEY=CANARY, SERPER_API_KEY=CANARY, REDFLAG_CACHE_FROZEN="1"
    )
    assert assembly.tools is None
    (note,) = assembly.notes
    assert "REDFLAG_CACHE_FROZEN" in note and "REDFLAG_CACHE_DIR" in note
    assert "not a real run" in note


def test_the_cache_notes_the_settings_of_each_role(tmp_path: Path) -> None:
    cache = tmp_path / "cache"
    put_together(
        tmp_path, ANTHROPIC_API_KEY=CANARY, SERPER_API_KEY=CANARY, REDFLAG_CACHE_DIR=str(cache)
    )
    described = json.loads((cache / "cache.json").read_text(encoding="utf-8"))
    for role in ("reader", "analyst"):
        assert "effort=" in described["roles"][role]["settings"]
        assert "max_tokens=" in described["roles"][role]["settings"]


def test_an_experiment_with_another_effort_does_not_change_what_the_cache_is_taken_for(
    tmp_path: Path,
) -> None:
    """Found on 3 December: E-10 asked the reader with medium effort, the cache's
    description said so from then on, and every replay looked for answers of that
    effort, which were never given without a salt."""
    cache = tmp_path / "cache"
    keys = {"ANTHROPIC_API_KEY": CANARY, "SERPER_API_KEY": CANARY, "REDFLAG_CACHE_DIR": str(cache)}
    put_together(tmp_path, **keys)
    usual = (cache / "cache.json").read_text(encoding="utf-8")
    assert "effort=low" in json.loads(usual)["roles"]["reader"]["settings"]
    put_together(tmp_path, **keys, REDFLAG_EFFORT="reader=medium")
    assert (cache / "cache.json").read_text(encoding="utf-8") == usual


def test_an_experiment_can_put_a_variant_into_a_role(tmp_path: Path) -> None:
    """E-27. The run says so, and what the replay cache is taken for stays as it was."""
    cache = tmp_path / "cache"
    keys = {"ANTHROPIC_API_KEY": CANARY, "SERPER_API_KEY": CANARY, "REDFLAG_CACHE_DIR": str(cache)}
    usual = put_together(tmp_path, **keys)
    described = (cache / "cache.json").read_text(encoding="utf-8")
    strong = put_together(tmp_path, **keys, REDFLAG_VARIANT="reader-strong")
    assert strong.providers["reader"] != usual.providers["reader"]
    assert strong.providers["analyst"] == usual.providers["analyst"]
    assert any("variant reader-strong" in note for note in strong.notes)
    assert (cache / "cache.json").read_text(encoding="utf-8") == described
    unknown = put_together(tmp_path, **keys, REDFLAG_VARIANT="nothing-like-it")
    assert unknown.providers["reader"] == usual.providers["reader"]
    assert any("has no variant" in note for note in unknown.notes)


def test_an_experiment_can_give_reported_supports_a_share(tmp_path: Path) -> None:
    """E-29. Without the setting the weights are those of the file."""
    keys = {"ANTHROPIC_API_KEY": CANARY, "SERPER_API_KEY": CANARY}
    usual = put_together(tmp_path, **keys)
    assert usual.tools.weights.reported == 0 and not usual.tools.reported_supports
    weighed = put_together(tmp_path, **keys, REDFLAG_REPORTED_SUPPORT="0.5")
    assert weighed.tools.weights.reported == 0.5 and weighed.tools.reported_supports
    assert any("E-29" in note for note in weighed.notes)


def test_an_experiment_can_show_the_judge_of_a_superlative_the_pitch(tmp_path: Path) -> None:
    keys = {"ANTHROPIC_API_KEY": CANARY, "SERPER_API_KEY": CANARY}
    usual = put_together(tmp_path, **keys)
    assert usual.tools.pitch_context and not any("E-32" in note for note in usual.notes)
    without = put_together(tmp_path, **keys, REDFLAG_PITCH_CONTEXT="0")
    assert not without.tools.pitch_context
    assert any("E-32" in note for note in without.notes)


def test_an_experiment_can_read_a_claimed_limit_loosely(tmp_path: Path) -> None:
    keys = {"ANTHROPIC_API_KEY": CANARY, "SERPER_API_KEY": CANARY}
    usual = put_together(tmp_path, **keys)
    assert usual.tools.strict_limits and not any("E-39" in note for note in usual.notes)
    loose = put_together(tmp_path, **keys, REDFLAG_STRICT_LIMITS="0")
    assert not loose.tools.strict_limits and any("E-39" in note for note in loose.notes)


def test_an_experiment_can_add_a_query_with_the_year_of_the_cutoff(tmp_path: Path) -> None:
    keys = {"ANTHROPIC_API_KEY": CANARY, "SERPER_API_KEY": CANARY}
    usual = put_together(tmp_path, **keys)
    assert usual.tools.latest_year == usual.tools.research.policy.cutoff.year
    assert not any("E-34" in note for note in usual.notes)
    without = put_together(tmp_path, **keys, REDFLAG_LATEST_QUERY="0")
    assert without.tools.latest_year is None
    assert any("E-34" in note for note in without.notes)
