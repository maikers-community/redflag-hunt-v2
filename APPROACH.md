# Approach – Red Flag Hunt (team of three)

Entry point: `analyst.py` (the steps are in `src/redflag/kitrun.py`). Run it with the
project's environment: `make setup`, keys in `.env` or in the shell
(`ANTHROPIC_API_KEY`, and `SERPER_API_KEY` or `BRAVE_API_KEY`), then
`.venv/bin/python analyst.py stories/<story>.json`.

## 1. Search
How does your system find sources for a claim (queries per claim, providers, rate limits)?

An analyst model reads the whole pitch once and states, per sentence, the checkable
claim, its facts (figure, period, definition, direction) and up to three queries. Code
adds two: one built from the words of the sentence, the same in every run, and one
with the year of the reference date, so that the latest figure is looked for. Queries
go to Serper (Brave takes over if Serper refuses; without either key the kit's search
wrapper is used). Per sentence the hits of all its queries are fused and up to 24 pages
are fetched with the kit's fetch helper. What a first pass leaves open is searched a
second time with queries worded anew. Last, every sentence that is open or so far only
found agreement reads the pages that the other sentences fetched: a page found for
one statement often decides another. Four sentences are
worked on at a time; a provider that answers "rate limit" is waited for and retried.

## 2. Sources
Which source beats which, and how does your system decide?

A source policy in data (`src/redflag/source_policy.toml`), applied by code, never by a
model: the Target's own domains (the story's `excluded_domains` and what the company
profile finds), its press releases wherever they are hosted, job advertisements and
social profiles are never cited. A page that only repeats the Target's statement can
contradict and cannot support. Sources have tiers: registers, filings and authorities,
then listed press, analysts and encyclopaedias, then every other independent page;
services that publish modelled estimates are never cited. Where sources disagree, the
decision in code prefers the independent voice, the exact figure, the later dated
figure and the higher tier. A claim to be the largest or the leader is supported only
by a listed source. And where a contradiction can be cited, a sentence is never given
as supported: pages that agree with a pitch are easy to find, and in every case we
could check against a key a sentence with sources on both sides was a red flag.

## 3. Definitions and dates
How do you catch a more favourable definition, a different period or a figure after the reference date?

The judge answers separate questions for every passage: same entity, same metric, same
period, same scope, and copies out the claimed and the source's figure. Code then
applies the 20% rule to the two figures (units, ranges, "more than", percent against
percentage points). A contradiction needs one of three mechanisms: numeric (more than
20% under the same definition), definitional (the passage shows a narrower definition)
or superlative (the passage names who is larger). A claim that names a line ("more than
X") is not supported by a figure below that line, and a figure in another currency
supports nothing. A contradiction that states its period and is later than the supports
overrules them (a listing that still names something as current against a later
report that it ended). Pages published after the reference date are not cited.

## 4. Self-check
What does your step 07 check, and what happens when a quote or a verdict fails?

A quote is cut by code from the stored page text and has to pass the kit's matcher
before a judge ever sees it. Step 07 checks every quote of every entry once more against
the page stored in step 04, with `rfh.match` (on the page, whole words, 6 to 60 words).
A quote that fails is dropped and listed under `dropped`; an entry that keeps no quote
becomes not verifiable. There is no second attempt by a model: a quote is never
re-worded. Before that, every page a quote may be cited from is fetched a second time
without the cache, and a quote that is not on the page again is not cited: some sites
answer one request with the article and the next with a consent page, and the jury's
fetch would then find an invented quote.

## 5. Reproducibility
Which steps are deterministic, where can two runs of your pipeline differ, and what did you do about it?

Deterministic: quote cutting, the 20% rule, the source policy, the decision between
candidates, step 07 and step 08 (a rule in code over the checked judgements), and the
outputs. Not deterministic: the wording of the analyst's queries, search results and
the judge's answers. What we did. (1) One query a sentence is built by code, so two
runs share pages whatever the analyst words. (2) A run reads widely (up to 24 pages a
sentence) and judges every quote it kept, so that the page that decides is not a
matter of rank. (3) Every sentence also reads the pages the others found. (4) What the
reader noted on each page is stored with the page in step 04: a run from step 05 cuts
the same passages from the same pages and asks only the judge again. (5) All decisions
that can be code are code, and an entry without clear evidence stays not verifiable.
Measured on the practice story with `rfh.compare`: three fresh full runs agree in 91%,
91% and 100% of their verdicts and score the same on every key item (13 of 17 each); a
run from step 05 against the run it starts from: 100% of the verdicts, the same screen
verdict. Before these five: fresh runs scored 3, 5 and 9, and agreed in 64% to 91%.

## 6. What did not work
What did you try and drop, and what would you build with one more day?

Dropped after measuring: a stronger reader model (no gain), quoting whole paragraphs
(fewer valid quotes), a second judgement of borderline cases (as many right as wrong),
weighting old figures down by a fixed factor (as many judgements worse as better).
With one more day: direct access to registers and filed accounts, a classification of
sources by kind instead of by list, and three inner runs with a verdict only where none
disagrees.

## Steps you changed

| Step | Changed? | What it does now (one line) |
|---|---|---|
| 01_claims | yes | One claim per sentence with its facts, from an analyst model. In a full run the research loop (search, read, judge, search again for what is open) runs once when this step is asked, and every step stores its part of it |
| 02_plan | yes | The queries that were asked per sentence: one built by code, the analyst's, one with the year of the reference date, and those of the second pass |
| 03_search | yes | The hits of every query, as returned |
| 04_pages | yes | Every page read, fetched with `rfh.fetch`, with its text; with the first page, what the reader model noted on each page (where a claim is spoken to) |
| 05_passages | yes | Per sentence the quotes that code cut where the reader pointed and that `rfh.match` accepted; from step 05 on, cut again from the stored pages and notes |
| 06_judgements | yes | Per sentence a verdict decided by code from the judge's answers on each quote, with up to five quotes that were on their page at a second fetch |
| 07_check | yes | Every quote against the stored page with `rfh.match`; no quote left, no verdict |
| 08_screen | yes | pass, watch or pursue by a rule over the checked judgements, with three findings |
| report | yes | Our analyst report, built from the stored steps alone: verdict with three findings, every statement with what the source says, the open statements with why each is open, and per statement its evidence with the quote marked on its page and the trail of what was searched, read and judged |

Model(s), cost and runtime per story: claude-opus-5-5 (analyst, judge) and
claude-haiku-5-5 (reader); about 1.50 USD and 6 minutes for the practice story.
