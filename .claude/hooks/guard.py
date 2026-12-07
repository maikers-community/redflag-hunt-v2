#!/usr/bin/env python3
"""PreToolUse guard for Claude Code sessions in this repository (brief 9.6).

Claude Code runs this before a tool call and passes the call as JSON on stdin. Exit
code 2 blocks the call and shows stderr to Claude; exit code 0 lets it pass.

What is refused:

* reading or writing secret files such as ``.env``, and printing the environment
* any access to the sealed benchmark sets ``bench/heldout`` and ``bench/rehearsal``, and
  to the staging directory of sealed stories unless the call comes from the subagent
  that writes or verifies them (``agent_type`` of the call)
* changing the organiser's kit under ``vendor/kit`` or the brief ``docs/MASTERPLAN.md``
* force-pushing, deleting remote refs, rewriting history, bypassing the pre-push check
* ``git clean -x``, which would delete ignored files such as ``.env`` and run outputs
* removing or moving away a directory that holds the kit, a sealed set or the brief
* a ``find`` over such a directory whose results are handed to another command
* changing the repository's visibility, creating repositories that are not private
* searches that ignore ``.gitignore`` and ``.ignore``

This is a guard against accidents, not a sandbox. A shell command can hide what it does,
and a program that Claude starts can read any file. The permission rules in
``.claude/settings.json`` are a second layer; sealed material is additionally protected
at rest (see docs/DECISIONS.md).

Standard library only, and Python 3.9 syntax: it runs under whatever ``python3`` the
machine has. Tested by tests/test_guard_hook.py.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import sys

SEALED_DIRS = ("bench/heldout", "bench/rehearsal")
#: Where a sealed story is written and verified before it is sealed. The subagents that
#: do that work there; the main session and every other agent stay out.
SEALED_STAGING = ".staging/sealed"
AUTHORING_AGENTS = ("bench-author", "bench-verifier")
#: The directory above it, which also holds the unverified stories of the open sets.
STAGING = ".staging"
KIT_DIR = "vendor/kit"
BRIEF = "docs/MASTERPLAN.md"

EDIT_TOOLS = ("Edit", "Write", "NotebookEdit", "MultiEdit")
PATH_KEYS = ("file_path", "notebook_path", "path")
PATTERN_KEYS = ("pattern", "glob")

SECRET_NAMES = (".sealkey", ".netrc", "id_rsa", "id_ed25519", "id_ecdsa", "credentials.json")
SECRET_SUFFIXES = (".pem", ".p12", ".pfx")

SHELLS = ("sh", "bash", "zsh", "dash", "ksh")
WRAPPERS = (
    "sudo", "command", "builtin", "time", "nohup", "nice", "exec", "noglob", "stdbuf",
    "xargs", "env", "caffeinate", "timeout",
    "if", "then", "else", "elif", "do", "while", "until", "!",
)  # fmt: skip
FILE_MUTATORS = (
    "rm", "mv", "cp", "touch", "mkdir", "rmdir", "chmod", "chown", "chgrp", "ln", "tee",
    "truncate", "dd", "rsync", "patch", "install", "unzip", "tar", "shred", "ditto",
)  # fmt: skip
GIT_MUTATORS = (
    "checkout", "restore", "rm", "mv", "clean", "apply", "am", "stash", "reset", "revert",
    "cherry-pick", "merge", "rebase", "pull", "switch",
)  # fmt: skip
#: Commands that say whether a file exists without reading it.
PRESENCE_ONLY = ("ls", "test", "[", "stat")
GIT_PRESENCE = ("check-ignore", "status", "ls-files")
#: Name filters of `find` that cannot match benchmark material.
CODE_EXTENSIONS = (
    "py", "pyi", "sh", "toml", "cfg", "ini", "yml", "yaml", "lock", "html", "css", "js", "ts",
)  # fmt: skip
GIT_OPTIONS_WITH_VALUE = ("-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path")
PROSE_OPTIONS = {
    "git": ("-m", "--message"),
    "gh": ("-b", "--body", "-t", "--title", "-n", "--notes", "-m", "--message"),
}

_ASSIGNMENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
_NUMBERISH = re.compile(r"^[0-9.]+[smhd]?$")
_PIECE_SPLIT = re.compile(r"""[\s'"`;|&()<>=,:{}\[\]$@]+""")
_BRACES = re.compile(r"([^\s{}]*)\{([^{}]*)\}([^\s{}]*)")
_KIT_MENTION = re.compile(r"vendor/kit(?![\w.\-])")  # not vendor/kit.manifest.json
_PUSH_OVERRIDE = re.compile(r"REDFLAG_PUSH_UNVERIFIED\s*=")
_FEEDS_A_READER = re.compile(r"\|\s*(?:xargs|while|parallel)\b")
_GLOB = re.compile(r"[*?\[]")
_SUBSTITUTION = re.compile(r"\$\(([^()]*)\)|`([^`]*)`|[<>]\(([^()]*)\)")
_REDIRECT_TARGET = re.compile(r"""(?:>>?|>\|)\s*["']?([^\s"'<>|;&]+)""")
_SECRET_VARIABLE = re.compile(
    r"\$\{?[A-Za-z0-9_]*(?:KEY|TOKEN|SECRET|PASSWORD|PASSWD)[A-Za-z0-9_]*\}?"
)
_WHOLE_ENVIRONMENT = re.compile(
    r"os\.environ\s*[),]|dict\(\s*os\.environ|os\.environ\.(?:items|values|copy)\(|process\.env\s*[),]"
)
_SECRET_LOOKUP = re.compile(
    r"""(?:environ|getenv|process\.env)[^;\n]*["'][A-Za-z0-9_]*(?:KEY|TOKEN|SECRET|PASSWORD)[A-Za-z0-9_]*["']"""
)

PREFIX = "Blocked by the repository guard: "
SECRET = PREFIX + (
    "`{thing}` is a secret file. Keys are read by the program itself, never by Claude Code "
    "(brief 6.9 and 9.6). `make doctor` shows which keys are set."
)
ENVIRONMENT = PREFIX + (
    "this would print the environment, which may hold API keys (brief 6.9). "
    "`make doctor` shows which keys are set."
)
SEALED = PREFIX + (
    "`{thing}` is in a sealed benchmark set (invariant I7). The sealed sets are only "
    "touched through `make eval-heldout`, `make seal` and `make sealed-status`."
)
KIT = PREFIX + (
    "the organiser's kit under vendor/kit/ is never changed (invariant I4). "
    "Adapters belong in src/redflag/."
)
BRIEF_EDIT = PREFIX + (
    "docs/MASTERPLAN.md is not edited. Propose the change in docs/DECISIONS.md; Johannes decides."
)
HISTORY = PREFIX + (
    "force-pushing, deleting remote refs and rewriting history need Johannes's approval "
    "(brief 9.6 and 9.8)."
)
IGNORED_SWEEP = PREFIX + (
    "`git clean -x` deletes ignored files, which here means the keys in .env, run outputs "
    "and caches. Deleting data needs Johannes's approval (brief 9.8)."
)
PRE_PUSH = PREFIX + (
    "the pre-push check that the remote is private must not be bypassed (invariant I6)."
)
VISIBILITY = PREFIX + (
    "the repository's visibility and existence, repositories that are not created with "
    "--private, and gists are Johannes's to decide: nothing may become public (invariant I6)."
)
SEARCH = PREFIX + (
    "this search ignores .gitignore and .ignore and could read secret or sealed files. "
    "Use the Grep tool, or `rg` without --no-ignore and -u."
)
UNREADABLE = PREFIX + "the guard could not read this tool call, so it is refused."


def decide(payload: object, project_dir: str) -> str | None:
    """The reason for refusing this tool call, or None to let it pass."""
    if not isinstance(payload, dict):
        return UNREADABLE
    tool = payload.get("tool_name")
    tool_input = payload.get("tool_input")
    if not isinstance(tool, str) or not isinstance(tool_input, dict):
        return UNREADABLE
    cwd = payload.get("cwd")
    if not isinstance(cwd, str) or not cwd:
        cwd = project_dir
    authoring = payload.get("agent_type") in AUTHORING_AGENTS
    project = _Project(project_dir, () if authoring else (SEALED_STAGING,))

    if tool == "Bash":
        command = tool_input.get("command")
        return _check_command(command, cwd, project, 0) if isinstance(command, str) else UNREADABLE

    writing = tool in EDIT_TOOLS
    for key in PATH_KEYS:
        value = tool_input.get(key)
        if isinstance(value, str) and value:
            reason = project.path_violation(value, cwd, writing)
            if reason:
                return reason
    if tool in ("Glob", "Grep"):
        base = tool_input.get("path")
        base = os.path.join(cwd, base) if isinstance(base, str) and base else cwd
        for key in PATTERN_KEYS if tool == "Glob" else ("glob",):
            value = tool_input.get(key)
            if isinstance(value, str) and value:
                reason = project.pattern_violation(value, base)
                if reason:
                    return reason
    return None


class _Project:
    """Where the protected places are, with and without symlinks followed, lower-cased."""

    def __init__(self, project_dir: str, more_sealed: tuple[str, ...] = ()) -> None:
        self.roots = _variants(project_dir, "/")
        self.sealed_dirs = SEALED_DIRS + more_sealed

    def _inside(self, candidates: set[str], relative: str) -> bool:
        for root in self.roots:
            target = root + "/" + relative
            for candidate in candidates:
                if candidate == target or candidate.startswith(target + "/"):
                    return True
        return False

    def in_sealed(self, path: str, cwd: str) -> bool:
        candidates = _variants(path, cwd)
        return any(self._inside(candidates, directory) for directory in self.sealed_dirs)

    def in_kit(self, path: str, cwd: str) -> bool:
        return self._inside(_variants(path, cwd), KIT_DIR)

    def holds(self, path: str, cwd: str, relative: str) -> bool:
        """Whether ``path`` is a directory above ``<project>/<relative>``."""
        candidates = _variants(path, cwd)
        return any(
            (root + "/" + relative).startswith(candidate.rstrip("/") + "/")
            for root in self.roots
            for candidate in candidates
        )

    def is_bench_dir(self, path: str, cwd: str) -> bool:
        """Whether ``path`` is the directory that holds the benchmark sets."""
        return any(v == root + "/bench" for v in _variants(path, cwd) for root in self.roots)

    def is_exactly(self, path: str, cwd: str, relative: str) -> bool:
        return any(v == root + "/" + relative for v in _variants(path, cwd) for root in self.roots)

    def at_or_under(self, path: str, cwd: str, relative: str) -> bool:
        return self._inside(_variants(path, cwd), relative)

    def is_brief(self, path: str, cwd: str) -> bool:
        return self._inside(_variants(path, cwd), BRIEF.lower())

    def path_violation(self, path: str, cwd: str, writing: bool) -> str | None:
        candidates = _variants(path, cwd)
        if any(_is_secret_name(candidate) for candidate in candidates):
            return SECRET.format(thing=path)
        if self.in_sealed(path, cwd):
            return SEALED.format(thing=path)
        if writing and self.in_kit(path, cwd):
            return KIT
        if writing and self.is_brief(path, cwd):
            return BRIEF_EDIT
        return None

    def pattern_violation(self, pattern: str, base: str) -> str | None:
        """A glob that names a secret file or reaches into a sealed set."""
        if _is_secret_name(pattern):
            return SECRET.format(thing=pattern)
        lowered = _normalise(pattern)
        if any(directory in lowered for directory in self.sealed_dirs):
            return SEALED.format(thing=pattern)
        if any(part in ("heldout", "rehearsal") for part in lowered.split("/")):
            return SEALED.format(thing=pattern)
        literal = re.split(r"[*?\[{]", pattern, maxsplit=1)[0]
        if literal and self.in_sealed(literal, base):
            return SEALED.format(thing=pattern)
        return None


def _variants(path: str, cwd: str) -> set[str]:
    """``path`` made absolute, as written and with symlinks followed, lower-cased."""
    try:
        joined = os.path.normpath(os.path.join(cwd, os.path.expanduser(path)))
        variants = {joined.lower(), os.path.realpath(joined).lower()}
    except (OSError, ValueError):
        return set()
    return variants


def _normalise(text: str) -> str:
    return re.sub(r"/+", "/", text.replace("\\", "/").replace("/./", "/")).lower()


def _is_secret_name(path: str) -> bool:
    base = path.rstrip("/").rsplit("/", 1)[-1].lower()
    if base.startswith(".env"):
        return base != ".env.example"
    return base in SECRET_NAMES or base.endswith(SECRET_SUFFIXES)


# --- Shell commands ------------------------------------------------------------------------


def _check_command(
    command: str, cwd: str, project: _Project, depth: int, consumed: bool = False
) -> str | None:
    """``consumed`` says that what this command prints becomes input of another command."""
    if depth > 4:
        return None
    # Commands inside $(...), backticks and <(...) are commands too, and what they print
    # becomes the arguments of the command around them.
    for match in _SUBSTITUTION.finditer(command):
        inner = match.group(1) or match.group(2) or match.group(3) or ""
        reason = _check_command(inner, cwd, project, depth + 1, consumed=True)
        if reason:
            return reason
    consumed = consumed or bool(_FEEDS_A_READER.search(command))
    in_kit = project.in_kit(".", cwd)
    for segment in _split_segments(command):
        tokens = _tokens(segment)
        words = _strip_wrappers(tokens)
        name = os.path.basename(words[0]) if words else ""
        checked = _without_prose(name, words, tokens)

        reason = _nested_shell_violation(name, words, cwd, project, depth)
        if reason is None and _PUSH_OVERRIDE.search(" ".join(checked)):
            reason = PRE_PUSH  # the override of the pre-push check is Johannes's to use
        if reason is None:
            reason = _environment_violation(name, words, segment)
        if reason is None:
            reason = _path_rules(name, words, checked, segment, cwd, project, in_kit)
        if reason is None:
            reason = _removal_violation(name, words, cwd, project)
        if reason is None:
            reason = _find_violation(name, words, cwd, project, consumed)
        if reason is None:
            reason = _git_violation(name, words)
        if reason is None:
            reason = _gh_violation(name, words)
        if reason is None:
            reason = _search_violation(name, words)
        if reason:
            return reason

        if name == "cd" and len(words) > 1:
            cwd = os.path.normpath(os.path.join(cwd, os.path.expanduser(words[1])))
            in_kit = project.in_kit(".", cwd)
    return None


def _split_segments(command: str) -> list[str]:
    """Split at shell operators that are outside quotes: ; newline | || & && |&"""
    segments: list[str] = []
    current: list[str] = []
    quote: str | None = None
    index = 0
    length = len(command)
    while index < length:
        char = command[index]
        if quote:
            current.append(char)
            if char == "\\" and quote == '"' and index + 1 < length:
                current.append(command[index + 1])
                index += 1
            elif char == quote:
                quote = None
        elif char in "'\"":
            quote = char
            current.append(char)
        elif char == "\\" and index + 1 < length:
            current.append(char)
            current.append(command[index + 1])
            index += 1
        elif char in ";\n|&":
            follows = command[index + 1] if index + 1 < length else ""
            redirect = current and current[-1] == ">" and char in "&|"
            if redirect or (char == "&" and follows == ">"):
                current.append(char)  # part of a redirection such as 2>&1, &> or >|
            else:
                segments.append("".join(current))
                current = []
                while index + 1 < length and command[index + 1] in ";\n|&":
                    index += 1
        else:
            current.append(char)
        index += 1
    segments.append("".join(current))
    return [segment for segment in (part.strip(" \t(){}") for part in segments) if segment]


def _tokens(segment: str) -> list[str]:
    try:
        return shlex.split(segment, posix=True)
    except ValueError:
        return segment.split()


def _strip_wrappers(tokens: list[str]) -> list[str]:
    """Drop leading assignments and wrapper commands to find the command that runs."""
    index = 0
    while index < len(tokens):
        token = tokens[index]
        if _ASSIGNMENT.match(token):
            index += 1
            continue
        base = os.path.basename(token)
        if base not in WRAPPERS:
            break
        index += 1
        while index < len(tokens) and (
            (tokens[index].startswith("-") and base not in ("if", "then", "do", "!"))
            or (base == "env" and _ASSIGNMENT.match(tokens[index]))
            or (base in ("timeout", "nice") and _NUMBERISH.match(tokens[index]))
        ):
            index += 1
        if base == "env" and index >= len(tokens):
            return ["env"]
    return tokens[index:]


def _nested_shell_violation(
    name: str, words: list[str], cwd: str, project: _Project, depth: int
) -> str | None:
    if name in SHELLS:
        for position, word in enumerate(words[1:], start=1):
            if re.match(r"^-[a-z]*c$", word) and position + 1 < len(words):
                return _check_command(words[position + 1], cwd, project, depth + 1)
    if name == "eval" and len(words) > 1:
        return _check_command(" ".join(words[1:]), cwd, project, depth + 1)
    return None


def _environment_violation(name: str, words: list[str], segment: str) -> str | None:
    arguments = words[1:]
    only_flags = all(argument.startswith("-") for argument in arguments)
    names_a_secret = bool(_SECRET_VARIABLE.search(segment))
    if name == "printenv" or (name in ("env", "set") and not arguments):
        return ENVIRONMENT
    if name in ("export", "declare", "typeset") and only_flags:
        return ENVIRONMENT
    if name in ("echo", "printf") and names_a_secret:
        return ENVIRONMENT
    # A verbose curl prints the request headers, and with them the key.
    verbose = any(a in ("-v", "--verbose") or a.startswith("--trace") for a in arguments)
    if name == "curl" and names_a_secret and verbose:
        return ENVIRONMENT
    if _WHOLE_ENVIRONMENT.search(segment):
        return ENVIRONMENT
    if "print" in segment and _SECRET_LOOKUP.search(segment):
        return ENVIRONMENT
    return None


def _without_prose(name: str, words: list[str], tokens: list[str]) -> list[str]:
    """The tokens that can name files. Commit messages and printed text are left out."""
    prefix = tokens[: max(0, len(tokens) - len(words))]  # assignments and wrappers
    if name in ("echo", "printf"):
        kept = []
        for position, word in enumerate(words):
            if word.startswith(">") or (position and words[position - 1] in (">", ">>", ">|")):
                kept.append(word)
        return prefix + kept
    options = PROSE_OPTIONS.get(name)
    if not options:
        return tokens
    kept = []
    skip = False
    for word in words:
        if skip:
            skip = False
        elif word in options or (name == "git" and re.match(r"^-[a-zA-Z]*m$", word)):
            skip = True
        elif not any(
            word.startswith(option + "=") for option in options if option.startswith("--")
        ):
            kept.append(word)
    return prefix + kept


def _path_rules(
    name: str,
    words: list[str],
    checked: list[str],
    segment: str,
    cwd: str,
    project: _Project,
    in_kit: bool,
) -> str | None:
    text = " ".join(checked)
    # `bench/{dev,heldout}/x` names two paths: check each of them as well.
    for match in _BRACES.finditer(text):
        head, alternatives, tail = match.groups()
        text += " " + " ".join(head + part + tail for part in alternatives.split(","))
    pieces = [piece for piece in _PIECE_SPLIT.split(text) if piece]
    is_git = name in ("git", "gh")
    targets = [] if is_git else _REDIRECT_TARGET.findall(segment)

    # Asking whether a file exists does not read it: `ls -l .env`, `test -f .env`.
    presence_only = name in PRESENCE_ONLY or (
        name == "git" and _git_subcommand(words)[0] in GIT_PRESENCE
    )
    for piece in targets if presence_only else pieces:
        if _is_secret_name(piece):
            return SECRET.format(thing=piece)

    lowered = _normalise(text)
    for directory in project.sealed_dirs:
        if directory in lowered:
            return SEALED.format(thing=directory)
    for word in text.split():
        word = word.strip("'\"")
        if project.in_sealed(word, cwd):
            return SEALED.format(thing=word)
        # A wildcard directly below bench/ would take in the sealed sets: name the set.
        wildcard = _GLOB.search(word)
        if wildcard and project.is_bench_dir(
            word[: wildcard.start()].rpartition("/")[0] or ".", cwd
        ):
            return SEALED.format(thing=word)
        # The same below the staging directory, whose sealed part is plain text: a
        # wildcard there is fine once the path has named the open part.
        if SEALED_STAGING in project.sealed_dirs:
            literal = word[: wildcard.start()] if wildcard else word
            reaches = project.at_or_under(literal.rpartition("/")[0] or ".", cwd, STAGING)
            in_open = project.at_or_under(literal, cwd, STAGING + "/open")
            if wildcard and reaches and not in_open:
                return SEALED.format(thing=word)
            if (
                not wildcard
                and project.is_exactly(word, cwd, STAGING)
                and name not in PRESENCE_ONLY
                and name != "mkdir"
            ):
                return SEALED.format(thing=word)
    for piece in pieces:
        if project.in_sealed(piece, cwd):
            return SEALED.format(thing=piece)

    mutating = _mutates(name, words)
    touches_kit = (
        in_kit or bool(_KIT_MENTION.search(lowered)) or any(project.in_kit(p, cwd) for p in pieces)
    )
    if touches_kit and (mutating or any(project.in_kit(target, cwd) for target in targets)):
        return KIT
    touches_brief = BRIEF.lower() in lowered or any(project.is_brief(p, cwd) for p in pieces)
    if touches_brief and (mutating or any(project.is_brief(target, cwd) for target in targets)):
        return BRIEF_EDIT
    return None


def _mutates(name: str, words: list[str]) -> bool:
    """Whether the command changes the files it names (and does not merely read them)."""
    arguments = words[1:]
    if name == "tar":  # listing and creating an archive read; extracting writes
        return any(
            a in ("--extract", "--get") or re.match(r"^-?[A-Za-z]*x[A-Za-z]*$", a)
            for a in arguments[:1] + [a for a in arguments[1:] if a.startswith("-")]
        )
    if name == "unzip":
        return not any(a in ("-l", "-t", "-Z", "-p", "-v") for a in arguments)
    if name in FILE_MUTATORS:
        return True
    if name == "git":
        return _git_subcommand(words)[0] in GIT_MUTATORS
    if name in ("sed", "gsed"):
        return any(a.startswith("-i") or a.startswith("--in-place") for a in arguments)
    if name == "perl":
        return any(re.match(r"^-[A-Za-z0-9]*i", a) for a in arguments)
    if name in ("awk", "gawk"):
        return "inplace" in " ".join(arguments)
    if name == "find":
        if "-delete" in arguments:
            return True
        for position, argument in enumerate(arguments):
            if argument in ("-exec", "-execdir", "-ok", "-okdir"):
                run = arguments[position + 1 :]
                if run and _mutates(os.path.basename(run[0]), run):
                    return True
    return False


def _removal_violation(name: str, words: list[str], cwd: str, project: _Project) -> str | None:
    """Removing or moving away a directory that holds the kit, a sealed set or the brief."""
    arguments = [word for word in words[1:] if not word.startswith("-")]
    if name == "mv":
        removed = arguments[:-1]  # the last argument is where things go
    elif name in ("rm", "rmdir", "shred"):
        removed = arguments
    elif name == "find" and "-delete" in words:
        removed = _find_roots(words)
    elif name == "git":
        subcommand, rest = _git_subcommand(words)
        paths = [word for word in rest if not word.startswith("-")]
        dry_run = any(a == "--dry-run" or re.match(r"^-[A-Za-z]*n[A-Za-z]*$", a) for a in rest)
        if subcommand == "mv":
            removed = paths[:-1]
        elif subcommand == "rm":
            removed = paths
        elif subcommand == "clean" and any(re.match(r"^-[A-Za-z]*[xX][A-Za-z]*$", a) for a in rest):
            return IGNORED_SWEEP
        elif subcommand == "clean" and not dry_run:
            removed = paths or ["."]  # without a path it sweeps the whole repository
        else:
            return None
    else:
        return None
    for path in removed:
        if project.holds(path, cwd, KIT_DIR):
            return KIT
        if any(project.holds(path, cwd, directory) for directory in project.sealed_dirs):
            return SEALED.format(thing=path)
        # The staging directory holds the unverified work of every author: nobody
        # removes it or its open part as a whole, the authoring subagents included.
        if project.is_exactly(path, cwd, STAGING) or project.is_exactly(
            path, cwd, STAGING + "/open"
        ):
            return SEALED.format(thing=path)
        if project.holds(path, cwd, BRIEF.lower()):
            return BRIEF_EDIT
    return None


def _find_roots(words: list[str]) -> list[str]:
    """Where a ``find`` command searches: its arguments before the first expression."""
    roots = []
    for word in words[1:]:
        if word.startswith("-") or word in ("(", "!", "\\(", "\\!"):
            break
        roots.append(word)
    return roots or ["."]


def _find_violation(
    name: str, words: list[str], cwd: str, project: _Project, consumed: bool
) -> str | None:
    """A ``find`` over a directory that holds the sealed sets, with its results being read.

    Listing names is harmless. Handing the files to another command (``-exec``,
    ``xargs``, ``$(find ...)``) reads them, unless the name filter admits only code.
    """
    if name != "find":
        return None
    roots = _find_roots(words)
    if not any(
        project.holds(root, cwd, directory) for root in roots for directory in project.sealed_dirs
    ):
        return None
    if not consumed and not any(word in ("-exec", "-execdir", "-ok", "-okdir") for word in words):
        return None
    patterns = [
        words[position + 1]
        for position, word in enumerate(words[:-1])
        if word in ("-name", "-iname")
    ]
    only_code = bool(patterns) and all(
        "." in pattern and pattern.rsplit(".", 1)[-1].lower() in CODE_EXTENSIONS
        for pattern in patterns
    )
    return None if only_code else SEALED.format(thing=" ".join(roots))


def _git_subcommand(words: list[str]) -> tuple[str, list[str]]:
    """The git subcommand and its arguments, past global options such as ``-C dir``."""
    index = 1
    while index < len(words):
        word = words[index]
        if word in GIT_OPTIONS_WITH_VALUE:
            index += 2
        elif word.startswith("-"):
            index += 1
        else:
            return word, words[index + 1 :]
    return "", []


def _git_violation(name: str, words: list[str]) -> str | None:
    if name != "git":
        return None
    subcommand, arguments = _git_subcommand(words)
    hooks_overridden = any("hookspath" in word.lower() for word in words)
    if subcommand == "push":
        if "--no-verify" in arguments or hooks_overridden:
            return PRE_PUSH
        for argument in arguments:
            if (
                argument in ("--force", "--mirror", "--delete", "--prune", "--force-if-includes")
                or argument.startswith("--force-with-lease")
                or re.match(r"^-[A-Za-z]*[fd][A-Za-z]*$", argument)
                or (len(argument) > 1 and argument[0] in "+:")
            ):
                return HISTORY
    if subcommand == "config" and hooks_overridden:
        # Reading the setting is fine. Removing it, or pointing it anywhere but at the
        # repository's own hooks, switches the pre-push check off.
        unset = any(a.startswith("--unset") or a == "--remove-section" for a in arguments)
        positional = [a for a in arguments if not a.startswith("-")]
        if unset or (len(positional) >= 2 and positional[1] != ".githooks"):
            return PRE_PUSH
    if subcommand in ("filter-branch", "filter-repo"):
        return HISTORY
    if subcommand == "reflog" and "expire" in arguments:
        return HISTORY
    if subcommand == "update-ref" and "-d" in arguments:
        return HISTORY
    if subcommand == "grep" and ("--no-index" in arguments or "--untracked" in arguments):
        return SEARCH
    return None


def _gh_violation(name: str, words: list[str]) -> str | None:
    if name != "gh" or len(words) < 2:
        return None
    area = words[1]
    action = words[2] if len(words) > 2 else ""
    arguments = words[3:]
    if area == "repo":
        if action == "edit" and any(a.startswith("--visibility") for a in arguments):
            return VISIBILITY
        if action in ("delete", "fork", "rename", "archive", "unarchive", "transfer"):
            return VISIBILITY
        if action == "create" and (
            "--private" not in arguments or "--public" in arguments or "--internal" in arguments
        ):
            return VISIBILITY
    if area == "gist" and action in ("create", "edit"):
        return VISIBILITY
    if area == "api" and any(
        fragment in word for word in words[2:] for fragment in ("visibility=", "private=")
    ):
        return VISIBILITY
    return None


def _search_violation(name: str, words: list[str]) -> str | None:
    arguments = words[1:]
    if name in ("grep", "egrep", "fgrep"):
        for argument in arguments:
            long_option = argument.startswith("--") and "recursive" in argument
            if long_option or re.match(r"^-[A-Za-z]*[rR][A-Za-z]*$", argument):
                return SEARCH
    if name == "rg":
        for argument in arguments:
            if (
                argument.startswith("--no-ignore")
                or argument == "--unrestricted"
                or re.match(r"^-[A-Za-z]*u[A-Za-z]*$", argument)
            ):
                return SEARCH
    return None


def main() -> int:
    try:
        payload = json.loads(sys.stdin.read())
        project_dir = os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()
        reason = decide(payload, project_dir)
    except Exception as error:  # noqa: BLE001 - a guard that cannot decide refuses
        reason = UNREADABLE + " (" + type(error).__name__ + ")"
    if reason:
        sys.stderr.write(reason + "\n")
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
