# Checkpoint 2: dev and sealed (milestone D9)

Measured 2026-12-03 with the pipeline as of commit `0434280`, the stand-in scorer,
search by Serper. Sealed: ten stories that no session has read, every answer asked
live (`20261203-heldout-checkpoint-2`, 5.69 USD). Dev: twelve stories from the cache
(`20261203-dev-checkpoint-2-dev`), every answer of it asked live on 2 and 3 December.

| | dev | sealed (checkpoint 2 of 3) | sealed, checkpoint 1 |
|---|---|---|---|
| stories | 12 | 10 | 10 |
| points | 116 of 200 | 105 of 179 | 89 of 179 |
| normalised score (95% interval over stories) | 0.579 (0.476 to 0.680) | 0.585 (0.444 to 0.733) | 0.496 (0.375 to 0.633) |
| red-flag recall | 63% | 58% | 48% |
| true-claim support | 55% | 66% | 59% |
| false contradictions | 7% | 0% | 0% |
| false support | 7% | 2% | 0% |
| abstention | 14% | 15% | 24% |
| invalid quotes | 0 | 0 | 0 |
| acceptable evidence page fetched | 90% | 87% | 86% |
| deciding passage among the candidates | 79% | 80% | 80% |
| judged right, evidence not counted | 16 items | 18 items (143 points if it counted) | 19 items (136) |
| runtime per story, live | fresh run of 3 December: median 223 s, maximum 263 s | median 164 s, maximum 214 s | median 267 s, p95 490 s |
| cost per story at full price | 0.54 USD with the provider's cache | 0.57 USD | 0.92 USD |

## What changed on the sealed set

Sixteen points more than at checkpoint 1 (0.585 against 0.496), ten points of recall,
and nine points less abstention; still no true claim contradicted; one true claim
supported wrongly (2%), where there was none. The sealed score is now that of dev: the
gap of checkpoint 1 (0.57 against 0.50) is gone.

**What this does not show.** One run each. Two fresh runs of the same code differ in a
tenth to a seventh of their judgements (E-18, E-22), and by up to 0.12 on the mean: the
two intervals overlap almost wholly, and the difference between the checkpoints is
inside what two runs of one code differ by. Between the two lie E-14, the judge's
prompt in version 6, the review fixes and the base of q; none of them was measured
beyond noise on dev, and this checkpoint cannot say which of them, if any, did it.

## Where the sealed points are lost now

Of 79 key items: no relevant page retrieved for 9 (22 points), deciding fact not in the
quote for 14 (30 points), abstained where a judgement was due for 5 (15 points). The
largest loss is the one of checkpoint 1: a right judgement on a quote that does not
hold what the key asks for (18 items; 143 points if they counted, against 105).

One checkpoint is left, for day 11.
