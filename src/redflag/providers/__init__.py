"""Which provider answers: read from ``providers.toml``, chosen by the keys that are set.

Provider detection is what makes invariant I9 possible: keys handed out on the event
day may be for a provider the system was not developed with, and nothing but the keys
may change after the freeze. The file lists the providers in order of preference; the
first one whose key is present is used.
"""

from __future__ import annotations

import tomllib
from collections.abc import Collection, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, get_args

from redflag.models import ModelSpec, Role

CONFIG_PATH = Path(__file__).with_name("providers.toml")
EFFORTS = ("low", "medium", "high", "xhigh", "max")
_ROLES: tuple[str, ...] = get_args(Role.__value__)


class ConfigError(Exception):
    """``providers.toml`` cannot be used as it is."""


@dataclass(frozen=True, slots=True)
class RoleConfig:
    model: str
    effort: str
    max_tokens: int
    usd_per_mtok_in: float
    usd_per_mtok_out: float
    refusal_fallback: bool = False
    #: The price of a token read from the provider's cache; ``None``: not stated.
    usd_per_mtok_cache_read: float | None = None

    def spec(self) -> ModelSpec:
        settings = f"effort={self.effort} max_tokens={self.max_tokens}"
        if self.refusal_fallback:
            settings += " refusal_fallback"
        return ModelSpec(
            self.model,
            self.usd_per_mtok_in,
            self.usd_per_mtok_out,
            settings,
            self.usd_per_mtok_cache_read,
        )


@dataclass(frozen=True, slots=True)
class ModelProviderConfig:
    name: str
    #: The name of the environment variable that holds the key. Never the key itself.
    key: str
    endpoint: str
    api_version: str
    roles: Mapping[str, RoleConfig]
    #: Other models for a role, by a name of their own: for an experiment that asks a
    #: role with another model (E-27). Each is the role it stands in for and its table.
    variants: Mapping[str, tuple[str, RoleConfig]] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class SearchProviderConfig:
    name: str
    key: str
    endpoint: str
    usd_per_query: float


@dataclass(frozen=True, slots=True)
class ProviderConfig:
    #: In order of preference.
    models: tuple[ModelProviderConfig, ...]
    search: tuple[SearchProviderConfig, ...]
    #: True: every search provider whose key is set is asked. False: only the first.
    ask_all_search: bool = False


@dataclass(frozen=True, slots=True)
class Selection:
    model: ModelProviderConfig | None
    search: SearchProviderConfig | None
    #: What a run should say about the choice, for the run log.
    notes: tuple[str, ...]
    #: Search providers that are asked besides the first, where the file says "all".
    more_search: tuple[SearchProviderConfig, ...] = ()
    #: Search providers whose key is set and that are not asked: each takes over when the
    #: one before it refuses for its key or its credit.
    standby_search: tuple[SearchProviderConfig, ...] = ()
    #: Model providers whose key is set and that are not asked: each takes over when
    #: the one before it keeps failing or refuses for its key or its credit.
    standby_models: tuple[ModelProviderConfig, ...] = ()


def load_config(path: Path = CONFIG_PATH) -> ProviderConfig:
    """Read and check the provider file. Raises ``ConfigError`` with the reason."""
    try:
        with path.open("rb") as handle:
            data = tomllib.load(handle)
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise ConfigError(f"cannot read {path.name}: {exc}") from exc
    try:
        models = tuple(
            _model_provider(name, _table(data, "models", name))
            for name in _priority(data, "models")
        )
        search = tuple(
            SearchProviderConfig(
                name=name,
                key=_text(table := _table(data, "search", name), "key"),
                endpoint=_https(table, "endpoint"),
                usd_per_query=_price(table, "usd_per_query"),
            )
            for name in _priority(data, "search")
        )
        ask = data.get("search", {}).get("ask", "first")
        if ask not in ("first", "all"):
            raise ValueError('search.ask must be "first" or "all"')
    except (TypeError, ValueError) as exc:
        raise ConfigError(f"{path.name}: {exc}") from exc
    return ProviderConfig(models, search, ask_all_search=ask == "all")


def select(
    config: ProviderConfig, present: Collection[str], known: Collection[str] = ()
) -> Selection:
    """Choose a model provider and a search provider from the keys that are present.

    ``known`` are the key variables the system documents. One that is set but that no
    configured provider uses is mentioned, so that nobody waits for a key to take effect.
    """
    models = [provider for provider in config.models if provider.key in present]
    model = models[0] if models else None
    there = [provider for provider in config.search if provider.key in present]
    search = there[0] if there else None
    more = tuple(there[1:]) if config.ask_all_search else ()
    notes: list[str] = []
    if model is None:
        wanted = " or ".join(provider.key for provider in config.models) or "none configured"
        notes.append(f"no key of a model provider is set ({wanted}): nothing can be judged")
    if search is None:
        wanted = " or ".join(provider.key for provider in config.search) or "none configured"
        notes.append(f"no key of a search provider is set ({wanted}): nothing can be researched")
    if search is not None and not config.ask_all_search:
        notes.extend(
            f"{provider.key} is set, but {search.name} answers every search "
            f"({CONFIG_PATH.name}); {provider.name} takes over if a provider refuses for its "
            "key or its credit"
            for provider in there[1:]
        )
    notes.extend(
        f"{provider.key} is set, but {models[0].name} answers every call of a model "
        f"({CONFIG_PATH.name}); {provider.name} takes over if it keeps failing or "
        "refuses for its key or its credit"
        for provider in models[1:]
    )
    used = {model.key for model in config.models} | {engine.key for engine in config.search}
    notes.extend(
        f"{name} is set, but no adapter uses it yet"
        for name in sorted(present)
        if name in known and name not in used
    )
    standby = () if config.ask_all_search else tuple(there[1:])
    return Selection(model, search, tuple(notes), more, standby, tuple(models[1:]))


def _role(where: str, entry: object) -> RoleConfig:
    """One table of a role: its model, how it is asked, and what its tokens cost."""
    if not isinstance(entry, dict):
        raise ValueError(f"{where} needs a table")
    effort = _text(entry, "effort")
    if effort not in EFFORTS:
        raise ValueError(f"{where}.effort must be one of {', '.join(EFFORTS)}")
    max_tokens = entry.get("max_tokens")
    if not isinstance(max_tokens, int) or isinstance(max_tokens, bool) or max_tokens < 256:
        raise ValueError(f"{where}.max_tokens must be a whole number from 256")
    return RoleConfig(
        model=_text(entry, "model"),
        effort=effort,
        max_tokens=max_tokens,
        usd_per_mtok_in=_price(entry, "usd_per_mtok_in"),
        usd_per_mtok_out=_price(entry, "usd_per_mtok_out"),
        refusal_fallback=entry.get("refusal_fallback", False) is True,
        usd_per_mtok_cache_read=(
            _price(entry, "usd_per_mtok_cache_read") if "usd_per_mtok_cache_read" in entry else None
        ),
    )


def _model_provider(name: str, table: Mapping[str, Any]) -> ModelProviderConfig:
    roles: dict[str, RoleConfig] = {}
    for role in _ROLES:
        if not isinstance(table.get(role), dict):
            raise ValueError(f"models.{name} needs a table for the role {role!r}")
        roles[role] = _role(f"models.{name}.{role}", table[role])
    variants: dict[str, tuple[str, RoleConfig]] = {}
    listed = table.get("variants", {})
    if not isinstance(listed, dict):
        raise TypeError(f"models.{name}.variants must be a table of tables")
    for variant, entry in listed.items():
        where = f"models.{name}.variants.{variant}"
        stands_for = entry.get("role") if isinstance(entry, dict) else None
        if not isinstance(stands_for, str) or stands_for not in _ROLES:
            raise ValueError(f"{where}.role must be one of {', '.join(_ROLES)}")
        variants[variant] = (stands_for, _role(where, entry))
    return ModelProviderConfig(
        name=name,
        key=_text(table, "key"),
        endpoint=_https(table, "endpoint"),
        # Only a provider whose requests carry a version has one.
        api_version=_text(table, "api_version") if "api_version" in table else "",
        roles=roles,
        variants=variants,
    )


def _priority(data: Mapping[str, Any], section: str) -> list[str]:
    names = data.get(section, {}).get("priority")
    if not isinstance(names, list) or not all(isinstance(name, str) for name in names):
        raise TypeError(f"{section}.priority must be a list of names")
    if len(set(names)) != len(names):
        raise ValueError(f"{section}.priority names a provider twice")
    return names


def _table(data: Mapping[str, Any], section: str, name: str) -> Mapping[str, Any]:
    table = data[section].get(name)
    if not isinstance(table, dict):
        raise ValueError(f"{section}.priority names {name!r}, but there is no [{section}.{name}]")
    return table


def _text(table: Mapping[str, Any], field: str) -> str:
    value = table.get(field)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-empty text")
    return value


def _https(table: Mapping[str, Any], field: str) -> str:
    value = _text(table, field)
    if not value.startswith("https://"):
        raise ValueError(f"{field} must be an https address, since a key is sent to it")
    return value


def _price(table: Mapping[str, Any], field: str) -> float:
    value = table.get(field)
    if isinstance(value, bool) or not isinstance(value, int | float) or value < 0:
        raise ValueError(f"{field} must be a price, zero or more")
    return float(value)
