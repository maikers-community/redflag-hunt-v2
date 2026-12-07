"""Ask the project's search provider, the way a run does.

usage: python scripts/search_web.py "<query>" ["<query>" ...]

For the authors and verifiers of benchmark stories, whose own search tool has a limit a
long session runs into (2026-11-30). The provider is the one a run would choose from
the keys that are set. Every query is paid from the project's budget and noted in the
ledger with the purpose ``authoring`` (brief 9.9); a query costs about a tenth of a
cent. Results are printed with their rank, address, date, title and snippet.
"""

from __future__ import annotations

import sys
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(_ROOT / "src"), str(_ROOT)]

from redflag import ledger  # noqa: E402 - the import path is set just above
from redflag.assemble import SEARCH_PROVIDERS  # noqa: E402
from redflag.config import ENV_VARS, load_settings  # noqa: E402
from redflag.interfaces import SearchError, SearchPort  # noqa: E402
from redflag.net import HttpTransport  # noqa: E402
from redflag.providers import ConfigError, load_config, select  # noqa: E402

_USAGE = 'usage: python scripts/search_web.py "<query>" ["<query>" ...]\n'


def _provider() -> tuple[SearchPort, str, float]:
    """The search provider a run would use, its name and what one query costs."""
    settings = load_settings()
    known = [variable.name for variable in ENV_VARS if variable.secret]
    chosen = select(load_config(), settings.secrets.names(), known).search
    if chosen is None or chosen.name not in SEARCH_PROVIDERS:
        raise ConfigError("no key of a search provider is set (make doctor)")
    key = settings.secrets.get(chosen.key) or ""
    port = SEARCH_PROVIDERS[chosen.name](key, HttpTransport(), chosen)
    return port, chosen.name, chosen.usd_per_query


def main(
    argv: Sequence[str] | None = None,
    search: SearchPort | None = None,
    *,
    name: str = "test",
    usd_per_query: float = 0.0,
    ledger_path: Path | None = None,
) -> int:
    queries = [query for query in (sys.argv[1:] if argv is None else argv) if query.strip()]
    if not queries or any(query.startswith("--") for query in queries):
        sys.stderr.write(_USAGE)
        return 2
    if search is None:
        try:
            search, name, usd_per_query = _provider()
        except ConfigError as error:
            sys.stderr.write(f"{error}\n")
            return 2
    asked = 0
    failed = False
    for query in queries:
        sys.stdout.write(f"query: {query}\n")
        try:
            results = search.search(query)
        except SearchError as error:
            sys.stdout.write(f"error: {error}\n---\n")
            failed = True
            continue
        asked += 1
        for result in results:
            date = f"  [{result.date}]" if result.date else ""
            sys.stdout.write(
                f"{result.rank:2d}  {result.url}{date}\n    {result.title}\n    {result.snippet}\n"
            )
        sys.stdout.write("---\n")
    if asked and usd_per_query > 0:
        ledger.add(
            ledger_path or _ROOT / ledger.LEDGER,
            day=datetime.now().astimezone().date(),
            purpose="authoring",
            cost_usd=asked * usd_per_query,
            by_provider={name: asked * usd_per_query},
        )
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
