# State

Milestone: D11. **The freeze is in force since 6 December (D-109): only defect fixes with a test, and keys.** D7 complete (tag m7), D9 complete (tag m9), D6 complete (m6). D8 — Reliability: 3 of 5 exit entries; open F-120 (stability: 29% measured, 5% allowed) and F-123 (no second model provider, by decision D-087). D5 as built: F-091 open, `m5` not set. D10: 3 of 5 exit entries; open F-139 (Johannes rehearses with the runbook) and F-143 (the freeze)
Last session: 2026-11-30 to 2026-12-05; tags m0 to m4, m6, m7, m9
Kit: not received (shim in use)
Scores: dev (12 stories, 200 points, stand-in scorer): 143, normalised 0.713 (0.614 to 0.812), recall 74%, false contradictions 3.4%, false supports 1.8%, run `20261204-dev-d10-doubts`. **Validation (four stories the rules of this week were not read from, 71 points): 26, normalised 0.37 (0.31 to 0.33 before E-38); 24 of 31 key items judged as the key expects, 10 of them on a quote that counts** (E-37, E-38, D-102). Sealed checkpoint 2 of 3 (10 stories, before the second pass): 105 of 179, 0.585 (0.444 to 0.733), recall 58%; checkpoint 1: 0.496
Runtime and cost: a fresh story 264 s at the median, 373 s at most, 0.68 USD (five stories, 4 December, two passes and the dated query; `20261204-dev-fresh-d10-b`: 39 of 79 points, the five fresh runs before had 29 to 38)
Spend: 7 December €53 (60 USD released by Johannes) · total €200 of €300; at the provider at most 96 USD are left (Johannes, 4 December) (`make spend`)
Next: 1) Johannes: rehearse with the runbook (F-139) 2) nothing live is owed before the freeze; E-04, E-05 and E-09 are open experiments of D7's depth 3) the freeze (F-143) once the rehearsal is done 4) the final sealed checkpoint on day 11, the only one left 5) kit intake when the kit arrives
Provisional: two passes as the default (D-086: measured on dev, unseen by the sealed set); two rules of a conflict (D-095, E-28: read from the sentences they turn); the rule of the verdict (D-083); the second model provider, never run live; the base of q (E-21); everything D5 changed in behaviour; every score until the kit's scorer replaces the stand-in; prices and model names
Open questions: Q-030, Q-028, Q-026, Q-020, Q-021; Q-001 to Q-021 except Q-014

## Where things stand

- **Features: 152 of 178.** `make check`: 3,406 tests; `make test-all` adds 47 injected runs.
- **A second pass** (E-23) is the first change since D5 whose interval excludes zero:
  a sentence that the first pass leaves open is researched again with queries the
  analyst words anew. +8 points of 200 on dev, no more false judgements.
- **Quality** (journal, 3 December; E-24 to E-27): three remedies at the quote and a
  stronger reader gained nothing and are off. Where the 71 lost points are: the journal.
- **The decision** (E-28): a support by a figure near the limit of the 20% rule counts
  for less; a counterexample to a superlative outweighs pages that repeat the claim. +5.
- **4 December**: an own site behind a short word is left out of searches (+0); a quote is widened to the fact its judgement rests on (E-30, E-31, E-33: +6); the judge of a superlative sees the rest of the pitch (E-32: +3); the latest figure (E-34 to E-36: +4).
- **Two runs differ, and that is not solved.** 29% of the entries are not the same in
  five fresh runs (E-22); two runs share a quarter of the pages they read. The runbook
  says: one run a story, a second only after a failure.
- **Three dress rehearsals** from a fresh clone (`make rehearse`), two with a sealed
  story as the unseen one: 164 to 354 s from clone to a valid output, the unseen runs
  174 and 250 s, 3 and 5 of 5 red flags caught, no judgement against a key in the last.
- **The report** says how far an answer carries (D-105): sources behind a judgement, why a
  statement is open, a qualified "yes" (D-106). `make demo`: a company by name.
- **The report** is written at the end of every run; reworked with Johannes on 4 and 5 December.
- **Defects.** Repaired on 3 December: PDFs encrypted with an empty password were
  never read (D-089; effect on points not measured). Open: a cache filled by two
  providers replays only the first one's answers.

## Review of D8 and D9 (3 December)

No blocker, five major and twelve minor findings; the journal says what was done about
each. Left open, each with its reason in decision D-084: two date rules admit a page as
undated that could be one after the cutoff; calls in flight at a switch of the model
provider are costed with the old prices; F-119, F-125 and F-131 pass against checks
narrower than their text.

## For Johannes

- **Event day.** The entry point is `analyst.py` (kit 261206, D-110): `.venv/bin/python analyst.py <story>`; practice story 13 of 17, VALID (E-40 to E-43). Nothing goes to `emercons/redflaghunt` without your word.
- **`docs/ROADMAP.md`**: three quality programmes, the way to a product. E-39 is on (D-108).
- **Rehearse once yourself**, with `docs/RUNBOOK_EVENT_DAY.md` only (F-139); then the freeze.
- **Remembered for kit intake** (D-090): the second judgement of borderline cases is off
  (one case for, one against on dev); turn it on if the kit's scorer punishes a wrong
  contradiction harder than assumed.
- Still open: a copy of `.sealkey`; a story by hand (F-112); Q-030. Keep the lid open during a run.

## Known limits

- Every number rests on one run; two fresh runs differ by up to 0.12 on the mean.
- Two passes were measured on dev only. The last sealed checkpoint is the final one.
- The verdict's thresholds are mine (D-083).
- F-126 stays open by decision (D-081); F-091 because the keys changed since D4.
