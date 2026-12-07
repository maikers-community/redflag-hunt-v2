# Architecture

How the system is built, for someone who has to change it under time pressure. The
reasons are in `docs/DECISIONS.md` (D-numbers) and the brief (`docs/MASTERPLAN.md`,
section 6); the measurements are in `docs/EXPERIMENTS.md` (E-numbers).

## One run

`./run <story>` is a shell wrapper around `python -m redflag` (`src/redflag/cli.py`).

```
story file
   |  S1  story.py        read it, whatever it looks like: sentences with IDs
   |  --  output.py       write a valid placeholder at once; from here on only replace it
   |  S3  claims.py       analyst: one claim per sentence, three queries, the company's names
   |  S4  research.py     search (Serper, Brave standing by); queries without the claimed value
   |  S5  sources.py      what may be read and cited: source_policy.toml, one rule each
   |      research.py     fetch (the kit's helper); reader: which segments state the fact
   |  S6  evidence.py     code cuts the quote from the page text and validates it (I1)
   |  S7  judge.py        analyst: same entity, metric, period, scope? supports or contradicts?
   |      numbers.py      figures are parsed and compared by code, not by the model
   |  S8  decision.py     expected value of each judgement; none where nothing is to be gained
   |  S9  verdict.py      yes or no and three findings, a rule over the entries
   v  S10 output.py, runlog.py, trace.py, report.py
output.json  run_log.json  trace.jsonl  report.html
```

Sentences are worked on by four threads (`pipeline.py`). Every sentence gets its first
research pass before any gets a second; the second round is built and off (E-16).

## What holds whatever happens (invariant I2)

Four layers, from the inside out. Each assumes that the one inside it failed.

1. **A stage degrades, it does not fail.** A model call that yields nothing leaves its
   sentence `not_verifiable`; an exception in one sentence is caught and logged.
2. **The output file is always valid.** `OutputWriter` writes a placeholder first and
   replaces the file atomically for each finished sentence (`output.atomic_write_text`).
   A judgement whose quote the matcher does not confirm against the logged page text is
   withheld at this last step as well.
3. **The clock** (`deadline.py`): no new research after 780 s, finalise at 900 s, a
   watchdog thread writes the best output and exits 0 at 1,020 s, and on SIGTERM,
   SIGINT and SIGHUP (D-082).
4. **Outside the interpreter** (`run`): a timer ends a process that is stuck in native
   code at 1,050 s, and if the Python process leaves no output, the wrapper writes the
   emergency output itself. It always exits 0.

`REDFLAG_FAULTS` puts failures in on purpose (`faults.py`); `make test-all` runs 47 such
runs of the real command.

## The models

Two roles, and which model fills each is configuration (`providers/providers.toml`):

| role | does | asked |
|---|---|---|
| reader | points at the passage of a page, by segment number | once per page and sentence |
| analyst | claims, the company's description, the judgement | once per story, once per quote |

Every call goes through `models.Models`: one time limit for the call, bounded retries, a
repair attempt for an answer that does not fit its schema, a limit of calls at once that
halves on a rate-limit error, a breaker, the accounting. A provider is a class with
`spec()` and `complete()` (`providers/anthropic.py`, `providers/openai.py`). With two
keys the second provider stands by and takes over when the first keeps failing or
refuses for its key. The system prompt of a role is marked for the provider's cache.

Prompts are files (`prompts/*.md`) with a header that names their inputs, outputs and
version. What a run reads from the web is wrapped in tags and called material; a test
checks that for every prompt, and a recorded run with instructions in every page plays
back to the same judgements (`tests/test_injection.py`).

## Evidence

- A model never writes the words of a quote. The reader names segment numbers and an
  anchor; `evidence.py` cuts 6 to 45 consecutive words from the page text around the
  anchor and checks them with the kit's matcher.
- What may be cited is decided by rules, each with its reason, in
  `source_policy.toml`: never the company's own pages, press releases, job
  advertisements, social profiles, pages published after the cutoff; a page that
  reports the company's words can contradict and cannot support; registers and filings
  are cited to contradict only (D-069). Sources have tiers 1 to 4 (brief 6.4).
- The decision (`decision.py`, `decision.toml`, `docs/POLICY.md`) estimates for each
  judged quote the probability p that the judgement is right and q that the quote
  counts, and gives the judgement with the highest expected value under the points of
  the challenge. A wrong contradiction costs more than silence.

## State and evidence of a run

| file | holds |
|---|---|
| `output.json` | per sentence: claim, judgement, URL and quote; the verdict |
| `run_log.json` | status, runtime, cost per provider, every call, stage timings, the text and hash of every cited page, warnings |
| `trace.jsonl` | every query, skipped address, fetch, passage, quote, judgement and decision, with its reason |
| `report.html` | the story, a claim card per sentence, the verdict; no script, no external asset |

`make inspect`, `make validate`, `make audit` and `make report` read these files.

## The benchmark and the evaluation

`bench/dev` (twelve stories, open), `bench/adversarial` (six, one per trap) and two
sealed sets that no session reads (`sealed.py`, D-078): stories are written by one
subagent, verified by another, and sealed stories are encrypted on arrival. Three
sealed checkpoints are allowed.

`evaluate.py` runs a set, scores it with the kit's scorer (a stand-in until it
arrives), and writes a report with rates, a loss funnel and the cost. Answers of
searches, pages and models are kept in a cache keyed by what was asked
(`.cache/replay`), so a run of the evaluation is free unless something that is asked
changed. `make eval-compare` says whether two runs differ beyond noise (a paired
bootstrap over stories). An experiment is an option of `make eval-dev`, never a setting
of the shell (D-074).

## Where to change what

| to change | look at |
|---|---|
| which pages count | `source_policy.toml`, `sources.py`, `tests/test_sources.py` |
| how a figure is read or compared | `numbers.py`, `tests/test_numbers.py` |
| when a judgement is given | `decision.toml`, `decision.py`, `docs/POLICY.md` |
| what a model is asked | `prompts/*.md` (raise the version; `make eval-dev LIVE=1`) |
| which model, which price | `providers/providers.toml` |
| the kit's schema, matcher, fetch, scorer | `kit.py`, `kit_shim/`, the `kit-intake` skill |
| limits of time | `config.py`, `docs/DECISIONS.md` D-082 |
