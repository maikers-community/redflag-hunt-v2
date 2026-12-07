"""The domain guide (brief 6.6, feature F-101): how pitches stretch the truth.

``docs/DOMAIN.md`` covers every type of claim in the table of brief 6.6: the typical
stretch, the mechanism, what settles it, and words that give it away in English and in
German.
"""

from __future__ import annotations

import re

from tests.conftest import REPO_ROOT

GUIDE = (REPO_ROOT / "docs" / "DOMAIN.md").read_text(encoding="utf-8")
BRIEF = (REPO_ROOT / "docs" / "MASTERPLAN.md").read_text(encoding="utf-8")
PART = GUIDE.split("## How pitches stretch the truth, and what settles each case")[1]
#: The claim types as the guide heads them, by the words the brief's table uses.
TYPES = {
    "Market size": "Market size",
    "Market growth": "Market growth",
    "Customers and users": "Customers and users",
    "Revenue": "Revenue",
    "Growth": "Growth of the company",
    "Profitability": "Profitability",
    "Headcount": "Headcount",
    "Market position": "Market position",
    "Geography": "Geography",
    "Funding and valuation": "Funding and valuation",
    "Partners and customers": "Partners and customers",
    "History and credentials": "History and credentials",
}


def sections() -> dict[str, str]:
    found = re.split(r"^### (?:\d+\. )?(.+)$", PART, flags=re.MULTILINE)
    return dict(zip(found[1::2], found[2::2], strict=True))


def test_the_types_are_those_of_the_briefs_table() -> None:
    table = BRIEF.split("| Claim type | Typical stretch | What settles it |")[1].split("\n\n")[0]
    rows = [line.split("|")[1].strip() for line in table.splitlines()[2:] if line.startswith("|")]
    assert rows == list(TYPES)


def test_every_type_has_its_stretch_its_mechanism_what_settles_it_and_both_languages() -> None:
    written = sections()
    for heading in TYPES.values():
        assert heading in written, heading
        text = written[heading]
        for part in ("**Stretch:**", "**Mechanism:**", "**Settles it:**"):
            assert part in text, f"{heading}: {part}"
        assert re.search(r"numeric|definitional|superlative", text), heading
        for language in ("English", "German"):
            hints = re.search(rf"\*\*{language}:\*\* (.+?)(?=\n- \*\*|\n\n|\Z)", text, re.DOTALL)
            assert hints is not None, f"{heading}: no hints in {language}"
            assert len(re.findall(r'"[^"]+"', hints.group(1))) >= 5, f"{heading}: {language}"


def test_the_three_mechanisms_are_each_named_for_some_type() -> None:
    mechanisms = " ".join(line for line in PART.splitlines() if line.startswith("- **Mechanism:**"))
    for mechanism in ("numeric", "definitional", "superlative"):
        assert mechanism in mechanisms
