# Submission of jo20ow: Red Flag Hunt

This branch is a copy of commit `0ead645` of the private repository
`jo20ow/redflag-hunt`, where the full history (240 commits) is. The organisers have
been invited there.

## What a run gives

The analyst report of a run on the practice story (`out/<story_id>/report.html`):
the verdict, the pitch statement by statement, and the evidence of one statement
with its quote marked on the fetched page.

![The verdict](docs/screenshots/report-1-verdict.jpg)

![The pitch, statement by statement](docs/screenshots/report-2-statements.jpg)

![The evidence of one statement](docs/screenshots/report-3-evidence.jpg)

## Run it

1. Put the organiser's kit, unchanged, into `vendor/kit/`.
2. `make setup`, then fill in `.env`: `ANTHROPIC_API_KEY`, and `SERPER_API_KEY` or
   `BRAVE_API_KEY`.
3. `.venv/bin/python analyst.py vendor/kit/stories/practice.json`
4. `python -m rfh.validate out/<story_id> --entry analyst.py` (from `vendor/kit/`'s path)

`APPROACH.md` describes the approach. The entry point is `analyst.py`, the steps are in
`src/redflag/kitrun.py`.

## What this copy leaves out

This repository is public, so the copy holds no story files, keys or run outputs;
the three pictures above are all it shows of a run:

- the organiser's kit (`vendor/kit/`) and the challenge documents (`docs/challenge/`)
- this team's benchmark stories with their keys (`bench/`) and the runs on them
  (`evals/runs/`, `evals/rehearsals/`, recorded runs of two of them under `tests/fixtures/`)
- the working brief and the roadmap (`docs/MASTERPLAN.md`, `docs/ROADMAP.md`)

Because of that, part of the test suite does not pass in this copy. It passes in the
private repository at the commit named above.
