"""The verdict (stage S9, brief 6.7, feature F-136): a rule over the entries.

The sentences here are invented; no story of a benchmark set is used (invariant I3).
"""

from __future__ import annotations

import re

import pytest
from hypothesis import given
from hypothesis import strategies as st

from redflag.output import Decision, Entry, Evidence, Judgement
from redflag.verdict import (
    FINDINGS,
    Basis,
    Materiality,
    conclude,
    decide,
    finding,
    host_of,
    materiality,
)

QUOTE = "The register lists a revenue of 3.9 billion euros for the financial year."
URL = "https://www.register.example/companies/1"


def entry(
    sentence_id: str, judgement: str, claim: str = "Target states a figure.", quote: str = QUOTE
) -> Entry:
    wanted = Judgement(judgement)
    evidence = None if wanted is Judgement.NOT_VERIFIABLE else Evidence(URL, quote)
    return Entry(sentence_id, claim, wanted, evidence)


CORE, MARKET, SIDE = Materiality.CORE, Materiality.MARKET, Materiality.PERIPHERAL


# --- How much a claim matters -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("sentence", "expected"),
    [
        ("Target's revenue rose to 4.6 billion euros last year.", CORE),
        ("Der Umsatz stieg im vergangenen Jahr auf 4,6 Milliarden Euro.", CORE),
        ("Le chiffre d'affaires a atteint 4,6 milliards d'euros.", CORE),
        ("Target serves more than 40,000 customers.", CORE),
        ("Die EBIT-Marge liegt bei 18 Prozent.", CORE),
        ("Target is the largest provider in Europe.", MARKET),
        ("Target ist Marktf\N{LATIN SMALL LETTER U WITH DIAERESIS}hrer in Deutschland.", MARKET),
        ("The market for industrial sensors grows by 9% a year.", MARKET),
        ("Der Marktanteil betr\N{LATIN SMALL LETTER A WITH DIAERESIS}gt 25 Prozent.", MARKET),
        ("Target was founded in 1999 in Munich.", SIDE),
        ("Target won the innovation prize twice.", SIDE),
        (
            "Target betreibt Standorte in zehn Staaten.",
            SIDE,
        ),
    ],
)
def test_how_much_a_sentence_matters(sentence: str, expected: Materiality) -> None:
    assert materiality(sentence) is expected


def test_with_both_kinds_of_words_the_first_says_what_the_sentence_is_about() -> None:
    assert materiality("Revenue of 2 billion in a market of 40 billion.") is CORE
    assert materiality("In a market of 40 billion, our revenue is 2 billion.") is MARKET


def test_a_contradicted_superlative_is_a_claim_about_the_market() -> None:
    assert materiality("Target has the most customers of all.", mechanism="superlative") is MARKET
    assert materiality("Target has the most customers of all.") is CORE


def test_the_claim_of_the_entry_counts_where_the_sentence_says_little() -> None:
    assert materiality("It rose again.", "Target's revenue rose.") is CORE


def test_the_order_is_core_before_market_before_the_rest() -> None:
    assert CORE < MARKET < SIDE


# --- Yes or no ----------------------------------------------------------------------------------


def judged(*kinds: tuple[Materiality, str]) -> list[tuple[Materiality, Entry]]:
    return [(kind, entry(f"S{n}", word)) for n, (kind, word) in enumerate(kinds, start=1)]


@pytest.mark.parametrize(
    ("kinds", "decision"),
    [
        ([], "no"),  # nothing was verified
        ([(CORE, "supported")], "yes"),
        ([(SIDE, "supported")], "yes"),
        ([(CORE, "contradicted")], "no"),  # one contradiction of the core economics
        ([(CORE, "contradicted"), (CORE, "supported"), (MARKET, "supported")], "no"),
        ([(MARKET, "contradicted")], "yes"),
        ([(MARKET, "contradicted"), (CORE, "supported")], "yes"),
        ([(MARKET, "contradicted"), (MARKET, "contradicted")], "no"),  # two about the market
        ([(SIDE, "contradicted"), (SIDE, "contradicted")], "yes"),
        ([(SIDE, "contradicted"), (MARKET, "contradicted")], "yes"),
        ([(SIDE, "contradicted")] * 3, "no"),  # three of any kind
        ([(SIDE, "contradicted"), (SIDE, "contradicted"), (MARKET, "contradicted")], "no"),
    ],
)
def test_the_rule_of_the_decision(kinds: list[tuple[Materiality, str]], decision: str) -> None:
    assert decide(judged(*kinds)) is Decision(decision)


def test_entries_that_are_not_verifiable_decide_nothing() -> None:
    entries = [entry("S1", "not_verifiable"), entry("S2", "not_verifiable")]
    verdict = conclude({}, entries)
    assert verdict.decision is Decision.NO and verdict.findings == ()


@given(
    st.lists(
        st.tuples(
            st.sampled_from([CORE, MARKET, SIDE]), st.sampled_from(["supported", "contradicted"])
        ),
        max_size=12,
    )
)
def test_one_more_contradiction_never_turns_a_no_into_a_yes(
    kinds: list[tuple[Materiality, str]],
) -> None:
    before = decide(judged(*kinds))
    for extra in (CORE, MARKET, SIDE):
        after = decide(judged(*kinds, (extra, "contradicted")))
        if before is Decision.NO and kinds:
            assert after is Decision.NO


# --- The findings -------------------------------------------------------------------------------

SENTENCES = {
    "S1": "Target was founded in 1999.",
    "S2": "Target's revenue rose to 4.6 billion euros.",
    "S3": "Target is the largest provider in Europe.",
    "S4": "Target serves 40,000 customers.",
    "S5": "Target has offices in twelve countries.",
}


def test_the_findings_are_the_contradictions_that_matter_most_then_the_supports() -> None:
    entries = [
        entry("S1", "contradicted", "Target was founded in 1999."),
        entry("S2", "supported", "Target's revenue is 4.6 billion euros."),
        entry("S3", "contradicted", "Target is the largest provider in Europe."),
        entry("S4", "contradicted", "Target serves 40,000 customers."),
        entry("S5", "supported", "Target has offices in twelve countries."),
    ]
    verdict = conclude(SENTENCES, entries)
    assert verdict.decision is Decision.NO
    assert [text.split(",")[0] for text in verdict.findings] == ["S4", "S3", "S1"]
    assert "(core economics)" in verdict.findings[0] and "(market)" in verdict.findings[1]
    assert "(peripheral)" in verdict.findings[2]
    fewer = conclude(SENTENCES, [entries[1], entries[2], entries[4]])
    assert [text.split(",")[0] for text in fewer.findings] == ["S3", "S2", "S5"]
    assert fewer.decision is Decision.YES
    assert len(conclude(SENTENCES, entries).findings) == FINDINGS


def test_a_finding_names_its_sentence_the_claim_the_quote_and_the_source() -> None:
    text = finding(
        entry("S2", "contradicted", "Target's revenue is 4.6 billion euros."),
        CORE,
        SENTENCES["S2"],
        Basis("numeric", "4.6 billion euros", "3.9 billion euros"),
    )
    assert text == (
        "S2, contradicted (core economics). Claimed: 4.6 billion euros; found: 3.9 billion "
        "euros. Claim: Target's revenue is 4.6 billion euros. Source, register.example: "
        f'"{QUOTE}"'
    )


@pytest.mark.parametrize(
    "noted",
    [
        Basis("numeric", "4.6 billion euros", "3.5 billion euros"),  # not what the quote says
        Basis("numeric", "5 billion euros", "3.9 billion euros"),  # not what the sentence says
        Basis("numeric", "", "3.9 billion euros"),
        Basis(),
    ],
)
def test_a_value_that_is_not_literally_in_the_entry_is_not_repeated(noted: Basis) -> None:
    """The judge names values in its own words. One that code cannot find in the
    sentence or the claim, and in the quote, stays out of the finding."""
    made = entry("S2", "contradicted", "Target's revenue is 4.6 billion euros.")
    text = finding(made, CORE, SENTENCES["S2"], noted)
    assert "Claimed:" not in text and "3.5" not in text and "5 billion" not in text
    assert QUOTE in text


def test_a_long_quote_is_shown_whole() -> None:
    """Review of D9: what stands in quotation marks is the quote, never a part of it."""
    long = " ".join(f"word{n}" for n in range(80))
    text = finding(entry("S2", "supported", quote=long), CORE, "", Basis())
    assert text.endswith(f'"{long}"')


def test_a_value_counts_as_literal_only_as_whole_words() -> None:
    """Review of D9: "5" is not in "25%", and the claimed value is looked for in the
    claim, which calls the company Target, not in the sentence, which may name it."""
    made = entry("S2", "contradicted", "Target holds 25% of it.", "Its share is 12 percent.")
    assert "Claimed:" not in finding(made, MARKET, "", Basis("numeric", "5", "12"))
    assert "Claimed: 25%; found: 12." in finding(made, MARKET, "", Basis("numeric", "25%", "12"))
    named = Basis("numeric", "Acme's 25%", "12")
    assert "Acme" not in finding(made, MARKET, "Acme's 25% share of it.", named)


@pytest.mark.parametrize(
    ("sentence", "expected"),
    [
        ("Target grew by 300% last year.", CORE),
        ("Target ist im letzten Jahr um 40 Prozent gewachsen.", CORE),
        ("We expanded in order to serve more regions.", SIDE),
        ("Im Ergebnis ist das Unternehmen breiter aufgestellt.", SIDE),
        ("Das Konzernergebnis lag bei 12 Millionen Euro.", CORE),
        ("The order book stands at 2 billion.", CORE),
    ],
)
def test_growth_is_core_economics_and_everyday_words_are_not(
    sentence: str, expected: Materiality
) -> None:
    """Review of D9: the brief names growth among the core economics (6.7)."""
    assert materiality(sentence) is expected


def test_the_source_is_named_by_its_host() -> None:
    assert host_of("https://www.register.example/companies/1") == "register.example"
    assert host_of("https://data.example.org/x?y=1") == "data.example.org"
    assert host_of("not an address") == "not an address"


WORD = re.compile(r"[^\W_]+", re.UNICODE)
#: The words of the form of a finding, which are no facts.
FORM = {
    "contradicted", "supported", "core", "economics", "market", "peripheral",
    "claimed", "found", "claim", "source",
}  # fmt: skip

words = st.lists(
    st.sampled_from(["alpha", "beta", "gamma", "12", "7.5", "Mrd", "percent"]),
    min_size=6,
    max_size=20,
)


@given(
    st.lists(
        st.tuples(st.sampled_from(["supported", "contradicted", "not_verifiable"]), words, words),
        min_size=1,
        max_size=8,
    ),
    st.sampled_from(["", "omega 99", "12", "alpha"]),
    st.sampled_from(["", "omega 99", "7.5", "beta"]),
)
def test_the_verdict_states_no_fact_that_is_not_in_an_entry(
    drawn: list[tuple[str, list[str], list[str]]], claimed: str, found: str
) -> None:
    """Feature F-136: every word of every finding is a word of the entry it names (its
    ID, claim, quote or the host of its address) or of the fixed form. The judge's
    values ("omega 99") get in only where the entry holds them."""
    entries = [
        entry(f"S{n}", judgement, " ".join(claim), " ".join(quote))
        for n, (judgement, claim, quote) in enumerate(drawn, start=1)
    ]
    by_id = {made.sentence_id: made for made in entries}
    basis = {made.sentence_id: Basis("numeric", claimed, found) for made in entries}
    verdict = conclude({}, entries, basis)
    assert len(verdict.findings) <= FINDINGS
    for text in verdict.findings:
        made = by_id[text.split(",")[0]]
        assert made.evidence is not None and made.judgement.value in text
        allowed = {
            word.casefold()
            for part in (
                made.sentence_id,
                made.claim,
                made.evidence.quote,
                host_of(made.evidence.url),
            )
            for word in WORD.findall(part)
        }
        said = {word.casefold() for word in WORD.findall(text)}
        assert said <= allowed | FORM, said - allowed - FORM
    judged_ids = [made.sentence_id for made in entries if made.evidence is not None]
    assert len(verdict.findings) == min(FINDINGS, len(judged_ids))
