# Recordings for the fixture stories

**Exercise material. The stories these recordings belong to have deliberately altered
facts and are not statements of the companies. Everything here stays in this private
repository.**

With `REDFLAG_REPLAY_DIR` pointing at one of these directories, `./run` answers every
search, every page fetch and every model call from the files in it and sends nothing
over the network (`src/redflag/replay.py`).

| File | What it holds | Where it comes from |
|---|---|---|
| `pages/*.json` | The text of each page as the stand-in fetch helper returned it, with its address and hash | Fetched on 2026-11-26 |
| `search.json` | Search results per query | Written by hand |
| `models.json` | Model answers per step (`claims`, `passage:S2:2`, `judge:S2:1`) | Written by hand |

The search results and the model answers are **not recordings of a real provider**: no
key was available on 2026-11-26. They are written in the shape the pipeline expects and
point at the passages of the answer keys in `tests/fixtures/stories/`. Among the search
results of each sentence there is one of the company's own pages, which the run has to
skip, and one page without a recording, which cannot be fetched.

Since milestone D4 a run first searches for the company itself, to find its own sites
and leave them out of the later searches. In these recordings the two searches of that
step (the company's name, and the name with "investor relations") have no results, on
purpose: so every later query is asked as it was written here, and the company's own
page among the results of a sentence is still there to be skipped.

Since 4 December 2026 a sentence that names no year is also searched with the year of
the cutoff (experiment E-34). The four queries of that kind that these stories give
rise to are in `search.json` without results, for the same reason: what a run does
with the answers written here stays what it was.

So what these recordings show is that the pipeline does the right thing with such
answers: it cuts the quote out of the page, validates it, judges, logs and writes. They
do not show that a real model gives such answers. Recordings of live runs do that; they
are in `tests/fixtures/recorded/`. These here stay, because they are constructed so
that every decision path is walked, which a real run does not do on demand.
