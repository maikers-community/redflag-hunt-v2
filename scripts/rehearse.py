"""A dress rehearsal of the event day (brief, D10; feature F-145).

From nothing to a submitted answer, timed: a fresh clone of the committed state into
an empty directory, `make setup` as the README says, the keys, `make doctor`, a practice
story, then a story that plays the unseen one. Each step is timed and written into a
log under `evals/rehearsals/`.

    make rehearse PRACTICE=bench/dev/dev-03.json [SEALED=rehearsal-01 | UNSEEN=<story>]
                  [KEYS=<key file>] [ONLY="OPENAI_API_KEY BRAVE_API_KEY"]

``SEALED`` names a story of the sealed set `bench/rehearsal`: it is opened into the
temporary directory of the rehearsal, run as the unseen story, compared with its key,
and removed with the clone. The log holds counts only, never what the story says.

The clone is made from this repository's HEAD, so what is not committed is not
rehearsed. The key file is copied into the clone and removed with it at the end; its
content is never printed. ``ONLY`` keeps just the named variables of it, to rehearse on
the keys of the other providers (invariant I9: after the freeze only keys change).
Stories are copied into the clone under a neutral name. The runs are real: they cost
what a run costs.
"""

from __future__ import annotations

import datetime
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
LOGS = ROOT / "evals" / "rehearsals"
KEY_FILE = ".env"
#: From `git clone` to the first valid output (feature F-140), and the rule of the event.
SETUP_LIMIT_S = 15 * 60
RUN_LIMIT_S = 20 * 60


def step(
    log: list[dict[str, object]], name: str, command: list[str], cwd: Path, **more: object
) -> int:
    """Run one step, time it, and note how it ended. Its output is not kept: it may hold
    paths, never keys, but a log of a rehearsal should say little."""
    started = time.monotonic()
    done = subprocess.run(
        command, cwd=cwd, capture_output=True, text=True, check=False, env=clean_environment()
    )
    seconds = round(time.monotonic() - started, 1)
    last = (done.stdout.strip().splitlines() or [""])[-1][:200]
    log.append(
        {"step": name, "seconds": seconds, "exit": done.returncode, "last_line": last, **more}
    )
    sys.stdout.write(f"{name}: {seconds} s, exit {done.returncode}\n")
    return done.returncode


def clean_environment() -> dict[str, str]:
    """The caller's environment without any setting of a run: a rehearsal takes its
    keys from the key file of the clone, as the event day does."""
    kept = {k: v for k, v in os.environ.items() if not k.startswith("REDFLAG_")}
    for name in list(kept):
        if name.endswith("_API_KEY"):
            del kept[name]
    kept.pop("VIRTUAL_ENV", None)
    return kept


def copy_keys(source: Path, clone: Path, only: list[str]) -> list[str]:
    """Put the key file into the clone. Returns the names of the variables it sets."""
    names: list[str] = []
    kept: list[str] = []
    for line in source.read_text(encoding="utf-8").splitlines():
        name = line.split("=", 1)[0].strip().removeprefix("export ").strip()
        is_setting = "=" in line and not line.lstrip().startswith("#")
        if is_setting and only and name.endswith("_API_KEY") and name not in only:
            continue
        if is_setting and line.split("=", 1)[1].strip():
            names.append(name)
        kept.append(line)
    target = clone / KEY_FILE
    target.write_text("\n".join(kept) + "\n", encoding="utf-8")
    target.chmod(0o600)
    return sorted(names)


def carry_spend(clone: Path) -> int:
    """Append what the runs in the clone noted in its ledger to this repository's.

    The clone starts with the committed ledger; what its runs added is the tail.
    """
    name = Path("evals") / "ledger.jsonl"
    try:
        now = (clone / name).read_text(encoding="utf-8").splitlines()
    except OSError:
        return 0
    committed = subprocess.run(
        ["git", "show", f"HEAD:{name.as_posix()}"],
        cwd=clone,
        capture_output=True,
        text=True,
        check=False,
    ).stdout.splitlines()
    added = now[len(committed) :]
    if added:
        with (ROOT / name).open("a", encoding="utf-8") as ledger:
            ledger.write("\n".join(added) + "\n")
    return len(added)


def agreement(output: dict[str, Any], key_path: Path | None) -> dict[str, object]:
    """How the judgements compare with the labels of an answer key, in counts.

    Not the score: a judgement that agrees counts here whatever its quote is.
    """
    if key_path is None or not key_path.is_file():
        return {}
    key = json.loads(key_path.read_text(encoding="utf-8"))
    judged = {entry["sentence_id"]: entry["judgement"] for entry in output["entries"]}
    wanted = {"red_flag": "contradicted", "true_claim": "supported"}
    items = [item for item in key["items"] if item.get("label") in wanted]
    flags = [item for item in items if item["label"] == "red_flag"]
    right = [i for i in items if judged.get(i["sentence_id"]) == wanted[i["label"]]]
    wrong = [
        i
        for i in items
        if judged.get(i["sentence_id"]) in wanted.values()
        and judged.get(i["sentence_id"]) != wanted[i["label"]]
    ]
    return {
        "key_items": len(items),
        "red_flags_in_key": len(flags),
        "judged_as_the_key_expects": len(right),
        "red_flags_caught": sum(1 for i in right if i["label"] == "red_flag"),
        "judged_against_the_key": len(wrong),
    }


def run_story(
    log: list[dict[str, object]], clone: Path, story: Path, role: str, key: Path | None = None
) -> None:
    """One story through the one command, then the checks of the runbook."""
    name = f"{role}.json"
    shutil.copyfile(story, clone / name)
    started = time.monotonic()
    code = step(log, f"{role}: ./run", ["./run", name], clone)
    taken = time.monotonic() - started
    out = f"out/{role}"
    step(log, f"{role}: make validate", ["make", "validate", f"OUT={out}"], clone)
    step(log, f"{role}: make audit", ["make", "audit", f"OUT={out}"], clone)
    facts: dict[str, object] = {"step": f"{role}: result", "exit_of_run": code}
    try:
        latest = clone / out / "latest"
        run_log = json.loads((latest / "run_log.json").read_text(encoding="utf-8"))
        output = json.loads((latest / "output.json").read_text(encoding="utf-8"))
        judged = [entry["judgement"] for entry in output["entries"]]
        facts.update(
            status=run_log["status"],
            runtime_s=run_log["runtime_s"],
            inside_the_deadline=taken < RUN_LIMIT_S,
            cost_usd=run_log["cost"]["total_usd"],
            providers=run_log["providers"],
            warnings=len(run_log["warnings"]),
            entries=len(judged),
            contradicted=judged.count("contradicted"),
            supported=judged.count("supported"),
            decision=output["verdict"]["decision"],
            report=(latest / "report.html").is_file(),
            **agreement(output, key),
        )
    except (OSError, ValueError, KeyError) as error:
        facts["problem"] = f"{type(error).__name__}: {error}"
    log.append(facts)


def main(argv: list[str]) -> int:
    options = dict(argument.split("=", 1) for argument in argv if "=" in argument)
    practice = options.get("PRACTICE", "")
    if not practice:
        sys.stderr.write(__doc__ or "")
        return 2
    keys = Path(options.get("KEYS") or ROOT / KEY_FILE)
    only = options.get("ONLY", "").split()
    practice_path = ROOT / practice
    stories: list[tuple[str, Path, Path | None]] = [
        ("practice", practice_path, practice_path.with_suffix(".key.json"))
    ]
    if options.get("UNSEEN"):
        stories.append(("unseen", ROOT / options["UNSEEN"], None))
    sealed_id = options.get("SEALED", "")
    for _role, path, _key in stories:
        if not path.is_file():
            sys.stderr.write(f"rehearse: no story at {path}\n")
            return 2
    if not keys.is_file():
        sys.stderr.write(f"rehearse: no key file at {keys}\n")
        return 2
    commit = subprocess.run(
        ["git", "rev-parse", "--short", "HEAD"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    log: list[dict[str, object]] = []
    began = time.monotonic()
    work = Path(tempfile.mkdtemp(prefix="redflag-rehearsal-"))
    clone = work / "redflag-hunt"
    try:
        step(log, "git clone", ["git", "clone", "--quiet", str(ROOT), str(clone)], work)
        step(log, "make setup", ["make", "setup"], clone)
        names = copy_keys(keys, clone, only)
        log.append({"step": "keys", "variables_set": names})
        step(log, "make doctor", ["make", "doctor"], clone)
        if sealed_id:
            # Opened beside the clone, outside the repository, and removed with it.
            from redflag import sealed

            directory = sealed.opened(ROOT, sealed.set_of(sealed_id), work / "opened")
            stories.append(
                ("unseen", directory / f"{sealed_id}.json", directory / f"{sealed_id}.key.json")
            )
        for position, (role, path, key) in enumerate(stories):
            run_story(log, clone, path, role, key)
            if position == 0:
                to_first = round(time.monotonic() - began, 1)
                log.append(
                    {
                        "step": "from clone to the first valid output",
                        "seconds": to_first,
                        "within_15_minutes": to_first <= SETUP_LIMIT_S,
                    }
                )
        carry_spend(clone)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    LOGS.mkdir(parents=True, exist_ok=True)
    stamp = datetime.datetime.now(datetime.UTC).strftime("%Y%m%dT%H%M%SZ")
    document = {
        "rehearsal": stamp,
        "commit": commit,
        "practice": practice,
        "unseen": sealed_id or ("a story given by its path" if options.get("UNSEEN") else None),
        "only_keys": only,
        "total_seconds": round(time.monotonic() - began, 1),
        "steps": log,
    }
    path = LOGS / f"{stamp}.json"
    path.write_text(json.dumps(document, indent=1) + "\n", encoding="utf-8")
    sys.stdout.write(f"rehearsal log: {path}\n")
    failed = [entry for entry in log if entry.get("exit") not in (None, 0)]
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
