# Demo script

Two minutes, one claim from the story to its evidence (brief, section on the event day).
The company is called "Target" throughout. Nothing here names a company or a figure:
which claim is shown is chosen on the day, from the report of the run that was submitted.

## Before

- Open `out/<story>/latest/report.html` of the submitted run in a browser, full screen.
  It needs no network.
- Choose the claim beforehand. A good one:
  - is **contradicted**, about the core economics (it is then the first finding);
  - has a quote that states the figure in one sentence of running text;
  - comes from a source of tier 1 or 2, whose name the room knows;
  - shows a deviation in the card ("the source's figure is N% below the claimed one").
- Read the quote on its page once (the link in the card), so that the page is what the
  card says it is.
- Have a second claim ready, a **supported** one, in case a question asks for it.

## The two minutes

| time | on screen | say |
|---|---|---|
| 0:00 | the verdict panel | "This is what the system returned for the unseen story: would it take Target to the next stage, yes or no, and the three findings that matter most. It ran for about four minutes and cost about half a dollar." |
| 0:20 | the story, sentences marked by colour | "The story is the entry point. Red is contradicted, green is supported, grey is not verifiable. Grey is a decision too: a wrong contradiction costs more than silence, so the system says nothing where the evidence is thin." |
| 0:40 | click the chosen sentence: its claim card | "One claim. Target says this. The source says that. Side by side: claimed, found, the deviation, and the rule that makes it a red flag." |
| 1:00 | the quote, highlighted in its page | "This is the line, where it stands on the page. No model wrote these words: code cut them out of the fetched text and checked them against it. A quote that cannot be checked never leaves the system." |
| 1:20 | the row "Why it counts" | "And why this source counts: who it is, that it speaks in its own voice, and when it was published. Target's own pages and press releases are never cited; a page that repeats what Target says can contradict a claim but not support it." |
| 1:40 | the research trail, scrolled once | "Below is the trail: what was searched, what was read, what was set aside and why. Every step of every run is on file." |
| 1:50 | back to the verdict | "It was built in the two weeks before today, which the organiser allowed. On our own benchmark it finds about six of ten red flags, and it tells us where it loses the rest." |

## Three candidate paths

The table above is the frame; which claim fills it is chosen from the report of the
submitted run. Three kinds of claim, in the order of preference. Each path is two
clicks at most: the sentence in the story, and (only to show the page itself) the link
of the source.

### Path A: a figure that is stretched (numeric)

- **The claim:** a figure of the core economics (revenue, profit, customers) that the
  source puts more than a fifth lower. In the report: a red sentence, mechanism
  "numeric", the first finding of the verdict.
- **Clicks:** the sentence in the story (its card opens, with the quote marked in its
  page). Optional second click: the source's address in the row "Source".
- **Say** (after the opening of the table): "Target states this figure. The register
  [or: the statistics office, the paper] states that one, for the same company, the
  same measure and the same year. That is N per cent below the claim; from a fifth on
  we call it a red flag. Code compared the two numbers, not a model. Here is the
  sentence on its page."
- **Choose it when** the row "Deviation" shows a percentage and the quote holds the
  figure in one sentence of running text.

### Path B: "the largest", and someone else is (superlative)

- **The claim:** Target calls itself the largest, the leading or the first in a market,
  and a source names who is ahead. In the report: a red sentence, mechanism
  "superlative", a finding about the market.
- **Clicks:** the sentence in the story; the card shows the quote that names the
  competitor.
- **Say:** "Target says it is the largest in this market. This source names another
  company as the largest, in the same market and by the same measure. One named
  competitor ahead is enough to contradict a superlative; the system does not need
  Target's own figure for it. Note what it does not do: it never searches for the
  claimed number, because a stretched number is not in any independent source. It
  searches for the ranking."
- **Choose it when** the quote names the competitor and the market in one sentence,
  and the room knows the competitor.

### Path C: a wider measure sold as a narrower one (definitional), or a true claim

- **The claim:** registered users presented as customers, an order intake presented as
  revenue, a forecast presented as today; mechanism "definitional". Or, if the run has
  none: a bold claim that is **supported**, to show that the system does not only
  contradict.
- **Clicks:** the sentence in the story; in the card the rows "Claimed" and "Found"
  stand side by side.
- **Say (definitional):** "Target gives this number as its customers. The source gives
  the same number, and calls it registered accounts. The number is right and the word
  is not: that is the third kind of red flag, and the hardest to find, because nothing
  is wrong with the figure."
- **Say (supported):** "Not every bold claim is stretched. Target says this, and an
  independent source in its own voice says the same, within a few per cent. The system
  marks it green and shows why this source may support a claim: it is not Target's
  own text and not a report of what Target says."
- **Choose it when** paths A and B have no clean quote, or as the second claim if a
  question asks for one.

## If asked

- **"Does it make up quotes?"** No quote leaves the system unless code found it in the
  text of the fetched page. That is tested, and audited after every run.
- **"How good is it?"** State the numbers of the README as they are, with their date:
  the share of points on our own stories and on the sealed ones, and that a tenth of
  the judgements change between two runs.
- **"Why is this sentence grey?"** Open its card: the trail says what was found and why
  it did not count.
- **"What does it cost, how long does it take?"** The run facts under the title.

## Not in the demo

No second story, no terminal, no live run: the network of the room is not ours. If the
report cannot be opened, `make inspect OUT=out/<story>` shows the same entries as text.
