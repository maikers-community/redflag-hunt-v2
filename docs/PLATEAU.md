# The fix round (D7): what moved and what did not

Feature F-114 asks that the dev score improved over checkpoint 1 beyond noise, or for a
written explanation of the plateau. This is the explanation, and since 3 December a
little more than that.

## The numbers

| | dev | sealed |
|---|---|---|
| checkpoint 1 (2 December, 11 dev stories) | 104 of 182, 0.569 | 89 of 179, 0.496 |
| baseline of D7 (judge's prompt 6, 12 stories) | 116 of 200, 0.583 | |
| checkpoint 2 (3 December) | 116 of 200, 0.579 | 105 of 179, 0.585 |
| two passes (E-23) | 124 of 200, 0.621 | not measured |

Dev now against the dev run of checkpoint 1, on the eleven stories both have: +0.058
(-0.056 to +0.169). Not beyond noise.

## Why a comparison of two runs cannot show much

Two fresh runs of the same code differ in a tenth to a seventh of their judgements and
by up to 0.12 on the mean (E-00, E-18, E-22). Five fresh runs of five stories scored
29 to 38 of 79 points. The cause is at the top of the pipeline: the queries are worded
by a model, two runs share a quarter of the pages they read (E-22), and the reader
names other passages on the same page when asked again (E-10, E-17). A change that is
worth three points cannot be seen between two runs; it can only be seen where both
runs share everything but the change.

## What was tried in D7, each as one experiment

| | what | result |
|---|---|---|
| E-13, E-14 | which of several quotes is cited | two to six points on replay, kept as rules that follow from the challenge's wording; noise |
| E-15 | the judge's prompt without example years | noise; kept (it had to change) |
| E-16 | a second round with typed queries | +1 of 200; off |
| E-10 | the reader with more effort | no gain, no steadier; stays low |
| E-19 | a first query built by code | -7 of 200, a little steadier; off |
| E-20 | never cite a row of a table | -1; not kept |
| E-21 | the base of q, calibrated | no judgement changes; kept |
| E-23 | a second pass with queries worded anew | **+8 of 200, +0.042 (+0.006 to +0.084)**; the default |

## What the plateau was

Selection, not retrieval: the deciding passage is among the candidates for four key
items of five, and the largest loss is a right judgement on a quote that does not
count (16 to 19 key items on either set). Rules about which quote to cite (E-13, E-14,
E-20) move one or two items each and cannot be told from noise. The three quotes that
looked like gaps of the keys were rejected by a verifier: they are quotes the pipeline
should not have cited.

## What broke it

Reading the variance as a resource. If a second run settles what the first left open,
a run can make that second attempt itself, for the open sentences only (E-23). It only
adds judgements, so it can be measured against its own first pass, and there the
interval excludes zero.

## What is left

- The run-to-run difference itself (F-120: 29% of entries are not the same in five
  fresh runs; the limit is 5%). Not solved, and not solvable before the freeze.
- Quotes that do not count: a judge that is asked whether the quote alone states the
  fact, or a reader that returns more than one passage a page. Not tried.

## The five largest causes of the error analysis, one by one (feature F-116)

`docs/ERROR_ANALYSIS_1.md` ranks ten causes. The first five, and what became of each:

| | cause (points lost on dev then) | what was done |
|---|---|---|
| 1 | the latest figure is not among the judged candidates, or only as a row of a table (9); an older candidate is cited beside the right one (3) | The citing: E-13 (the newer and the exact figure first) and E-14 (of two figures of one year the nearer). The retrieval of the latest period: no experiment of its own. E-23's second pass asks for it by other words where the first pass found nothing; a query that names the latest period was not built, because the queries are the model's and the period is in the claim it restates. Skipped for time. |
| 2 | a superlative needs a look at the competitor, and no query looks (6) | E-16: the second round with a query for each rival, measured again on twelve stories: +1 of 200, off. E-23's second pass is the general form and is on. |
| 3 | right judgement, sound quote, wording the key does not list (5) | Sent to a verifier (D-075) on 3 December: all three quotes rejected. Not a gap of the keys; the cause belongs to 1 and 6 (a quote that does not hold what decides). |
| 4 | a superlative red flag is supported from a page that tells the company's history (4) | E-14: a superlative is contradicted only by a quote that names who is ahead; the support from the company's history is the company's voice and cannot support (source policy). |
| 5 | a target stated as the present, judged by the 20% rule and supported (4) | Not done. It needs the judge to tell a target from a result (a definitional contradiction), which is a change of its prompt and a full run of every judgement, about 5 USD, for one key item on dev. Skipped: the budget of the last days went to stability and the second pass. |

