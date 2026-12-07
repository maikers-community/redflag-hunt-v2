# Error analysis 1 (milestone D6)

Written 2026-11-30. The basis is run `20261127-dev-d5-final`: the pipeline of D5 as it
stands (commit `a4c00d4`), eight dev stories, 55 key items, 83 of 131 points, replayed
from the cache. Twenty key items did not score in full; together they lose the other 48
points. Each was read in the trace of its run: the claim, the queries, every candidate
the judge saw with its verdict, what the policy chose and what the scorer said.
`evals/runs/20261127-dev-d5-final/report.md` has the table of the twenty.

The run that was meant to be the basis, `20261130-dev-d6-checkpoint1` over the ten
stories verified today, is no measurement: the search provider refused half the
searches of the two new stories for lack of credit (question Q-029). Nothing below
rests on it.

Points are what an item could have scored and did not; a wrong judgement loses its
penalty too (a supported red flag: 3 + 1, a contradicted true claim: 1 + 2). The
category is the one of brief 7.3 that the evaluation assigned, or the one that fits
after reading where the rule's first guess was off.

## The ten largest causes

| # | Cause | Items | Points | Category (brief 7.3) |
|---|---|---|---|---|
| 1 | The latest figure is not among the judged candidates, or only as a row of a table (9 points); an older or weaker candidate is cited beside the right one (3 points, repaired by E-13) | 4 | 12 | query miss and passage missed for the 9, deciding fact missing from quote for the 3 (corrected after E-13; see the text) |
| 2 | A superlative needs a look at the competitor, and no query looks | 2 | 6 | query miss |
| 3 | Right judgement, sound quote, wording the key does not list | 3 | 5 | deciding fact missing from quote |
| 4 | A superlative red flag is supported from a page that tells the company's history | 1 | 4 | independence error |
| 5 | A target stated as the present, judged by the 20% rule and supported | 1 | 4 | period error |
| 6 | The passage names the topic and not the deciding fact | 2 | 4 | deciding fact missing from quote |
| 7 | The fact stands only in rows of a table, or the reader finds nothing | 2 | 4 | passage missed |
| 8 | A true claim is contradicted through an old filing and another metric | 1 | 3 | number error |
| 9 | A page about one brand is refused for a claim about the group; a bound is cited instead | 1 | 3 | entity error |
| 10 | A true claim stays without support although a page states it | 3 | 3 | only inadmissible pages found, over-abstention |
| | | 20 | 48 | |

**1. The older or weaker candidate is cited (12 points).** dev-01 S3, dev-06 S7,
dev-08 S2, dev-08 S11. In each the judge saw four or five passages that contradict the
claim, and the one cited states an older or weaker figure than the key's: an average
of two years ago, a quarter that is two quarters old, a data broker's estimate, a
campaign site's "more than 70". *Corrected the same day, after experiment E-13 looked
at the candidates one by one:* only in dev-08 S11 was this a matter of choice (the
encyclopaedia's exact count of 2026 was judged and not cited; repaired, 3 points). In
dev-08 S2 the key's figure was among the candidates as a row of a table, which the
policy rates below running text. In dev-01 S3 and dev-06 S7 the latest figure was not
among the judged candidates at all: the page that states it was not read. So nine of
the twelve points are a matter of retrieval and of which candidates reach the judge
(nothing ranks candidates by how recent their data is before the judge sees them), not
of the policy. Fix round: a query for the latest period ("2026", the last quarter)
where the first round's figures are older than a year, and the candidate with the
latest data among the five that are judged.

**2. No query looks at the competitor (6 points).** dev-06 S5 ("first"), dev-07 S7
("largest in the world"). The queries ask for rankings and for the company's own
history; none asks when the obvious rivals started or what they process. The judge
then sees passages that name no one ahead and abstains, rightly. The three new
adversarial stories and three of the stories written today are built on this. Fix
round: for a superlative, one query per likely competitor that the first round's pages
name, asking for the competitor's figure or date (a second, targeted round; E-03 found
no gain for a general loop, this is a narrower one).

**3. A sound quote the key does not list (5 points).** dev-02 S9 (a regulator's
"competitors together hold about four percent"), dev-04 S9 ("top 3" where the key has
"ten largest" and "fourth place"), dev-08 S6 (the English sentence with the two margins;
the key has the German words only). These are gaps of the keys, not of the pipeline;
the stand-in scorer is stricter than a reader (U1). They go to a verifier as Q-027's
items did (D-075); until then they count as lost.

**4. A red-flag superlative supported from the company's own history (4 points).**
dev-01 S5. Two passages say that the company invented the product in the year it
names; one passage of another page names the firm that built it a decade earlier. The
policy gave "supported" the higher value (p = 0.03 for a contradiction). For a claim of
"first" or "largest", one named earlier or larger competitor outweighs any number of
pages that repeat the claim: the estimate of p does not know that. Fix round: a
candidate that contradicts a superlative by naming a competitor sets the judgement,
unless another candidate contradicts it about that competitor.

**5. A target as the present state, supported by the 20% rule (4 points).** dev-07 S6
("now runs at a margin above 55%"). The sources give 52 to 53% for the year and 49% for
the half year, all above 80% of 55, so code confirmed that the figures agree; that
55% is the target for 2028 is on a page the run did not read. The 20% rule is the
challenge's rule, so the numeric reading is defensible; what was missed is the
definitional one. Fix round: when the claimed figure equals a figure that a candidate
calls a target, outlook or ambition, the item is definitional; a query for the
company's targets belongs to claims with "now", "today", "already".

**6. The passage names the topic, not the fact (4 points).** dev-08 S7 (the
announcement of a development partnership, without the year the system is due),
dev-06 S2 (a ranking of education apps on one store for a claim about language apps
worldwide). The judgement is right in both; a reader would call the first quote fair
and the second weak. The policy's q does not tell them apart. Fix round: the judge
already copies the source's term; q should fall when the passage does not hold the
deciding term the claim turns on.

**7. Rows of a table, or nothing found (4 points).** dev-04 S6 (the share of staff in
one country: no passage was validated at all), dev-01 S7 (the profit stands in a row
of figures on a register aggregator, cited, and not counted). Quotes over the rows of a
fact box are built and off (Q-020). The first item is a retrieval miss in substance:
the pages with the sentence were not among those read.

**8. A true claim contradicted (3 points).** dev-06 S6. Five candidates: three
support, one with the latest figure; one, a filing of 2022, gives monthly and daily
users in one sentence, and the judge read the claim's figure as the monthly one and
called it a definitional stretch. The policy followed that one (p = 0.96). It is the
only false contradiction of the run and the costliest kind of error. Fix round: a
contradiction that rests on a period two years before the latest supporting candidate
does not outweigh it (the same ordering as cause 1), and a definitional contradiction
needs the claim's own words to name the other measure.

**9. A brand's page refused for the group (3 points).** dev-02 S4. The encyclopaedia's
exact count of countries was judged "neither" because the page is about the main brand
and the claim about the group; the policy then cited a ticket seller's "over 40",
a bound. The count is the group's network in every source. Fix round: the entity
question should accept the brand that carries the metric (the Target profile knows the
brands); and cause 1's preference for the exact figure.

**10. A true claim left without support (3 points).** dev-02 S6 (a bank's customer
magazine states the figure; the passage is in the company's voice), dev-05 S9 (the
only page is a filing with a regulator, which may contradict and not support: D-069),
dev-05 S4 (the pages read give other metrics). One point each; the first two are the
price of rules that protect against false support, and they stay.

## What the loss funnel says

Of 55 key items, 52 had a relevant page retrieved, 48 a passage found, 44 a quote with
the deciding fact, 35 a judgement that scored. Retrieval (causes 2 and 7, part of 10,
and after the correction nine points of cause 1) loses 22 points. Selection among
candidates and what a quote has to hold (the rest of 1, and 3, 6, 9) loses 15.
Judgement and policy proper (4, 5, 8) lose 11. The first reading, that the next
points are in which candidate is cited, was wrong for cause 1: they are in which
candidates reach the judge.

## Found today outside the score

Writing and verifying seventeen stories exercised the same fetch helper, source policy
and number library that a run uses. What their authors and verifiers ran into, each a
defect a run would hit too:

- **A figure with three decimals and a scale word is read a thousand times too large.**
  `parse_quantity("2.446 billion")` gives 2,446 billion, marked ambiguous. An author
  had to write the key's figure in millions to get the ratio right. English pages
  write annual figures this way all the time. (number error; not yet seen to cost a
  point on dev, because the judge copies figures mostly with one or two decimals.)
- **The job-advertisement rule refuses a trade paper's articles.** A sidebar with
  "jetzt bewerben" and "wir suchen" makes every article of that site a job page; three
  stories lost evidence pages to it, and the refusal changes between fetches with the
  rotating teaser. (policy error)
- **The press-release rule refuses an audit office's PDF.** A PDF is one line per page,
  so "for further information" and the company's name stand on one line. (policy error)
- **A long PDF is cut off**, at about sixty pages for a competition authority's
  decision; the section that states the market shares is past the cut. (passage missed;
  experiment E-09)
- **Pages whose text changes between two fetches** (rotating teasers) are common; the
  hash in a key drifts while the quote holds. Harmless for a run, noted for the keys.
- **Regulators and agencies answer 403 or 202** to the fetch helper (several national
  regulators, a securities regulator, two news agencies). (page not retrieved)
- **The search provider's "not enough credits" is read as a bad request**, the run goes
  on with the searches that were answered before, and the second provider, whose key is
  set, is not asked. The evaluation caught it (exit 5, nothing recorded). On the event
  day this would halve a run's research without a word in the output; failover between
  search providers is planned for D8 and should not wait for it. (reliability)

Added on 2026-12-02, from the second half of the authoring:

- **A PDF that is generated at request time carries the day of the fetch** as its date
  and is refused as published after the cutoff (a regulator's print version of a
  release). (policy error)
- **A page's list of its newest articles is read as the page's date**: an article of
  the autumn is refused after the cutoff once the list shows a December day. (policy
  error)
- **The judge's prompt shows real years as examples of a period.** Any story holds
  some year; the test that guards the prompts against the dev set then refuses the
  story. The examples should be placeholders.

## Proposed order for the fix round (D7)

1. Done as E-13 for what the policy can do (3 points). What is left of cause 1: the
   latest period in the queries and among the judged candidates (9 points; searches).
   Causes 8 and 9 stay as described (6 points; no extra call).
2. A named competitor decides a superlative (cause 4; 4 points; no extra call).
3. A targeted competitor query for superlatives (cause 2; 6 points; a few searches).
4. Targets and outlooks as a definitional contradiction (cause 5; 4 points).
5. The number reading with three decimals and a scale word; the two false positives of
   the source policy (no points on dev yet, defects in parts that must not be wrong).
6. Failover of the search provider on a refusal for lack of credit.

Each is one experiment with a paired comparison on dev (brief 7.4). The keys' gaps of
cause 3 go to a verifier first, so that the fix round is not measured against them.
