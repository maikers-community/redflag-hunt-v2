# Pages kept from live runs

**Exercise material. Everything here stays in this private repository.**

Three pages as live runs fetched them on 2026-11-26, in the form a recording holds them
(`src/redflag/record.py`). They are kept apart from the recordings of whole runs in
`../recorded/`, because those are replaced when the pipeline changes and these must not
be: tests are written against their text.

- Two encyclopaedia pages that state a number of employees in a fact box, a line of
  three or four words. One of them states it again in a sentence, the other does not.
  The first live runs missed two red flags on them (feature F-178, decision D-051).
- The text of a PDF with words broken at line ends ("Pro- zent", feature F-062).
