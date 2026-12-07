"""Settings come from the environment and `.env`; a bad value never stops a run."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from redflag.config import (
    DEFAULT_HARD_DEADLINE_S,
    ENV_VARS,
    MAX_HARD_DEADLINE_S,
    load_dotenv,
    load_settings,
)
from redflag.faults import FaultPlan

# --- .env parsing --------------------------------------------------------------------------


def test_dotenv_reads_assignments(tmp_path: Path) -> None:
    env = tmp_path / ".env"
    env.write_text(
        "\n".join(
            [
                "# a comment",
                "",
                "PLAIN=value",
                "export EXPORTED=yes",
                "  SPACED  =  padded value  ",
                'DOUBLE="quoted # not a comment"',
                "SINGLE='single quoted'",
                "INLINE=value # trailing comment",
                "EMPTY=",
                "URL=https://example.org/a?b=c#frag",
                "not an assignment",
                "=missing_name",
                "1BAD=name",
            ]
        ),
        encoding="utf-8",
    )
    assert load_dotenv(env) == {
        "PLAIN": "value",
        "EXPORTED": "yes",
        "SPACED": "padded value",
        "DOUBLE": "quoted # not a comment",
        "SINGLE": "single quoted",
        "INLINE": "value",
        "EMPTY": "",
        "URL": "https://example.org/a?b=c#frag",
    }


@pytest.mark.parametrize(
    ("line", "value"),
    [
        ('KEY="abc"  # the key of the event', "abc"),
        ("KEY='abc' # note", "abc"),
        ('KEY="abc"#note', "abc"),
        ('KEY="a # b" # note', "a # b"),
        ('KEY="abc"', "abc"),
        ("KEY=abc # note", "abc"),
        ("KEY=abc#def", "abc#def"),
        ('KEY="abc"   ', "abc"),
        ("KEY=  abc  ", "abc"),
        ('KEY="abc', '"abc'),
        ('KEY="abc"def', '"abc"def'),
        ('KEY=a"b', 'a"b'),
        ('KEY=""', ""),
        ('KEY="" # nothing yet', ""),
        ('KEY="abc" # say "hi"', "abc"),
    ],
)
def test_a_quoted_value_may_be_followed_by_a_comment(tmp_path: Path, line: str, value: str) -> None:
    """Found by review on 2026-11-26: with a comment after the closing quote, the quotes
    stayed part of the value. A key read like that is refused by its provider, while
    `make doctor` reports it as set."""
    env = tmp_path / ".env"
    env.write_text(line + "\n", encoding="utf-8")
    assert load_dotenv(env) == {"KEY": value}


def test_dotenv_missing_file_is_empty(tmp_path: Path) -> None:
    assert load_dotenv(tmp_path / "nope") == {}
    assert load_dotenv(tmp_path) == {}  # a directory


@given(st.binary(max_size=500))
def test_dotenv_never_raises(raw: bytes) -> None:
    import tempfile

    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / ".env"
        path.write_bytes(raw)
        result = load_dotenv(path)
    assert all(re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name) for name in result)


# --- Settings ------------------------------------------------------------------------------


def test_defaults(tmp_path: Path) -> None:
    settings = load_settings({"REDFLAG_ROOT": str(tmp_path)})
    assert settings.root == tmp_path
    assert settings.out_dir == tmp_path / "out"
    assert settings.run_dir is None
    assert settings.hard_deadline_s == DEFAULT_HARD_DEADLINE_S == 1020.0
    assert settings.faults == FaultPlan()
    assert settings.warnings == ()


def test_root_defaults_to_the_repository(repo_root: Path) -> None:
    assert load_settings({}).root == repo_root


def test_environment_overrides(tmp_path: Path) -> None:
    settings = load_settings(
        {
            "REDFLAG_ROOT": str(tmp_path),
            "REDFLAG_OUT_DIR": str(tmp_path / "elsewhere"),
            "REDFLAG_RUN_DIR": str(tmp_path / "elsewhere" / "s" / "r1"),
            "REDFLAG_HARD_DEADLINE_S": "2.5",
            "REDFLAG_FAULTS": "stall=1",
        }
    )
    assert settings.out_dir == tmp_path / "elsewhere"
    assert settings.run_dir == tmp_path / "elsewhere" / "s" / "r1"
    assert settings.hard_deadline_s == 2.5
    assert settings.faults == FaultPlan(stall_s=1.0)


def test_a_relative_out_dir_is_resolved_against_the_root(tmp_path: Path) -> None:
    settings = load_settings({"REDFLAG_ROOT": str(tmp_path), "REDFLAG_OUT_DIR": "results"})
    assert settings.out_dir == tmp_path / "results"


def test_dotenv_supplies_values_and_the_real_environment_wins(tmp_path: Path) -> None:
    (tmp_path / ".env").write_text(
        "REDFLAG_HARD_DEADLINE_S=30\nREDFLAG_OUT_DIR=from_dotenv\n", encoding="utf-8"
    )
    from_file = load_settings({"REDFLAG_ROOT": str(tmp_path)})
    assert from_file.hard_deadline_s == 30.0
    assert from_file.out_dir == tmp_path / "from_dotenv"

    overridden = load_settings({"REDFLAG_ROOT": str(tmp_path), "REDFLAG_HARD_DEADLINE_S": "40"})
    assert overridden.hard_deadline_s == 40.0
    assert overridden.out_dir == tmp_path / "from_dotenv"


@pytest.mark.parametrize("value", ["abc", "", "-5", "0", "nan", "inf", "1e400"])
def test_an_unusable_deadline_falls_back_to_the_default(tmp_path: Path, value: str) -> None:
    settings = load_settings({"REDFLAG_ROOT": str(tmp_path), "REDFLAG_HARD_DEADLINE_S": value})
    assert settings.hard_deadline_s == DEFAULT_HARD_DEADLINE_S
    if value:
        assert any("REDFLAG_HARD_DEADLINE_S" in w for w in settings.warnings)


def test_a_deadline_beyond_the_rule_is_clamped(tmp_path: Path) -> None:
    settings = load_settings({"REDFLAG_ROOT": str(tmp_path), "REDFLAG_HARD_DEADLINE_S": "5000"})
    assert settings.hard_deadline_s == MAX_HARD_DEADLINE_S
    assert MAX_HARD_DEADLINE_S < 20 * 60  # the rule: under 20 minutes
    assert any("REDFLAG_HARD_DEADLINE_S" in w for w in settings.warnings)


def test_fault_spec_problems_become_warnings(tmp_path: Path) -> None:
    settings = load_settings({"REDFLAG_ROOT": str(tmp_path), "REDFLAG_FAULTS": "bogus"})
    assert settings.faults == FaultPlan()
    assert any("bogus" in w for w in settings.warnings)


@given(st.dictionaries(st.sampled_from([v.name for v in ENV_VARS]), st.text(max_size=30)))
def test_load_settings_never_raises(environ: dict[str, str]) -> None:
    environ = {k: v for k, v in environ.items() if "\x00" not in v}
    settings = load_settings(environ)
    assert 0 < settings.hard_deadline_s <= MAX_HARD_DEADLINE_S


# --- The registry and .env.example ---------------------------------------------------------


def names_in_env_example(repo_root: Path) -> list[str]:
    names = []
    for line in (repo_root / ".env.example").read_text(encoding="utf-8").splitlines():
        match = re.match(r"^#?\s*([A-Z][A-Z0-9_]*)=", line)
        if match:
            names.append(match.group(1))
    return names


def test_env_example_documents_exactly_the_supported_variables(repo_root: Path) -> None:
    documented = names_in_env_example(repo_root)
    assert sorted(documented) == sorted(v.name for v in ENV_VARS)
    assert len(documented) == len(set(documented))


def test_env_example_contains_no_values_for_secrets(repo_root: Path) -> None:
    secrets = {v.name for v in ENV_VARS if v.secret}
    for line in (repo_root / ".env.example").read_text(encoding="utf-8").splitlines():
        match = re.match(r"^#?\s*([A-Z][A-Z0-9_]*)=(.*)$", line)
        if match and match.group(1) in secrets:
            assert match.group(2).strip() == "", line


def test_every_key_variable_is_marked_secret() -> None:
    for variable in ENV_VARS:
        assert variable.secret == variable.name.endswith(("_KEY", "_TOKEN", "_SECRET")), variable
        assert variable.purpose.strip()


# --- Keys ----------------------------------------------------------------------------------

CANARY = "canary-settings-key-51c0de"


def test_keys_are_available_to_the_code_that_needs_them(tmp_path: Path) -> None:
    (tmp_path / ".env").write_text(
        f"ANTHROPIC_API_KEY={CANARY}\nSERPER_API_KEY=  \nBRAVE_API_KEY='from-dotenv'\n",
        encoding="utf-8",
    )
    environ = {"REDFLAG_ROOT": str(tmp_path), "BRAVE_API_KEY": " from-environment "}
    secrets = load_settings(environ).secrets
    assert secrets.get("ANTHROPIC_API_KEY") == CANARY
    assert secrets.get("BRAVE_API_KEY") == "from-environment", "the environment wins, trimmed"
    assert secrets.get("SERPER_API_KEY") is None, "a blank value is no key"
    assert secrets.get("OPENAI_API_KEY") is None
    assert secrets.names() == ("ANTHROPIC_API_KEY", "BRAVE_API_KEY")


def test_only_documented_key_variables_are_treated_as_keys(tmp_path: Path) -> None:
    environ = {"REDFLAG_ROOT": str(tmp_path), "SOME_OTHER_KEY": "x", "REDFLAG_OUT_DIR": "o"}
    assert load_settings(environ).secrets.names() == ()
    assert load_settings(environ).secrets.get("SOME_OTHER_KEY") is None
    assert load_settings(environ).secrets.get("REDFLAG_OUT_DIR") is None


def test_no_description_of_the_settings_shows_a_key(tmp_path: Path) -> None:
    settings = load_settings({"REDFLAG_ROOT": str(tmp_path), "ANTHROPIC_API_KEY": CANARY})
    for shown in (repr(settings), str(settings), repr(settings.secrets), str(settings.secrets)):
        assert CANARY not in shown
    assert "ANTHROPIC_API_KEY" in repr(settings.secrets), "the name is shown, the value is not"
    assert f"{settings.secrets!r:>10}".count(CANARY) == 0
    with pytest.raises(TypeError):
        import pickle

        pickle.dumps(settings.secrets)


# --- The soft limits of a run (brief 6.8) ---------------------------------------------------


def test_the_soft_limits_default_to_13_and_15_minutes(tmp_path: Path) -> None:
    settings = load_settings({"REDFLAG_ROOT": str(tmp_path)})
    assert (settings.research_stop_s, settings.finalise_s, settings.hard_deadline_s) == (
        780.0,
        900.0,
        1020.0,
    )
    assert settings.max_run_cost_usd == 5.0
    assert settings.replay_dir is None


def test_a_shorter_hard_deadline_shortens_the_soft_limits_with_it(tmp_path: Path) -> None:
    settings = load_settings({"REDFLAG_ROOT": str(tmp_path), "REDFLAG_HARD_DEADLINE_S": "510"})
    assert settings.research_stop_s == pytest.approx(390.0)
    assert settings.finalise_s == pytest.approx(450.0)
    assert settings.warnings == ()


def test_soft_limits_can_be_set(tmp_path: Path) -> None:
    environ = {
        "REDFLAG_ROOT": str(tmp_path),
        "REDFLAG_RESEARCH_STOP_S": "600",
        "REDFLAG_FINALISE_S": "700.5",
        "REDFLAG_MAX_RUN_COST_USD": "1.25",
        "REDFLAG_REPLAY_DIR": "tests/fixtures/replay/fx",
    }
    settings = load_settings(environ)
    assert (settings.research_stop_s, settings.finalise_s) == (600.0, 700.5)
    assert settings.max_run_cost_usd == 1.25
    assert settings.replay_dir == tmp_path / "tests/fixtures/replay/fx"
    assert settings.warnings == ()


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("REDFLAG_RESEARCH_STOP_S", "soon"),
        ("REDFLAG_RESEARCH_STOP_S", "-5"),
        ("REDFLAG_FINALISE_S", "nan"),
        ("REDFLAG_FINALISE_S", "0"),
        ("REDFLAG_MAX_RUN_COST_USD", "a lot"),
        ("REDFLAG_MAX_RUN_COST_USD", "-1"),
        ("REDFLAG_MAX_RUN_COST_USD", "inf"),
    ],
)
def test_an_unusable_limit_falls_back_to_its_default(tmp_path: Path, name: str, value: str) -> None:
    settings = load_settings({"REDFLAG_ROOT": str(tmp_path), name: value})
    assert (settings.research_stop_s, settings.finalise_s) == (780.0, 900.0)
    assert settings.max_run_cost_usd == 5.0
    assert len(settings.warnings) == 1
    assert name in settings.warnings[0]


def test_the_limits_always_come_in_order(tmp_path: Path) -> None:
    """Research stops before the run finalises, and that before the watchdog fires."""
    environ = {
        "REDFLAG_ROOT": str(tmp_path),
        "REDFLAG_RESEARCH_STOP_S": "5000",
        "REDFLAG_FINALISE_S": "4000",
    }
    settings = load_settings(environ)
    assert settings.research_stop_s < settings.finalise_s < settings.hard_deadline_s
    assert settings.hard_deadline_s == 1020.0
    assert len(settings.warnings) == 2


def test_the_number_of_workers_can_be_set(tmp_path: Path) -> None:
    assert load_settings({"REDFLAG_ROOT": str(tmp_path)}).workers == 4
    assert load_settings({"REDFLAG_ROOT": str(tmp_path), "REDFLAG_WORKERS": "1"}).workers == 1
    for unusable in ("0", "-2", "many", "17", "2.5"):
        settings = load_settings({"REDFLAG_ROOT": str(tmp_path), "REDFLAG_WORKERS": unusable})
        assert settings.workers == 4
        assert len(settings.warnings) == 1 and "REDFLAG_WORKERS" in settings.warnings[0]


def test_offline_is_off_unless_asked_for(tmp_path: Path) -> None:
    assert load_settings({"REDFLAG_ROOT": str(tmp_path)}).offline is False
    for value in ("1", "true", "YES"):
        assert load_settings({"REDFLAG_ROOT": str(tmp_path), "REDFLAG_OFFLINE": value}).offline
    for value in ("", "0", "no", "off"):
        assert not load_settings({"REDFLAG_ROOT": str(tmp_path), "REDFLAG_OFFLINE": value}).offline


def test_a_directory_to_record_into_can_be_named(tmp_path: Path) -> None:
    assert load_settings({"REDFLAG_ROOT": str(tmp_path)}).record_dir is None
    absolute = load_settings({"REDFLAG_ROOT": str(tmp_path), "REDFLAG_RECORD_DIR": "/somewhere/x"})
    assert absolute.record_dir == Path("/somewhere/x")
    relative = load_settings({"REDFLAG_ROOT": str(tmp_path), "REDFLAG_RECORD_DIR": "recorded/x"})
    assert relative.record_dir == tmp_path / "recorded" / "x"


def test_the_cache_is_off_unless_a_directory_is_named(tmp_path: Path) -> None:
    plain = load_settings({"REDFLAG_ROOT": str(tmp_path)})
    assert (plain.cache_dir, plain.cache_frozen, dict(plain.cache_salts)) == (None, False, {})
    chosen = load_settings(
        {
            "REDFLAG_ROOT": str(tmp_path),
            "REDFLAG_CACHE_DIR": "evals/cache",
            "REDFLAG_CACHE_FROZEN": "1",
            "REDFLAG_CACHE_SALTS": "judge=v2, passage = b",
        }
    )
    assert chosen.cache_dir == tmp_path / "evals" / "cache"
    assert chosen.cache_frozen
    assert dict(chosen.cache_salts) == {"judge": "v2", "passage": "b"}
    assert chosen.warnings == ()


def test_a_cache_salt_that_cannot_be_read_is_said_and_left_out(tmp_path: Path) -> None:
    settings = load_settings(
        {"REDFLAG_ROOT": str(tmp_path), "REDFLAG_CACHE_SALTS": "judge, passage=b"}
    )
    assert dict(settings.cache_salts) == {"passage": "b"}
    assert any("REDFLAG_CACHE_SALTS" in warning for warning in settings.warnings)


def test_a_second_research_round_is_off_unless_it_is_asked_for(tmp_path: Path) -> None:
    """Experiment E-06: built, measured, and not worth its time on dev as it is."""
    root = {"REDFLAG_ROOT": str(tmp_path)}
    assert load_settings(root).research_rounds == 1
    assert load_settings({**root, "REDFLAG_RESEARCH_ROUNDS": "2"}).research_rounds == 2
    assert load_settings({**root, "REDFLAG_RESEARCH_ROUNDS": " 1 "}).research_rounds == 1
    for unusable in ("0", "3", "two", "-1", "1.5"):
        settings = load_settings({**root, "REDFLAG_RESEARCH_ROUNDS": unusable})
        assert settings.research_rounds == 1
        assert len(settings.warnings) == 1
        assert "REDFLAG_RESEARCH_ROUNDS" in settings.warnings[0]


def test_no_estimates_is_a_switch_that_is_off_unless_it_is_set(tmp_path: Path) -> None:
    root = {"REDFLAG_ROOT": str(tmp_path)}
    assert not load_settings(root).no_estimates
    for on in ("1", "true", " YES "):
        assert load_settings({**root, "REDFLAG_NO_ESTIMATES": on}).no_estimates
    for off in ("", "0", "no", "off"):
        assert not load_settings({**root, "REDFLAG_NO_ESTIMATES": off}).no_estimates


def test_how_many_candidates_are_judged_is_five_unless_a_number_from_one_to_six_is_set(
    tmp_path: Path,
) -> None:
    root = {"REDFLAG_ROOT": str(tmp_path)}
    assert load_settings(root).judged_at_most == 5
    assert load_settings({**root, "REDFLAG_JUDGED_AT_MOST": " 3 "}).judged_at_most == 3
    assert load_settings({**root, "REDFLAG_JUDGED_AT_MOST": "1"}).judged_at_most == 1
    assert load_settings({**root, "REDFLAG_JUDGED_AT_MOST": "6"}).judged_at_most == 6
    for unusable in ("0", "7", "five", "-1", "2.5", "\N{SUPERSCRIPT TWO}"):
        settings = load_settings({**root, "REDFLAG_JUDGED_AT_MOST": unusable})
        assert settings.judged_at_most == 5
        assert len(settings.warnings) == 1
        assert "REDFLAG_JUDGED_AT_MOST" in settings.warnings[0]


def test_second_judgement_is_a_switch_that_is_off_unless_it_is_set(tmp_path: Path) -> None:
    root = {"REDFLAG_ROOT": str(tmp_path)}
    assert not load_settings(root).second_judgement
    for on in ("1", "true", " YES "):
        assert load_settings({**root, "REDFLAG_SECOND_JUDGEMENT": on}).second_judgement
    for off in ("", "0", "no", "off"):
        assert not load_settings({**root, "REDFLAG_SECOND_JUDGEMENT": off}).second_judgement


def test_research_only_is_a_switch_that_is_off_unless_it_is_set(tmp_path: Path) -> None:
    assert not load_settings({"REDFLAG_ROOT": str(tmp_path)}).research_only
    switched = load_settings({"REDFLAG_ROOT": str(tmp_path), "REDFLAG_RESEARCH_ONLY": "1"})
    assert switched.research_only


def test_the_effort_of_a_role_can_be_set_for_an_experiment(tmp_path: Path) -> None:
    """Experiment E-10. What is no role or no effort is said and ignored."""
    root = {"REDFLAG_ROOT": str(tmp_path)}
    assert load_settings(root).efforts == {}
    assert load_settings({**root, "REDFLAG_EFFORT": "reader=medium"}).efforts == {
        "reader": "medium"
    }
    both = load_settings({**root, "REDFLAG_EFFORT": " reader = medium , analyst=high "})
    assert both.efforts == {"reader": "medium", "analyst": "high"} and both.warnings == ()
    wrong = load_settings({**root, "REDFLAG_EFFORT": "reader=enormous,nobody=high,analyst=low"})
    assert wrong.efforts == {"analyst": "low"} and len(wrong.warnings) == 2


def test_two_passes_are_what_a_run_does_unless_it_is_told_otherwise(tmp_path: Path) -> None:
    """Experiment E-23, decision D-086."""
    root = {"REDFLAG_ROOT": str(tmp_path)}
    assert load_settings(root).passes == 2
    assert load_settings({**root, "REDFLAG_PASSES": "1"}).passes == 1
    assert load_settings({**root, "REDFLAG_PASSES": " 3 "}).passes == 3
    wrong = load_settings({**root, "REDFLAG_PASSES": "9"})
    assert wrong.passes == 2 and "REDFLAG_PASSES" in wrong.warnings[0]


def test_the_effort_of_one_step_can_be_set_as_well(tmp_path: Path) -> None:
    """E-10 for the judge alone: the claims, and with them the queries, keep theirs."""
    settings = load_settings({"REDFLAG_ROOT": str(tmp_path), "REDFLAG_EFFORT": "judge=high"})
    assert settings.efforts == {"judge": "high"} and settings.warnings == ()


def test_the_share_of_a_reported_support_is_a_number_from_0_to_1(tmp_path: Path) -> None:
    """Experiment E-29."""
    root = {"REDFLAG_ROOT": str(tmp_path)}
    assert load_settings(root).reported_support is None
    assert load_settings({**root, "REDFLAG_REPORTED_SUPPORT": " 0.5 "}).reported_support == 0.5
    assert load_settings({**root, "REDFLAG_REPORTED_SUPPORT": "0"}).reported_support == 0
    for wrong in ("2", "-0.1", "half", "nan"):
        settings = load_settings({**root, "REDFLAG_REPORTED_SUPPORT": wrong})
        assert settings.reported_support is None
        assert "REDFLAG_REPORTED_SUPPORT" in settings.warnings[0]


def test_the_pitch_for_the_judge_of_a_superlative_is_a_switch(tmp_path: Path) -> None:
    """Experiment E-32."""
    root = {"REDFLAG_ROOT": str(tmp_path)}
    assert load_settings(root).pitch_context is True, "the default since D-099"
    assert load_settings({**root, "REDFLAG_PITCH_CONTEXT": "1"}).pitch_context is True
    assert load_settings({**root, "REDFLAG_PITCH_CONTEXT": "0"}).pitch_context is False


def test_reading_a_claimed_limit_strictly_is_a_switch_that_is_on(tmp_path: Path) -> None:
    """Experiment E-39; the default since D-108."""
    root = {"REDFLAG_ROOT": str(tmp_path)}
    assert load_settings(root).strict_limits is True
    assert load_settings({**root, "REDFLAG_STRICT_LIMITS": "1"}).strict_limits is True
    assert load_settings({**root, "REDFLAG_STRICT_LIMITS": "0"}).strict_limits is False


def test_the_query_for_the_latest_figure_is_a_switch(tmp_path: Path) -> None:
    """Experiment E-34."""
    root = {"REDFLAG_ROOT": str(tmp_path)}
    assert load_settings(root).latest_query is True, "the default since D-100"
    assert load_settings({**root, "REDFLAG_LATEST_QUERY": "0"}).latest_query is False
