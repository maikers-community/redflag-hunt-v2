"""The sites that runs read and cite, by how often, each with the tier the policy gives it.

usage: python scripts/hosts.py <directory of runs>... [--top N]

Reads every ``trace.jsonl`` under the directories (and the ``output.json`` beside it) and
prints one line a site: how often it was cited, how often one of its pages was read, and
its tier in the source policy. The sites that no list names come first among equals:
they are the ones a list would have to learn (``docs/ROADMAP.md``, A.1). Nothing is
fetched and nothing is asked.
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from collections.abc import Iterable
from pathlib import Path
from urllib.parse import urlsplit

_ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(_ROOT / "src"), str(_ROOT)]

from redflag.sources import UNLISTED_TIER, SourcePolicy  # noqa: E402 - path set above


def host_of(url: str) -> str:
    return (urlsplit(url.strip()).hostname or "").lower().removeprefix("www.")


def count(traces: Iterable[Path]) -> tuple[Counter[str], Counter[str]]:
    """How often each site was read and how often cited, over ``traces``."""
    read: Counter[str] = Counter()
    cited: Counter[str] = Counter()
    for trace in traces:
        for line in trace.read_text(encoding="utf-8").splitlines():
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if isinstance(event, dict) and event.get("kind") == "fetch" and event.get("ok"):
                read[host_of(str(event.get("url") or ""))] += 1
        try:
            output = json.loads((trace.parent / "output.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for entry in output.get("entries", []) if isinstance(output, dict) else []:
            evidence = entry.get("evidence") if isinstance(entry, dict) else None
            if isinstance(evidence, dict) and evidence.get("url"):
                cited[host_of(str(evidence["url"]))] += 1
    read.pop("", None)
    cited.pop("", None)
    return read, cited


def as_text(read: Counter[str], cited: Counter[str], policy: SourcePolicy, top: int) -> str:
    hosts = sorted(
        set(read) | set(cited),
        key=lambda host: (-cited[host], -read[host], policy.tier(f"https://{host}/"), host),
    )
    tiers = Counter(policy.tier(f"https://{host}/") for host in hosts)
    unlisted = sum(
        cited[host] for host in hosts if policy.tier(f"https://{host}/") == UNLISTED_TIER
    )
    lines = [
        f"{len(hosts)} sites; by tier: "
        + ", ".join(f"tier {tier}: {number}" for tier, number in sorted(tiers.items())),
        f"citations: {sum(cited.values())}, of them {unlisted} of sites that no list names",
        "cited  read  tier  site",
    ]
    lines += [
        f"{cited[host]:5d} {read[host]:5d}  {policy.tier(f'https://{host}/'):4d}  {host}"
        for host in hosts[:top]
    ]
    return "\n".join(lines) + "\n"


def main(arguments: list[str]) -> int:
    top = 100
    if "--top" in arguments:
        place = arguments.index("--top")
        try:
            top = int(arguments[place + 1])
        except (IndexError, ValueError):
            sys.stderr.write(__doc__ or "")
            return 2
        arguments = arguments[:place] + arguments[place + 2 :]
    if not arguments:
        sys.stderr.write(__doc__ or "")
        return 2
    traces = sorted({trace for name in arguments for trace in Path(name).rglob("trace.jsonl")})
    read, cited = count(traces)
    sys.stdout.write(f"{len(traces)} runs\n" + as_text(read, cited, SourcePolicy.load(), top))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
