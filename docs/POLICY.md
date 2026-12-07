# The decision policy

How a sentence gets its entry (stages S7 and S8, brief 6.6 and 2.2; features F-096,
F-098, F-099, F-100, F-161). The code is `src/redflag/judge.py` (one candidate),
`src/redflag/decision.py` (one sentence) and `src/redflag/pipeline.py` (`_judge`). The
numbers are in `src/redflag/decision.toml`.

**Where it stands on 2026-12-03.** Everything below is built and tested. The estimates
were read against a run on the twelve dev stories (`20261203-dev-e20-base-3`, a replay
of the answers of `20261202-dev-d7-judge6`) with `scripts/calibrate.py`, and one number
was changed after it: the base of q (see "Calibration" at the end). The plot is
`docs/calibration.svg`. The other weights are still set by hand from counts.

## 1. One candidate: the judge and what code makes of its answer

The judge (prompt `judge`, version 5) sees the facts of the sentence, numbered, and one
quoted passage in its paragraph. It answers, in this order:

0. which fact the passage speaks to;
1. same entity; 2. same metric; 3. same period; 4. same geography and scope, each with
   a few words of reason;
5. what the source says, in one sentence;

then its stance (supports, contradicts, neither), and it copies out what its answer
rests on: the claimed figure, the source's figure, the source's period, a competitor the
passage names, the term of the source's own measure, whether a lower value flatters,
and which of the four questions it is not sure of.

Code decides (`judge.decide`):

| Case | Result |
|---|---|
| The passage is the Target's own text | nothing |
| Another entity | nothing |
| Contradicts, numeric | needs all four questions answered "same". Where both figures can be read, `numbers.compare` applies the 20% rule in the direction that flatters; a judge whose arithmetic does not hold is not followed |
| Contradicts, definitional | needs the same entity |
| Contradicts, superlative | needs the same entity, metric and scope |
| Supports | needs all four; needs the page to speak in its own voice (a passage that reports the Target's words, or a filing, cannot support); and where both figures can be read they must not contradict |
| Neither | nothing |

Which direction flatters, and the claimed figure where the judge names none, come from
the typed fact of the claim analysis, not from the judge.

## 2. What the decision weighs: the inputs

Every judged candidate that says something becomes a `Signal`. These are all the
inputs of the two estimates:

| Input | From | Moves p | Moves q |
|---|---|---|---|
| `stance` | the judge, checked by code | a contradiction raises p, a support lowers it | |
| `mechanism` | code (`judge.decide`) | definitional and superlative count less than numeric: code cannot check them by arithmetic | |
| `ratio`, the margin | `numbers.compare`: source value over claimed value | the further below 80%, the more; full weight at 50% | |
| `by_limit` | `numbers.compare` (decision D-053) | "over 100" read as a little over 100 counts less | |
| `tier` | `SourcePolicy.counted_tier`, from the address (source_policy.toml, `[tiers]`) | a higher tier counts more; tier 4 counts nothing | tier 4: q = 0 |
| `independent` | the reader's `speaker`, made more cautious by the source policy | the Target's own word never lowers p: it cannot support | a support that is not independent: q = 0 |
| `doubts`, the confidence in the definition | the judge's `doubts`, of the questions the mechanism needs; plus one when figures were named and code could not compare them | each doubt takes the candidate towards saying nothing | |
| `understates` | `numbers.compare`: the source is more than 20% better than the claim | lowers p further: red flags only overstate | |
| `period_end` | the judge's `source_period`, parsed; where the judge names none, the day the page was published | decides a conflict within a tier, and between equal quotes which is cited | |
| `estimate` | the page is on the list of estimate aggregators in `source_policy.toml`, whatever tier it is weighed as while Q-026 is open | among the candidates of one stance it is the last to be cited (experiment E-13); p is not changed by it | |
| agreement (no field: the other signals) | the other candidates of the sentence | a second source that says the same adds half of the first, a third a quarter | |
| `fact_in_quote` | `evidence.states` on the quote and the copied figure, name or term | | much lower without it |
| `prose` | `evidence.is_prose` | | lower for rows of a table |
| `names_subject` | the Target's names or the named competitor in the quote | | lower without it |

## 3. The estimates

**p**, the probability that the sentence is a red flag given the judged candidates, is a
sum in log-odds:

    logit p = logit(prior) + (what the contradicting candidates are worth)
                           - (what the supporting candidates are worth)

One candidate is worth `contradicts` or `supports`, plus the addend of its tier
(`tier_1`, `tier_2`, `tier_3`), plus those of its mechanism (`definitional`,
`superlative`), of its margin (`margin`, in full at `margin_full` of the claimed value,
nothing at `margin_none`) or of an understatement (`understates`), times `by_limit` if
that applies, times `doubt` for each doubt. A support by a figure below the claimed one
counts in proportion to how far it is from the limit of the 20% rule: nothing at
`margin_none`, in full from `support_full` on (E-28: a rounded figure at 80% may as
well lie below it). A support whose passage reports the Target's own statement is
worth the share `reported` of that, which is 0: it says nothing (E-29). Without evidence p is `prior`. Several candidates on one side are added with the factor
`repeat` for each further one.

**Conflicts** (brief 6.4: the higher tier, then the more recent period, then agreement).
When candidates disagree, the side whose best source is of a lower tier is multiplied by
`overruled`. Within a tier the same happens to the side whose latest period is older by
more than `period_gap_days`. One exception, `counterexample` (E-28): within a tier, where
a candidate contradicts a superlative, the supporting side is the one multiplied,
whatever the periods. A page that names an earlier or a larger one refutes "the
first"; pages that repeat the claim do not confirm it, and a counterexample is by
its nature of an earlier period. And `dated_first` (E-36): within a tier, where
no supporting candidate states the period of its figure (`period_stated`) and a
contradicting one does, the supporting side is the one multiplied. An undated
contradiction is weighed as it always was. And `later_first` (E-41), which comes
before the tiers: a contradiction that states its period and is later, by more than
`period_gap_days`, than every support that states one (or, with `dated_first`, where no
support states one) overrules the supports although one of them is of tier 2. A
support of tier 1 is never overruled this way. And `conflict_is_no_support` (E-41): where
the estimate would give "supported" although a contradiction can be cited, the supports
are set aside: p is estimated from the contradictions alone, and the entry is
contradicted if that carries it and open if not. Not where a source of tier 1
supports, where the contradiction reads a limit as a value, or where its data is older
than the supports' by more than `period_gap_days`. What is left after that is the number of sources on each
side, which the sums hold. So a weaker source never overrules a primary one, not even
three of them.

**q**, the probability that a quote is accepted as valid evidence, is `base` in
log-odds with an addend for each of: the deciding fact is not in the quote
(`fact_missing`); the quote is not running text (`not_prose`); the quote does not name
its subject (`subject_missing`). It is 0 for a quote that may
not carry the judgement at all.

## 4. The rule

With the scorer's points table (read from the scorer, `ScorerPort.points`; nothing of it
is written in the policy):

    EV(contradicted) = caught * q_c * p + true_claim_contradicted * (1 - p)
    EV(supported)    = confirmed * q_s * (1 - p) + red_flag_supported * p
    EV(not_verifiable) = 0

q_c and q_s are the best q among the candidates that may carry that judgement. The
judgement with the highest expected value is given; none when no value is above zero.
There is no threshold in the code. The quote cited is the one with the best q for the
judgement; between equal quotes the higher tier, then the later period, then the order
of research.

**Several facts.** Each fact of the sentence that a candidate speaks to is decided on
its own. The entry reports a contradicted fact (the one worth most); or else the boldest
supported one. If that is not the fact the sentence was researched for, the entry's
claim is the text of the fact that was judged.

The trace has one `policy` event per decided fact: p, q, the expected value, the number
of candidates, the page cited and a sentence with the values of both judgements.

## 5. Where the numbers are from

`src/redflag/decision.toml`, `source`: set by hand on 2026-11-27 from the counts of run
`20261126-dev-d4-final`. That run judged with prompt version 4, which named none of the
inputs above, so the counts give two things only: the prior (42 red flags among 90
sentences) and the worth of one clean candidate (32 of 33 contradictions were red
flags, 2 of 37 supports). The addends and factors are chosen so that the rules of the
brief hold (the tests of `tests/test_decision.py` state each one) and are otherwise
unmeasured.

## Calibration (feature F-093, experiment E-21)

`uv run --frozen python scripts/calibrate.py evals/runs/<run> --plot docs/calibration.svg`
shows, per bin of an estimate, how many key items it holds and what share came true.

**p**, the probability that a key item is a red flag: 74 key items, Brier score 0.073,
mean gap between estimate and outcome 6%. Of the 43 items estimated at 80% or more, 98%
are red flags; of the 25 estimated below 20%, 16%. Nothing was changed.

**q**, the probability that the quote of a right judgement counts: 68 key items. With
the base of 2.2 (in log-odds) the mean estimate of the top bin was 88% and 78% of its
quotes counted: too sure. The simplest correction that works is one number: the base
was moved to 1.5, the difference of the two in log-odds. Brier score 0.186 before, 0.178
after; the estimates now spread over two bins (71% estimated, 89% counted, 18 items;
82% estimated, 74% counted, 47 items). **No judgement of the twelve stories changes**
(116 points with either base): the gain is an estimate that says what it knows, not a
score. q still tells apart too little: what makes a quote not count (a table row that
the stand-in scorer accepts, a period that differs, a sentence that does not name its
subject) is only partly in its inputs.

Why no fitted model: 68 key items of twelve stories, the pipeline developed on eight of
them. Weights are changed by hand, one at a time, each measured on dev (brief 6.1,
principle 5).

## 6. What is not in the policy

- Estimate aggregators (tier 4) are weighed like any unlisted site while
  `REDFLAG_NO_ESTIMATES` is not set (experiment E-07, question Q-026).
- The judge sees five candidates of a sentence at most (three until experiment E-12,
  decision D-076); research finds up to six.
  `REDFLAG_JUDGED_AT_MOST` sets another number for an experiment (E-12).
- A second judgement of borderline cases (E-08, feature F-102) is built and off
  (`REDFLAG_SECOND_JUDGEMENT=1`). A judgement is borderline when the judge had a doubt,
  when the contradiction reads a limit as a value or its source value is above
  `borderline_ratio` of the claimed one, when the quote does not hold the deciding
  fact, or when another candidate says the opposite. The judge is then shown the quote
  alone, without the lines around it. If it does not come to the same judgement by the
  same mechanism, the candidate gets one doubt more and the sentence is decided again.
- Agreement is counted by stance, not by value: two sources that both contradict with
  different figures agree.
