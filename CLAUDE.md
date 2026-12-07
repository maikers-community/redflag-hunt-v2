# Red Flag Hunt: working notes for Claude Code

Talk to Johannes in German. Everything in the repository is in English.
The brief is `docs/MASTERPLAN.md`; never edit it. Authority: the kit in `vendor/kit/`,
then `docs/challenge/`, then the brief, then your own judgement. Follow the higher
source and record the deviation in `docs/DECISIONS.md`.

## Sessions

- Start with the `session-start` skill, end with the `session-end` skill.
- When the kit appears in `vendor/kit/`: the `kit-intake` skill comes first.
- One milestone per session. Exit criteria met early: continue with that milestone's
  depth backlog, not with the next milestone.
- State lives in files: `docs/STATE.md`, `docs/JOURNAL.md`, `backlog/features.json`,
  `docs/DECISIONS.md`, `docs/QUESTIONS.md`, `docs/ASSUMPTIONS.md`,
  `docs/EXPERIMENTS.md`, `evals/LEADERBOARD.md`.

## Commands

- `make setup`, `make check` (lint, types, tests; under 90 s), `make test-all` (and the slow suite, as CI), `make smoke`, `make doctor`
- `./run <story_path>`, `make run STORY=...`, `make validate OUT=out/<story>`,
  `make inspect OUT=out/<story>`, `make audit OUT=out` (quotes and sources of runs), `make spend`, `make report RUN=out/<story>`, `make rehearse PRACTICE=<story> [SEALED=rehearsal-0n]` (a real run from a fresh clone)
- `scripts/fetch_text.py <url>` (a page as a run sees it), `scripts/hosts.py <runs>` (sites read and cited), `scripts/verify_key.py [--bench]
  <story> <key>`, `REDFLAG_RECORD_DIR=<dir> ./run <story>` (a run, written down for playback)
- `uv run --frozen python scripts/check_backlog.py [--open D1 | --hash F-021]`
- `make eval-dev [NAME=x] [LIVE=1] [RESEARCH=1] [PASSES=n] [ROUNDS=2] [FIXED_QUERY=1] [NO_ESTIMATES=1] [SECOND=1] [JUDGED=5] [EFFORT=reader=medium] [INJECT=hostile|neutral] [SALTS=stage=word] [DAY_CAP=eur] [RECORD="note"]`
  (`bench/dev` from the replay cache), `make eval-compare A=<run> B=<run>`, `make funnel RUN=<run>` (where the points are lost), `make demo` (a page to check a company by its name), `make bench-status`, `scripts/calibrate.py <run>`

## Invariants (brief, section 5)

- I1 No quote leaves the system unless code confirmed it against the fetched page text.
- I2 `./run` always exits 0 before the deadline with a schema-valid output.
- I3 No fact from any story or key in code, prompts or configuration.
- I4 Files under `vendor/kit/` are never edited.
- I5 Only admissible sources are cited.
- I6 No secrets in git; no story, output or benchmark material in any public place.
- I7 The sealed sets `bench/heldout/` and `bench/rehearsal/` are never read.
- I8 No test or backlog entry is deleted or relaxed to make a run pass.
- I9 After the freeze only keys change: providers are chosen from the keys present.

## Working rules

- Test first. A feature passes only after its acceptance checks ran in this session;
  its evidence is the command and the relevant output lines.
- A change in behaviour is an experiment: measure it on dev, record it.
- Questions go to `docs/QUESTIONS.md` with a default assumption; continue on the default.
- Ask Johannes first: spend beyond 25 EUR a day or 300 EUR in total, a new paid service,
  a dependency with a non-permissive licence, deleting data or rewriting history,
  anything that becomes public, any change to an invariant or to the brief.
- Generated prose calls the company "Target". Quotes and URLs stay verbatim.
- Report shortfalls as plainly as successes, with numbers and commands.

## Gotchas

- A guard hook refuses shell text that names `.env`, a sealed set, `grep -r`, `env` or
  `printenv`, also inside a heredoc. Use the Grep tool or `rg`, `make doctor` for keys,
  and the Write tool for files that mention those names.
- `.env` is created by `make setup`. Johannes fills it in. You never read it. To ask
  whether it exists: `test -f .env`. `ls -l .env` is refused by the `Read(.env)` rule.
- Tool-call text turns `\uXXXX` into the character itself. In Python sources write
  `\N{EN DASH}` and the like, so that the file stays ASCII.
- `./run` uses `.venv`; without it only the standard-library path works (placeholders).
  The package is not installed: `python -m redflag...` needs `PYTHONPATH=src:.`.
- Tests: warnings are errors, 90% coverage of `src/redflag` and `kit_shim`; four processes with each file in one, on
  fewer than eight processors one process (D-067; `make test WORKERS=0`). The Stop hook runs `make check` when a turn ends and sends you back while it fails.
- `make check | tail && git commit` commits after a failed check: a pipe reports the exit
  code of `tail`. Run `make check` on its own, or capture `$?` before using the output.
- A test that fails once and then passes is a finding, not noise (journal, 2026-11-25).
- Tests are offline: `REDFLAG_OFFLINE=1` is set for every test, and a connection or name
  lookup beyond this machine fails the test. For a pipeline run use `REDFLAG_REPLAY_DIR`.
  `make doctor` says "not ready" while one of these or `REDFLAG_FAULTS` is set.
- A test must be able to fail for the reason in its name: break the code it is about and
  see it fail (D-047). Do that with `PYTHONDONTWRITEBYTECODE=1`, or a stale `.pyc` stays (D-054).
- A test of a real HTTP exchange needs a server that answers `Connection: close` (D-039).
- Test placeholders for keys must not look like keys (`sk-...`): the secret scan flags them.
  A key that arrives in the chat is never repeated and never written to a file (D-049).
- A subagent's report can be wrong about what it wrote. Check the files (D-045).
- A sleeping machine or a bad network gives a live run that looks measured and is not: check a run's calls for failures before reading its points (journal, 2026-12-03). The replay cache finds answers by what was asked: after a change to a prompt or a stage, run `make eval-dev LIVE=1` once. A run of an evaluation takes no `REDFLAG_*` setting from the shell: an experiment is an option of `make eval-dev` (D-074).
- A story or key that changes has to be verified again and recorded (`bench/AUTHORING.md`, 7).
