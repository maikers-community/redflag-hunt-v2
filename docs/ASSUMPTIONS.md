# Assumptions

What is not known until the organiser's starter kit arrives, and what the system
assumes in the meantime (brief, section 3). Kit intake sets every row to `confirmed` or
`refuted` and names the kit file that settles it. The last column is the status:
`open`, `confirmed` or `refuted`.

U1 matters most. If the key expects one specific value, two correct contradictions from
different sources are not equally good, and evidence selection has to prefer the value
a careful human would most likely have found: the primary source first, then the most
widely reported figure.

| ID | Unknown | Working assumption | Where it is encoded | Status |
|---|---|---|---|---|
| U1 | How the final matcher decides that a quote "contains the deciding fact" (a specific value? any value that contradicts? a specific URL?) | The quote must contain the key's value after normalisation; the URL is not constrained. | `kit_shim/scorer.py`: a key item says in `must_state` what a quote has to state, and a quote from any admissible page that states it counts. The evidence code checks the same thing with the fact the reader names (D-051). At kit intake: read how the kit's scorer and key do it, and convert the keys | open |
| U2 | Story file format; whether the company is named in the text or in metadata | Sentences with IDs in JSON or plain text; both placements are supported. | `src/redflag/story.py` (accepts several JSON layouts and text markers; keeps IDs as written) | open |
| U3 | Output schema | Per sentence: ID, claim, judgement, evidence (URL, quote); plus verdict (decision, three findings). | `kit_shim/output.schema.json`, `src/redflag/output.py` | open |
| U4 | Exact run command and output location | `./run <story_path>`, outputs under `out/`. | `run`, `src/redflag/cli.py` (`out/<story>/<run>/output.json`) | open |
| U5 | Word counting and normalisation in the matcher | Whitespace-separated words; case, spacing, accents and number formats normalised. | `kit_shim/matcher.py`: white-space words, 6 to 60; case, spacing and accents normalised; number formats follow in D2. A quote has to start and end at a word of the page. Our own quotes have 12 to 45 words (`src/redflag/evidence.py`) | open |
| U6 | Which search backend the wrapper uses; whether other search providers are allowed | Other providers are allowed ("any provider"). | `src/redflag/providers/serper.py` is the first adapter (D-044); the kit's own wrapper is unknown (`kit_shim/search.py` only says so) | open |
| U7 | Fetch helper behaviour for PDFs, redirects, script-heavy pages, caching | Static HTML and PDF text; no script rendering. | `kit_shim/fetch.py` and `kit_shim/extract.py` (D-041): one line per block of text, PDF one line per page, no scripts | open |
| U8 | Blocklist contents | Unknown; loaded from the kit at runtime. | Not encoded yet (D2 source policy has a blocklist hook) | open |
| U9 | Whether several evidence items per sentence are allowed; whether `not_verifiable` carries evidence | One evidence item per judged entry; none for `not_verifiable`. | `kit_shim/output.schema.json`, `Entry` in `src/redflag/output.py` | open |
| U10 | Whether the verdict is scored | Not in the points; visible to the jury. | Placeholder verdict is "no" with no findings | open |
| U11 | Languages | Story in English; sources in English or German, quotes never translated. | Story reader handles UTF-8, UTF-16 and Windows-1252 | open |
| U12 | What counts as a crash | Non-zero exit, missing or invalid output, or exceeding 20 minutes. All three are guarded. | `run`, `src/redflag/cli.py`, `src/redflag/deadline.py` | open |
| U13 | How the "Target" rule applies to output fields | Generated prose says "Target"; quotes and URLs stay verbatim. | `TargetProfile.scrub` replaces the company's names in every claim (`src/redflag/target.py`); the prompts ask for "Target" as well. A test over all generated prose arrives with D9 | open |
| U14 | How "later pages do not count" is checked | A publication date after 2026-11-30 makes a page inadmissible. | Not encoded yet (D2) | open |
| U15 | The base of the 20% deviation | Relative to the claimed value: contradicted when the source is below 80% of the claim. The challenge document's example agrees ("claimed 25%, source below 20%"). | Not encoded yet (D2 number library) | open |
| U16 | How the event-day outputs are handed in (upload, or commit to the repository) | Handed in as files; `out/` stays out of git. | `.gitignore`; question Q-008 | open |
| U17 | How fast the kit's fetch helper and search wrapper are (the challenge says the kit baseline runs "end to end in 15 minutes") | Unknown; to be measured at kit intake before the deadline regime is tuned. | Not encoded | open |
| U18 | Whether the Anthropic API takes the requests the client sends (API version `2026-10-21`, `output_config.effort`, `output_config.format`, the refusal fallback) | As the API reference bundled with Claude Code on 2026-11-26 describes it. | `src/redflag/providers/anthropic.py` (D-042). Confirmed by the live runs of 2026-11-26: 55 of 56 model calls with both models were answered, with the answer format, the effort setting and the refusal fallback; one got no answer in 60 seconds (D-049). Not exercised: a refusal, and an answer cut off at the token limit | confirmed |
| U19 | Whether Serper takes the request the adapter sends (POST, key in `X-API-KEY`, `q` and `num`) | As the service has documented it for years; the response shape is from serper.dev. | `src/redflag/providers/serper.py` (D-044). Confirmed by the live runs of 2026-11-26: 30 searches answered (D-049) | confirmed |
| U20 | The exchange rate between the USD that providers charge and the EUR of the budget | One dollar counts as one euro. | `EUR_PER_USD` in `src/redflag/runlog.py`; question Q-016 | open |
| U21 | Whether the kit's fetch helper refuses addresses that are not public, follows redirects safely and limits size and time | Unknown. Until it is known, the checks of this repository have to stay in front of whatever fetches. | Today they live in `src/redflag/net.py` and `kit_shim/fetch.py`, and `assemble` hands `kit.fetch` to the pipeline as it is. At kit intake: keep an address check in front of the kit's helper, and re-check the Target rule on the address a redirect led to (D-047) | open |
| U22 | Whether the kit's matcher takes a quote that runs over a line break of the page text | It does. "Matching normalises ... spacing", and a line break is spacing. Such a quote is cut letter for letter, its line breaks included, so it matches under any normalisation that treats quote and page alike. | `QUOTE_OVER_ROWS` in `src/redflag/evidence.py`, which is `False`: such quotes are built and switched off until Johannes has answered question Q-020 (D-051). They would be used only for a fact in a line too short to quote, the row of a fact box, when the page states it nowhere in running text. At kit intake: give the kit's matcher a quote of two lines, whatever the switch says | open |
| U23 | Whether the kit's fetch helper tells when a page was published | Unknown. The stand-in reads it from the meta tags of a page and from the properties of a PDF, which the text of a page does not keep. | `FetchedPage.published`, `kit_shim/fetch.py`, `src/redflag/pubdate.py` (D-052). Without it the day comes from a date line near the top of the text or from the date the search engine shows, and a page that states its day nowhere else passes the cutoff rule unchecked. At kit intake: if the helper gives only text, decide whether the markup is fetched a second time for the date | open |
| U24 | Whether the kit names its blocklist as sites, as addresses or otherwise | Sites (`example.com`, with everything below) and addresses that start with an entry. | `Kit.blocklist`, `SourcePolicy` in `src/redflag/sources.py` (D-052). At kit intake: fill `Kit.blocklist` from the kit's list in the adapter, and extend the matching if the list has another form | open |
| U25 | How the penalty for a quote that is not on its page combines with the rest of the table | It is added to what the entry scores otherwise (a red flag marked supported with such a quote: -1 - 3), it applies to every entry, also for a sentence that is no key item, and a quote that the matcher refuses for its length counts as not on its page. | `kit_shim/scorer.py`, `tests/test_scorer.py`. At kit intake: read the kit's scorer; the system never emits such a quote (invariant I1), so the reading changes scores only if I1 is broken | open |
| U26 | What the organiser's scorer knows about a cited page besides its text | Only the address and the text, as the stand-in's interface has it. So the stand-in scorer cannot refuse a page for the day it was published or for the address it redirects to, which a run can (`SourcePolicy.assess_page`), and it takes the company's own site from the key's `own_domains` by the host of the cited address alone. | `kit_shim/scorer.py`, `ScorerPort.score(output, key, pages)` | open |
| U27 | Whether what a company filed with a register or a regulator may be cited | Yes, to contradict and never to support, whoever filed it: brief 6.4 names registers and filed accounts as the first tier, and a filing is the company's own statement on a page it does not control. A press release filed as an exhibit stays a press release. | `official_register` in `src/redflag/source_policy.toml`, `tests/test_sources.py` (D-062, D-069; Q-024 is answered). At kit intake: read what the rules and the blocklist say about filings; the rule is one table | open |

## What the challenge document adds

Read on 2026-11-25 (`docs/challenge/`). It agrees with section 2.1 of the brief. Not in
the brief: the baseline "running end to end in 15 minutes", and "Details in the kit
README" for the scoring. Rows U15 to U17 were added from that reading.

Rows U18 to U20 came with the providers of D1, row U21 from the review of D1. U18 and
U19 are about providers, not about the kit, and were settled by the first live runs.
Rows U22 to U24 came with the evidence code and the source policy of D2.
Row U25 came with the stand-in scorer of D3.
Row U27 came with the source policy's rule for registers in D4.
