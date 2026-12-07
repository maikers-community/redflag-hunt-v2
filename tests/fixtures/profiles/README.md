# Recorded answers for the profile of two dev stories

**Benchmark material. Everything here stays in this private repository.**

For `dev-03` and `dev-08` of `bench/dev`: what the analyst answered for the steps
`claims` and `profile` (`claude-opus-5-5`), and what the search (Serper) listed for the
three queries of the profile step: the company's name, the name with "investor
relations", and the register of its country. Recorded on 2026-11-26 from a run with
`REDFLAG_RESEARCH_ROUNDS=2` and `REDFLAG_RECORD_DIR`, in the form `REDFLAG_REPLAY_DIR`
reads; of what the run recorded, only these answers are kept.

`tests/test_profile.py` builds the profile of each story from them and compares it
with what the story's answer key says of the company (feature F-081). In the second
story the register search lists sister companies of the group, each with its number,
and no result that names the company in full: the profile holds no number then.
