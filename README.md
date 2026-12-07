# Red Flag Hunt

An analyst that reads a company pitch, finds what is stretched, and shows the line in
the source. Built for the "Red Flag Hunt" challenge of the hackathon on 7 December 2026.

> **Confidential.** The stories are exercise material that the organiser altered; they
> are not statements of the companies. Stories, outputs and benchmark material stay in
> this private repository. The company is only ever called "Target".

## Status

**3 December 2026, four days before the event.** The pipeline runs end to end against
real providers, and every run ends with a valid answer, a verdict and a report. 127 of
the 178 entries of the feature list pass (`backlog/features.json`). The organiser's kit
has not arrived: the output schema, the matcher, the fetch helper and the scorer are
stand-ins (`kit_shim/`, `docs/ASSUMPTIONS.md`).

What a run does:

1. It writes a valid answer at once (`not_verifiable` for every sentence) and from then
   on only replaces it, so that a crash, a kill or the deadline always leaves an answer.
2. One model call turns the story into one claim per sentence, with search queries
   that look for the metric and not for the claimed number.
3. For each checkable sentence it searches, leaves out the company's own pages, fetches
   the first results and lets a reader model point at the passage that states the
   deciding fact, by segment number.
4. Code cuts the quote out of the page text and validates it. A model never writes the
   words of a quote.
5. An analyst model judges the claim against up to five quotes, and code decides what
   its answers amount to: figures are compared by code, and a judgement is given only
   where its expected value is positive. The company's own text is never cited; a page
   that reports what the company says can contradict a claim but never support it.
6. Each finished sentence replaces the output file. The run log keeps the cost, the
   runtime and the text of every cited page; the trace keeps every step with its reason.
7. A rule over the entries gives the verdict, yes or no with three findings, and the
   run writes its analyst report: one HTML file that opens offline.

**Measured** on 2026-12-04 on our own benchmark, with a stand-in for the organiser's
scorer (the rows are in `evals/LEADERBOARD.md`, the experiments in `docs/EXPERIMENTS.md`):

- **Dev** (`bench/dev`, twelve stories, 200 points), run `20261204-dev-d10-doubts`,
  commit `7947026`: 143 points, normalised 0.713 (95% interval over stories 0.614 to
  0.812); red-flag recall 74%, true-claim support 66%, true claims contradicted 3%,
  no invalid quote. On 2 December it was 124. The 18 points are eight rules that
  were read from the items of dev they turn (E-28, E-30 to E-36): they are
  in-sample, and the last sealed checkpoint is their test.
- **Validation** (`bench/validation`, four stories written on 4 December, after those
  rules, 71 points): 22 points on its first run (`20261204-validation-val-on`,
  normalised 0.313, 0.194 to 0.453), 26 since E-38 (`20261204-validation-e38-doubts`,
  0.368). 24 of its 31 key items are judged as the key expects and one against it; 10
  of the 24 cite a quote that states the fact as the key writes it. The rules read
  from dev change nothing on these stories. This is the number to expect of a story
  the system has not seen, as long as a quote counts only in the key's own words.
- **Sealed** (ten stories that no session here has read), checkpoint 2, commit `0434280`,
  before the second pass became the default: 105 of 179 points, 0.585 (0.444 to 0.733);
  recall 58%, no true claim contradicted (`docs/CHECKPOINT_2.md`).
- **Cost**: 0.68 USD a story. **Time**: a fresh run of a story took 264 seconds at the
  median and 373 at most (five stories, 4 December, run `20261204-dev-fresh-d10-b`);
  the rules allow 1,200.
- **Two fresh runs of the same code differ** in a tenth to a seventh of their
  judgements and by up to 0.12 on the mean (`docs/PLATEAU.md`).

## Run it

```sh
make setup                      # locked dependencies, .env, git hooks
make doctor                     # is this machine ready for a real run, and if not, why not?
./run path/to/story.json        # the one command; always exits 0
make run STORY=path/to/story.json
make validate OUT=out/<story>   # is the newest output of that story valid?
make inspect OUT=out/<story>    # what was decided, sentence by sentence
make spend                      # today's and the total spend against the caps
```

Outputs go to `out/<story>/<UTC time>-<pid>/`: `output.json` (the answer),
`run_log.json` (cost, runtime, the fetched text of each cited page), `trace.jsonl`
(every query, page, passage, judgement and decision) and `report.html` (the analyst
report; `make report RUN=out/<story>` builds it again). `out/<story>/latest` points at
the newest run.

Keys go into `.env` (see `.env.example`). They are never committed. A run needs one
model provider and one search provider; `src/redflag/providers/providers.toml` says
which ones there are adapters for and which model fills which role. Without a key the
run still ends with a valid answer and says what is missing.

## Develop

```sh
make check      # lint, strict types, unit and property tests; under 90 seconds
make test-all   # the same, then 47 runs of ./run with failures put in on purpose
make smoke      # one benchmark story through the whole pipeline, from recorded answers
make eval-dev   # the verified stories of bench/dev from the replay cache: points, rates, loss funnel
```

`make eval-dev` answers every search, page and model call from the cache in
`.cache/replay` and pays nothing. The cache finds an answer by what was asked: after a
change to a prompt or to a stage, `make eval-dev LIVE=1` asks again what is not in it
(only the changed stage is paid for) and needs the keys. `RESEARCH=1` measures the
research alone, without the judge; `ROUNDS=2` turns the second round on.
`make eval-compare A=<run> B=<run>` says whether a change is better, worse or inside
the noise. The stories and
how they are written and verified: `bench/AUTHORING.md`; `make bench-status`.

`REDFLAG_RECORD_DIR=<directory> ./run <story>` writes down every search result, page
and model answer of a real run, so that it can be played back. Such recordings are in
`tests/fixtures/recorded/`; the hand-written ones in `tests/fixtures/replay/`
walk every decision path.

No test reaches the network or spends money, whatever keys are in `.env`: tests run
with `REDFLAG_OFFLINE` set, and a test that connects beyond this machine or looks up a
name fails. `REDFLAG_REPLAY_DIR=<directory> ./run <story>` answers everything from
recordings. A run with either of these, or with `REDFLAG_FAULTS`, says in its log
that it is no real run, and `make doctor` answers "not ready" while one of them is set.

Python 3.12, uv, ruff, mypy in strict mode, pytest with hypothesis. Dependencies are
pinned with hashes in `uv.lock`; each one is listed with its licence in
`docs/DECISIONS.md`.

## Where things are

| Path | Content |
|---|---|
| `run` | the one command (a thin shell wrapper) |
| `src/redflag/` | the system |
| `kit_shim/` | stand-in for the organiser's kit until it arrives, test double afterwards |
| `vendor/kit/` | the organiser's kit, unmodified (not received yet) |
| `tests/` | unit, property and command tests; `tests/fixtures/` holds the fixture stories and recordings |
| `scripts/` | tools: verify an answer key, show a page's text, check the feature list |
| `bench/` | benchmark stories and keys (from D3) |
| `evals/` | evaluation harness and leaderboard (from D3) |
| `backlog/features.json` | the definition of done |
| `docs/MASTERPLAN.md` | the brief: design, roadmap and working protocol |
| `docs/challenge/` | the organiser's challenge document |
| `docs/ARCHITECTURE.md`, `docs/OPERATIONS.md`, `docs/DEMO_SCRIPT.md` | how it is built, how it is run on the day, what is shown |
| `docs/STATE.md`, `docs/JOURNAL.md` | where the project stands, and how it got there |
| `docs/DECISIONS.md`, `docs/QUESTIONS.md`, `docs/ASSUMPTIONS.md`, `docs/EXPERIMENTS.md` | why, what is open, what is assumed, what was tried |
| `.claude/` | Claude Code configuration: guards, session skills, subagents |

## Known limits

- **Not a finished analyst.** 71% of the points on our own benchmark, with rules read
  from it; 59% on stories nobody here had read, before those rules. The largest loss: a judgement that is right, on a quote that
  does not hold what the key asks for (a table row, a figure of another period, a
  sentence that does not name what it is about). `docs/ERROR_ANALYSIS_1.md` ranks the
  causes.
- **Two runs of the same story differ.** A tenth of the judgements change between two
  fresh runs (E-18): the queries are worded by a model, so the runs read different
  pages, and the reader names other passages on the same page (E-17). The limit we set
  ourselves is 5% (feature F-120, open).
- Research per sentence: three queries, a fourth with the year of the cutoff where
  the sentence names no year (E-34), up to twelve pages, five quotes judged, and a
  second pass with queries worded anew for a sentence that stays open (E-23). A
  quote is widened within its paragraph to the fact its judgement rests on (E-31),
  and the judge of a "largest" or a "first" is shown the rest of the pitch (E-32). A round
  with typed queries and a second search provider are built and off; neither gained
  beyond noise (E-01, E-06, E-16).
- The company's own sites are recognised by the company's name in the address, also
  behind a short word. A site
  of the company under another name is not recognised. What else is never cited, or
  cited to contradict only, is in `src/redflag/source_policy.toml`, one rule each with
  its reason.
- One model provider, by decision (D-087). An adapter for a second one is in the
  repository, written from documentation and never called; it is not used. Serper and
  Brave are the two search providers; each takes over from the other.
- The verdict is a rule of ours over the contradictions (`docs/DECISIONS.md`, D-083),
  not the organiser's reasoning, which we have not seen.
- The story format, the output schema, the matcher and the scorer are assumptions until
  the organiser's kit arrives (`docs/ASSUMPTIONS.md`). Every score here is from a
  stand-in scorer.
- `./run` needs `make setup` to have run. Without the virtual environment it falls back
  to the system Python, which is enough for the placeholder only.
- A process killed with SIGKILL cannot report exit code 0. What is guaranteed then is a
  valid output file, and a log that holds the page of every quote in it.
- A PDF longer than the limit of the fetch helper is cut off, and a figure in a fact
  box or a table cannot be quoted as running text.

## Open risks for the event day

As of 3 December 2026, with what each would likely mean on the day.

| Risk | How likely | What it would mean | What stands against it |
|---|---|---|---|
| The organiser's kit differs from our stand-ins (schema, matcher, fetch helper, scorer) | certain in some detail: we have not seen it | adapter work in the build window; in the worst case entries that the real matcher does not count | everything of the kit sits behind `kit.py`; the `kit-intake` skill; an output whose findings a schema refuses is written without them |
| The unseen stories are unlike ours (other sectors, other languages, other traps) | likely | fewer points than on our benchmark: 0.62 on our open stories, 0.59 on sealed ones | sealed stories that no session read; a rule that prefers silence to a wrong contradiction |
| A different answer on a second run | certain: a tenth of the judgements change | the one run that counts may be a worse one than its neighbour; a second run is no better | one run per story, a second only after a failure (runbook) |
| A provider is down, slow or out of credit during the run | possible | a partial answer, valid, with fewer judgements | a second search provider takes over; calls pause and retry; the deadline regime; credit checked the evening before |
| The model provider is down during the run | unlikely, and then serious | every sentence `not_verifiable` | nothing: one model provider, by decision (D-087). Calls pause and retry; a second run is allowed after a failure |
| The network of the room fails | possible | as above | a phone's hotspot, tested the evening before |
| The laptop sleeps during a run | happened twice here | a run that looks like a lost network and ends at the deadline | lid open, power connected (runbook) |
| A citation that the organiser does not accept (a page we call admissible and they do not) | possible | points lost on that entry, or a penalty if it counts as invalid | the source rules follow the challenge text; `make audit` after every run |
| The verdict's rule is not the organiser's reasoning | likely | a yes where the jury expects a no, or the reverse; not scored | the rule is written down (D-083) and the findings show what it rests on |

This system was built in the two weeks before the event, which the organiser allowed.
