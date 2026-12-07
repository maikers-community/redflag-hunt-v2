"""The sealed benchmark sets (brief 7.2, "Isolation"; invariant I7).

A sealed story is written and verified in a staging directory that the main session of
Claude Code may not open, and is then taken into its set by this module: encrypted, one
file per story, beside an index that holds identifiers, tags and counts and nothing
else. The key of the encryption is a file of this machine that is in no repository.
Only a checkpoint opens a set: into a directory outside the repository that is removed
when the checkpoint ends, and what it prints is aggregates.

    python -m redflag.sealed claim <story_id> "<company>"    claimed | taken
    python -m redflag.sealed seal <story_id>                 staging -> the sealed set
    python -m redflag.sealed list [heldout|rehearsal]        identifiers, tags, counts
    python -m redflag.sealed coverage                        the tags of every set
    python -m redflag.sealed checkpoint heldout [--decision D-123] [--record NOTE]

Nothing here prints a company, a sentence, a value or an address of a sealed story, also
not in an error message.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import shutil
import signal
import sys
import tempfile
import threading
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from datetime import date
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator

from redflag import bench, ledger
from redflag.config import default_root
from redflag.folding import fold
from redflag.output import atomic_write_text

SETS = ("heldout", "rehearsal")
#: The sets a checkpoint may open. A rehearsal story is opened by its rehearsal (D10).
CHECKPOINT_SETS = ("heldout",)
KEY_FILE = ".sealkey"
STAGING = Path(".staging") / "sealed"
INDEX = "INDEX.json"
CLAIMS = Path("bench") / "claims.json"
CHECKPOINTS = Path("evals") / "checkpoints.json"
#: Days 6, 9 and 11 (brief 7.2). One more needs a decision of its own.
LIMIT = 3
_ROW_NOTE = "sealed checkpoint"
_WORKSPACE = "redflag-sealed-"
OPEN_SETS = ("dev", "adversarial", "human")
REPORT = "verification.md"

_MAGIC = b"RFSEAL1\n"
_NONCE, _TAG = 16, 32
_STORY_ID = re.compile(r"^(heldout|rehearsal)-\d{2}$")
_NOTICE = "Exercise material with deliberately altered facts"
_TAG_FORM = re.compile(r"[a-z][a-z-]*:[a-z0-9][a-z0-9_-]*")
_INDEX_NOTICE = (
    "The stories of this sealed set: identifiers, tags and counts. The stories and their "
    "keys are the encrypted files beside this one (python -m redflag.sealed)."
)
_CLAIMS_NOTICE = (
    "Which story has which company, as salted hashes: no company twice in the benchmark "
    "(bench/AUTHORING.md, 11). Written by `python -m redflag.sealed claim`."
)
#: What a company's name is written with or without: no part of what tells two apart.
_LEGAL_FORMS = frozenset(
    [
        "ag",
        "se",
        "gmbh",
        "co",
        "kg",
        "kgaa",
        "mbh",
        "plc",
        "ltd",
        "limited",
        "inc",
        "incorporated",
        "corp",
        "corporation",
        "nv",
        "bv",
        "sa",
        "sas",
        "spa",
        "srl",
        "ab",
        "asa",
        "oyj",
        "as",
        "aps",
        "llc",
        "lp",
        "group",
        "gruppe",
        "holding",
        "holdings",
        "the",
        "company",
        "und",
        "and",
    ]
)


class Refused(ValueError):
    """Why something was not done, in words that say nothing of a story's content."""


# --- Encryption at rest ------------------------------------------------------------------------


def encrypt(key: bytes, plain: bytes) -> bytes:
    """``plain`` as a sealed file: a stream from SHAKE-256 over key and nonce, and an
    HMAC-SHA-256 over nonce and ciphertext. Standard library only (decision D-078)."""
    nonce = secrets.token_bytes(_NONCE)
    cipher = _xor(plain, _stream(key, nonce, len(plain)))
    return _MAGIC + nonce + _mac(key, nonce + cipher) + cipher


def decrypt(key: bytes, blob: bytes) -> bytes:
    """What ``encrypt`` was given. ``Refused`` for another key or a file that changed."""
    head = len(_MAGIC)
    if not blob.startswith(_MAGIC) or len(blob) < head + _NONCE + _TAG:
        raise Refused("not a sealed file")
    nonce = blob[head : head + _NONCE]
    tag = blob[head + _NONCE : head + _NONCE + _TAG]
    cipher = blob[head + _NONCE + _TAG :]
    if not hmac.compare_digest(tag, _mac(key, nonce + cipher)):
        raise Refused("the sealed file does not open with this key, or it has changed")
    return _xor(cipher, _stream(key, nonce, len(cipher)))


def _stream(key: bytes, nonce: bytes, length: int) -> bytes:
    return hashlib.shake_256(b"redflag-seal-stream\0" + key + nonce).digest(length)


def _mac(key: bytes, message: bytes) -> bytes:
    return hmac.new(
        hashlib.sha256(b"redflag-seal-mac\0" + key).digest(), message, "sha256"
    ).digest()


def _xor(one: bytes, other: bytes) -> bytes:
    return (int.from_bytes(one, "big") ^ int.from_bytes(other, "big")).to_bytes(len(one), "big")


def the_key(root: Path, *, create: bool = False) -> bytes:
    """The key of this machine. It is made at the first sealing and is in no repository."""
    path = root / KEY_FILE
    try:
        return bytes.fromhex(path.read_text(encoding="ascii").strip())
    except FileNotFoundError:
        if not create:
            raise Refused(
                f"no {KEY_FILE} on this machine: the sealed sets open only where they were sealed"
            ) from None
    except ValueError:
        raise Refused(f"{KEY_FILE} cannot be read as a key") from None
    key = secrets.token_bytes(32)
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        os.write(descriptor, key.hex().encode("ascii") + b"\n")
    finally:
        os.close(descriptor)
    return key


# --- Companies ---------------------------------------------------------------------------------


def set_of(story_id: str) -> str:
    """``heldout`` for ``heldout-03``. ``Refused`` for the identifier of no sealed story."""
    if not _STORY_ID.match(story_id):
        raise Refused("a sealed story is called heldout-NN or rehearsal-NN")
    return story_id.split("-")[0]


def company_key(name: str) -> str:
    """A company's name without case, accents, signs and legal form."""
    words = re.findall(r"[a-z0-9]+", fold(name))
    kept = [word for word in words if word not in _LEGAL_FORMS] or words
    return "".join(kept)


def claim(root: Path, story_id: str, company: str) -> bool:
    """Take ``company`` for the story. ``False``: another story of the benchmark has it.

    A story has one company: a second claim of the same story replaces its first.
    """
    wanted = company_key(company)
    sealed_already = {str(entry["story_id"]) for name in SETS for entry in listing(root, name)}
    if story_id in sealed_already:
        raise Refused(f"{story_id} is sealed: its company stays claimed for it")
    if not wanted:
        raise Refused("that is no company name")
    if not re.fullmatch(r"[a-z][a-z0-9]*(-[a-z0-9]+)+", story_id):
        raise Refused("that is no identifier of a story")
    for directory in [*(root / "bench" / name for name in OPEN_SETS)]:
        for story in bench.stories(directory):
            if story.story_id != story_id and wanted in _names_of(story.key_path):
                return False
    document = _claims(root)
    hashed = _hashed(document["salt"], wanted)
    for other, hashes in document["claims"].items():
        if other != story_id and hashed in hashes:
            return False
    document["claims"][story_id] = [hashed]
    _write_claims(root, document)
    return True


def _names_of(key_path: Path) -> set[str]:
    try:
        company = json.loads(key_path.read_text(encoding="utf-8")).get("company") or {}
    except (OSError, ValueError, AttributeError):
        return set()
    return _company_keys(company)


def _company_keys(company: Mapping[str, Any]) -> set[str]:
    names = [company.get("name"), *(company.get("aliases") or [])]
    return {company_key(str(name)) for name in names if name} - {""}


def _hashed(salt: str, key: str) -> str:
    return hashlib.sha256(f"{salt}\0{key}".encode()).hexdigest()


def _claims(root: Path) -> dict[str, Any]:
    try:
        document = json.loads((root / CLAIMS).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        document = None
    if not isinstance(document, dict) or not isinstance(document.get("claims"), dict):
        document = {"salt": secrets.token_hex(16), "claims": {}}
    return {"salt": str(document["salt"]), "claims": dict(document["claims"])}


def _write_claims(root: Path, document: Mapping[str, Any]) -> None:
    (root / CLAIMS).parent.mkdir(parents=True, exist_ok=True)
    written = {
        "notice": _CLAIMS_NOTICE,
        "salt": document["salt"],
        "claims": dict(sorted(document["claims"].items())),
    }
    atomic_write_text(root / CLAIMS, json.dumps(written, indent=2) + "\n")


# --- Sealing -----------------------------------------------------------------------------------


def seal(root: Path, story_id: str) -> dict[str, Any]:
    """Take a verified story from its staging directory into its sealed set.

    What a program can check offline is checked first; what needs the network was
    checked by the verifier, whose report has to end with ``accept``. The staging
    directory is removed. Returns the story's entry in the index.
    """
    set_name = set_of(story_id)
    staging = root / STAGING / story_id
    texts = {}
    for what, name in (("story", f"{story_id}.json"), ("key", f"{story_id}.key.json")):
        try:
            texts[what] = (staging / name).read_text(encoding="utf-8")
        except OSError:
            raise Refused(f"{story_id}: the {what} is not in its staging directory") from None
    try:
        texts["report"] = (staging / REPORT).read_text(encoding="utf-8")
    except OSError:
        raise Refused(f"{story_id}: no {REPORT} in its staging directory") from None
    try:
        story, key = json.loads(texts["story"]), json.loads(texts["key"])
    except ValueError:
        raise Refused(f"{story_id}: the story or the key is not JSON") from None
    problems = _problems(root, story_id, story, key, texts["report"])
    if problems:
        raise Refused(f"{story_id} is not sealed: " + "; ".join(problems))

    directory = root / "bench" / set_name
    entries = {entry["story_id"]: entry for entry in listing(root, set_name)}
    if story_id in entries:
        raise Refused(f"{story_id} is sealed already: a sealed story is not replaced")
    claims = _claims(root)
    names = sorted(_hashed(claims["salt"], name) for name in _company_keys(key["company"]))
    for other, hashes in claims["claims"].items():
        if other != story_id and set(names) & set(hashes):
            raise Refused(f"{story_id}: its company belongs to another story of the benchmark")
    if not set(names) & set(claims["claims"].get(story_id) or []):
        raise Refused(f"{story_id}: its company was not claimed for it (make claim)")

    directory.mkdir(parents=True, exist_ok=True)
    # A new key is made for the first story only: a second key would leave the stories
    # before it closed, or this one, whichever key is on the machine later.
    first = not any(True for name in SETS for _ in (root / "bench" / name).glob("*.sealed"))
    blob = encrypt(the_key(root, create=first), json.dumps(texts).encode("utf-8"))
    path = directory / f"{story_id}.sealed"
    path.write_bytes(blob)
    # A report holds every round; the count of the last one is the one that was accepted.
    blind = next(iter(reversed(list(bench.BLIND.finditer(texts["report"])))), None)
    items = key["items"]
    entry = {
        "story_id": story_id,
        "sealed": date.today().isoformat(),
        "blob_sha256": "sha256:" + hashlib.sha256(blob).hexdigest(),
        "tags": sorted(str(tag) for tag in key.get("tags") or []),
        "sentences": len(story["sentences"]),
        "labels": _counted(str(item["label"]) for item in items),
        "mechanisms": _counted(str(item["mechanism"]) for item in items if item.get("mechanism")),
        "item_tags": _counted(str(tag) for item in items for tag in item.get("tags") or []),
        "blind_found": int(blind.group(1)) if blind else None,
        "blind_items": int(blind.group(2)) if blind else None,
    }
    entries[story_id] = entry
    document = {"notice": _INDEX_NOTICE, "stories": [entries[name] for name in sorted(entries)]}
    atomic_write_text(directory / INDEX, json.dumps(document, indent=2) + "\n")
    claims["claims"][story_id] = names
    _write_claims(root, claims)
    shutil.rmtree(staging)
    return entry


def _problems(root: Path, story_id: str, story: object, key: object, report: str) -> list[str]:
    """What keeps a story out of its set, named without its content."""
    if not isinstance(story, dict) or not isinstance(key, dict):
        return ["the story or the key is not an object"]
    problems = []
    schema = json.loads((root / "bench" / "key.schema.json").read_text(encoding="utf-8"))
    for error in sorted(Draft202012Validator(schema).iter_errors(key), key=str):
        where = "/".join(str(part) for part in error.absolute_path) or "<root>"
        problems.append(f"the key does not fit its schema at {where}")
    if problems:
        return problems
    if not (story.get("story_id") == key.get("story_id") == story_id):
        problems.append("the story, the key and the directory do not carry the same identifier")
    for name, document in (("story", story), ("key", key)):
        if not str(document.get("notice", "")).startswith(_NOTICE):
            problems.append(f"the {name} does not say that it is exercise material")
    sentences = story.get("sentences")
    told = [(s.get("id"), s.get("text")) for s in sentences] if isinstance(sentences, list) else []
    if not told or told != [(item["sentence_id"], item["sentence"]) for item in key["items"]]:
        problems.append("the key has not one item per sentence, with the sentence's own words")
    lines = [line.strip(" `*_.") for line in report.splitlines() if line.strip(" `*_.")]
    if not lines or lines[-1].lower() != "accept":
        problems.append("the last word of the verifier's report is not accept")
    # Tags go into the index as they are: a kind and a word, nothing that tells a story.
    tags = [
        *(key.get("tags") or []),
        *(tag for item in key["items"] for tag in item.get("tags") or []),
    ]
    if not all(isinstance(tag, str) and _TAG_FORM.fullmatch(tag) for tag in tags):
        problems.append(
            "a tag is not of the form kind:word (lower case, digits, hyphens, underscores)"
        )
    return problems


def _counted(values: Any) -> dict[str, int]:
    return dict(sorted(Counter(values).items()))


def listing(root: Path, set_name: str) -> list[dict[str, Any]]:
    """The index of a sealed set: identifiers, tags and counts."""
    if set_name not in SETS:
        raise Refused(f"the sealed sets are {' and '.join(SETS)}")
    try:
        document = json.loads((root / "bench" / set_name / INDEX).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    found = document.get("stories") if isinstance(document, dict) else None
    return [entry for entry in found or [] if isinstance(entry, dict) and entry.get("story_id")]


def opened(root: Path, set_name: str, into: Path) -> Path:
    """Write the stories of a sealed set, their keys and their record into ``into``.

    ``into`` is a directory outside the repository that its caller removes. Returns the
    directory of the set, which an evaluation reads like an open one.
    """
    key = the_key(root)
    directory = into / "bench" / set_name
    (directory / "reports").mkdir(parents=True)
    for entry in listing(root, set_name):
        story_id = str(entry["story_id"])
        blob = (root / "bench" / set_name / f"{story_id}.sealed").read_bytes()
        if "sha256:" + hashlib.sha256(blob).hexdigest() != entry.get("blob_sha256"):
            raise Refused(f"{story_id}: the sealed file is not the one its index names")
        texts = json.loads(decrypt(key, blob))
        (directory / f"{story_id}.json").write_text(texts["story"], encoding="utf-8")
        (directory / f"{story_id}.key.json").write_text(texts["key"], encoding="utf-8")
        report = directory / "reports" / f"{story_id}.verification.md"
        report.write_text(texts["report"], encoding="utf-8")
        bench.record(directory, story_id, report)
    return directory


# --- Coverage (feature F-111) ------------------------------------------------------------------

_COVERED = ("country", "size", "sector", "names", "lang", "format", "source", "trap", "distortion")


def coverage(root: Path) -> str:
    """The coverage tags of every set as a table: how many stories or key items carry
    each. Of a sealed set only the counts of its index are known, and only they are shown."""
    columns: dict[str, Counter[str]] = {}
    sizes: dict[str, int] = {}
    for name in OPEN_SETS:
        counted: Counter[str] = Counter()
        stories_ = bench.verified(root / "bench" / name)
        for story in stories_:
            key = json.loads(story.key_path.read_text(encoding="utf-8"))
            counted.update(str(tag) for tag in key.get("tags") or [])
            counted.update(str(tag) for item in key["items"] for tag in item.get("tags") or [])
            counted.update(f"label:{item['label']}" for item in key["items"])
            counted.update(
                f"mechanism:{item['mechanism']}" for item in key["items"] if item.get("mechanism")
            )
        columns[name], sizes[name] = counted, len(stories_)
    for name in SETS:
        counted = Counter()
        entries = listing(root, name)
        for entry in entries:
            counted.update(str(tag) for tag in entry.get("tags") or [])
            for field, prefix in (
                ("item_tags", ""),
                ("labels", "label:"),
                ("mechanisms", "mechanism:"),
            ):
                for tag, count in (entry.get(field) or {}).items():
                    counted[prefix + str(tag)] += int(count)
        columns[name], sizes[name] = counted, len(entries)
    names = [name for name in (*OPEN_SETS, *SETS) if sizes[name]]
    kinds = ("label", "mechanism", *_COVERED)
    tags = sorted(
        {tag for counted in columns.values() for tag in counted if tag.split(":")[0] in kinds},
        key=lambda tag: (kinds.index(tag.split(":")[0]), tag),
    )
    lines = [
        "| Tag | " + " | ".join(names) + " |",
        "|---|" + "---|" * len(names),
        "| stories | " + " | ".join(str(sizes[name]) for name in names) + " |",
    ]
    lines += [
        f"| {tag} | " + " | ".join(str(columns[name][tag] or "") for name in names) + " |"
        for tag in tags
    ]
    return "\n".join(lines) + "\n"


# --- Checkpoints (features F-105 and F-110) ----------------------------------------------------

_NOT_MEASURED = {
    2: "there was nothing to evaluate",
    3: "the spend is too close to a cap for a live run (make spend)",
    4: "the cache did not hold every answer",
    5: "a provider refused calls: the key, the account's limit or the request",
}
_KEPT = ("run", "date", "commit", "set", "scorer", "mode", "rates", "intervals", "runtime_s",
         "cost", "funnel", "categories")  # fmt: skip


def checkpoints(root: Path, set_name: str) -> list[dict[str, Any]]:
    """The checkpoints that were measured on a sealed set, the first one first."""
    try:
        text = (root / CHECKPOINTS).read_text(encoding="utf-8")
    except FileNotFoundError:
        text = "{}"
    except OSError as error:
        raise Refused(f"{CHECKPOINTS} cannot be read: {error.strerror}") from None
    try:
        document = json.loads(text)
    except ValueError:
        raise Refused(
            f"{CHECKPOINTS} is not valid: repair it from git before a checkpoint"
        ) from None
    found = document.get(set_name) if isinstance(document, dict) else None
    recorded = [entry for entry in found or [] if isinstance(entry, dict)]
    # The leaderboard has a row for every checkpoint that was counted. Fewer records
    # than rows means the record was lost, and the next run would count from one.
    try:
        board = (root / "evals" / "LEADERBOARD.md").read_text(encoding="utf-8")
    except OSError:
        board = ""
    rows = sum(1 for line in board.splitlines() if f"| {set_name} |" in line and _ROW_NOTE in line)
    if rows > len(recorded):
        raise Refused(
            f"{CHECKPOINTS} records {len(recorded)} checkpoints of {set_name} and the "
            f"leaderboard shows {rows}: repair the record from git before a checkpoint"
        )
    return recorded


def checkpoint(
    root: Path,
    set_name: str,
    *,
    code_root: Path,
    out: Callable[[str], object],
    live: bool = True,
    cache_dir: Path | None = None,
    decision: str | None = None,
    note: str | None = None,
    jobs: int = 4,
    day_cap_eur: float | None = None,
) -> int:
    """Run the pipeline on a sealed set and say what it scored, in aggregates only.

    The set is opened into a directory outside the repository, with a cache of its own,
    and both are removed when the checkpoint ends, however it ends. A run that was no
    measurement is not counted. The fourth checkpoint and every later one needs a
    decision of its own in ``docs/DECISIONS.md`` that names ``eval-heldout``.
    """
    from redflag import evaluate  # the evaluation imports the pipeline: only when it runs

    if set_name not in CHECKPOINT_SETS:
        out(f"a checkpoint runs on {' or '.join(CHECKPOINT_SETS)}")
        return 2
    try:
        done = checkpoints(root, set_name)
    except Refused as refusal:
        out(str(refusal))
        return 2
    number = len(done) + 1
    if number > LIMIT:
        used = {entry.get("decision") for entry in done}
        if not decision or decision in used or not _decided(root, decision, number):
            out(
                f"no checkpoint: {set_name} was scored {len(done)} times, and the sealed set "
                f"is scored at {LIMIT} checkpoints only (brief 7.2). One more needs a decision "
                f'of its own in docs/DECISIONS.md that names eval-heldout and "checkpoint '
                f'{number}": make eval-heldout DECISION=D-123'
            )
            return 2
    try:
        if not listing(root, set_name):
            out(f"no sealed story in {set_name}: nothing to evaluate")
            return 2
        the_key(root)
    except Refused as refusal:
        out(str(refusal))
        return 2

    # What a checkpoint left behind that was killed outright: nothing handles that.
    for stale in Path(tempfile.gettempdir()).glob(_WORKSPACE + "*"):
        shutil.rmtree(stale, ignore_errors=True)
    workspace = Path(tempfile.mkdtemp(prefix=_WORKSPACE))
    # ``finally`` does not run for a signal that nobody handles (a timeout of the shell,
    # a closed terminal): while the set is open, such a signal is an exit.
    handled = {
        number_: signal.signal(number_, _stop)
        for number_ in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT)
        if threading.current_thread() is threading.main_thread()
    }
    try:
        set_dir = opened(root, set_name, workspace)
        code = evaluate.run_set(
            set_dir,
            name=f"checkpoint-{number}",
            live=live,
            cache_dir=cache_dir or workspace / "cache",
            runs_dir=workspace / "runs",
            leaderboard=workspace / "board.md",
            note=None,
            jobs=jobs,
            salts="",
            root=code_root,
            out=lambda line: None,  # its lines name stories and files of the workspace
            day_cap_eur=ledger.DAY_CAP_EUR if day_cap_eur is None else day_cap_eur,
        )
        if code != 0:
            out(
                f"not a measurement, and not counted as a checkpoint: "
                f"{_NOT_MEASURED.get(code, f'the evaluation ended with {code}')}"
            )
            return code
        (run_dir,) = (workspace / "runs").iterdir()
        metrics = json.loads((run_dir / "metrics.json").read_text(encoding="utf-8"))
    except Refused as refusal:
        out(str(refusal))
        return 2
    finally:
        shutil.rmtree(workspace, ignore_errors=True)
        for number_, before in handled.items():
            signal.signal(number_, before)

    kept = {name: metrics[name] for name in _KEPT}
    kept.update(
        checkpoint=number,
        decision=decision if number > LIMIT else None,
        runs_not_exit_0=len(metrics["exit_codes"]),
    )
    try:
        document = json.loads((root / CHECKPOINTS).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        document = {}
    document = document if isinstance(document, dict) else {}
    document[set_name] = [*done, kept]
    (root / CHECKPOINTS).parent.mkdir(parents=True, exist_ok=True)
    atomic_write_text(root / CHECKPOINTS, json.dumps(document, indent=1) + "\n")
    words = f"{_ROW_NOTE} {number}" + (f": {note}" if note else "")
    evaluate.add_row(root / "evals" / "LEADERBOARD.md", evaluate.board_row(metrics, words))
    for line in summary(kept):
        out(line)
    return 0


def _stop(number: int, _frame: object) -> None:
    raise SystemExit(128 + number)


def _decided(root: Path, decision: str, number: int) -> bool:
    """Whether ``docs/DECISIONS.md`` has this decision and it allows this checkpoint: it
    names the sealed scorer and the checkpoint by its number. The decision that
    describes the mechanism names the scorer too, and allows nothing."""
    if not re.fullmatch(r"D-\d{3}", decision):
        return False
    try:
        text = (root / "docs" / "DECISIONS.md").read_text(encoding="utf-8")
    except OSError:
        return False
    sections = re.split(r"(?m)^## ", text)
    return any(
        re.match(rf"{decision}\b", section)
        and "eval-heldout" in section
        and re.search(rf"\bcheckpoint {number}\b", section)
        for section in sections
    )


def summary(kept: Mapping[str, Any]) -> list[str]:
    """A checkpoint in lines to print: aggregates and counts of error categories."""
    rates, spans, time, cost = kept["rates"], kept["intervals"], kept["runtime_s"], kept["cost"]

    def percent(name: str) -> str:
        value = rates[name]
        return "n/a" if value is None else f"{value:.0%}"

    span = spans["normalised"]
    lines = [
        f"sealed checkpoint {kept['checkpoint']} on {kept['set']}, {kept['date']}, commit "
        f"{kept['commit']}, scorer {kept['scorer']}, {kept['mode']}",
        f"{rates['stories']} stories, {rates['points']} of {rates['max_points']} points, "
        f"normalised {rates['normalised']:.3f}"
        + (f" ({span[0]:.3f} to {span[1]:.3f})" if span else ""),
        f"red-flag recall {percent('red_flag_recall')}, true-claim support "
        f"{percent('true_claim_support')}, false contradictions "
        f"{percent('false_contradiction')}, false support {percent('false_support')}, "
        f"abstention {percent('abstention')}, invalid quotes {rates['invalid_quotes']}",
        f"retrieval: acceptable evidence page fetched {percent('evidence_page_fetched')}, "
        f"deciding passage among the candidates {percent('deciding_passage_found')}",
        f"judged right, evidence not counted: {rates['judged_right_not_counted']} key items "
        f"({rates['points_if_counted']} points if it counted)",
        f"runtime per story: median {time['median']} s, p95 {time['p95']} s, maximum "
        f"{time['max']} s; runs that did not exit with 0: {kept['runs_not_exit_0']}",
        f"cost: charged {cost['charged_usd']:.2f} USD, {cost['per_story_usd']:.3f} USD per story",
        "loss funnel (key items that survive each stage, points lost at it):",
    ]
    lines += [
        f"  {row['stage']}: {row['items']}"
        + (f", {row['points_lost']} lost" if row["points_lost"] else "")
        for row in kept["funnel"]
    ]
    lines.append("error categories (key items, points lost):")
    lines += [
        f"  {row['category']}: {row['items']}, {row['points_lost']}" for row in kept["categories"]
    ] or ["  none"]
    return lines


# --- Command -----------------------------------------------------------------------------------

_USAGE = (
    'usage: python -m redflag.sealed claim <story_id> "<company>" | seal <story_id> | '
    "list [set] | coverage | checkpoint <set> [--decision D-123] [--record NOTE]\n"
)


def _shown(entry: Mapping[str, Any]) -> str:
    def counts(field: str) -> str:
        return ", ".join(f"{name} {count}" for name, count in (entry.get(field) or {}).items())

    blind = (
        f"  blind {entry['blind_found']} of {entry['blind_items']}"
        if entry.get("blind_found") is not None
        else ""
    )
    return (
        f"{entry['story_id']}  sealed {entry.get('sealed')}{blind}  "
        f"{entry.get('sentences')} sentences ({counts('labels')}; {counts('mechanisms')})\n"
        f"    {' '.join(entry.get('tags') or [])}\n"
        f"    {counts('item_tags')}"
    )


def main(argv: Sequence[str] | None = None, root: Path | None = None) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)
    root = root or default_root()

    def out(text: str) -> None:
        sys.stdout.write(text + "\n")

    try:
        if len(arguments) == 3 and arguments[0] == "claim":
            out("claimed" if claim(root, arguments[1], arguments[2]) else "taken")
            return 0
        if len(arguments) == 2 and arguments[0] == "seal":
            out(_shown(seal(root, arguments[1])))
            return 0
        if arguments[:1] == ["list"] and len(arguments) <= 2:
            for name in arguments[1:] or SETS:
                entries = listing(root, name)
                for entry in entries:
                    out(_shown(entry))
                out(f"{name}: {len(entries)} sealed stories")
            return 0
        if arguments == ["coverage"]:
            sys.stdout.write(coverage(root))
            return 0
        if arguments[:1] == ["checkpoint"] and len(arguments) >= 2:
            options = dict(zip(arguments[2::2], arguments[3::2], strict=False))
            if len(arguments) % 2 or set(options) - {"--decision", "--record", "--day-cap"}:
                sys.stderr.write(_USAGE)
                return 2
            try:
                # The cap of a day, where Johannes lifted it for that day (D-080).
                day_cap = float(options["--day-cap"]) if "--day-cap" in options else None
            except ValueError:
                sys.stderr.write(_USAGE)
                return 2
            return checkpoint(
                root,
                arguments[1],
                code_root=root,
                out=out,
                decision=options.get("--decision"),
                note=options.get("--record"),
                day_cap_eur=day_cap,
            )
    except Refused as refusal:
        sys.stderr.write(f"{refusal}\n")
        return 2
    sys.stderr.write(_USAGE)
    return 2


if __name__ == "__main__":
    sys.exit(main())
