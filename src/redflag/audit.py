"""``python -m redflag.audit <path>...``: is every quote on its page, and every page admissible?

Counts the two things that must not happen at all (brief 7.3):

* ``invalid_quotes``: a quote that the authoritative matcher does not find in the logged
  text of its page, or whose page is not in the run log.
* ``inadmissible_citations``: a citation that the source policy does not admit: the
  Target's own site or profile, its press release, a job advertisement, a page published
  after the cutoff; or a passage that reports the Target's own words and is used to
  support a claim.

The audit reads only what a run left behind: ``output.json`` and ``run_log.json``. It
asks no model and fetches nothing. A path may be a run directory, the directory of a
story under ``out/`` (every run in it), or ``out/`` itself. Exit code 0 when both
numbers are zero for every run, 1 otherwise.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from redflag.config import default_root
from redflag.interfaces import FetchedPage, Kit
from redflag.kit import load_kit
from redflag.sources import SourcePolicy
from redflag.target import TargetProfile


@dataclass(frozen=True, slots=True)
class RunAudit:
    path: Path
    entries: int = 0
    cited: int = 0
    invalid_quotes: list[str] = field(default_factory=list)
    inadmissible: list[str] = field(default_factory=list)
    #: Why the run cannot be audited, if it cannot.
    problem: str = ""

    @property
    def auditable(self) -> bool:
        return not self.problem

    @property
    def clean(self) -> bool:
        return self.auditable and not self.invalid_quotes and not self.inadmissible


def tools() -> tuple[Kit, SourcePolicy]:
    """The matcher and the policy that a run of this repository would use."""
    kit = load_kit(default_root())
    return kit, SourcePolicy.load(blocklist=kit.blocklist)


def audit_run(run_dir: Path, kit: Kit, policy: SourcePolicy) -> RunAudit:
    """Check every citation of the run in ``run_dir`` against its own run log."""
    try:
        output = json.loads((run_dir / "output.json").read_text(encoding="utf-8"))
        log = json.loads((run_dir / "run_log.json").read_text(encoding="utf-8"))
        entries = list(output["entries"])
        pages = {str(page["url"]): page for page in log.get("cited_pages", [])}
        target = TargetProfile("", [str(name) for name in log.get("target_names", [])])
        cited = [entry for entry in entries if entry.get("evidence")]
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        return RunAudit(run_dir, problem=f"cannot be read ({type(error).__name__}: {error})")
    if cited and not target.known:
        problem = "the run log names no Target, so its own pages cannot be told from others"
        return RunAudit(run_dir, len(entries), len(cited), problem=problem)
    invalid: list[str] = []
    inadmissible: list[str] = []
    for entry in cited:
        where = f"{entry.get('sentence_id')}: {entry['evidence'].get('url')}"
        quote, url = str(entry["evidence"].get("quote", "")), str(entry["evidence"].get("url"))
        page = pages.get(url)
        if page is None:
            invalid.append(f"{where}: the page is not in the run log")
            continue
        text = str(page.get("text", ""))
        if not quote or quote not in text:
            invalid.append(f"{where}: the quote is not literally in the logged text")
        elif not (verdict := kit.matcher.match(quote, text)).valid:
            invalid.append(f"{where}: {verdict.reason}")
        refusal = _refusal(entry, page, text, quote, target, policy)
        if refusal:
            inadmissible.append(f"{where}: {refusal}")
    return RunAudit(run_dir, len(entries), len(cited), invalid, inadmissible)


def _refusal(
    entry: Mapping[str, object],
    page: Mapping[str, object],
    text: str,
    quote: str,
    target: TargetProfile,
    policy: SourcePolicy,
) -> str:
    """Why the source policy does not admit this citation, or an empty text if it does."""
    url = str(page.get("url"))
    published = page.get("published")
    fetched = FetchedPage(
        url,
        str(page.get("final_url") or url),
        ok=True,
        text=text,
        published=str(published) if published else None,
    )
    as_address = policy.assess_url(url, target)
    as_page = as_address if not as_address.may_contradict else policy.assess_page(fetched, target)
    if not as_page.may_contradict:
        return f"{as_page.rule}: {as_page.reason}"
    if entry.get("judgement") == "supported":
        for assessment in (as_page, policy.assess_passage(quote, target)):
            if not assessment.may_support:
                return f"{assessment.rule}, and the entry is supported: {assessment.reason}"
    return ""


#: What a run writes into its directory. A directory that holds any of them is a run,
#: also when the output is missing: such a run is counted as failed, not passed over.
_RUN_FILES = ("output.json", "run_log.json", "trace.jsonl")


def run_directories(path: Path) -> list[Path]:
    """The runs under ``path``: itself, the runs of a story, or the runs of every story."""
    if any((path / name).is_file() for name in _RUN_FILES):
        return [path]
    if not path.is_dir():
        return []
    found: list[Path] = []
    for child in sorted(path.iterdir()):
        # ``latest`` is a link to a run that is listed under its own name.
        if child.is_dir() and not child.is_symlink():
            found.extend(run_directories(child))
    return found


def main(argv: Sequence[str] | None = None) -> int:
    paths = list(sys.argv[1:] if argv is None else argv)
    if not paths:
        sys.stderr.write("usage: python -m redflag.audit <run directory | out/<story> | out>...\n")
        return 2
    kit, policy = tools()
    runs = list(dict.fromkeys(run for path in paths for run in run_directories(Path(path))))
    if not runs:
        sys.stdout.write("no run was found under " + ", ".join(paths) + "\n")
        return 1
    audits = [audit_run(run, kit, policy) for run in runs]
    for audit in audits:
        if not audit.auditable:
            sys.stdout.write(f"NOT AUDITED: {audit.path}: {audit.problem}\n")
            continue
        sys.stdout.write(
            f"{'ok' if audit.clean else 'FAILED'}: {audit.path}: {audit.entries} entries, "
            f"{audit.cited} cited, invalid_quotes={len(audit.invalid_quotes)}, "
            f"inadmissible_citations={len(audit.inadmissible)}\n"
        )
        for finding in (*audit.invalid_quotes, *audit.inadmissible):
            sys.stdout.write(f"  {finding}\n")
    count = len(audits)
    sys.stdout.write(
        f"total: {count} run{'' if count == 1 else 's'}, "
        f"{sum(audit.entries for audit in audits)} entries, "
        f"{sum(audit.cited for audit in audits)} cited, "
        f"invalid_quotes == {sum(len(audit.invalid_quotes) for audit in audits)}, "
        f"inadmissible_citations == {sum(len(audit.inadmissible) for audit in audits)}"
        f"{'' if all(a.auditable for a in audits) else ', and not every run could be audited'}\n"
    )
    return 0 if all(audit.clean for audit in audits) else 1


if __name__ == "__main__":
    sys.exit(main())
