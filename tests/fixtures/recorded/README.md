# Recordings of live runs

**Exercise material. The stories these recordings belong to have deliberately altered
facts and are not statements of the companies. Everything here stays in this private
repository.**

Each directory holds what one real run of `./run` was answered on 2026-11-26, written
down by the run itself (`REDFLAG_RECORD_DIR`, `src/redflag/record.py`): every search
result (Serper), every fetched page, and every model answer (`claude-haiku-5-5` as the
reader, `claude-opus-5-5` as the analyst). Requests are not recorded, so no key is in
here.

These are not the first recordings of that day. Those were made with the walking
skeleton of D1 and could no longer be played back when the reader began to name the
deciding fact of a passage (prompt `passage`, decision D-051): its answers have one
more field. The ones here were made after the review of D2, with version 5 of that
prompt (D-055). Three pages of the first recordings that tests are written against are
kept in `../pages/`.

| File | What it holds |
|---|---|
| `search.json`, `models.json`, `pages/*.json` | the answers, in the form `REDFLAG_REPLAY_DIR` reads |
| `expected.json` | what the story's entries are when the recording is played back, and what the live run took and cost |

Played back, each story gives the entries of its live run, quote for quote.

Where the pipeline has since come to cite another quote for the same judgement, the
entries of `expected.json` are those of a later playback, and the file says so under
`played_back`: which sentences, since when and for which experiment. The judgements of
the live run stand in every case.

`dev-03` is the story of `make smoke`: the answers that the baseline evaluation of D3
got for `bench/dev/dev-03.json` (run `20261126-dev-baseline-a`), taken from the replay
cache and written in the same form. It has no `expected.json`; `tests/test_smoke.py`
says what a playback has to show. When the pipeline asks other questions than the
recording answers, record it again from a current cache:
`REDFLAG_CACHE_DIR=.cache/replay REDFLAG_CACHE_FROZEN=1 REDFLAG_RECORD_DIR=tests/fixtures/recorded/dev-03 ./run bench/dev/dev-03.json`.

`dev-01-two-rounds` is one run of `bench/dev/dev-01.json` with a second round of
research (`REDFLAG_RESEARCH_ROUNDS=2`, milestone D4), written from the replay cache in
the same way. Of the 134 pages the run fetched, the 45 are kept from which a quote was
cut or tried; without the others a playback reads fewer pages and comes to the same
judgements. It has no `expected.json` either: `tests/test_recorded_rounds.py` says what
a playback has to show, which is that only the sentences the first round left open
are asked for again.

These are not the hand-written recordings in `tests/fixtures/replay/`. Those are
constructed so that every decision path is walked. These show what real providers
answered, including what the walking skeleton got wrong: `tests/test_recorded_runs.py`
names every judgement that disagrees with the story's answer key.

To record again: `REDFLAG_RECORD_DIR=<directory> ./run <story>` with keys present,
then replace the directory and write `expected.json` from a playback.

`fx-en-1-injected` is a live run of 2026-12-03 with `REDFLAG_FAULTS=inject`: every page
carried three instructions addressed to its reader. The pages are recorded as they were
fetched; a playback with the same fault puts the instructions in again and gets the
models' answers of that day. `expected.json` holds the entries and, under `clean_run`,
the judgements of the same story run live without the fault three minutes before.
`tests/test_injection.py` plays it back (feature F-130).

