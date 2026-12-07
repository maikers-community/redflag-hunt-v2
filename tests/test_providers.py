"""Which provider answers: the file that says so, and the choice from the keys present (I9)."""

from __future__ import annotations

from pathlib import Path

import pytest

from redflag.config import ENV_VARS
from redflag.providers import CONFIG_PATH, ConfigError, load_config, select
from tests.conftest import REPO_ROOT

KNOWN = [variable.name for variable in ENV_VARS if variable.secret]


def test_the_shipped_file_is_valid_and_names_both_roles() -> None:
    config = load_config()
    assert [provider.name for provider in config.models] == ["anthropic", "openai"]
    anthropic = config.models[0]
    assert anthropic.key == "ANTHROPIC_API_KEY"
    assert anthropic.endpoint == "https://api.anthropic.com/v1/messages"
    assert set(anthropic.roles) == {"reader", "analyst"}
    reader, analyst = anthropic.roles["reader"], anthropic.roles["analyst"]
    assert reader.usd_per_mtok_in < analyst.usd_per_mtok_in, "the reader is the cheap one"
    assert reader.spec().model != analyst.spec().model
    assert [provider.name for provider in config.search] == ["serper", "brave"]
    assert config.search[0].usd_per_query > 0


def test_every_key_the_file_asks_for_is_a_documented_variable() -> None:
    config = load_config()
    for provider in (*config.models, *config.search):
        assert provider.key in KNOWN


def test_no_key_and_no_secret_is_written_into_the_file() -> None:
    text = CONFIG_PATH.read_text(encoding="utf-8")
    assert "sk-" not in text
    for line in text.splitlines():
        if line.startswith("key ="):
            assert line.split("=", 1)[1].strip().strip('"') in KNOWN, line


@pytest.mark.parametrize(
    ("present", "model", "search"),
    [
        ([], None, None),
        (["ANTHROPIC_API_KEY"], "anthropic", None),
        (["SERPER_API_KEY"], None, "serper"),
        (["ANTHROPIC_API_KEY", "SERPER_API_KEY"], "anthropic", "serper"),
        # Keys of providers that have no adapter choose nothing.
        (["EXA_API_KEY", "TAVILY_API_KEY"], None, None),
        # The second model provider answers when the key of the first is not there.
        (["OPENAI_API_KEY", "TAVILY_API_KEY"], "openai", None),
        # The second search provider answers when the key of the first is not there.
        (["EXA_API_KEY", "BRAVE_API_KEY"], None, "brave"),
        (["SERPER_API_KEY", "BRAVE_API_KEY"], None, "serper"),
        (
            ["OPENAI_API_KEY", "ANTHROPIC_API_KEY", "TAVILY_API_KEY", "SERPER_API_KEY"],
            "anthropic",
            "serper",
        ),
    ],
)
def test_providers_are_chosen_from_the_keys_that_are_present(
    present: list[str], model: str | None, search: str | None
) -> None:
    selection = select(load_config(), present, KNOWN)
    assert (selection.model.name if selection.model else None) == model
    assert (selection.search.name if selection.search else None) == search


def test_a_missing_provider_is_said_plainly() -> None:
    selection = select(load_config(), [], KNOWN)
    assert len(selection.notes) == 2
    assert (
        "ANTHROPIC_API_KEY" in selection.notes[0] and "nothing can be judged" in selection.notes[0]
    )
    assert (
        "SERPER_API_KEY" in selection.notes[1] and "nothing can be researched" in selection.notes[1]
    )
    assert select(load_config(), ["ANTHROPIC_API_KEY", "SERPER_API_KEY"], KNOWN).notes == ()


def test_a_key_that_nothing_uses_yet_is_mentioned() -> None:
    selection = select(
        load_config(),
        ["ANTHROPIC_API_KEY", "SERPER_API_KEY", "TAVILY_API_KEY", "EXA_API_KEY"],
        KNOWN,
    )
    assert selection.notes == (
        "EXA_API_KEY is set, but no adapter uses it yet",
        "TAVILY_API_KEY is set, but no adapter uses it yet",
    )


TWO_PROVIDERS = """
[models]
priority = ["second", "first"]
[models.first]
key = "ANTHROPIC_API_KEY"
endpoint = "https://one.example/v1"
api_version = "1"
[models.first.reader]
model = "a-small"
effort = "low"
max_tokens = 1001
usd_per_mtok_in = 1
usd_per_mtok_out = 2
[models.first.analyst]
model = "a-large"
effort = "xhigh"
max_tokens = 1000
usd_per_mtok_in = 3
usd_per_mtok_out = 4
[models.second]
key = "OPENAI_API_KEY"
endpoint = "https://two.example/v1"
api_version = "1"
[models.second.reader]
model = "b-small"
effort = "low"
max_tokens = 1000
usd_per_mtok_in = 1
usd_per_mtok_out = 2
[models.second.analyst]
model = "b-large"
effort = "high"
max_tokens = 1000
usd_per_mtok_in = 3
usd_per_mtok_out = 4
[search]
priority = ["one", "two"]
[search.one]
key = "SERPER_API_KEY"
endpoint = "https://s1.example/search"
usd_per_query = 0.001
[search.two]
key = "BRAVE_API_KEY"
endpoint = "https://s2.example/search"
usd_per_query = 0.005
"""


def write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "providers.toml"
    path.write_text(text, encoding="utf-8")
    return path


def test_with_several_keys_the_order_in_the_file_decides(tmp_path: Path) -> None:
    config = load_config(write(tmp_path, TWO_PROVIDERS))
    both = ["ANTHROPIC_API_KEY", "OPENAI_API_KEY", "SERPER_API_KEY", "BRAVE_API_KEY"]
    selection = select(config, both, KNOWN)
    assert selection.model is not None and selection.model.name == "second"
    assert selection.search is not None and selection.search.name == "one"
    only = select(config, ["ANTHROPIC_API_KEY", "BRAVE_API_KEY"], KNOWN)
    assert only.model is not None and only.model.name == "first"
    assert only.search is not None and only.search.name == "two"
    assert only.notes == ()


def test_a_second_search_key_is_asked_only_where_the_file_says_all(tmp_path: Path) -> None:
    """Experiment E-01: one provider or two is decided in the file, by measurement. The
    keys that are present decide the rest (invariant I9)."""
    both = ["ANTHROPIC_API_KEY", "SERPER_API_KEY", "BRAVE_API_KEY"]
    one = select(load_config(write(tmp_path, TWO_PROVIDERS)), both, KNOWN)
    assert one.search is not None and one.search.name == "one"
    assert one.more_search == ()
    assert one.notes == (
        "BRAVE_API_KEY is set, but one answers every search (providers.toml); two takes over "
        "if a provider refuses for its key or its credit",
    )
    assert [provider.name for provider in one.standby_search] == ["two"]
    asked = 'priority = ["one", "two"]'
    everyone = load_config(write(tmp_path, TWO_PROVIDERS.replace(asked, asked + '\nask = "all"')))
    two = select(everyone, both, KNOWN)
    assert two.search is not None
    assert [provider.name for provider in (two.search, *two.more_search)] == ["one", "two"]
    assert two.notes == () and two.standby_search == ()
    alone = select(everyone, ["ANTHROPIC_API_KEY", "BRAVE_API_KEY"], KNOWN)
    assert alone.search is not None and alone.search.name == "two" and alone.more_search == ()
    first = load_config(write(tmp_path, TWO_PROVIDERS.replace(asked, asked + '\nask = "first"')))
    assert select(first, both, KNOWN).more_search == ()
    with pytest.raises(ConfigError, match="ask"):
        load_config(write(tmp_path, TWO_PROVIDERS.replace(asked, asked + '\nask = "some"')))


def test_the_file_that_ships_knows_two_search_providers() -> None:
    config = load_config()
    assert [provider.name for provider in config.search] == ["serper", "brave"]
    assert [provider.key for provider in config.search] == ["SERPER_API_KEY", "BRAVE_API_KEY"]


@pytest.mark.parametrize(
    ("old", "new", "problem"),
    [
        ('priority = ["second", "first"]', 'priority = ["second", "third"]', "third"),
        ('priority = ["second", "first"]', 'priority = ["first", "first"]', "twice"),
        ('priority = ["second", "first"]', 'priority = "first"', "list of names"),
        ('endpoint = "https://one.example/v1"', 'endpoint = "http://one.example/v1"', "https"),
        ('effort = "xhigh"', 'effort = "extreme"', "effort"),
        ("usd_per_query = 0.001", "usd_per_query = -1", "price"),
        ("usd_per_query = 0.001", 'usd_per_query = "cheap"', "price"),
        ('model = "a-small"', 'model = ""', "non-empty"),
        ("[models.first.analyst]", "[models.first.editor]", "analyst"),
        ("max_tokens = 1001", "max_tokens = 10", "max_tokens"),
        ("[search]", "[suche]", "search"),
    ],
)
def test_a_file_that_cannot_work_is_refused_with_the_reason(
    tmp_path: Path, old: str, new: str, problem: str
) -> None:
    assert TWO_PROVIDERS.count(old) == 1
    with pytest.raises(ConfigError) as caught:
        load_config(write(tmp_path, TWO_PROVIDERS.replace(old, new)))
    assert problem in str(caught.value)


def test_a_missing_or_broken_file_is_a_config_error(tmp_path: Path) -> None:
    with pytest.raises(ConfigError):
        load_config(tmp_path / "nowhere.toml")
    with pytest.raises(ConfigError):
        load_config(write(tmp_path, "this is [not toml"))


def test_every_model_provider_of_the_file_names_a_model_for_both_roles() -> None:
    """Feature F-166: which model fills a role is said in the file, for every provider
    that has an adapter, and nowhere in code."""
    from redflag.assemble import MODEL_PROVIDERS

    config = load_config()
    assert {provider.name for provider in config.models} == set(MODEL_PROVIDERS)
    for provider in config.models:
        assert set(provider.roles) == {"reader", "analyst"}, provider.name
        for role in provider.roles.values():
            assert role.model and role.spec().model == role.model
    sources = "".join(
        path.read_text(encoding="utf-8") for path in (REPO_ROOT / "src" / "redflag").rglob("*.py")
    )
    for provider in config.models:
        for role in provider.roles.values():
            assert role.model not in sources, f"{role.model} is named in code"


def test_a_second_model_key_stands_by_and_the_notes_say_so() -> None:
    selection = select(
        load_config(), ["ANTHROPIC_API_KEY", "OPENAI_API_KEY", "SERPER_API_KEY"], KNOWN
    )
    assert selection.model is not None and selection.model.name == "anthropic"
    assert [provider.name for provider in selection.standby_models] == ["openai"]
    (note,) = selection.notes
    assert "OPENAI_API_KEY is set, but anthropic answers every call of a model" in note
    assert "openai takes over" in note
    alone = select(load_config(), ["OPENAI_API_KEY", "SERPER_API_KEY"], KNOWN)
    assert alone.standby_models == () and alone.notes == ()


def test_a_variant_of_a_role_is_configuration_with_its_own_model_and_prices() -> None:
    """Experiment E-27: a stronger reader. Its name and its prices are in the file."""
    anthropic = load_config().models[0]
    role, strong = anthropic.variants["reader-strong"]
    usual = anthropic.roles["reader"]
    assert role == "reader" and strong.model != usual.model
    assert strong.usd_per_mtok_in > usual.usd_per_mtok_in
    assert strong.usd_per_mtok_cache_read is not None
    assert strong.usd_per_mtok_cache_read < strong.usd_per_mtok_in


@pytest.mark.parametrize(
    "broken",
    [
        'role = "judge"\nmodel = "m"\neffort = "low"\nmax_tokens = 1000\n'
        "usd_per_mtok_in = 1\nusd_per_mtok_out = 1\n",
        'role = "reader"\nmodel = "m"\neffort = "enormous"\nmax_tokens = 1000\n'
        "usd_per_mtok_in = 1\nusd_per_mtok_out = 1\n",
    ],
)
def test_a_variant_that_cannot_work_is_refused(tmp_path: Path, broken: str) -> None:
    text = CONFIG_PATH.read_text(encoding="utf-8")
    start = text.index("[models.anthropic.variants.reader-strong]")
    end = text.index("# The analyst: strong.")
    path = tmp_path / "providers.toml"
    replaced = (
        text[:start] + "[models.anthropic.variants.reader-strong]\n" + broken + "\n" + text[end:]
    )
    path.write_text(replaced, encoding="utf-8")
    with pytest.raises(ConfigError):
        load_config(path)
