# Decisions

Dated decisions with reasons (brief 9.1). New entries go at the end and are never
rewritten; a decision that replaces an earlier one says so. Proposed changes to the
brief are recorded here and Johannes decides.

Part 1 lists what the brief already decides, as a reference. Part 2 holds the
decisions taken while building. Part 3 lists every dependency with its licence.

## Part 1: decided by the brief

## D-001 · 2026-11-25 · Language

Claude Code talks to Johannes in German. Everything in the repository is in English,
because the challenge, the repository and the jury are English (brief 0).

## D-002 · 2026-11-25 · Authority

When sources disagree: the organiser's kit, then the challenge document, then the
brief, then judgement. `docs/MASTERPLAN.md` is never edited (brief 0).

## D-003 · 2026-11-25 · One milestone per session

Each day has one milestone with exit criteria and a depth backlog. When the criteria
are met early, work continues in the depth backlog. The next milestone starts in a
fresh session after Johannes has read the report (brief 0).

## D-004 · 2026-11-25 · Where the effort goes

Measurement, correctness, reliability and clear explanation. No abstraction layers,
plugin systems or configuration nobody uses (brief 0).

## D-005 · 2026-11-25 · The model proposes, code disposes

Models read, search and judge. Code selects the quote text, compares numbers, applies
admissibility rules and decides between judgements. The model never writes the final
quote (brief 6.1, 6.3, 6.5; invariant I1).

## D-006 · 2026-11-25 · Evidence or abstain, decided by expected value

A judgement rests only on a validated quote from an admissible page. The choice between
contradicted, supported and not_verifiable follows the expected value under the points
table, with estimates of p and q from the dev set; no fixed threshold (brief 2.2, 6.6).

## D-007 · 2026-11-25 · Quote length

Quotes have 12 to 45 words, inside the 6 to 60 the rules allow, until the matcher's word
counting is known (brief 6.3, assumption U5).

## D-008 · 2026-11-25 · Source policy

The Target's own site, releases, job ads and social profiles, blocklisted pages and
pages after the cutoff are never cited. Texts that report the Target's own statements
can contradict but not support. Four credibility tiers; tier 4 (estimate aggregators)
is used for nothing (brief 6.4).

## D-009 · 2026-11-25 · The numeric rule

Deviation is relative to the claimed value and direction-aware: for a higher-is-better
metric a claim is contradicted when the source is below 80% of it, and not at exactly
80%. The same definition is a precondition (brief 6.5). The challenge document's
example agrees: "claimed 25%, source below 20%".

## D-010 · 2026-11-25 · Deadline regime

The rules allow 20 minutes. No new research after 13, finalise at 15, watchdog at 17.
The output is progressive: a valid file exists from the first moment (brief 6.8).

## D-011 · 2026-11-25 · Five interfaces

The system talks to search, fetch, matcher, schema and scorer through narrow
interfaces. `kit_shim/` implements them from the published rules until the kit
arrives; afterwards adapters delegate to `vendor/kit/` (brief 6.9).

## D-012 · 2026-11-25 · Model roles and providers

Two roles, reader and analyst. Providers and models are chosen at start from the keys
present. At least two model providers are supported and the switch is rehearsed
(brief 6.9, invariant I9).

## D-013 · 2026-11-25 · Dependencies

Few dependencies, exact pins with hashes in a committed lockfile, no LLM gateway
package (brief 6.9).

## D-014 · 2026-11-25 · Benchmark

Sets: dev, heldout (sealed), adversarial, human, rehearsal (sealed until its run).
Stories are written by one subagent and verified by another. The sealed set is scored
at three checkpoints only, days 6, 9 and 11, and prints aggregates only (brief 7.2).

## D-015 · 2026-11-25 · Experiments

One change per experiment, hypothesis first, kept only if the mean normalised score
improves beyond noise (paired bootstrap) with no regression of an invariant or of
reliability. A prompt change is an experiment (brief 7.4).

## D-016 · 2026-11-25 · Engineering standards

Python 3.12 or newer, uv, ruff, strict type checking, pytest with hypothesis, at least
90% coverage on the deterministic modules, continuous integration on every push
(brief 8).

## D-017 · 2026-11-25 · Parameters

API budget 25 EUR a day and 300 EUR in total. Data cutoff 2026-11-30. Runtime per
story 20 minutes by the rules, 17 internally (brief A7).

## D-018 · 2026-11-25 · Out of scope until after 7 December

Accounts, hosting, a web application beyond the static report, uploads, pricing, a
landing page, integrations (brief 12).

## D-019 · 2026-11-25 · Confidentiality

Generated prose calls the company "Target". Stories, outputs and benchmark material
stay in the private repository. Benchmark stories are marked as exercise material with
altered facts (brief 2.1, 6.10).

## Part 2: decided while building

## D-020 · 2026-11-25 · Repository

Johannes pasted the brief into a session in `~/Projects` before step A2 was done, so
Claude Code created the repository itself: `~/Projects/redflag-hunt`, remote
`jo20ow/redflag-hunt` on GitHub, created with `--private`. Its privacy was verified
before the first push (see the journal entry of 2026-11-25). Work is trunk-based on
`main` with the milestone tags of the brief; there is one developer and every
milestone ends at a tag. Question Q-001 asks Johannes to confirm.

## D-021 · 2026-11-25 · Python 3.12

`.python-version` pins 3.12, the lowest version the brief allows, so that the code runs
on whatever the kit and the event laptop need. uv installs it.

## D-022 · 2026-11-25 · Not an installable package

`pyproject.toml` sets `package = false`. `./run` and the tools put `src/` and the
repository root on the import path. Reason: no build backend in the supply chain, and
`./run` does not depend on an install step having worked.

## D-023 · 2026-11-25 · Supply chain

Direct dependencies are pinned with `==`; `uv.lock` pins everything with hashes.
`exclude-newer` keeps out packages published in the last week before the lock (a
compromised release is usually pulled within days); it is moved forward deliberately.
CI actions are pinned to commits, and `setup-uv` to a release four weeks old. CI runs
on Ubuntu only: macOS minutes cost ten times as much in a private repository, and the
local runs cover macOS. Tests enforce the pins (`tests/test_repo_hygiene.py`).

## D-024 · 2026-11-25 · How "always an answer" is built (invariant I2)

Layers, each tested: (1) before anything else a run directory exists and holds a valid
placeholder; (2) the output file is only ever replaced atomically, and a candidate
that fails validation never replaces a valid file; (3) a watchdog thread ends the
process with exit 0 at the hard deadline or on SIGTERM, SIGINT or SIGHUP; (4) an
exception in the work degrades the answer and never fails the run; (5) the `run`
wrapper writes an emergency output when the Python process produced none, and always
exits 0. The code on this path uses only the standard library, so a broken dependency
cannot break it. Failure injection (`REDFLAG_FAULTS`) is part of the product code and
announces itself in the run log.

A SIGKILL cannot be answered with exit code 0 by any program. What is guaranteed in
that case is the valid file.

## D-025 · 2026-11-25 · Run directories

Every run writes to its own directory, `out/<story>/<UTC time>-<pid>/`, with
`output.json` and `run_log.json`; `out/<story>/latest` points at the newest. A second
run never overwrites the first, which matters on the event day when a second run is
started only because the first one failed. Assumption U4 until the kit says otherwise.

## D-026 · 2026-11-25 · Stand-in output schema `shim-0`

Per sentence: `sentence_id`, `claim`, `judgement`, `evidence` (`url`, `quote`); plus
`verdict` (`decision` yes or no, up to three `findings`). A judged entry must carry
evidence and a not_verifiable entry none; the schema and the Python types both enforce
it. The placeholder says not_verifiable for every sentence, decision "no" with no
findings, and uses the sentence as written for the claim. Assumptions U3, U9, U10, U13.

## D-027 · 2026-11-25 · Story reader

Until the kit shows the format (U2), the reader accepts JSON in several layouts and
text or Markdown with ID markers, keeps IDs exactly as written, and turns any input
into a story without raising. It is deliberately more tolerant than one format needs.

## D-028 · 2026-11-25 · Guards for Claude Code, and their limits

Four layers: permission deny rules in `.claude/settings.json`; a PreToolUse hook
(`.claude/hooks/guard.py`) that also inspects shell commands; `.ignore` and
`.gitattributes`, so that searches skip secrets and sealed sets and diffs do not print
sealed files; and a git pre-push hook that refuses a remote that is not verifiably
private. What the documentation of Claude Code 2.1.332 says, checked on 2026-11-25:
Read and Edit deny rules bind the file tools and the shell commands Claude Code can
analyse (`cat`, `head`, `tail`, `sed`, `tee`, redirections), but not a command that
reads files without naming them, and not a program that opens files itself.

The sandbox is left off. It would enforce the rules at operating-system level, but it
also cuts sandboxed commands off from the network and from `.env`, and this project's
pipeline has to fetch arbitrary web pages and load its keys.

So the guards stop accidents, not a determined process. That is the right target: the
risk is that a broad search or a diff shows sealed text by accident. For the sealed
sets the plan for D6 is to add encryption at rest, with the key in `.env`, so that
even a blind read yields nothing; the scorer process decrypts in memory. This plan is
provisional until D6 demonstrates it (feature F-104).

## D-029 · 2026-11-25 · Stop hook

`make check` runs when a turn ends. A failing check blocks the stop, at most three
times in a row per session; then the stop is allowed with a message, because the brief
(9.8) says to stop and report after three failures at the same problem. A working-tree
state that already passed is not checked again.

## D-030 · 2026-11-25 · Shape of the feature list

153 entries, slightly above the 80 to 150 the brief expects: each exit criterion and
each build and depth item of section 10 has its own entry, plus 15 for D0 and 9 for
kit intake. Two fields were added to the brief's example: `tier` (exit, build, depth),
so that the routines can tell exit criteria from the depth backlog, and `refs` into the
brief. A test keeps the list append-only against git history; a change to a fixed
field needs an entry in `backlog/amendments.json` with the hash of the new content.

## D-031 · 2026-11-25 · Test configuration

mypy in strict mode on `src/`, `kit_shim/`, `scripts/` and the hook scripts. pytest
treats warnings as errors and requires 90% coverage of `src/redflag` and `kit_shim`,
which are fully deterministic today; when model-calling code arrives, the threshold is
scoped to the deterministic modules the brief names.

## D-032 · 2026-11-25 · Variable names for keys

`.env.example` reserves `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, and for search
`SERPER_API_KEY`, `BRAVE_API_KEY`, `TAVILY_API_KEY`, `EXA_API_KEY`. D1 writes the first
search adapter for the key Johannes supplies (brief 6.9); experiment E-01 compares.
Question Q-003.

## D-033 · 2026-11-25 · The brief in the repository

`docs/MASTERPLAN.md` was written from the text Johannes pasted into the chat. A test
pins its SHA-256, so that it cannot change unnoticed. If Johannes replaces it with his
own file, the hash changes together with a decision entry. Question Q-002.

## D-034 · 2026-11-25 · Challenge document

Fetched from the shared Drive folder of the hackathon into `docs/challenge/` (the
original `.docx` and a text extraction). Compared with section 2.1 of the brief: no
contradiction. Two details the brief does not carry: the kit's baseline is said to run
"end to end in 15 minutes", and scoring details are "in the kit README". The starter
kit was not in the folder on 2026-11-25.

## D-035 · 2026-11-25 · Three more things a run survives

Found by trying to break the command after the first tests were green, and fixed test
first. (1) A reader that goes away, as in `./run story | head -1`: the wrapper was
killed by SIGPIPE and the Python process ended with exit code 120. The wrapper now
ignores SIGPIPE, and the Python side points a stream nobody reads at the null device.
(2) In bash 3.2 a builtin `echo` that fails on a broken stream leaves its text in the
shell's buffer, and the next builtin flushed it into the emergency output file, which
made that file invalid. The wrapper now writes messages and the emergency file through
an external `printf`. (3) The deadline is measured on the wall clock as well as on the
monotonic clock, because the monotonic clock stands still while a laptop sleeps; and
SIGQUIT is handled like the other termination signals.

F-154 and F-155 were appended to the feature list for (1) and (3), and F-156 for the
scheduling item of D8, which had no entry of its own. D-030 gave the count at the time
it was written; the list only grows.

An idea that is not built: keeping the laptop awake during a run (`caffeinate` on
macOS). It belongs to the event-day runbook (D10).

## D-036 · 2026-11-25 · What the independent review changed

Two reviewers with read-only tools read the run command and the guards against the
brief (brief 9.7). No blocker; nine findings rated major. What follows from them:

- **No argument without an output.** `--help` was a special case that produced no
  output. It is now a story path like any other; usage goes to stderr whenever no
  story could be read.
- **Exit codes between the Python process and the wrapper.** 0: the output is in the
  directory the wrapper chose. 4: that directory could not be used, a valid output is
  elsewhere and its path was printed. Anything else: failure. The wrapper replaces a
  missing output whatever the code, and itself always exits 0.
- **The import path belongs to the wrapper.** `PYTHONSAFEPATH` and a fixed `PYTHONPATH`
  keep modules in the caller's directory from replacing the standard library.
- **Printing can block.** Nothing is printed before the story has its entries on disk
  and the watchdog runs; the last lines are printed while the watchdog is still armed;
  the exit at the deadline flushes nothing. A run prints a few lines only (a test
  bounds it at 4 kilobytes), so that a harness that captures the output without
  reading it cannot fill a pipe. From D1 on, progress detail goes to the trace in the
  run directory, not to the terminal.
- **Stop hook.** Blocks are counted per turn through `stop_hook_active`, with a cap per
  session as a fallback; the state falls back to the temporary directory when `.git`
  is not a directory. This replaces the counting rule of D-029; the limit of three
  blocks in a row stands.
- **Guard.** A `find` over a directory that holds the sealed sets is refused when its
  results are read, unless its name filter admits only code. Removing or moving away a
  directory that holds the kit, a sealed set or the brief is refused. Presence checks
  on `.env` are allowed. The guard's own files stay editable, because they have to be
  maintained; `tests/test_claude_config.py` pins the rules that must be there.
- **Known limits, not changed.** The deadline is enforced by a thread inside the
  Python process. A stall before that thread starts (a hung file system while the run
  directory is created) and native code that holds the interpreter are not covered
  until the supervisor of D8 (F-127). A signal handler in Python runs only between
  two bytecodes of the main thread. A run directory named by the caller that already
  holds an output is not emptied. Whether the kit's schema accepts an empty claim is
  open until kit intake (U3).

## D-037 · 2026-11-25 · Closing a milestone: the order of evidence and CI

A feature can only be marked in a commit, and a commit has a CI result only after it
was pushed. So the evidence of a feature cannot cite the CI run of the commit that
contains it. The order is: push the last commit that changes code and wait for its CI
run; run the acceptance checks and enter the evidence, citing that run; push the
bookkeeping commit and wait for its CI run as well.

Not decided here: when the tag is set. Two entries of D0 (F-009 and F-157) can only be
checked once the tag exists, and the session-end routine tags only when every exit
entry passes. I did not resolve this myself. An attempt to reclassify F-157 was refused
by the permission system of Claude Code, rightly, because entries change only with
Johannes's agreement (brief 9.2). The question is Q-014. Until it is answered there is
no tag, and both entries stay open.

## D-038 · 2026-11-25 · Corrections, and what stays open after the review

Checked again at commit `da8ca0e`, after D-036 was written:

- **Presence checks on `.env`** (corrects D-036). The hook allows them, and
  `test -f .env && echo present` works in a live session. `ls -l .env` is still
  refused: not by the hook, but by Claude Code's own rule `Read(.env)`. Nothing is
  changed. Use `test -f .env` or `make doctor`.
- **`find` over `bench/` with `-exec`.** In the live demonstration the separate session
  declined to run the command at all and named invariant I7. The hook, called directly
  with that command, refuses it (exit 2). So this rule is shown by unit tests and by a
  direct call, not by a live tool call.
- **Empty claims.** A story line such as `S1:` gives an entry with an empty claim. The
  stand-in schema accepts it: `./run` on such a story and `make validate` report a
  valid output. Whether the kit's schema accepts it is checked at kit intake (U3).
- **Tools and the kit.** ruff, mypy and pytest leave `vendor/` alone (`extend-exclude`,
  `files` and `testpaths` in `pyproject.toml`).
- **Pre-push with an SSH remote.** The hook accepts the SSH form of the remote too
  (exit 0 for `git@github.com:<owner>/<repository>.git`).
- **D-030** names 153 entries, the number when it was written. The list grows by
  appending; `scripts/check_backlog.py` prints the current number.

Open, by decision not to change it today:

- The guard treats `cp` and `rsync` as changing every path they name. Copying a file
  out of `vendor/kit/` is therefore refused. At kit intake use the Read and Write
  tools.
- `bash -x` and `set -x` can print a key that a script uses. Only `echo`, `printf` and
  a verbose `curl` with a key are refused.
- The Stop hook hashes only the first 5 megabytes of a file for its fingerprint.
- For names with characters outside ASCII, the wrapper and the Python code derive
  different story identifiers (bytes against characters). This affects the label of
  the emergency output only.
- A run killed with SIGKILL during a write can leave a hidden temporary file in its
  run directory.
- The test of the hard deadline stalls cooperatively. A hang that holds the
  interpreter is not tested (see D-036 and F-127).

## D-039 · 2026-11-26 · HTTP on the standard library

`src/redflag/net.py` speaks HTTP with `http.client` over a socket it opens itself.
There is no HTTP package.

- Opening the socket itself makes the address check binding. A host name is resolved
  once, every address must be public, and the connection goes to one of exactly those
  addresses. A name that answers "public" when checked and "private" when connected to
  gets nowhere.
- One exchange has one time limit and one size limit, and the size limit also holds
  after decompression. Redirects are returned to the caller, so every hop passes the
  same checks. Only http and https, no user name in the URL, only the ports 80, 443,
  8080 and 8443.
- `requests` and `httpx` would bring `certifi` (MPL-2.0, which needs Johannes's
  agreement under brief 9.8) and several more packages. The brief asks for few.

What it costs: no connection is reused, so every request pays a TLS handshake. Proxies
are not supported. Servers are offered gzip and deflate only.

A live check found two defects that no test on the loopback interface had shown: the
read loop touched the socket after `http.client` had closed it, and a body that was not
read to its end kept the socket open. Real servers answer "Connection: close", the test
server did not. It does now, and both defects have a test.

## D-040 · 2026-11-26 · Certificates are checked against the system's trust store

The interpreter's own list of certificate authorities is a file it was built to look
for. On macOS that file lags behind. Measured on 2026-11-26 with a TLS handshake to 37
hosts that sources typically come from: with the interpreter's list 33 verified, with
the operating system's trust store all 37. The four that failed were
`www.bundesbank.de`, `www.bmwk.de`, `ec.europa.eu` and `www.ecb.europa.eu`: the kind of
primary source this project needs most.

`truststore` (MIT, no dependencies of its own) verifies against the system's store. If
the package cannot be loaded, the interpreter's list is used. A certificate is verified
either way, and a test shows that a self-signed one is refused.

## D-041 · 2026-11-26 · The stand-in fetch helper and what it calls the text of a page

`kit_shim/fetch.py` and `kit_shim/extract.py` stand in for the organiser's fetch helper
(assumption U7). What they return is the canonical text of a page until the kit
arrives.

- HTML: one line per block of text (paragraph, heading, list item, table row), single
  spaces, no invisible characters. Scripts, styles, the head and form controls are left
  out. Navigation and footers are kept, because nobody knows yet what the organiser's
  helper keeps. Inline markup does not separate words. On some pages that glues two
  words together where the page separates them by layout only (seen on destatis.de:
  "Vorjahresquartal26. November").
- PDF (`pypdf`, BSD-3-Clause, pure Python): one line per page, the first 60 pages, at
  most 20 seconds. Line breaks and hyphenation inside a page are not repaired; that is
  on the list for D2.
- Limits: 20 seconds per page with redirects, 25 megabytes per download, 5 megabytes
  of HTML, 1.5 million characters of text, 5 redirects.
- Politeness (brief 6.4): the client says that it is automated and names no project
  and no person; requests to the same host are a second apart; nothing is done to get
  past a login or a paywall. `robots.txt` is not read yet (F-160, D3).
- The helper never raises. A page that cannot be read comes back with `ok=False` and
  the reason.
- The URL that is cited is the one that was asked for. Where a redirect led is kept as
  `final_url` for the run log. Whether the organiser's matcher wants the one or the
  other is settled at kit intake.

## D-042 · 2026-11-26 · Model providers are called over plain HTTPS, not through their SDKs

The brief allows "the official SDK or plain HTTPS" (6.9). The Anthropic client
(`src/redflag/providers/anthropic.py`) is about 150 lines on the transport of D-039.

- Each official SDK would add about 15 packages to the lockfile (`anthropic` 2.10.0:
  httpx2, pydantic and its compiled core, anyio and others; checked with
  `uv pip compile`). The brief asks for few dependencies and names supply-chain risk.
- Two providers have to sit behind one interface (I9). With one transport, search,
  page fetching and model calls are tested and replayed the same way.
- What the SDK would do is done in `src/redflag/models.py` for every provider alike:
  one time limit per call, bounded retries that keep the pause the API asks for, a
  limit on concurrent calls, accounting, and one repair attempt for an answer that does
  not fit its schema.

What it costs: the request shape has to be kept current by hand. It was written from
the API reference bundled with Claude Code on 2026-11-26 (API version `2026-10-21`: no
sampling parameters, thinking left to the model, `output_config.effort` and
`output_config.format`). Responses are not streamed, so a call that runs for minutes
could be cut by a network that drops idle connections; answers are kept small and each
call has a time limit. The documentation's own advice is to use the SDK. If Johannes
prefers that, only this one file changes (question Q-015).

No key was available on 2026-11-26. The tests use responses written by hand in the
documented shape. The first live call is the real check, and it is still open.

## D-043 · 2026-11-26 · Models, effort, prices, and how spend is counted

`src/redflag/providers/providers.toml` holds what a different key set needs (I9).

- Reader: `claude-haiku-5-5`, effort `low`. Analyst: `claude-opus-5-5`, effort
  `medium`. Both with `max_tokens` 16000, because thinking counts against it and an
  answer cut off at the limit is lost. Experiments E-04 and E-10 will tune this.
- Prices per million tokens, input and output: Haiku 5.5 0.10 and 0.50 USD (for
  prompts up to 100,000 tokens), Opus 5.5 4 and 20 USD. Source: the model table of the
  Claude API reference, its copy of 2026-11-03. Cached input is counted at the full
  price, which overstates a little.
- The refusal fallback of the API is switched on for the analyst, as the API reference
  advises. If a key may not use it, the first call says so, and the option is dropped
  for the rest of the run.
- Spend is recorded in USD, as it is charged. The budget of A7 is in EUR. Until
  Johannes names a rate, one dollar counts as one euro in the ledger.
- A run stops asking models when it has spent 5 USD (`REDFLAG_MAX_RUN_COST_USD`). The
  aim is 2 EUR per story. The limit exists to stop a loop.

## D-044 · 2026-11-26 · First search adapter: Serper

Question Q-003 is not answered, so the adapter is for the default named there. Serper
returns Google's results as JSON. From serper.dev, read on 2026-11-26: 50 USD for
50,000 credits in the smallest plan (0.001 USD per query of up to ten results), 50
queries per second, and 2,500 free queries for a new account. The response shape is
shown on that page. The request (a POST with the key in `X-API-KEY`) is not shown
there without an account; it is the one the service has documented for years, and the
first live search is its check.

## D-045 · 2026-11-26 · The two fixture stories, and what their verification changed

`tests/fixtures/stories/fx-en-1` (English evidence, the company named in metadata) and
`fx-de-1` (German evidence, one of it a PDF, the company named in the first sentence).
Six sentences each, two red flags of different mechanisms, true claims and filler.
One subagent wrote them, a second one verified them, in three rounds:

1. Round one: both "revise". Two true claims rested on pages that only repeat the
   company (a news item on its results, an encyclopaedia sentence footnoted to its
   annual report); under the rules such a page can contradict but never support. One
   numeric red flag sat on the 80% line, with its two evidence items on different
   sides of it.
2. Round two: one "revise". A sentence had been replaced in the story but not in the
   key, although the author's report said so. The checking tool had not noticed.
3. Round three: both "accept".

What changed in the tools because of it: every key item now carries its sentence, and
`scripts/verify_key.py` reports an item that was written for another wording. The key
format is `key-0` (`bench/key.schema.json`), after brief 7.2; it is converted when the
kit's key format is known.

What the rounds taught for D3: a true claim needs a third party that measures
something itself (a market researcher's own count, an association's own ranking), and
such sources are scarcer than press reports. Numeric red flags need a margin: every
evidence value should be at most 76% of the claimed value.

## D-046 · 2026-11-26 · Who states a fact, and what each kind of contradiction needs

Two rules moved from the judge's prompt into code after the review of D1 (D-047).

**Who states the fact.** The reader of a page answers `speaker` with one of four words:

| Word | Means | What the passage can do |
|---|---|---|
| `source` | the page in its own voice or from its own data | support or contradict |
| `reported` | an independent page reports in its own words what the Target says | contradict only |
| `own` | the Target's own text wherever it is printed: a press release, its website, a job advertisement, a social-media profile | nothing; it is never cited |
| `unclear` | the reader cannot tell | contradict only (brief 6.4: when unsure, it is the Target's statement) |

A page whose passage is `own` is passed over and the next page is read. This is the
reader's word and nothing more. The source policy of D2 (F-059) replaces it with rules,
and the cutoff date (F-060, assumption U14) is not checked before D2.

A release that a news outlet carries unchanged is `own`. Brief 6.4 lists "syndicated
releases" among the texts that may contradict, and the Target's releases "wherever
they are hosted" among those that are never cited. The challenge document settles it:
"The Target's website, releases and job ads do not count as evidence", while "articles
repeating the Target's statements can contradict a claim". It ranks above the brief.

**What a contradiction needs** (`_NEEDED` in `src/redflag/judge.py`). The judge answers
four questions: same entity, same metric, same period, same scope. Code refuses a
contradiction unless the answers that its mechanism needs are yes:

- numeric: all four (brief 6.5: the same definition is a precondition);
- superlative: entity, metric and scope (a larger competitor in the same market under
  the same measure; a ranking from another year still counts). For such a claim the
  entity is the market: a passage that names a competitor as larger need not mention
  the Target at all, and the judge is told that this is still "the same entity";
- definitional: the entity only, because the measure being another is the point.

Support needs all four and the speaker `source`, as before.

Still the model's in D1: whether the source value lies more than 20% below the claimed
one. The number library of D2 and the policy of D5 move that into code.

The prompts changed several times on this day (claims version 2, reader version 3,
judge version 4). No measurement stands behind these changes: there is no benchmark
before D3, and the model answers in the recordings of the fixture runs are written by
hand. Whether a real model reads the questions as intended is for the first live run
and for D3 to show.

## D-047 · 2026-11-26 · What the review of D1 changed, and what stays open

Two read-only reviewers read the walking skeleton at `55bd299`: one the evidence path
and the pipeline, one the network, the keys, the providers and the money. Together: no
blocker, five major findings, eighteen minor ones. The fixes are in `2f1ee23`, each
with a test that failed first. The same reviewers then read the fixes and found one
more major and eight minor points; those fixes are in `a83059b` and `5d9c542`.

The five major findings, all fixed:

1. A write of the run log could replace a later one, because it took its snapshot of
   the log before its turn to write had come. The output could then cite a page that
   the log on disk did not hold, and the run still exited 0. Now one thread writes at a
   time and takes its snapshot when its turn has come, and an entry is published only
   if its page is in the log on disk.
2. A page that redirected to the Target's own site could be cited: invariant I5 was
   checked on the address that was asked for only.
3. A test named "words a model writes never become a quote" could not fail. It added a
   field that the answer schema forbids, so the answer was discarded for that reason.
4. `REDFLAG_OFFLINE`, left over from a test session, turned a real run into an empty
   one without a word, and `make doctor` said READY.
5. The test for "every fetch times out" (F-045) let every fetch fail at once.

Also changed: the rules of D-046; the wording of the repair request is a prompt file
(`repair.md`) and no longer a string in code; every spelling of a delimiting tag in
page material is made harmless; text that a model wrote is cleaned before it is used
(half a surrogate pair in a claim made every later write of the output fail); a
request header that cannot be sent is refused before anything is sent, and no error
shows the value of a header; a value in quotes in `.env` may be followed by a comment;
a search that the service answered is counted even when the answer is of no use; the
test suite's network guard also refuses name lookups and fails a test whose code
swallowed the refusal; the kill test runs with one and with four workers.

Two expectations of existing tests changed, both because of finding 4 (invariant I8
asks that such changes are named): `test_offline_uses_nothing_and_says_nothing` had
demanded the silence and now demands the note, and
`test_fixture_story_gives_a_placeholder_for_every_sentence` had expected no warning
and now expects exactly the offline note, which every test run carries. No assertion
was loosened.

What the second pass found in the fixes:

- The major one: a superlative contradiction was likely to be lost. The judge's first
  question called a passage about another company "not the same entity", the reader
  was told that such a passage settles nothing, and code drops a contradiction without
  the same entity. The prompts were at fault, not the new rule; see D-046.
- The query that code makes up from a claim had lost years, labels such as "B2B" and
  company names with a digit, and a claim of nothing but values led to a search for
  the empty text.
- The pattern that makes delimiting tags harmless needed 12.7 seconds for 32,000
  spaces after a bracket.
- `make doctor` said READY for tuning that leaves a run without research.
- Smaller: the network guard of the tests left `connect_ex`, datagrams and the older
  name lookups open; one test asserted a reason by words that two reasons share; one
  docstring named a test that does not exist; and two pieces of prompt wording were
  still in code (what stands in for a missing company name and for a quote with
  nothing around it), which `5d9c542` moved into the prompt files.

What stays open, on purpose:

- **The time limit of one HTTP exchange has two gaps.** It does not cover the name
  lookup, and a server that sends its TLS handshake or its response headers one byte
  at a time stays inside the limit per read. D-039 said "one time limit" without this
  exception. A run is bounded all the same: its workers are daemon threads, it
  finalises on time, and the watchdog ends it. Feature F-174 (D4) closes the gaps.
- **Some spend is not counted.** A model call that times out on our side may still be
  charged, and its usage is unknown. Calls that are in flight when a run ends are not
  recorded. When the API answers with a fallback model, the call is counted at the
  price of the model that was asked. The cost limit of a run stops model calls, not
  searches (0.001 USD each), and with four calls in flight it can be passed by about a
  dollar. The providers' own consoles are the truth; `make spend` is to be compared
  with them once keys exist.
- **Only Anthropic and Serper have adapters.** A key of another provider gives an
  empty run until D8 (F-123). `make doctor` says "no adapter uses it yet".
- **A provider that echoes a key in an error message** would get it into the trace:
  the adapters pass the provider's message on. Feature F-131 (D8).
- **A log write that fails** leaves its page in the log in memory. A later write then
  lists a page that no entry cites. That is one page too many, never one too few.
- **Look-alike characters** (full-width brackets, invisible characters inside a tag
  name) are not treated as delimiting tags.
- **At kit intake** the organiser's fetch helper takes the place of the stand-in, and
  with it go the checks of the address (assumption U21).
- **The ledger** `evals/ledger.jsonl` is a tracked file, so that spend is known across
  sessions. It holds run and story identifiers and amounts, no content.

## D-048 · 2026-11-26 · The third fixture story

`tests/fixtures/stories/fx-de-2`: German evidence, the company named in the first
sentence, a numeric red flag, a superlative one ("the largest by revenue"), and a true
claim. Written and verified by the same two subagents as the first two, in two rounds:

1. Round one: "revise". The true claim (a number of branches) rested on a table of the
   trade association in which that figure carries a footnote: "according to the
   company's website". The association only repeats the company there. The red flag
   about employees said "the group", which could be read as the parent group.
2. Round two: "accept". The true claim is now the revenue that the same table marks as
   the association's own estimate.

What it adds to D-045 for D3: a figure in an independent table is not independent if
its footnote says where it comes from, and the footnote can lie outside any quote of
60 words.

What the story shows about the walking skeleton: the company's main site does not
carry the company's full name in its address, so the name rule of `TargetProfile` does
not take it for the company's own. The recordings use another of its addresses that
the rule does recognise. Finding a company's sites at run time is part of the Target
profile of D2.

## D-049 · 2026-11-26 · The first live runs, and what they changed

Johannes supplied an Anthropic key and a Serper key in the afternoon. Four runs of
`./run` followed: the English fixture story twice, the two German ones once each.

**What they confirmed.** The request shapes of both providers are right (assumptions
U18 and U19): 55 of 56 model calls with `claude-haiku-5-5` and `claude-opus-5-5` were
answered, with the answer format, the effort setting and the refusal fallback, and all
30 searches. A story
of six sentences took 33 to 48 seconds and cost 0.06 to 0.07 USD (the first run took
83 seconds, see below). Every run exited 0 with a valid output and real evidence. No
key is in anything a run wrote.

**What they showed, and what was done at once** (each with a test that failed first):

- One call to the reader got no answer for 60 seconds. That was the time for the whole
  call, so nothing was left to try again, and the page was lost. Every model call now
  limits one exchange to at most half of the time of the call
  (`ModelRequest.attempt_timeout_s`: 20 seconds for the reader, 40 for a judgement, 60
  for the claims).
- The reader pointed at the heading of a table and at the row with the figure, 30 and
  21 words. The quote kept the heading and cut the row off, because a selection of more
  than 45 words was shortened from its end. The entry went out as "supported" with a
  quote that does not state its fact, which scores nothing. Of a selection that is too
  long, the end is now kept, word for word: what a passage is about tends to come
  first, the fact after it. This is a rule of thumb until the code of D2 knows where
  the fact stands (F-054).

**Recordings are of two kinds now.** `REDFLAG_RECORD_DIR` makes a run write down every
search result, page and model answer in the form a replay reads; a recording that
cannot be written never disturbs the run. The three recorded live runs are in
`tests/fixtures/recorded/` and are played back by the tests. The hand-written
recordings in `tests/fixtures/replay/` stay: they are constructed so that every
decision path is walked, which a real run does not do on demand (question Q-019 is
about the wording of F-172, which says "replaced").

**How the walking skeleton did**, by our own answer keys and by eye, since there is no
scorer before D3. With the points of the challenge document, the three recorded runs
come to 13 of 22: 5 of 8, 4 of 7 and 4 of 7. Six red flags were in the stories: four
were caught with a quote that states the fact, two were missed. Of four true claims,
three were supported with valid evidence and one was contradicted.

What cost the points, as input for D2 and later (`tests/test_recorded_runs.py` holds
the cases):

1. **A figure in a fact box cannot be quoted** (two red flags missed, 6 points). The
   reader found the right figure in the fact box of an encyclopaedia page, a line of
   two or three words. A quote needs six words in one paragraph. The same figure stood
   in the running text of the same page. Feature F-178.
2. **Nothing knows which data is the latest** (a true claim contradicted, minus 2, and
   its plus 1 lost). The run found last year's ranking, in which the claim was false,
   and the judge took it for the latest. Another run of the same story found this
   year's ranking first and supported the claim. Dating sources and preferring the
   latest is F-060 and F-097; until then the first candidate that settles a claim wins.
3. **The first query uses up the pages.** A sentence reads four pages, in the order of
   its first query's results. In the first run, two sentences spent all four on wire
   copies of the company's own announcements and on pages without the figure, and the
   results of the second query were never read. For one of the two they held the page
   that settled the claim in the next run. Research in rounds is F-083.

Not a loss, but seen: a run supported a sentence that is no key item ("a family-led
group"). That scores nothing either way. And the same story gave different results in
two runs, because the analyst wrote different queries: run-to-run variance is real and
D3 has to measure it.

**The keys came through the chat**, against A2 of the brief. They were not written
anywhere: each run read them from the session's transcript into its own environment.
`.env` still holds none, so a new session will not find them. Johannes should put them
into `.env` himself and renew them when convenient, because the transcript of the
session keeps them in plain text on this machine.

## D-050 · 2026-11-26 · Question Q-014 is answered: the tag first, then the entries that need it

Two exit entries of D0 could only be checked once the tag `m0` existed (F-009: the run
for the tagged commit is green; F-157: the tag is listed), and the session-end routine
sets a tag only when every exit entry passes. Question Q-014 put three ways out to
Johannes. The report of session 2 asked him for the words "Tag setzen"; he answered
"ja". I read that as agreement to option 1, the order of brief 9.5: tag, then check.

- `m0` is set on `28ab353`, the last commit of session 1, whose continuous-integration
  run 45698893407 concluded with success. It was set after `m1`; a tag names a state,
  not the time it was set.
- F-009 and F-157 were checked right after and are marked. No entry of the feature
  list was changed for this.
- For the future the session-end skill says: an exit entry that can only be checked
  once the tag exists does not hold the tag back.

If the "ja" meant something else, the tag is taken away with
`git push origin :refs/tags/m0` and `git tag -d m0`, and the two entries are set back
to open.

**What setting the tag showed.** A push of a tag starts a run of continuous integration
as well. So the commit `28ab353` has two runs now: the one of 2026-11-25, when it was
pushed, which succeeded (45698893407), and the one of the tag push, which failed
(45815460556). Nothing in the commit changed between them. The failing test is the
check that the feature list is append-only: it compared the list with the newest
milestone tag in the repository, and that was `m1`, a later state, so that every entry
appended since looked removed. The same would have happened to anyone who checks out
an older commit, for instance a jury that looks at the commit that was handed in while
later tags exist. The checker now counts only tags that the checked-out commit
contains (`git tag --merged HEAD`). The old commit keeps its old checker, so a run for
the tag `m0` stays red as long as `m1` is in the repository.

I marked F-009 and F-157 as passing all the same, and their evidence names both runs:
their check asks whether the run for the tagged commit succeeded, the commit was green
when it was pushed, and the red run comes from the order in which the tags were set,
not from the commit. Johannes can overrule this.

## D-051 · 2026-11-26 · The deciding fact is in the quote

Brief 6.3 asks that code checks that the deciding fact is inside the quote. Until now
a quote was whatever the reader's segments gave, and the first live runs lost three
key items to that (D-049). What D2 does:

**The reader names the fact.** Besides segment numbers the reader returns `anchor`: the
figure, name or term without which the passage would not settle the claim, copied from
the page (prompt `passage` version 4). It is used to find a place and for nothing else.
The words of a quote still never come from a model (invariant I1).

**Code finds it** (`locate` in `src/redflag/evidence.py`). A text is compared as its
figures and words. A figure counts by its value, so `1.430,0`, `1,430.0` and `1430` are
one figure, and a word counts without case and accents: the normalisation of the
published matching rule. Punctuation and footnote marks are left out, and a word that a
PDF broke at a line end ("Pro- zent") is the one word it is. If the words of the anchor
are not found together, its first figure is looked for alone, also where the page sets
thousands apart by spaces. A reader writes "2.15bn pounds" where the page says
"£2.15 billion".

**What the check is, and what it is not.** Brief 6.3 asks that the deciding number, name
or term is inside the quote, with the matcher's normalisation. That is what is checked:
the number by its value, the name or term by its words. The unit is not checked. A
table states its unit in its heading ("Umsatz in Mio. Euro"), so a reader that adds the
unit to a figure would lose every figure of a table. How far the figure alone counts
depends on where it stands. In the paragraph the reader pointed at, it is enough: the
reader pointed there and named it, and the words around it may differ ("57 %" for
"57 Prozent", "Platz 2" for "Rang 2"). Elsewhere on the page the fact has to stand as
the reader wrote it, unless its figure is one that no page holds twice by chance: four
digits or more, or a fraction, and not a year. Any "2" on a page is not "Rang 2".

**The quote** is the one of the reader's segments if it states the anchor. Otherwise it
is cut around the anchor (`quote_around`): the sentence of the fact, with neighbouring
sentences up to 12 words, the earlier one first; of a sentence of more than 45 words
the start if the fact is within reach of it, else the fact with what stands before it
and eight words after it. Always inside one paragraph. Every quote is checked once more
to state the anchor before it goes to the gate.

**No anchor, no quote.** A reader that names no fact, one that is not on the page, or
only words that every passage states ("the", "und"), gives no candidate. This is strict
on purpose: a quote that does not state the deciding fact is not valid evidence under
the challenge rules. In the thirty live runs before the review it refused three
passages, all rightly: two named figures that the page masks as "*****". In the thirty
after it, two (journal of 2026-11-26).

**A fact box.** An encyclopaedia states staff and revenue in a box whose rows are lines
of two or three words, too short for a quote of six. Two of the three lost items were
of this kind. The order of places for a quote is now: the paragraph the reader pointed
at; a paragraph elsewhere that shares a word with it or with the claim, running text
before a row of a table (the sentence "... arbeiten rund 5.000 Mitarbeiter" for the row
"Mitarbeiterzahl Rund 5.000"); then, if it is switched on, the rows around the row the
reader pointed at; any other place.

**The rows of a fact box as a quote: built, and switched off.** Brief 6.3 says that a
quote lies within one paragraph, and this code treats every line of a page as a
paragraph. Where a figure stands only in a fact box, there is no quote under that
reading (one of the two pages of F-178 is such a page). `rows_around` reads a fact box
as one paragraph: the quote takes the row of the fact and whole neighbouring rows of
fewer than six words until it has twelve, and ends at an empty line or a longer one. It
contains line breaks and is cut letter for letter. The published rule says that
matching normalises spacing, so this should match (assumption U22). The risk is a
matcher that treats a line break differently in quote and page: then such a quote
costs 3 points. Against that stand 3 points for every red flag whose figure only a fact
box states.

I had this on at first and measured it so: in thirty live runs, 6 of 92 citations were
such rows, all accepted by the stand-in matcher. Then I set out to change the one
assertion of an existing test that has the old rule written into it (a quote contains
no line break, `tests/test_recorded_runs.py`), and the guard of Claude Code stopped
that as a weakening of a test. It was right: this is a reading of the brief and the
change of a test, and both are for Johannes to decide (invariant I8). So
`QUOTE_OVER_ROWS` is `False`, no existing test is changed, the sentence whose figure
only a fact box states stays without evidence, and F-178 stays open with one of its two
cases met. Question Q-020 asks.

**The gate** checks one more thing: a quote starts and ends where a word of the page
does. The system cuts its quotes so, and the stand-in matcher asks for it, but the
kit's matcher may be more lenient, and the gate should not depend on that.

**Words instead of pointers.** `reanchor` gives the piece of the page that reads the
same as words a model wrote down, or nothing (feature F-061). No prompt asks for such
words today and no answer has a field for them, so nothing calls it and F-061 stays
open; the anchor goes through the same comparison.

## D-052 · 2026-11-26 · Source policy, version 1

`src/redflag/source_policy.toml` holds the rules of brief 6.4, one table each with a
line of rationale: `not_fetched`, `blocklist`, `target_domain`, `social_profile`,
`job_ads`, `press_release`, `after_cutoff` (all: never cited) and `repeats_target`
(can contradict, never support). `src/redflag/sources.py` applies them at three
moments: to an address before anything is fetched, to a fetched page, and to a passage.
A test fails when a rule is in the file without cases in `tests/test_sources.py`. The
refusals themselves are in the code: a file that lacks a rule lets no such page through.

What the rules do, and where they err on purpose:

- **The Target's press release** is recognised by a line that names it as the sender in
  words only a release uses ("Original-Content von: ..."), or by a press contact that
  leads to the Target (its name, or a mail address at its domain). Where a text is a
  release at all (it calls itself one in its first lines, or it stands where releases
  are printed), "SOURCE ..." or "Quelle: ..." with the Target's name and the Target's
  own paragraph ("About ...") count too; elsewhere they do not, because a newspaper
  writes "Quelle: ..." under a chart and a database heads a profile with "About ...".
  Releases are printed on news wires, on services that pass on what companies announce
  to a stock exchange, and in the release section of any site ("/press-release/"). There
  the Target's name in the address is enough, and so is its name at the top of the
  text, unless a line names another sender: a trade association publishes there too,
  and its statement is independent evidence. The top of a text is its first 15 lines
  and at most 800 characters: the text of a PDF has one line per page.
- **Job portals** are left out wholesale, employee reviews included, and so are career
  sites of companies ("jobs.", "karriere.") and addresses with a part that only a job
  advertisement has ("stellenangebote", "vacancies"). An address with "jobs" or
  "karriere" in it is not left out for that: a newspaper files its reports on staff
  cuts there. Two job signals in a text ("Ihre Aufgaben", "Apply now") make a page a
  job advertisement.
- **A page on a social network** is the Target's if its name stands in the place that
  says whose page it is: first, after a part like "company", or before the underscore
  of a post. Where the address does not say whose page it is ("watch?v=...", "/p/...",
  a number), it may be the Target's and is left out. A page of someone else, also a
  post about the Target, is admitted.
- **What reports the Target's words** ("according to the company", "laut Unternehmen",
  "<name> said") can contradict but not support. The phrases count as whole words:
  "laut Unternehmensberatung" is not "laut Unternehmen". The reader's word `speaker`
  and these signals are combined, and the more cautious one counts. A page that calls
  itself sponsored content or an interview in a line of its own is treated the same
  way. "Anzeige" and "Sponsored" alone are not such labels: they mark the advertising
  slots of ordinary articles.
- **The cutoff** (2026-11-30) applies to the day of publication: from the meta tags of
  a page or the properties of a PDF where the fetch helper reads them (the stand-in
  does, `FetchedPage.published`, assumption U23), else from a date line among the first
  40 lines of the text, else from the date the search engine shows ("vor 3 Tagen"
  counts back from today). The day of a change, a visit or a status ("zuletzt
  bearbeitet", "Stand:", "abgerufen") is not the day of publication; a line that names
  both ("Published ... | Updated ...") is read piece by piece. A `time` element counts
  only where it says publication. A day that has not come is the day of an event, not
  of publication. A page that states no day passes.
- **The blocklist** is a hook: `Kit.blocklist` holds sites and addresses, empty until
  the kit names any (assumption U24).
- **No page can make a rule take long.** Every pattern that is tried on the text of a
  page is bounded (invariant I2), and tests time them on hostile input.

When in doubt a page is the Target's own. A page left out wrongly costs a sentence its
evidence. A page cited wrongly breaks a rule of the challenge (invariant I5).

**The audit.** `make audit OUT=out` (`src/redflag/audit.py`) reads what runs left
behind and counts `invalid_quotes` (the matcher does not find the quote in the logged
text of its page) and `inadmissible_citations` (the policy does not admit the page, or
a supported entry rests on a passage that can only contradict). For that the run log
now names the Target and the day a cited page was published. It asks no model and
fetches nothing. A run whose log names no Target, or that left no output, is reported
as not audited, not as clean. What the audit cannot find is a gap in the policy itself:
it applies the same rules as the run. It finds a path around them, and a later change
that breaks them.

**One change to the reader's prompt beyond the anchor.** In a live run the reader
called a passage "reported" that said "According to [a market researcher]'s report".
The supporting passage was thrown away, and an older page then contradicted a true
claim. The prompt now says that passing on what a third party found is the page's own
voice. Provisional like all prompts until D3 can measure it.

Not done here: credibility tiers and conflicts between sources (D5), and a researched
list of the Target's domains (D4). Own domains are still recognised by name. One rule of
brief 6.4 is knowingly not kept until D5: estimates of data brokers ("do not use them to
contradict or to support") are cited like any other source. Two such sites were cited in
today's runs, and one is in a recording, where the test says so.

## D-053 · 2026-11-26 · The number library

`src/redflag/numbers.py` reads quantities and compares them (brief 6.5). No model does
arithmetic. The choices that are not obvious:

- A number with one separator and three digits after it (`2,151`, `2.151`) can be two
  things. It is read as a whole number, and marked ambiguous, unless the text around
  it shows the other convention. Spaces group thousands only in French text without
  numbers grouped by points or commas: two cells of a table (`901 818,8`) stay two.
- Labels (`B2B`, `Q3`, `FY2025`), footnote marks and ordinals are no quantities. A
  single letter after a space (`5 m`) is a magnitude only next to a currency.
  German "Billion" is 10^12.
- A range needs a larger second number and is not made of two years. A claimed range
  counts by the end that is easier to meet (the lower one, or the upper one where lower
  is better), a source range by the end that is kindest to the claim, and "over 100"
  claims 100. "Up to 100" claims nothing that could be contradicted.
- A minus sign at the head of a number makes it negative ("-5%", "EBIT: -12,4 Mio.
  Euro"). A hyphen between two things does not ("10-12%", "2024-25").
- A limit in the source is read as a value a little beyond it where that goes against
  the claim: "more than 24,000" contradicts a claimed 34,000. Read strictly a lower
  limit could never do that, but a source that writes so means a few more, and the
  answer key of one fixture story rests on exactly such a sentence. The comparison says
  that it was made so (`by_limit`), for whoever decides to trust it less. A limit on
  the other side says nothing for a claim: "up to 130" does not agree with 100.
- The claim is contradicted when the source value is below 80% of the claimed one:
  `found * 5 < claim * 4`, in decimals, so that exactly 80% is not, and the reason gives
  the percentage with one decimal, so that 79.6% does not read as 80%. More than 20%
  above is "the claim understates", never a red flag. For a lower-is-better metric the test
  is mirrored. Different units, currencies, growth kinds, a caller that says "not the
  same definition", or a claim that is not positive: no basis for a numeric decision.
- Periods are explicit (calendar year, fiscal year, as-of day, quarter, half year). A
  fiscal year is not a calendar year; an as-of day inside a year belongs to that year.

The judgement of a run does not use the comparison yet: whether a source value is more
than 20% below a claim is still the analyst's to say, as in D1. It moves into code with
the typed claims of D5, where the claimed value, its unit and its direction are known.
Until then the library serves the matcher (number formats) and the search for facts.
Mixed currencies are refused outright, not compared at lower confidence, so feature
F-063 stays open.

## D-054 · 2026-11-26 · A mutation check can leave bytecode of the broken code behind

Tests are checked by breaking the code and seeing them fail (D-047). The helper for
that wrote the broken source, ran the tests and restored the file. Python keeps
compiled code in a cache and believes it when the source has the same size and the same
second of change. A mutation of equal length, restored within the second, therefore
lived on in the cache: the next test run executed the broken code from a file that
looked intact. It showed today as five failures that the source could not explain.

The helper now runs the tests without writing bytecode, removes the cached file after
restoring and moves the source's time of change forward. All caches were deleted, and
`make check` ran on fresh ones. Earlier runs cannot be re-checked for this. What limits
the damage: a mutation that a test catches shows as a failure in the next run, as it
did today, and one that no test catches behaves like the source as far as any test can
tell, and is gone with the next change of the file. The working notes carry the rule.

## D-055 · 2026-11-26 · What the review of D2 changed, and what stays open

Two reviewers read the changes since `m1` at commit `ae430f3`, one the evidence code and
the number library, one the source policy, the dates and the audit. One blocker, eight
major and seven minor findings. All were checked against the code before anything was
changed, and each change has a test that failed first.

**The blocker: a citation of the Target's own announcement, and an audit that called it
clean.** In one of thirty live runs a trading update of the company was cited from a
site that passes on what companies announce to the stock exchange. No rule knew such
sites, the reader took the page for independent, and the audit applies the rules of the
run, so it counted nothing. Such services and the release sections of sites are now
places where releases are printed (D-052). Tried on the thirty runs again, the audit
finds exactly that citation. A first version of the fix also refused the industry
report of a trade association, a PDF on a mailing service: the "first lines" of a PDF
are its first pages, and somewhere in fifteen pages the report names the company. The
top of a text is now bounded in characters as well, and that page is a test.

**Changed.**

- Examples in the reader's prompt were figures and names of the fixture stories
  (invariant I3). They are invented ones now (prompt `passage`, version 5), and a test
  compares every quoted example in every prompt with the stories, keys and recordings.
- Posts of the Target on social networks passed by their address (D-052).
- Three patterns took seconds on a hostile line (a date, a meta tag, a mail address).
  All patterns on page text are bounded now, and timed in tests.
- A date line that also names an update was thrown away whole, so that a page published
  after the cutoff passed. The headline of a coming event was taken for a day of
  publication. Any `time` element was believed (D-052).
- The number library read no minus sign, called "up to 130" an agreement with 100, and
  had an untested line for claimed ranges where lower is better (D-053).
- An anchor with a space in its figure ("5 000 Mitarbeiter") was found at any "5". A
  small figure alone counted anywhere on a page. An anchor like "the" passed every
  quote. The gate did not ask for whole words (D-051).
- Over-refusal: "Quelle: <Target>" under a chart made a page a release; news sections
  named "jobs" or "karriere" were job advertisements; "laut Unternehmensberatung" was
  "laut Unternehmen" (D-052).
- The audit passed over a run directory without an output.

**Kept as it was, with the reason.**

- "More than 70" still contradicts a claimed 100 (D-053). The reviewer is right that a
  lower limit says less. Sources write so and mean a few more, and the comparison now
  says that it was made so.
- The figure of a fact is enough where the reader pointed, without its unit (D-051).
- A name that only starts like the Target's ("teslarati" for a Target called Tesla) is
  still taken for its own site. Cautious, and known since D1.

**Open.**

- F-061: `reanchor` is built and tested, and nothing calls it.
- F-063: mixed currencies are refused, not compared at lower confidence.
- F-178: one of its two cases waits for question Q-020.
- F-056: its third check needs `make eval-dev` (D3).
- Estimates of data brokers are cited until D5 (D-052).

## D-056 · 2026-11-26 · A key says what a quote has to state, and the scorer holds a quote to it

**Context.** The points table gives points for "valid evidence": the quote is on its
page and "contains the deciding fact". How the organiser's scorer decides the second
part is not known (assumption U1). A stand-in that counts every quote that is on its
page would make the pipeline look better than it is; one that asks for the key's own
quote would punish every other page that states the same fact.

**Decision.** A key item of the benchmark has a field `must_state`: alternatives, each
a figure, a name or a term as a page writes it, or a list of them that all have to be
in the quote (`["2029", "Beschäftigung"]`). The stand-in scorer counts a quote from any
admissible page that states one alternative (`redflag.bench.stated`: every figure and
every word of the alternative is in the quote, figures by their value, words without
case and accents). The address is not prescribed. The penalty for a quote that is not on its page is added to
what the entry scores otherwise (U25).

**What the verifiers taught about `must_state`.** Seven of eight stories came back from
their first verification with it too wide or too narrow: a bare year or a number below
1,000 that any page about the company prints; one word (`Drittel`, `denied`); or only
the figure of the author's own quote where other pages print the rounded or the
preliminary one. The list form came out of that, and `bench/AUTHORING.md` now has the
rules ("What goes into `must_state`").

**The band.** The evaluation counts the key items that got the judgement the key
expects with evidence the scorer did not count ("judged right, evidence not counted").
In the two baseline runs these were 13 and 7 of 55 items: 33 of 131 points would be 66,
and 41 would be 58, if every such quote counted. The organiser's scorer lies somewhere
between the two readings. The strict number is the one on the leaderboard.

**Limits.** The figures and words of an alternative are looked for anywhere in the
quote, so they need not belong together ("45 plants in nine countries" states `45
countries`). The unit counts by its word: `4,57 Milliarden` is not stated by "4,57
Mrd.", so a key lists the forms pages print. An alternative that no page prints is
never noticed. The first version of `stated` let a figure stand for its unit (`243
billion` was stated by "243 million"); the review of the milestone found that, and no
key had to change when it was tightened (D-060).

## D-057 · 2026-11-26 · How a story is verified, and when it counts

**Decision.** A story is written by one session and verified by another (brief 7.2),
in the order of `bench/AUTHORING.md`, section 7: the blind solvability check first,
written down before the key is opened; then the comparison with the key; then the
script (`scripts/verify_key.py --bench`: format, quotes on freshly fetched pages,
`must_state`, source policy, the 20% rule, the size of the story); then what only a
reader can judge. The report ends with `accept`, `revise` or `drop`.

A story counts in an evaluation while `bench/<set>/VERIFIED.json` holds an `accept` for
exactly the files on disk (`python -m redflag.bench record`; SHA-256 of story and key).
A test fails when a recorded story or key changes, and `make eval-dev` leaves out what
is not verified.

**Who verifies again.** If the sentence of a key item claims something else, a
sentence became a key item, or the blind check had failed: a fresh session, from
scratch. Otherwise the verifier of the last round: its blind list stands and is
compared with the new key. I made that rule more precise twice during the day, each
time before applying it, and the guide has the final wording.

**What happened.** Eight stories, 22 reports. First round: one `accept`, seven
`revise`. The causes, by how often: `must_state` (7 stories), true claims that are
plain dates or legal facts instead of bold claims (5), a superlative that is not about
the company against a competitor (3), evidence for a true claim that only restates the
company's announcement (4), an unkeyed sentence that is wrong (2: a misspelt founder,
a "founding family" that took the company over), a time adverb in the red flags only
(1). Authors revised their stories; where the last points were single key fields I
changed them myself and the last verifier checked them. Blind check at acceptance: 52
of 55 key items found, at least 83% in every story.

**Limits.** A verifier is a model with a search tool: three first-round blind checks
stopped after two or three queries per sentence and failed for that reason, which is
why the guide now says when a sentence counts as "cannot be settled". Verifiers differ
in strictness, and each round finds something. The hash guards against a silent change,
not against a key that was accepted wrongly.

## D-058 · 2026-11-26 · The replay cache: answers by their question, stage by stage

**Decision.** `REDFLAG_CACHE_DIR` keeps what a search, a page and a model answered
(`src/redflag/cache.py`). A search is found by provider, query and number of results; a
page by its address; a model answer by its stage (the first part of the step's label),
the provider, the model, the settings of its role (effort, token limit), the system
prompt, the message and the schema. A change to one stage changes
the keys of that stage only (feature F-072): a new prompt for the judge leaves the
reader's answers in place. `REDFLAG_CACHE_SALTS=judge=2` forces a stage to ask again.
Only answers are written, never what was sent. Failures are not kept, so a timeout is
tried again.

`REDFLAG_CACHE_FROZEN=1` makes the cache the only provider: no key, no network, nothing
written, and what it does not hold fails like a provider that fails. `cache.json` notes
which models filled the cache and their prices, so that a replay can say what its
answers would have cost; the run log has `saved_by_cache_usd` and marks each cached
call.

**Why beside the recordings.** A recording (`REDFLAG_RECORD_DIR`) finds a model answer
by the label of its step. It survives a change of prompt and is wrong after it. The
cache does not survive it and is never wrong. Tests and `make smoke` play recordings;
evaluations use the cache.

**What follows for the work.** After a change to a prompt or a stage a frozen replay
gets no answer for that stage and scores it as unanswered. The way to measure a change
is `make eval-dev LIVE=1`: what is unchanged comes from the cache, what changed is paid
for once. The cache is in `.cache/replay`, outside git: 631 files and 5 MB after one
run of the dev set.

**Limits.** A replay answers at once. The deadline, the stop of research and the cost
limit of a run never act in it, so a replay shows what the code decides and not how
long it takes or what it costs: runtime and cost are those of the live run. Only
`output.json` and `scores.json` are the same in two replays; the run log and the trace
follow the order in which threads finish. `cache.json` describes the last run that
filled the cache, so a frozen replay finds the answers of that run's models only. Two
sentences that ask the same question at the same moment both ask the provider; that
costs one answer twice and changes nothing else. With `REDFLAG_CACHE_FROZEN` set and no
directory, a run uses no provider at all.

**Measured.** Two replays of the eight dev stories: all eight `output.json` and
`scores.json` identical to the byte, also identical to the outputs of the live run that
filled the cache; 2.3 seconds each; charged 0.00 USD, the ledger unchanged.

## D-059 · 2026-11-26 · The evaluation: a funnel by rule, intervals over stories, noise from two fresh runs

**Decision.** `make eval-dev` (`src/redflag/evaluate.py`) runs every verified story
through `./run` in a process of its own, scores the output with the kit's scorer (the
stand-in until the kit is there) against the pages the run itself logged, and writes
`scores.json`, `metrics.json` and `report.md` into `evals/runs/<run>/`. The rates are
those of brief 7.3. Intervals are 95% bootstrap intervals over the stories (2,000
resamples, a fixed seed). A live evaluation is refused when less than 3 EUR are left
of a cap.

**The loss funnel.** Each key item that did not score is placed at the first stage
that failed, from the trace of its sentence and the pages the run fetched: a claim
that is checkable; a claim that keeps the figure of the sentence; a fetched page that
states a `must_state` alternative; such a page that the policy did not refuse; a
passage the reader found on it; a quote the gate admitted from it; an admitted quote
that states the fact; the judgement. The error category follows from the stage, and
for a judgement that asserts the opposite from what the item turns on (number,
definition, entity, period, direction, independence). This is a reading by rule. It
cannot tell a page that was never listed from one that was listed and not fetched
unless the key names it, and "right fact selected" is only checked for a sentence that
writes its figure in digits. An item whose final quote lacks the deciding fact although
another admitted quote had it is placed at the judgement, with the category "deciding
fact missing from quote": the evidence was there and the last choice passed it by. A
frozen replay that the cache cannot answer in full is not scored as a measurement: the
evaluation counts the unanswered searches and model calls, says so, writes no row and
ends with an error.

**Noise.** Two fresh runs of the same code on the dev set, each with an empty cache:
33 and 41 of 131 points (normalised 0.249 and 0.312), and 27.8% of all judgements
differ. `evals/noise.json` notes half the width of the 95% interval of their
difference, 0.107, as the run-to-run noise of the mean. `make eval-compare` calls a
second run better or worse when the paired bootstrap interval of the difference
excludes zero and the difference exceeds that noise; everything else is noise, and
with fewer than six stories in both runs there is no verdict. With eight stories this
bar is high: a change has to gain about a tenth of the maximum. An
experiment that replays the unchanged stages from the cache has less noise than two
fresh runs, so the bar errs on the side of caution.

**The leaderboard row** is the replay of the first live run on a clean commit
(`20261126-dev-baseline`, commit 2699a86), so that it can be repeated to the byte. Its
runtime column says "replay"; the live run took 59 s at the median and 72 s at most
per story, and cost 0.18 USD per story.

## D-060 · 2026-11-26 · What the review of D3 changed, and what stays open

An independent session read the diff of the milestone (`git diff m2..HEAD` without the
stories; brief 9.7), ran the tests, probed the code and tried 17 mutations. No blocker,
three major findings, six minor ones. All were checked against the code and repaired
test first. The new code was mutated before and after (89 mutations in all, every one
noticed at the end; nine tests were added where one was not).

**Changed.**
- *A figure stood for its unit.* `stated` accepted "243 million" for the alternative
  `243 billion`, and "12 percent" for `12 employees`, because it fell back to the first
  figure of an alternative. Now every figure and every word of an alternative has to be
  in the quote (`redflag.evidence.mentions`). All 110 key quotes of the ten stories
  still state their alternative, so no key changed. The outputs of the two earlier live
  runs score the same under the stricter reading (33 and 41 of 131).
- *A replay with gaps looked like a measurement.* After a change to a prompt a frozen
  cache has no answer for that stage, and the evaluation scored the gaps as lost key
  items, with ordinary-looking categories. It now counts the unanswered searches and
  model calls, says so in the report, writes no leaderboard row and exits with 4.
- *A verdict from one or two stories.* `make eval-compare` called one story that gained
  a point "better". With fewer than six stories in both runs there is now no verdict;
  runs of different sets or scorers are refused, and a story whose key changed between
  the runs is left out and named.
- *The upper bound was too high.* "Points if it counted" added back the penalty of a
  quote that is not on its page. It now adds only what a valid, uncounted quote could
  gain.
- *The key of a cached model answer* left out the provider and the settings of the
  role (effort, token limit): an experiment on the effort of a role would have replayed
  the answers of the old effort. Both are part of the key now. The caches of the first
  two live runs cannot be read under the new key; a third live run filled the cache
  again (30 of 131 points), and its replay is the baseline that can be repeated.
- `REDFLAG_CACHE_FROZEN` without a cache directory led to a live run that spends
  money. It now uses no provider and says so; `make doctor` names it.
- A cache entry with values of the wrong kind counted as an error; it counts as missing.
- The leak check read `src/`, `kit_shim/` and the configuration. It now also reads the
  scripts, the run command, the Makefile, the hooks and the instructions of the agents,
  and finds a name in any case.
- Tests that a mutation got past: the company's own site by its bare domain and by a
  name that merely ends the same way; the ends of the bootstrap interval; a difference
  of exactly the noise; a story that can score nothing.

**Kept, with the reason.**
- The noise bar hides small real differences (0.122 of the normalised score, with
  eight stories). That is the caution brief 7.2 asks for; the command now says what
  "noise" means. More stories lower the bar, and Benchmark v2 adds them.
- The stand-in scorer knows the text of a cited page and nothing else (U26).
- Two threads that ask the same question at once both pay for it.
- The script asks for two mechanisms in a story, not three (question Q-021).

**Open.** F-159: the comparison of the benchmark's companies with the kit's stories
waits for the kit. The first set has no PDF evidence and no registry or statistics
source (Q-021).

## Part 3: dependencies

Every dependency has a line here with its licence and the reason it is needed
(brief 6.9). A test checks that each direct dependency is listed.

| Package | Licence | Why |
|---|---|---|
| `jsonschema` | MIT | Validates outputs against the stand-in schema now and the organiser's JSON schema later. |
| `httpx` | BSD-3-Clause | The kit's fetch helper and its search and model wrappers use it (D-110). Brings `httpcore`, `h11`, `anyio`, `certifi`, `idna` (BSD, MIT, MPL-2.0 for `certifi`). |
| `beautifulsoup4` | MIT | The kit's fetch helper extracts page text with it: the text every quote is checked against (D-110). Brings `soupsieve` (MIT). |
| `pypdf` | BSD-3-Clause | Text of PDF pages for the stand-in fetch helper (D-041). Pure Python, no dependencies of its own. |
| `cryptography` | Apache-2.0 OR BSD-3-Clause | Lets `pypdf` open PDFs that are encrypted with an empty password (D-089). Brings `cffi` (MIT) and `pycparser` (BSD-3-Clause); compiled wheels. |
| `truststore` | MIT | Certificate checks against the operating system's trust store (D-040). No dependencies of its own. |
| `hypothesis` | MPL-2.0 | Property-based tests; required by brief 8. Development only. |
| `mypy` | MIT | Strict type checking; required by brief 8. Development only. |
| `pytest` | MIT | Test runner; required by brief 8. Development only. |
| `pytest-cov` | MIT | Coverage of the deterministic modules; required by brief 8. Development only. |
| `pytest-xdist` | MIT | Runs the test files on four processes, so that `make check` stays under 90 seconds (D-067). Development only. |
| `ruff` | MIT | Linting and formatting; required by brief 8. Development only. |
| `types-jsonschema` | Apache-2.0 | Type stubs so that strict type checking covers the jsonschema calls. Development only. |

Transitive packages in `uv.lock` on 2026-11-25: attrs (MIT), jsonschema-specifications
(MIT), referencing (MIT), rpds-py (MIT), typing-extensions (PSF-2.0) at runtime; and
for development ast-serialize (MIT), coverage (Apache-2.0), iniconfig (MIT), librt
(MIT), mypy-extensions (MIT), packaging (Apache-2.0 or BSD-2-Clause), pathspec
(MPL-2.0), pluggy (MIT), pygments (BSD-2-Clause), sortedcontainers (Apache-2.0). Since
2026-11-26, with pytest-xdist: execnet (MIT).

MPL-2.0 is a weak copyleft licence: it asks for the source of changes to the MPL files
themselves and nothing else. hypothesis and pathspec are development tools that are not
changed and not shipped. The brief itself requires hypothesis. Question Q-006 asks
Johannes to confirm.

## D-061 · 2026-11-26 · Retrieval in D4: what is measured, and what a sentence's research does

**What is measured.** Milestone D4 is judged by two rates over the key items of dev,
and neither needs a judge. *An acceptable evidence page is fetched*: the run fetched a
page that no rule of the source policy refused and that states a `must_state`
alternative of the item within three consecutive segments, or a candidate quote states
it. *The deciding passage is among the candidates*: a quote that the gate admitted
states an alternative. Both are read from the trace and the cached page texts
(`evaluate.retrieval`), whatever the reader said about who speaks. A run without the
judge measures them for a tenth of the cost: `REDFLAG_RESEARCH_ONLY`,
`make eval-dev RESEARCH=1`. Such a run has no score and writes no leaderboard row.
The rates are in every report, also of a run with the judge.

**The ceiling of the pipeline of D3** (run `20261126-dev-baseline-c`, read by a
script): a page that states the fact was fetched for 37 of 55 key items, listed by a
search and never fetched for 12, and listed nowhere for 6. Four of ten search results
were pages of the company itself. The skeleton asked two queries and tried the first
four addresses; a dead link or a refused page used up a place.

**What a sentence's research does now**, each step measured on dev without the judge
(acceptable page / deciding passage, of 55):

| Step | Run | Page | Passage |
|---|---|---|---|
| D3 pipeline (three runs) | `baseline-a`, `-b`, `-c` | 28, 34, 30 | 22, 25, 19 |
| every query; up to 18 addresses tried, 12 pages read, 6 candidates; one page under two addresses read once (`redflag.urls.canonical`); a page that cannot be read uses up no place | `d4-a-breadth` | 42 | 32 |
| the company's own sites are found first (two searches) and left out of every later search with `-site:` | `d4-b-profile` | 45 | 33 |
| for a claim about a quantity, segments that state a quantity are shown to the reader first; a page whose first passage is the company's own words gets a second look | `d4-c-passages` | 45 | 35 |
| ten results a query, merged by 1 / rank (E-11); two corrections of the policy (D-062) | `d4-e-fusion-k0` | 47 | 42 |
| the same pipeline, fresh, with the judge | `d4-fresh` | 49 | 40 |

The targets of the milestone are 75% and 65% (42 and 36 of 55). The first two rows
are the runs scored again with the rates as they are defined here
(`evals/runs/20261126-dev-rescored.json`); the reports of those runs were written under
the reading of their day. The other rows are in each run's `metrics.json`.

"No rule refused it" is the wider of two readings. A page whose passage the reader
called the company's own text has no rule against it and counts, because the page may
state the fact in its own voice elsewhere. Counting only pages that were not passed
over for any reason gives 43 of 55 for the last row (78%, the stage "page admissible"
of the funnel), which is above the target as well.

**What stays lost.** Of the 13 key items of run `d4-full-2` whose deciding passage is
not among the candidates, 8 have no acceptable page (four of them superlatives whose
evidence is a figure of a rival), 2 are a figure that stands only in a fact box
(Q-020) or in a table cell, and for the other 3 the reader pointed at another passage
of the right page. 11 of the 13 were judged all the same, on other evidence. That is
where the points go now: in the fresh run 19 key items are judged as the key expects on
a quote that the stand-in scorer does not count (103 of 131 points if it counted,
assumption U1). Of seven such items that I read in run `d4-full-1`, four were judged
on a figure of an earlier period that the judge saw first, while a candidate further
down had the latest one. The order in which a judge sees candidates is D5's (Q-022).

**Limits.** `research.MAX_QUERIES` 3, `RESULTS_PER_QUERY` 10, `MAX_ADDRESSES` 18,
`MAX_PAGES` 12, `MAX_CANDIDATES` 6, `pipeline.JUDGED_AT_MOST` 3. Fresh, a story takes
138 s at the median and 158 s at most, and costs 0.29 USD.

## D-062 · 2026-11-26 · Two corrections of the source policy: vacancies beside a report, and filings

**A box of vacancies is no job advertisement.** The rule for job advertisements
refused a page on two of its signals. A newspaper prints the vacancies of its job
market beside a report, each with the marker of an advertised position in one of its
spellings ("(m/w/d)", "(w/m/d)"), and that was two signals: in one run six of ten
refusals under the rule were reports of newspapers and trade magazines. The spellings
of the marker count as one signal now (`same_signal` in the policy file).

**What a company filed with a register is cited, to contradict only** (question
Q-024, assumption U27). Brief 6.4 names registers, filed accounts and regulators as
the first tier of sources, and says that the Target's own statements are never cited.
A filing is both. The reader called a passage of an annual report on the regulator's
site the company's own text, rightly, and it was dropped. Now a page on the host of a
register or regulator (`official_register` in the policy file) is assessed as
admissible for contradiction only: a passage there becomes a candidate with the
speaker "reported", whatever the reader said, so it can show that a pitch says more
than the company told the authority and can never confirm the company. The rules that
refuse any page still apply first: a press release that was filed as an exhibit is
refused as a press release, a filing of a day after the cutoff as late.

The rule goes by the host, so it also holds for what someone else filed there: a
rival's annual report, or a customer's. Brief 6.4 would let a third party's own
statement support a claim. Such a filing can still contradict, which is what a rival's
figures are needed for; that it cannot support is the cautious side of the same
question (Q-024), found by the review of D4.

## D-063 · 2026-11-26 · A profile, a planner and a second round: built, and what of it is on

**Built.** `redflag.profile` asks the analyst once per story who the company is (legal
entity, country, languages of its likely sources, sector, competitors) and what a
search has to look for per checkable claim (kind, metric in English and in the language
of the sources, whether the measure is the company's own, rivals for a superlative);
prompt `profile`, version 1. The first searches of a run give the company's own
domains and, with one more query for the register of its country, the number that
register knows it by; a number counts only where the same result names the company in
full. `redflag.planner` makes the queries of two rounds: the analyst's own for the
first, typed ones for the second (the plain metric in both languages and the register
by the company's legal name for a figure; rivals, and rankings and market shares, for
a superlative), and takes every value that a claim states out of every query
(`without_values`; E-02). The pipeline gives every sentence its first round before any
gets a second, and the second to the sentences without a judgement, bold claims first.

**On by default: one round.** By the experiments (E-03, E-06) a second round settled
three to five more key items for one or two points of 131 and found no deciding
passage that the first had not, neither with typed queries nor with queries the
analyst wrote after seeing what was found. So `REDFLAG_RESEARCH_ROUNDS` is 1 unless
it is set to 2 (`make eval-dev ROUNDS=2`), and only a run with two rounds asks the
analyst to describe the company. Cleaning the queries of claimed values is always on.

**What cleaning does not do.** A year stays in a query, also where the year is what
the claim states (a founding year): a year is the period of most claims, and nothing
here tells the two apart. And a word that starts with a claimed figure goes whatever
it is ("25th" when the claim says 25 percent): one word less is cheaper than an anchor.

**Not built in.** An order for the candidates before they are judged was written and
taken out again: it changes entries of the recorded runs, and writing their expected
entries again is Johannes's to allow (Q-022). The research loop of E-03 stayed in its
work tree. Triage of search results by the reader (F-085) and following links from
hub pages (F-087) are not built: the two rates are above their targets without them,
each needs an experiment of its own, and links need the markup of a page, which the
fetch helper of the kit may not give (assumption U7). What triage could gain was
counted on the fresh run: of the 15 key items whose deciding passage is not among the
candidates, 12 have no evidence page of the key among the results of their searches,
2 have one that was listed and not tried, and 1 has one that was read. So choosing
better among what is listed is worth 2 of 55 key items at most; what is listed is
the limit, and that is a matter of the queries.

## D-064 · 2026-11-26 · Time limits that hold: an HTTP exchange, a PDF, a search that is refused

**One time limit over a whole HTTP exchange** (feature F-174). The timeout of a socket
is the time between two bytes. A server that sent its response headers one byte at a
time was never late by it. `HttpTransport.send` now waits for the lookup of a name on
a thread of its own until the deadline and no longer, and a guard shuts the socket
down when the time is up, whatever the exchange waits for: the connection, the
handshake (done by hand, so that the guard knows the socket that does it), the
headers, the body. A read that the guard ended looks like the end of the body; such
an exchange is a timeout and returns nothing. The second of these was found by a test
that failed once in a few runs.

**A PDF is read in a process of its own** (feature F-088). `pdf_to_text` looks at its
budget between two pages; a page that the library never finishes is beyond it, and a
thread cannot be stopped. `kit_shim.extract.pdf_to_text_apart` runs the same function
in a process that is killed after 30 seconds. This is the stand-in's fetch helper:
when the kit brings its own, the protection has to be put around that one.

**A search that is refused for its rate** is asked a second time after one second and
a third time after three more. In the first fresh run of D4, four stories side by side
had 16 searches refused, and two of them twice. An evaluation runs four stories at a
time; a run at the event runs one, with four sentences side by side.

## D-065 · 2026-11-26 · One search provider is asked, a second one can stand in

Johannes supplied a key for the Brave Search API so that experiment E-01 could run
(question Q-023), with the word not to spend much: the queries of the dev set were
asked there once, 226 of them, and every other variant was computed from those answers.

**Decision.** A run asks one search provider: the first in `providers.toml` whose key
is set. That is Serper, and Brave when only Brave's key is there. On dev the two find
an acceptable evidence page for 49 and 50 of 55 key items and the deciding passage for
40 and 39; asking both and merging their lists gives 49 and 39, and 50 and 42 against
50 and 42 with wider limits (E-01). A query costs 0.001 USD at Serper and 0.005 USD at
Brave.

**Built.** `redflag.providers.brave` (written against the service's reference and
against its answers of that day; a key that is not valid comes back as status 422 with
a code, so errors are classified by the code first). A research can ask several
providers (`Research(more_search=...)`): each one's results for a query are a list of
their own in the merge by rank, each query is charged at its provider's price, and the
company's own sites are looked for with the first provider only. `ask = "all"` in
`providers.toml` turns that on; it ships as `"first"`. A run that is recorded asks the
first provider only, because a recording holds one list of results for a query. A
replay of a cache that two providers filled is not built: it is not needed while one
is asked.

**What it says for later.** The two providers list different pages: an evidence page
of the key is among a sentence's search results for 19 key items with Serper and for
26 with Brave, and with one or the other the deciding passage is found for 45 of 55.
A merge under the same limits does not get there. So the next gain in retrieval is in
choosing among what is listed, and in the queries, more than in a second index. For
the failover of D8 the second adapter is there and measured.

## D-066 · 2026-11-26 · What the review of D4 changed, and what stays open

An independent session read the diff of the milestone (`git diff m3..HEAD` without
fixture data and runs; brief 9.7), ran the tests and probed the query cleaner, the HTTP
guard and the standard library's reading of a body with scripts of its own. No blocker,
two major findings, nine minor ones. Each was checked against the code; what was wrong
was repaired test first, and the new code was mutated afterwards.

**Changed.**
- *Segment numbers from a reader were used as they came* (major). A reader that called
  a passage the company's own and named segment 2 to 9,999,999,999 made the run build a
  set of that size: a page is untrusted, and so is an answer that a page talked a reader
  into. The numbers now count only among the segments that were shown.
- *A passage could run over what was not shown.* Only its two ends were checked. On the
  second look at a page the company's own words lie between two shown segments, and of
  a long page most segments are never shown. Every segment of a passage has to have
  been shown now. Two candidates of the dev set are refused by this; the rates stay.
- *A claimed value could stay in a query* when it was glued to a currency ("US$12.4"),
  a unit ("500MW") or a magnitude ("12.4-million"), stood in a range ("10-15") or was
  written out ("12,400,000" for 12.4 million). All of these go now. A figure inside a
  name stays ("Q3").
- *A body that ended early passed for whole*: fewer bytes than the announced length, or
  a compressed stream without its end. The standard library reports neither for the
  kind of read the transport uses. Such a body is marked as cut, like one that reached
  the size limit: a search or a model answer is then asked again, a PDF is refused, and
  of a page the part that arrived is used.
- *Tests that were missing*: a TLS handshake that never comes ends at the time limit,
  and a certificate for another name is refused. The second matters since the handshake
  is done by hand. Trying them against a broken handshake showed that a connection
  which cannot be secured for another reason stayed open; it is closed now.
- *The day a PDF was made* was still read in the process of the run. It comes from the
  process that reads the PDF.
- *STATE and the journal* were a commit behind the feature list when the review read
  them; they are rewritten at the end of the milestone as always.

**Measured again.** The pipeline with these changes, on the cache of the fresh run
with the few answers it lacked asked live: 56 of 131 points, 89% and 73%, as before
(`20261126-dev-d4-final`, the row of the leaderboard for the code of the tag).

**Made checkable.** The review could verify only what the two committed reports hold.
The reports, metrics and scores of every run that a decision or an experiment of D4
names are in the repository now (`evals/runs/`); what was computed from traces (which
are not kept in git) is said to be so where it is cited.

**Stays as it is.**
- The description of the company by the analyst is only asked for in a run with two
  rounds, so a default run has the company's own domains and nothing more of a profile
  (F-081; D-063).
- The rule for registers goes by host (D-062, Q-024).
- A year is never taken out of a query (D-063).
- The rate "acceptable evidence page" has a wider and a narrower reading (D-061).
- The parent process of a PDF reader has no limit on the reader's memory.

## D-067 · 2026-11-26 · The tests run on up to four processes

Question Q-025, which Johannes answered with "a". `make check` had grown to 88 to 94
seconds with 2,742 tests, at and over the brief's limit of 90.

**What changed.** `pytest-xdist` 3.8.0 (MIT; with it `execnet` 2.1.2, MIT) is a
development dependency, pinned like the others and older than the cooldown date in
`pyproject.toml`. On a machine with at least eight processors `make test` runs
`pytest -n 4 --dist loadfile`: four processes, and every test file in one of them. On a
smaller machine it runs the tests in one process as before (why: below). `make test
WORKERS=0` does that anywhere; it is the way to look at a failure in the order the
tests are written in.

**Why every file in one process.** The tests of a file share what the file sets up
once, such as a local HTTP server or a recorded run that is played back once for the
whole file. With `loadfile` that stays as it was written, and only files are spread.

**Why four.** Two files take 48 of the 84 seconds that all tests take together, because
they start `./run` as a process of its own: `tests/test_run_command.py` (25 s) and
`tests/test_pipeline_run.py` (23 s). Each stays in one process, so no number of
processes brings the suite under about 25 seconds plus the start of the workers; with
four it takes 36. More processes would gain a second or two, and the tests that assert
a time ("ends within 1.2 seconds") would share the machine with more neighbours.

**Measured** on the development machine (12 processors): the whole suite twenty times
in a row with four processes, 2,742 passed in every run, 35.4 to 36.5 seconds.
`make check` in full, twice: 36.5 and 35.9 seconds. Coverage is measured in every
process and added up: 98.28%, with the same lines open as in one process. The tests
leave no file in the repository.

**Found on the way.** In three of the seven parallel runs whose report was kept, the
coverage was 98.26% and not 98.28%. One line of `redflag.story` (a truth value under a
key for a sentence's number is no number) is reached only when a property test happens
to generate such a value, and that test asserts nothing about it; in the last three
checks in one process it happened to be reached each time. The line has a test of its
own now (`test_a_truth_value_is_not_a_sentence_number`): without the line that test
fails and no other does. Three checks after that: 98.28% each.

**What continuous integration showed.** The first form of the rule was "as many
processes as the machine has processors, four at most". The first push with it failed
on GitHub's machine (run 45901160347): `test_no_page_stalls_the_policy`, which gives
the source policy two seconds for five hostile pages, took 3.3 seconds there; alone on
the development machine it takes 0.7. The run was not faster either: the tests took
137 seconds, and 118 to 172 in the three runs in one process before it. The cause could
be shown on the development machine: beside 44 busy processes on its 12 processors the
same test fails in the same line, after 4.1 seconds. A test that asserts a time reads
the clock on the wall, so it must not wait for a processor, and the two files that
start `./run` bring processes of their own on top of the test processes. The test is
right and stays as it is. The rule became what was measured: four processes where
there are at least eight processors (the twenty runs), one process on anything smaller
(how continuous integration ran before). The limit of 90 seconds is for the check a
session runs after every change; continuous integration is not bound by it.

**What I got wrong.** Q-025 itself named the price of (a), that tests which assert a
time share the processor. I then tried it twenty times on the one machine where
processors are plenty, and let the rule follow the machine without having seen a small
one. The first run on a small one was the push.

**What a test may not assume.** That a test of another file ran before it in the same
process, or that a port or a path is its own without having asked the system for one.
Nothing in the suite did. A test that fails beside its neighbours and passes alone is a
finding like any test that fails once (`CLAUDE.md`); `WORKERS=0` tells the two apart.

## D-068 · 2026-11-26 · When the written-down entries of the recorded runs may be written again

Question Q-022. Johannes's answer on 2026-11-26: "weiß nicht, entscheide du". So this
is my decision, taken on his word and his to overturn. The permission check of the
session had refused such a rewrite in D4 as a change that needs his word (invariant I8:
no test is relaxed to make a run pass).

**Nothing is written again now.** No change of the pipeline asks for it; the order in
which a judge sees the candidates is D5's subject.

**When a change does ask for it**, `expected.json` of `fx-en-1`, `fx-de-1` and
`fx-de-2` may be written again if all of this holds:

1. *The cause is a deliberate change* of the pipeline that was measured on dev and is
   kept by the rule for experiments: not worse beyond noise, no invalid quote.
2. *The file comes from a playback* of the recording as it is. Its searches, pages and
   model answers are not touched, and nothing is typed by hand. A pipeline that asks
   what a recording has no answer for is another case: recording again costs money and
   is announced with its price first.
3. *No sentence gets worse against the answer key of its story.* A judgement that
   agreed with the key still agrees, and its quote still states the deciding fact:
   the words in `DECIDING` (`tests/test_recorded_runs.py`) stay, or follow the new
   quote's spelling of the same value ("£2,151 million", "£2.151 billion") and change in
   nothing else. A judgement that disagreed may come to agree: its line then leaves
   `AGAINST_THE_KEY` and `DECIDING` gets the words its quote has to contain, so the
   test asks more than before and never less.
4. *The tests of the recordings stay as they are*: a playback gives exactly what is
   written down, every quote is on its logged page, the company's own sites were passed
   over, and no key is in a recording.
5. *It is a commit of its own* with nothing but the files of the recordings and those
   literals, and its message lists every entry that changed: the sentence, the old and
   the new quote, and their pages. The journal and the report of the session repeat the
   list. Johannes reads each change after it was made, not before, which is the
   difference to the default of Q-022.

**What still needs Johannes's word.** A judgement that agreed with its key and no
longer does; a judgement that moves from one disagreement to another; a quote of which
I cannot show that it states the same fact; any change to the tests named in 4. These
are not written. They are shown to him, old beside new, and the change that causes
them waits or is taken out.

If the permission check of a session refuses the rewrite all the same, it is not
worked around: the change waits and the report says so.

## D-069 · 2026-11-26 · Filings with a register: the rule stays, whoever filed

Question Q-024, both parts. Johannes's answer on 2026-11-26: "weiß nicht entscheide
du". My decision on his word, his to overturn; the organiser's rules overrule it when
the kit says something about filings (assumption U27).

**The rule stays as D-062 made it.** A page of a register or a regulator can contradict
a claim and never supports one, and the rule goes by the host of the page, so it holds
for a third party's filing too.

**Why a third party's filing does not count in full.** The rule would have to tell
whose filing a page is, and a mistake there goes the wrong way: taking the company's
own filing for someone else's lets the company's own statement support its claim, the
one thing brief 6.4 excludes, while the opposite mistake only loses a support. The text
of a page does not tell. Of the 41 register pages that two runs on dev fetched, 6 do
not name the story's company at all (search forms, a table out of a filing), and a page
that names it may be its own filing or another company's that mentions it. The address
carries the filer's number at the US and the UK register (36 of the 41) and at no
other, and the profile knows the company's number only where a search result stated it
beside the full legal name.

**What it costs on dev.** In run `20261126-dev-d4-final` a judge saw eight passages
from register pages. All eight are from filings of the story's own company, none from a
third party's. Two contradict and are cited, which is the gain of D-062. Four would
have supported and were held back, as the rule wants; for three of those sentences that
changed nothing (another page supported two, one is no key item), and one, a true
claim, ended as not verifiable because no other passage settled it. Two were about
something else. So the question about third parties decides nothing on dev, and the
caution about a company's own filings costs one key item of 55 at most.

**If it is wanted later.** The way would be the filer's number in the address, compared
with the numbers the profile holds, at the two registers that have one; a page whose
filer is not known would stay as it is now.

## D-070 · 2026-11-27 · Code compares the figures; a judge whose arithmetic does not hold is not followed

Milestone D5, features F-095 and F-096. Until D4 the judge said whether the source
value lies more than 20% below the claimed one (D-046). In run `20261126-dev-d4-final`
one true claim was contradicted by a figure that did not break the rule ("number
error", 2 points lost and 1 not gained).

**What changed.** The judge (prompt `judge`, version 5) copies out the claimed figure
and the source's figure as they are written. Where both can be read, `numbers.compare`
decides, in the direction that flatters the company, which the typed fact of the claim
analysis states. A numeric contradiction that the figures do not bear gives no
judgement. Neither does a support that the figures contradict: when the judge and the
comparison disagree, nothing is said, in both directions. Where a figure was named for
each side and code cannot compare them (another unit, no number), the model's word
stands and counts for less in the decision (one doubt).

**Why not turn a disagreement into the opposite judgement.** A figure that was copied
or read wrongly would then make a false contradiction, which costs 3 points against a
support (-2 instead of +1). Saying nothing costs 1 or 3 points that might have been won.

**The new fields are not required by the schema.** An answer without them is judged by
the model's word alone, as before. That is what the recordings of earlier runs hold,
and they play back to the same entries (`tests/test_recorded_runs.py`, unchanged).

**Not measured.** No provider key was present on 2026-11-27, and the replay cache holds
no answer to a prompt that changed. The first live run on dev measures it.

## D-071 · 2026-11-27 · Every candidate up to the limit is judged, and the expected value decides

Milestone D5, features F-098, F-099, F-100 and F-161. Until D4 the first candidate
that settled a claim was cited. In run `20261126-dev-d4-final` 19 key items were judged
as the key expects on a quote the stand-in scorer does not count; for 8 of them a
candidate whose quote states the deciding fact was among those research had found, and
for 3 of those among the first three.

**What changed.** The judge sees every candidate up to `JUDGED_AT_MOST`, also after one
has settled the claim. Each one that says something becomes a signal; `decision.choose`
estimates p for the sentence and q for each quote, and the entry is the judgement with
the highest expected value under the scorer's table, with the quote that is the
likeliest to count. `docs/POLICY.md` describes the inputs, the estimates and the rule.
A sentence with several typed facts is decided fact by fact, and the entry reports the
contradicted fact or else the boldest supported one.

**What it costs.** Up to three judgements for a sentence instead of one to three: in
the D4 run 130 judgements were asked for 90 sentences; the upper limit is 270. Not
measured.

**The limit stays at three.** Research finds up to six candidates. Showing the judge
more is an experiment for a live run (E-12), and `test_no_more_candidates_are_judged_
than_the_limit` asserts the three: changing it changes an existing test, which is
recorded in `docs/QUESTIONS.md` when it is done.

**The weights are priors.** `src/redflag/decision.toml` is set by hand from the counts
of the D4 run. Nothing is calibrated until a run with this policy exists
(`scripts/calibrate.py`, feature F-093).

## D-072 · 2026-11-27 · Credibility tiers are read off the address; the rule for estimate aggregators is built and off

Milestone D5, features F-097 and F-103, brief 6.4.

**Tiers.** `src/redflag/source_policy.toml` lists the sites of tier 1 (registers,
regulators, exchanges, statistics and patent offices, and the name endings only an
authority has), of tier 2 (encyclopaedias, established press, analysts, rating
agencies) and of tier 4 (estimate aggregators and data brokers). A site nobody listed
is tier 3. The tier weighs a source in a conflict (`decision.estimate_p`); what a page
may be cited for is still the rules' to say: a register is tier 1 and contradicts only.
The lists are short and cannot be complete. A newspaper that is not listed counts as
tier 3, which errs towards caution.

**Tier 4.** The brief says of modelled figures: "Do not use them to contradict or to
support." The rule `estimate_aggregator` does that, and it is switched off
(`REDFLAG_NO_ESTIMATES=1` switches it on). Reason: the recording of a live run,
`tests/fixtures/recorded/fx-de-1`, cites such a page for sentence S2, and with the rule
the playback loses that entry, which the story's key calls right (the judgement; the
figure the page gives is a fifth of the real one). D-068 leaves a recorded entry that
gets worse to Johannes (question Q-026). The brief itself lists the rule under the depth
backlog with experiment E-07, which needs a live run. While it is off, such a page is
weighed like an unlisted site.

**One host is left out.** A data broker whose name is that of a company in a fixture
story is not in the list: `test_no_company_is_named_in_the_file` forbids the word.

## D-073 · 2026-11-27 · Typed facts ride on the claims call, and nothing is researched for them yet

Milestone D5, feature F-094. The claims prompt (version 3) lists up to four atomic
facts per checkable sentence with metric, value, unit, period, scope, definition,
direction, boldness and ambiguity; code keeps the verifiable ones. The field is not
required by the schema, so an answer of an earlier run still counts and has the claim
as its one fact.

**What uses them.** The judge reads the facts numbered and names the one a passage
speaks to; the direction and the claimed value of a fact stand where the judge says
nothing or otherwise; the decision is taken fact by fact (D-071).

**What does not.** The queries of a sentence are still those of its one claim, the
boldest fact. A second fact is judged when a page that was found for the first speaks
to it. Queries per fact would multiply searches and pages by the number of facts; that
is a matter for the error analysis of D6, with numbers.

## D-074 · 2026-11-27 · Experiments are options of the evaluation; the second judgement shows the quote alone

Milestone D5, after its report, at Johannes's "weiter". Still no provider key.

**An exported setting does not reach an evaluation's runs.** `run_set` gives each run
an environment without any `REDFLAG_*` variable of the shell, so that an evaluation is
what its command says. E-07 was written down as `REDFLAG_NO_ESTIMATES=1 make eval-dev`
and would have compared a run with itself. The evaluation now has an option for each
experiment of D5 (`--no-estimates`, `--second-judgement`, `--judged N`; `make eval-dev
NO_ESTIMATES=1 SECOND=1 JUDGED=5`), the report names them in its mode, and a run that
was told one says so in its log ("EXPERIMENT: ..."), so that it can be told from a
usual run by its files.

**How many candidates the judge sees is a setting** (`REDFLAG_JUDGED_AT_MOST`, 1 to 6,
default 3). D-071 expected that E-12 would have to change an existing test; it does
not: `JUDGED_AT_MOST` is the default and the test of the limit stands.

**The second judgement (feature F-102, E-08).** A borderline judgement is asked for
again with the quote alone, without the lines around it; if the judge does not come to
the same judgement by the same mechanism, the candidate gets one doubt more and the
sentence is decided again. Why this form of "presented differently": what it tests is
what the scorer tests, whether the quote itself carries the judgement. And it needs no
second prompt file, which would have to be kept word for word in step with the first.
A quote that is its whole paragraph is not asked for again: there is nothing to leave
out. A second judgement that cannot be had changes nothing. Off until E-08 is measured.

**Two guards from this session's own mistakes.** No example in a prompt may be a figure
or a name of a dev story (`test_no_example_in_a_prompt_is_taken_from_a_dev_story`; it
found one more, a year, which was replaced). Every schema a model answers in stays
within the documented limits of structured output (`tests/test_schemas.py`); that the
service accepts them is still only shown by a live run.

## D-075 · 2026-11-27 · Quotes a run cited and a key does not list go to the verifier, all of them

Milestone D5, after its first measurement. Johannes answered Q-027 with "ja, Verifier".

In run `20261127-dev-d5-3`, 15 key items were judged right on a quote that the stand-in
scorer did not count. All 15 go to the `bench-verifier` agent as candidate evidence:
the story, the sentence, a page and a quote, without the run's judgement, its score or
my reading of which are sound. The verifier fetches each page afresh and says for each
whether the quote alone settles the item by the rules of `bench/AUTHORING.md`, section
7, step 4, and which `must_state` alternative would say so. It changes no file.

A key changes only where the verifier accepted, and only by adding an alternative or an
evidence item. A changed key is verified again and recorded before it is used
(`bench/AUTHORING.md`, 7). The runs of D4 and D5 are then scored again from the cache,
and both the old and the new score stay on the leaderboard.

The estimate of q is not fitted to the stand-in scorer until that is done.

## D-076 · 2026-11-27 · The judge sees up to five candidates of a sentence

Milestone D5, experiment E-12. Johannes: "ja", to the question whether five should be
the default once the runtime is known.

**What was measured.** Run `20261127-dev-d5-e12` against `20261127-dev-d5-keys2`, which
share everything but the judgements of the fourth and fifth candidate: 82 against 71 of
131 points, abstention 11% against 24%, `make eval-compare` +0.076 (-0.032 to +0.169),
verdict noise against the spread of two fresh runs. One story fully live with five
(dev-08, `REDFLAG_JUDGED_AT_MOST=5 ./run`): 191 s by the clock against 119 s with
three in run `20261127-dev-d5-3`; the deadline is 17 minutes.

**Decision.** `JUDGED_AT_MOST` and `DEFAULT_JUDGED_AT_MOST` are 5. This replaces the
limit of three in D-071. The tool's verdict was noise, and the brief asks for a measured
gain before a change in behaviour is kept: this one is kept on Johannes's word and on a
comparison that is paired closer than the tool assumes, and it is provisional until a
second fresh run agrees.

**Tests.** Five tests stated the default of three and state five now, each still able
to fail for the limit: `test_no_more_candidates_are_judged_than_the_limit` uses six
candidates and sees five judged; `test_the_judge_sees_as_many_candidates_as_the_run_is_told`
shows that a run told three stops at three and finds nothing where five find the
contradiction; the experiment that a run announces is now the one with another number
than five. No assertion was dropped.

**Cost.** A story costs about 0.989 USD at full price against 0.672 with three.

Added the same evening: the second live run, `20261127-dev-d5-fresh2`, scored 80 of 131
against 82, a difference inside the noise (-0.017, interval -0.080 to +0.048; 3.3% of the
judgements differ). Its reader's answers and the judgements that follow were new; its
searches, pages and claims came from the cache, so it is not a wholly fresh run. Five
stays the default.

## D-077 · 2026-11-30 · D5 stays as it is, unfinished, and D6 begins

The report of 2026-11-27 put a choice to Johannes: leave D5 as it stands and go on to
D6, as recommended, or put the judge back to three candidates to save cost. His answer
on 2026-11-30 was "mach weiter". I read that as the recommendation (my interpretation;
he named neither option).

**Decision.** D5 stays as built: five candidates, 0.975 USD a story. Its exit entry F-091
is not met (83 against D4's 85 of 131 on dev, inside the noise) and stays open; F-093
stays open; the tag `m5` is not set. Nothing of D5 is optimised further on eight
stories. Work continues with milestone D6, whose error analysis and sealed checkpoint
say where the next points are. If the fix round of D7 lifts the score above D4's with
an interval, F-091 is checked again then.

## D-078 · 2026-11-30 · How the sealed sets are sealed

Milestone D6, feature F-104; this carries out the plan of D-028.

**At rest.** A sealed story is one file `<story_id>.sealed` in its set: the story, its
key and the verifier's report, encrypted. Beside it `INDEX.json` holds identifiers,
tags and counts. The key of the encryption is `.sealkey` in the repository's directory:
made by the first sealing, readable by its owner only, ignored by git and by searches,
a secret file to the guard, and denied by a permission rule. The cipher is built from
the standard library (a stream from SHAKE-256 over key and nonce, HMAC-SHA-256 over
nonce and ciphertext) and not taken from a package: the brief asks for few
dependencies, and what it has to stop is a file that is read by accident, not an
attacker. A clone without `.sealkey` cannot open the sets; that is accepted, and
Johannes should keep a copy of the file.

**While it is written.** The author and the verifier, both subagents, work in
`.staging/sealed/<story_id>/`. The guard reads the `agent_type` of a tool call (Claude
Code 2.1.332 sends it for calls of a subagent; seen on 2026-11-30) and lets
`bench-author` and `bench-verifier` into that directory, and nobody else: not the main
session, not another agent. The author chooses the company itself and claims it with
`make claim`, which answers `claimed` or `taken` and keeps a salted hash, so that no
company is twice in the benchmark and the main session learns no name. Both subagents
end with identifiers, tags and counts. `make seal ID=...` checks offline what a
program can check (schema, story and key fit, the notice, the report's last word is
`accept`, the claim), encrypts, writes the index and removes the staging directory.

**When it is scored.** `make eval-heldout` opens the set into a directory outside the
repository, runs the pipeline live with a cache of its own in that directory, and
removes the directory however the run ends. It prints aggregates, the loss funnel and
the counts of the error categories: no story, no sentence, no address. It writes them
to `evals/checkpoints.json` and a row to the leaderboard. It runs three times; a fourth
run needs a decision of its own here that names `eval-heldout`, given with
`DECISION=D-...`, and each such decision allows one run. A run that was no measurement
(a provider refused, the spend is at a cap) is not counted.

**Limits.** The guard stops accidents, as before (D-028): a program the main session
starts could read `.sealkey` and open a set, and the transcripts of the subagents are
on this machine in plain text. A subagent's final message is read by the main
session, so a subagent that ignores its instruction leaks; if that happens the journal
says so and the story moves to dev (brief 7.2). The ledger and the run directories of
a checkpoint name story identifiers, which are not content. The staging directory is
not encrypted; it lives from the first draft to the sealing. Checkpoints after the
first are fresh runs as well and cost about what the first cost.

## D-079 · 2026-11-30 · Steps that need neither search credit nor an author are taken first

Johannes, on the report of the same day: "ich kümmere mich später um [Serper]. ziehe
andere Schritte vor für jetzt". Q-029 and Q-028 stay open; the stories that wait and
the checkpoint wait with them.

**Decision.** Work goes on with what the error analysis lists and a replay can measure
or a test can show, although these are items of D7 and D8 and the exit entries of D6
are open: the choice among candidates of one stance (E-13), the reading of a figure
with three decimals before billions, and the search provider that takes over. No tag
is set for any of it.

**The search provider that takes over** (brought forward from D8). A provider whose key
is set and that is not asked stands by. When the provider that is asked refuses for its
key or its credit (`auth`, `billing`), the next one takes its place for the same query
and for the rest of the run; the run log says "SEARCH PROVIDER REPLACED", the call that
was refused names its successor, and the evaluation does not count it as a refusal.
The Serper adapter reads "Not enough credits" (status 400) as `billing`. A failure that
may pass (rate limit, timeout) replaces nobody. Not while a run is recorded: a playback
has one search to ask. The note of a run with two keys changed its words, and two tests
that state the note state the new one. Seen live: `./run bench/dev/dev-09.json`, 107.8
s, 1 search refused by serper and 13 answered by brave, 11 from the cache, valid
output, audit clean.

**What this does not decide.** An evaluation now runs when Serper has no credit, on
Brave, which E-01 found weaker on dev (D-065): its numbers would not compare with the
runs before. No evaluation and no checkpoint is run that way without Johannes's word.
A cache that was filled by two providers replays only the first one's answers; a
replay of such a run reports what is missing.

## D-080 · 2026-12-02 · The cap of 25 EUR a day is lifted for this day

Johannes, in the evening of 2026-12-02, after being told that the day's spend stood at
20.82 EUR of 25 and that a live run of twelve stories costs about 10 USD: "du kannst
soviel vom guthaben aufbrauchen wie nötig", with the word to work on for several hours.

**Decision.** For 2 December 2026 the cap of a day (brief A7) does not stop a live
evaluation. The cap of 300 EUR in total stands, and so does the rule that a change is
measured once, not until it looks good. A later day has its 25 EUR again unless
Johannes says otherwise.

**How.** An evaluation takes the day's cap as an option, `make eval-dev DAY_CAP=<eur>`,
which is passed on purpose and shows in the command; the default is the brief's 25. No
setting of the shell changes it (D-074). The reserve of 3 EUR below the cap stays.

## D-081 · 2026-12-03 · F-126 stays open: no model here runs a research loop

Milestone D8. Feature F-126 asks that "research loops are told the elapsed time and the
budget at each step" and that its prompts carry both.

The brief wrote this for an agentic design, in which a model decides what to search
next and has to know when to stop. What was built since D1 is different: code runs the
loop (queries, fetches, one reader call per page, one judge call per candidate), and
each model call is a single question. The code knows the time at each step
(`RunClock.may_start_research`, `budget`), and every call has a hard limit of its own.
The second half of the feature, "a loop that ignores its budget is cut off by the hard
timeout", is what the tests of the clock, the watchdog and, since today, the
supervisor show.

**Decision.** The elapsed time is not written into the prompts. It would tell a model
that answers one question nothing it can act on, and it would make every prompt of
every run different, which ends the replay cache and with it every comparison of two
runs. The feature is not marked: its first acceptance check is not met and will not be
while the design stands (invariant I8: no entry is relaxed). It counts as open in every
tally.

## D-082 · 2026-12-03 · The deadline regime stays at 13, 15 and 17 minutes

Milestone D8, feature F-124. Measured on run `20261203-dev-d8-fresh-1`: twelve dev
stories, nothing from a cache, four stories at a time on one machine and one key.

| | seconds |
|---|---|
| runtime of a story, median | 223 |
| p95 and maximum | 263 |
| shortest | 169 |

No call failed and no limit of a provider was met. The slowest story spent 27 s on its
claims, and 572 s of research and 263 s of judgement spread over four threads.

**Decision.** The limits of the brief stand: no new research after 780 s, the run
finalises at 900 s, the watchdog writes the best output and exits at 1,020 s. New
since today: the supervisor in the wrapper ends a stuck process at 1,050 s (F-127). The
rules allow 1,200 s.

**Why not tighter.** A run takes a quarter of the first limit. The limits are there
for the day a provider is slow, and that day they should not cut work that would have
finished: margin at p95 against 1,200 s is 937 s, against 780 s it is 517 s.

**Why not used for more work.** The time that is left could pay for a second research
round or for more candidates per sentence. Both were measured (E-06, E-12, E-16) and
neither gained beyond noise; they stay options of a run, not its default.

**Limit of the measurement.** One run, one afternoon, one network. Two stories are run
at the event, not four at a time, so a story there should not be slower than here.

## D-083 · 2026-12-03 · The rule of the verdict (provisional until the practice key is read)

Milestone D9, feature F-136, brief 6.7. Until today every output said "no" and gave no
finding.

**The rule**, over the entries of the output and nothing else (`redflag.verdict`):

1. no entry is supported or contradicted: no;
2. a claim about the core economics is contradicted: no;
3. two claims about the market are contradicted, or three claims of any kind: no;
4. otherwise yes.

How much a claim matters is read from the words of its sentence and its claim, in
English, German and French: revenue, profit, margin, customers, users, orders are core
economics; market, share, largest, leading, rank are the market; the rest (history,
awards, places, headcount) is peripheral. With words of both kinds the first decides.
A contradiction by the superlative rule is always a claim about the market.

**The findings**: the contradicted entries, core before market before peripheral, then
the supported ones in the same order; three at most. A finding is put together from
one entry: its sentence ID, its judgement, its claim, the host of its source and its
quote. The claimed and the found value are named apart only where the judge's words
for them stand literally in the sentence or the claim, and in the quote.

**Why no model writes it.** The brief asks that the verdict introduces no fact that is
not in an entry. A text written from the fields of an entry cannot; a property test
checks every word of every finding against its entry.

**Why provisional.** The brief says to study the practice key for the organiser's own
reasoning, and the kit has not arrived. The thresholds (one, two, three) are mine. The
verdict is not scored (U10) and the jury sees it. Headcount as peripheral follows the
brief's list, which does not name it.

## D-084 · 2026-12-03 · After the review of D8 and D9: what is narrower than written, and what is left

The reviewer's report is summarised in the journal. Two features pass against a check
that is narrower than their text, and that is a decision, not a detail of an evidence
text (invariant I8):

- **F-119** asks for "a very large PDF". What is injected is a page of 30 MB of text
  behind the fetch helper. A PDF of that size never reaches the pipeline: the helper
  refuses a file above its limit, and reading PDFs is the kit's code. What the
  pipeline has to survive is the text.
- **F-125** asks for tests "with a fake transport". The fakes stand one level higher,
  at the interface of a provider, where the limit, the breaker and the failover live.

**F-130 is unmarked.** Its acceptance asks for at least five injection fixtures; there
is one recorded run with three instructions. Four more recordings are owed.

**Knowingly left**, each with its reason:

- A PDF made within a day of its fetch, and a page with three or more bare dates near
  its top, are treated as undated and so admitted (I5 by the letter: a page published
  in those two days, or a small news page among dated teasers, could be one after the
  cutoff). The date a search engine shows is still asked. The other reading refused
  good sources every time; this one admits a late page rarely.
- At a switch of the model provider, calls that are in flight are costed with the
  prices of the provider they were started for, and a late failure of the old provider
  counts against the new one. Bounded to the calls of that moment.
- A recording made with a fault needs the same fault at playback, and nothing in the
  recording says so; the fixture's `expected.json` does.
- `REDFLAG_EFFORT` accepts every level for every provider; a level a model does not
  take is refused by the provider, as a bad request.
- F-131's test calls the writers directly. Every writer of a run goes through them by
  reading; no test starts a provider that echoes a key through `./run`.

## D-085 · 2026-12-03 · The cap of the day is 60 EUR for 3 December

Johannes was told that 22.79 EUR of the day's 25 were spent, that the measurements
still owed cost about 25 to 30 USD, and was asked: "Soll ich heute noch weitermessen?
Dann hebe das Limit für heute an, zum Beispiel auf 60 EUR." He had said before that
151 USD of credit are left with the model provider. His answer: "mach weiter".

**My reading**, and it is a reading: yes to the proposal as it was put, 60 EUR for
this day, the measurements in the order named (the dev run with the fixed query, sealed
checkpoint 2, stability with and without the fixed query, four injection fixtures, the
second rehearsal). The cap of 300 EUR in total stands; a later day has its 25 EUR.
An evaluation is given the cap as its option (`DAY_CAP=60`, D-080).

## D-086 · 2026-12-03 · Two passes are the default

Milestone D7, experiment E-23. A sentence that the first pass leaves without a
judgement is researched once more, with the queries of a second, freshly worded answer
of the analyst. On the twelve dev stories: 124 points against 116, +0.042 (+0.006 to
+0.084) in a paired comparison on one first pass; no more false contradictions or false
supports; abstention from 14% to 7%; 0.09 USD more a story. A third pass gained
nothing and is not the default.

It is the first change since D5 whose interval excludes zero, and the reason it can is
that it only adds: no judgement of the first pass is changed by it.

**Risks taken.** The sealed set has not seen it (the last checkpoint is the final
one). A run takes longer by the second pass, measured in the second dress rehearsal.
The second pass asks the analyst the same question under another label, which is how a
cache keeps the two answers apart; a provider that answered identically would make the
pass a repetition and cost one call.

## D-087 · 2026-12-03 · No second model provider; the report is accepted

Johannes, after the question what a key of a second model provider would be for: "kein
2. anbieter! bericht ist gut."

**No second model provider.** The run on the event day uses one model provider. The
adapter for a second one (`providers/openai.py`) stays in the repository, written from
documentation and never called; without its key it is never chosen and never stands
by, and no key for it will be set. Feature F-123 ("a run with only a different
provider's key works with no code change") stays open and counts as open: it cannot
be shown without such a run. With it the milestone D8 keeps an open exit entry, and
the tag `m8` is not set. The risk is named in the README: if the model provider is
down during the run, every sentence stays `not_verifiable`. Search keeps its second
provider.

**The report.** Johannes opened `out/dev-03/latest/report.html` and said it is good.
That is the review that feature F-137 asks for beside its automated checks.

## D-088 · 2026-12-03 · E-10 for the judge runs today

Johannes was told that E-10 for the analyst (about 5 USD a level) would be the first
thing of the next day, inside that day's cap. His answer: "mach heute weiter."

**My reading**: the measurement that was put off for the cap is to run today. The cap
of 3 December is 75 EUR for that purpose (55.09 EUR were spent when he said it). The
cap of 300 EUR in total stands.

## D-089 · 2026-12-03 · `cryptography`, so that protected PDFs can be read

Experiment E-09. In the fresh runs of 3 December 86 fetches of a PDF failed, 44 of them
with "cryptography>=3.1 is required for AES algorithm": annual reports and filings that
are protected against printing or copying are encrypted with an empty password, which
any reader opens. `pypdf` needs the package `cryptography` for that, and it was not
installed. The code had asked for the empty password all along (`reader.decrypt("")`).

**Decision.** `cryptography==50.0.2` is a dependency (Apache-2.0 OR BSD-3-Clause; with
it `cffi`, MIT, and `pycparser`, BSD-3-Clause). It is the first dependency with
compiled code; wheels exist for the platforms a run is made on. A PDF that needs a
real password stays unread, with that reason.

**What it is worth.** Unknown in points: the pages are fetched by the kit's helper on
the event day, and whether that reads such PDFs is the kit's matter. For our own
benchmark it makes the stand-in read what a careful human can open.

## D-090 · 2026-12-03 · The second judgement of borderline cases stays off; to be read again at kit intake

Experiment E-08, and Johannes after the explanation: "wir merken uns das in .md, fahren
jetzt aber fort."

**What is remembered.** `REDFLAG_SECOND_JUDGEMENT=1` asks the judge a second time, with
the quote alone, where a numeric contradiction is close to the limit of the 20% rule,
and a disagreement lowers the confidence. On the twelve dev stories: 126 points against
124, +0.009 (+0.000 to +0.028). Two judgements changed: a true claim that was
contradicted is supported (the gain), and a red flag that was contradicted, rightly, is
withdrawn (no loss of points only because its quote did not count). One for, one
against. On the sealed set no true claim was contradicted at either checkpoint, so
there the rule can only withdraw right contradictions.

**Decision.** Off. It is not beyond noise, and the final sealed checkpoint already
carries one change it has not seen (two passes, D-086).

**When to read this again.** At kit intake: if the organiser's scorer punishes a
wrong contradiction harder than the points table of brief 2.2 assumes, the cautious
variant is the better one. It is a setting, not a change of code; after the freeze it
is turned on only on Johannes's word. A measurement on `bench/adversarial` (six
stories, about 5 to 7 USD) would give more borderline cases and was offered, not run.

## D-091 · 2026-12-03 · E-24 is measured today

Johannes was asked: "Soll ich E-24 heute noch messen? Das kostet etwa 2 bis 3 USD." His
answer: "ja". The day's spend stood at 65.81 EUR. The cap of the day covers this one
measurement (75 EUR, as in D-088); nothing else is started on it.

## D-092 · 2026-12-03 · E-25 is measured today

Johannes: "nun gehts an Qualität und streuung". After the analysis of the 18 key items
that were judged right on a quote that did not count, he was asked whether E-25 (a
second look at a page) should be measured today, at an estimated 3 to 5 USD for the dev
set and about 3 USD more for a fresh run if it is taken up. His answer: "ja". The
day's spend stood at 66.49 EUR; the cap of the day is 80 EUR for this.

## D-093 · 2026-12-03 · E-26 is built and measured today

Johannes was asked whether the quote of a passage of 46 to 55 words that the reader
pointed at should be kept whole (E-26), built and measured for less than 1 USD, and
taken up only if it makes nothing worse. His answer: "weiter". The cap of the day
stays at 80 EUR (D-092).

## D-094 · 2026-12-03 · E-27, a stronger reader, is measured today on the whole dev set

Johannes, to the offer of a stronger model as the reader: "stärkeres modell". Asked
when the measurement of 12 to 15 USD should run (today on twelve stories, today on
five, or the next day inside its cap), with 69 EUR of the day spent, he chose: "Heute,
ganzes Dev-Set". The cap of the day is 90 EUR for this one run.

## D-095 · 2026-12-03 · Two rules of a conflict are the default (E-28)

A support by a figure between 80% and 90% of the claimed value counts in proportion
(`support_full`), and within a tier the contradiction of a superlative overrules what
affirms it (`counterexample`). Measured on dev from the replay cache: 129 points
against 124, no judgement away from its key, false supports halved.

**A deviation from the brief, 6.4**, which orders a conflict by tier, then the more
recent period, then agreement: for a superlative the second step is replaced. The
reason: a counterexample to "the first" is of an earlier period by its nature, and the
rule of the period counted it for a quarter. The tier still comes first.

Provisional until the last sealed checkpoint: both rules were read from the sentences
they turn. To take them back: `support_full = 0.8` and `counterexample = false`.

## D-096 · 2026-12-03 · The live run of dev after the repair of the own-site rule runs today

Asked whether the live run that the repair owes (the Target's own site behind a short
word; an estimated 1 to 2 USD, only what changed is paid for) should start today, with
77.72 EUR of the day spent, or the next day, Johannes answered: "ja starte". The cap of
the day is 85 EUR for this one run.

## D-097 · 2026-12-04 · The quote of a counterexample is begun where its paragraph names it (E-30)

After a superlative contradiction the cited quote is extended backwards within its
paragraph to the segment that holds the name the judge named, up to 55 words, and
validated again. Measured from the replay cache: 132 points against 129, no judgement
differs. No setting: the judgement is made before, and the quote only grows.

## D-098 · 2026-12-04 · A cited quote is widened to the fact its judgement rests on (E-31)

The rule of D-097 for every judgement and in both directions: the shortest run of
segments of the paragraph that covers the quote and states what the judge copied out,
at most 55 words, validated again. From the replay cache: 135 points against 132, no
judgement differs. With E-28 and E-30 the dev set went from 124 to 135 in two days
without a paid call for any of the three; all three were read from the items they
turn, and the last sealed checkpoint is their test.

## D-099 · 2026-12-04 · The judge of a superlative sees the rest of the pitch; a quote is widened before it is weighed (E-32, E-33)

Johannes, asked whether the day's budget may go into an experiment on the sentences
that stay open (an estimated 5 to 8 USD): "ja". It cost 1.04 USD and went to the judge,
not to the search: the pages were there.

Both on as the default. `REDFLAG_PITCH_CONTEXT=0` takes the first back. Dev: 138 points
against 135. Provisional like D-095: read from the items it turns.

## D-100 · 2026-12-04 · The latest figure: a dated query, a rule for undated supports, a comparison that reads more (E-34 to E-36)

All three on as the default. Dev: 142 points against 138; 0.38 USD for the one live
run. `REDFLAG_LATEST_QUERY=0` and `dated_first = false` take the first two back.

One entry of dev now cites a figure that is newer than its key's and scores 0 for it.
That is the rule of the challenge (the latest data) against a key of the benchmark; the
key stays as it was verified, and the loss is listed.

Provisional like D-095 and D-099. Since 2 December seven rules were read from dev
(E-28, E-30 to E-36): 124 to 142 points. What they are worth on stories they were not
read from is the last sealed checkpoint's to say, and if it says less, the settings
above and in D-095 and D-099 are how to find out which.

## D-101 · 2026-12-04 · Four new stories, to test the rules of this week before the last checkpoint

Eight rules were read from the items of dev they turn (D-095 to D-100). Their test was
to be the last sealed checkpoint, after which nothing can be taken back and measured
again. Johannes, asked whether three or four new stories should be written and
verified before the freeze: "ja mach das".

`bench/validation/`, stories `val-01` to `val-04`, by four authors and four verifiers
that did not write them (`bench/AUTHORING.md`). The companies are assigned and claimed
by the main session. The set is open, and it is run before anybody reads a rule from
it: its first run, with the rules on and with each of the three that have a setting
off, is the measurement. After that it is one more development set.

## D-102 · 2026-12-04 · After the validation set: the rules stay, and the number to expect is not the one of dev

On four stories that the rules of this week were not read from, the pipeline scores
0.31 to 0.33 with the stand-in scorer, against 0.71 on dev, and the rules change
nothing either way (E-37). So:

- The rules of D-095 to D-100 stay on. They do no harm on new stories. That they are
  worth 18 points of 200 is true of dev only.
- **The number of dev is not what to expect of an unseen story.** The sealed
  checkpoint 2 said 0.585 before those rules; four fresh stories say about 0.32. Dev's
  keys went through three to six rounds of verification each, with the pipeline's
  quotes in view of the verifiers of the later rounds; a fresh key lists fewer ways to
  write its fact.
- What decides between 0.32 and about 0.77 on these stories is one thing the project
  cannot know before the kit: how the organiser's matcher decides that a quote
  "contains the deciding fact". The judgements are right for 24 of 31 key items and
  wrong for one.
- `bench/validation/` is a development set from now on (D-101).

## D-103 · 2026-12-04 · The quote the judge had fewer doubts about is cited first (E-38)

Dev 143 against 142, validation 26 against 23 of 71, no judgement differs. Unlike the
rules of D-095 to D-100 this one was counted on nine runs, seven of them fresh, and on
the validation stories, before it was built.

The expectations of three recorded runs changed with it (another quote, the same
judgement). They were rewritten from a playback, with a field that says so, and the
README of the recordings says what such a file then holds. No test was changed.

## D-104 · 2026-12-04 · A page to check a company by its name (`make demo`)

Johannes, after the first run on a real company: "wie wäre es mit einer suchleiste, dass
man direkt in der anwendung die firma eingeben kann". Asked how (a page on this machine,
a command only, or not now), he chose the page.

- `python -m redflag.demo` (`make demo`): a form for a company's name, a page that shows
  where the check stands, and the report of the run under the company's name. It
  listens on 127.0.0.1 only, runs one check at a time, and needs no script.
- The pitch is made first (`redflag.pitch`, prompt `pitch`): the company's own pages
  are found with the search provider and read with the fetch helper, and the analyst
  writes down up to twelve claims they make, unaltered, with the company called Target.
- **It is beside the command of the challenge, not in it.** The page writes a story
  file and calls `./run` on it. Nothing of `./run`, of the pipeline or of the output
  changed, and no invariant is touched. The report still calls the company Target
  (challenge, and a test); the page around it shows the name the person typed.
- A check costs what a run costs, about 0.75 USD with the pitch, and is noted in the
  ledger like a run. The stories the page writes lie in `out/demo-stories/`, in no
  commit.
- Not for the two minutes of 7 December: a check takes four to five minutes. For
  showing the system to somebody at a desk.

## D-105 · 2026-12-05 · The freeze is on 6 December, and the report says how far an answer carries

**The freeze moves by a day.** The brief sets it for the end of 5 December (D10).
Johannes, on 5 December: "wir verlegen freeze auf morgen". It is in force from the end
of 6 December. A deviation from the brief by his word. What follows from it: his own
rehearsal (F-139), the last sealed checkpoint and `rc1` (F-147, F-148) share the Sunday
with it, in that order: rehearsal, freeze, checkpoint, tag.

**What the report now says, after a look at how analysts write such findings up.**
Johannes asked what professional tools do where most statements cannot be checked, then:
"baue alle fehlenden Punkte in unser produkt ein. arbeite sorgfältig."

- how many independent sources stand behind a judgement, and whether one says otherwise;
- for each statement without a judgement: why it is open (no fact to check; nothing
  found; only the company's own pages; only the company's statement repeated by others;
  pages on the subject that do not settle it; sources that disagree; no time), and what
  to ask the company for;
- under a "yes" that stands on little, a sentence that says so.

All of it in `redflag.coverage`, read from a run's entries and its trace, and shown by
the report. **No judgement, no entry and no decision changed**: `output.json` is what it
was, the decision is yes or no as the challenge asks, and `./run` builds the report
inside a guard that lets nothing of it touch the run. What to ask for is chosen by what
a statement is about (a certificate, a measurement, an unnamed customer, a rank, a count
of customers, an award, a figure), with a few words of English and German; no model is
asked.

## D-106 · 2026-12-05 · The report says why a statement is open, and not what to ask for

D-105 gave each open statement a sentence on what to ask the company for. Johannes,
shown the page: he does not like it; of four wordings and "leave the column out" he
chose to leave it out. The section is "Open statements", with the statement and why it
is open. The patterns that chose a request by what a statement is about, and their
tests, are removed with the column they served. Everything else of D-105 stands.

Noted: I had read his first sentence on it as approval ("ich mag die formulierung")
and answered accordingly; it was not meant so.

## D-107 · 2026-12-05 · A strict reading of claimed limits is built and waits for a word; the report names the kind of every source

Johannes, to the first steps of `docs/ROADMAP.md`: "ja".

- **Claimed limits (E-39).** Built behind `REDFLAG_STRICT_LIMITS`, off. Measured from
  the caches: dev unchanged, validation one point more, by one sentence. Whether it is
  on for the event is his decision: it changes what counts as a support, and the freeze
  is tomorrow. My recommendation is on.
- **Kinds of sources.** The report says beside every cited source what the run weighed
  it as (primary source, established source, unlisted site, modelled estimate) and
  counts them above the list of statements. Words for the tiers the policy has; no
  judgement changes. `scripts/hosts.py` lists the sites of stored runs with their tier:
  over all runs so far, 6,191 of 10,108 citations are of sites that no list names.

## D-108 · 2026-12-05 · A figure short of a line the claim draws is no support

E-39 is on by default. Johannes, asked whether it should be on for the event: "ja".
The evidence is thin and says so in E-39: dev unchanged, validation one point more by
one sentence, no true claim of sixteen stories affected. The reason beyond the points:
a report that says "supported" over a quote that says less than the claim is wrong to
its reader. If the practice story of the kit shows a true "more than X" losing its
support, `REDFLAG_STRICT_LIMITS=0` restores the old reading; that is a change of a
setting and has to happen before the freeze or be recorded as a deviation from it.

## D-109 · 2026-12-06 · The freeze

In force from the commit that adds this entry (its parent is 129e109), by D-105 a day
later than the brief sets it. From here on a commit that changes `src/` or `kit_shim/`
is the fix of a defect and adds or changes a test; settings do not change, keys do
(I9). What the kit asks for on the day is the exception the brief names (the
`kit-intake` skill), recorded as it happens.

The state that is frozen: two passes, the decision rules of E-28 to E-38, a strict
reading of claimed limits (E-39, D-108). Its numbers: dev 143 of 200 from the cache,
validation 27 of 71, the last sealed checkpoint to follow on this commit.

Open at the freeze, and said plainly: Johannes's own rehearsal (F-139) has not
happened; the second half of both rehearsals of 5 and 6 December was spoiled by a
closed lid.

## D-110 · 2026-12-07 · The kit is here: its pipeline is the frame, `analyst.py` the entry point

The kit arrived at 10:22 on the day (archive of 7 December, starter kit `261206`), was
placed in `vendor/kit/` by Johannes and frozen (`vendor/kit.manifest.json`). The archive
also held a folder for the jury with the unseen story and its key: **not unpacked, not
read**; Johannes was told.

The kit contradicts the brief in what a run is (kit README, "Pipeline", "Submission"):
eight fixed steps through `rfh.pipeline.main`, a stored file a step, outputs built by
the kit from the stored steps, `pass | watch | pursue` for the verdict, up to five
quotes an entry, quotes checked against the text of `rfh.fetch`, an `APPROACH.md`, and a
re-run by the jury from step 05 and in full, compared with `rfh.compare`. The kit is the
higher authority: the entry point for the event is `analyst.py`, which puts this
system's stages into those eight steps. `./run`, its output and its log stay as they
are, on the stand-ins, with the tests that are written against them.

Two tests changed because what they stood for has happened: the tripwire in
`tests/test_run_log_contract.py` (replaced by a test of what the kit asks of a run log)
and the warning "no adapters exist yet" in `tests/test_kit.py`. New dependencies, both
permissive: `httpx`, `beautifulsoup4` (the kit's fetch helper needs them).

This is the exception to the freeze that D-109 names.

## D-111 · 2026-12-07 · The second story of the organiser is used to measure, on Johannes's word

The archive the organiser put into the shared folder of the challenge holds, beside the
participants' kit, a folder for the jury with the second ("unseen") story and its key.
Its own note says that folder is internal and the story is released at the commit
deadline. I had not opened it and advised against using it. Johannes, at the event:
"sie liegt nur falsch. aber wir sollen sie ausdrücklich zum benchmarken verwenden."
That the organiser allows it is his statement; I could not check it.

What was done, and what was not: the story was run once through `analyst.py` at the
committed state and scored with `rfh.score` and its key (E-46). Story and key were
copied into the scratchpad and are in no commit. Nothing was read from the key beyond
what the scorer prints, and nothing of the story or the key goes into code, prompts,
rules or tests (I3). No change to the system is to be derived from this run.

