"""Hypothesis strategies shared by the output and schema tests."""

from __future__ import annotations

from hypothesis import strategies as st

from redflag.output import Decision, Entry, Evidence, Judgement, Output, Verdict

sentence_ids = st.integers(1, 999).map(lambda n: f"S{n}")
prose = st.text(max_size=200)
non_blank = st.text(min_size=1, max_size=300).filter(lambda s: bool(s.strip()))

urls = st.builds(
    lambda scheme, host, path: f"{scheme}://{host}{path}",
    st.sampled_from(["http", "https"]),
    st.from_regex(r"[a-z0-9]([a-z0-9-]{0,20}[a-z0-9])?(\.[a-z]{2,8}){1,2}", fullmatch=True),
    st.from_regex(r"(/[A-Za-z0-9_%.~-]{0,20}){0,4}", fullmatch=True),
)

evidence = st.builds(Evidence, url=urls, quote=non_blank)

entries = st.one_of(
    st.builds(
        Entry,
        sentence_id=sentence_ids,
        claim=prose,
        judgement=st.just(Judgement.NOT_VERIFIABLE),
        evidence=st.none(),
    ),
    st.builds(
        Entry,
        sentence_id=sentence_ids,
        claim=prose,
        judgement=st.sampled_from([Judgement.SUPPORTED, Judgement.CONTRADICTED]),
        evidence=evidence,
    ),
)

verdicts = st.builds(
    Verdict,
    decision=st.sampled_from(list(Decision)),
    findings=st.lists(non_blank, max_size=3).map(tuple),
)

outputs = st.builds(
    Output,
    story_id=st.from_regex(r"[A-Za-z0-9._-]{1,40}", fullmatch=True),
    entries=st.lists(entries, max_size=15, unique_by=lambda e: e.sentence_id).map(tuple),
    verdict=verdicts,
)
