# Checkpoint 1: dev and sealed (milestone D6)

Measured 2026-12-02 with the pipeline as of commit `d2bd294` (D5 with five candidates,
E-13 and the repairs of 2026-11-30), the stand-in scorer, search by Serper. The
leaderboard shows `d2bd294+` for dev and `ff3de40+` for sealed: between the two commits
only benchmark files and documents changed, and the `+` is the ledger and the
leaderboard that an evaluation itself writes. The review's fixes that followed
(`20261202-dev-d6-review-live`) leave dev at 104 of 182.

| | dev (`20261202-dev-d6-checkpoint1`) | sealed (checkpoint 1 of 3) |
|---|---|---|
| stories, key items | 11, 78 | 10, 79 |
| points | 104 of 182 | 89 of 179 |
| normalised score (95% interval over stories) | 0.569 (0.417 to 0.711) | 0.496 (0.375 to 0.633) |
| red-flag recall | 62% | 48% |
| true-claim support | 54% | 59% |
| false contradictions | 4% | 0% |
| false support | 8% | 0% |
| abstention | 13% | 24% |
| invalid quotes | 0 | 0 |
| acceptable evidence page fetched | 91% | 86% |
| deciding passage among the candidates | 79% | 80% |
| judged right, evidence not counted | 17 items (141 points if it counted) | 19 items (136 if it counted) |
| runtime per story | live stories 152 to 233 s | median 267 s, p95 490 s, all live |
| cost per story at full price | 0.935 USD | 0.917 USD |

The sealed run asked everything anew (9.17 USD); the dev run took the eight old stories
from the cache and ran three live (1.48 USD).

## The gap

Sealed is 0.073 below dev on the normalised score, and the intervals overlap widely: by
the numbers alone this is inside the noise of ten stories (two fresh runs of the same
code differ by 0.122). The gap that the numbers do show is inside dev:

| dev stories | points | normalised |
|---|---|---|
| dev-01 to dev-08, written 26 November, the pipeline was developed on them | 86 of 131 | 0.658 |
| dev-09 to dev-11, written 30 November to 2 December | 18 of 51 | 0.33 (0.667, 0.000, 0.333) |

The sealed stories were written with the three new dev stories, by the same guide and
under the same stricter verification, and score between the two groups. So the
measurement says two things. The pipeline is overfitted to the eight stories it grew up
with, or those stories are easier, by about 0.16; the eight old stories are no longer a
fair picture of what a new story scores. And the sealed set did its work: without it
the 0.658 would stand as the project's number.

What differs between the old stories and the new ones, as far as tags and reports say:

- **Verification got stricter.** The keys of 30 November and after went through two to
  four rounds; verifiers narrowed `must_state` wherever a quote about another company,
  period or measure could state an alternative. The old keys were widened after runs
  (D-075), the new ones were never fitted to a run's output. "Judged right, evidence not
  counted" is 19 key items on sealed: 47 points are lost at the last stage of the
  funnel, 40 of them on a right judgement whose quote does not hold what the key asks.
  This is the largest loss on both sets and the one that depends most on a scorer
  nobody has seen (U1).
- **More of what the error analysis found hard.** Every sealed story has a superlative
  red flag (10 against 9 in eleven dev stories), several need a look at the competitor,
  and year traps, unit traps and figures with a later interim state are in most of
  them. Red-flag recall falls from 62% to 48%.
- **Evidence that cannot be cited.** "Only inadmissible pages found" costs 16 points on
  sealed against 3 on dev: the pages that state the fact are the company's own voice or
  a register, which may not support. Eight key items; it is where true-claim support
  is lost.
- **The run abstains more and errs less.** Abstention 24% against 13%; no false
  contradiction and no false support in ten stories. On unfamiliar stories the policy
  falls back to "not verifiable" rather than guess, which is what it was built to do,
  and it costs recall.

Retrieval is about the same on both sets (an acceptable page fetched for 86% and 91% of
the key items, the deciding passage among the candidates for 80% and 79%). The gap is
not in finding pages.

## Loss on the sealed set, by stage and category

Of 79 key items, 71 had a relevant page retrieved (18 points lost), 63 an admissible
one (16), 62 a passage (3), 60 a quote with the deciding fact (6), 41 a judgement that
scored (47). By category: deciding fact missing from quote 16 items and 40 points,
query miss 8 and 18, only inadmissible pages found 8 and 16, over-abstention 4 and 10,
passage missed 1 and 3, policy error 1 and 3. No sentence of a sealed story was looked
at; these are the counts the sealed scorer prints.

## What follows for the fix round (D7)

1. Which quote is cited when the judgement is right: the quote has to hold the figure,
   the name or the term that decides, in the notation the page prints (40 points on
   sealed, 33 on dev). This is cause 6 of `docs/ERROR_ANALYSIS_1.md`, and it is larger
   than that analysis of eight stories showed.
2. Queries: the competitor for a superlative, the latest period for a figure (18 points
   on sealed, 16 on dev).
3. Pages in the company's voice: a second look for an independent page before the item
   is given up (16 points on sealed).
4. Measure every change on all eleven dev stories, and judge it by the three new ones
   as much as by the mean. dev-12 joins when the judge's prompt changes next.

Two sealed checkpoints are left (days 9 and 11). Nothing of the sealed set's content
may guide a change; the categories above may.
