"""The Target profile: names from the story, own domains recognised from the names."""

from __future__ import annotations

import pytest

from redflag.target import Description, TargetProfile, identifiers_in


@pytest.mark.parametrize(
    ("name", "url"),
    [
        ("Acme Sensors GmbH", "https://www.acmesensors.de/ueber-uns"),
        ("Acme Sensors GmbH", "https://acme-sensors.com/"),
        ("Acme Sensors GmbH", "https://careers.acme-sensors.com/jobs/123"),
        ("Acme Sensors GmbH", "https://acmesensors-group.co.uk/investors"),
        ("Acme", "https://acme.example/press"),
        ("M\N{LATIN SMALL LETTER U WITH DIAERESIS}ller Optik AG", "https://www.mueller-optik.de/"),
        ("M\N{LATIN SMALL LETTER U WITH DIAERESIS}ller Optik AG", "https://www.muller-optik.com/"),
        ("The Acme Company plc", "http://ACME.co.uk/"),
        ("SAP", "https://www.sap.com/about"),
    ],
)
def test_an_address_that_carries_the_companys_name_is_its_own(name: str, url: str) -> None:
    assert TargetProfile(name).is_own(url)


@pytest.mark.parametrize(
    ("name", "url"),
    [
        ("Acme Sensors GmbH", "https://registry.example/acme-sensors/accounts"),
        ("Acme Sensors GmbH", "https://www.sensor-news.example/acme-sensors-grows"),
        ("Acme Sensors GmbH", "https://en.wikipedia.org/wiki/Acme_Sensors"),
        ("Acme Sensors GmbH", "https://acme.example/"),
        ("SAP", "https://www.sapphire-news.example/"),
        ("SAP", "https://sapling.example/"),
        ("Acme", "https://example.org/"),
        ("Acme", "not a url"),
        ("Acme", ""),
    ],
)
def test_other_addresses_are_not(name: str, url: str) -> None:
    assert not TargetProfile(name).is_own(url)


def test_aliases_count_like_the_name() -> None:
    profile = TargetProfile("Acme Sensors GmbH", ["Acme", "ASG"])
    assert profile.is_own("https://acme.example/")
    assert profile.is_own("https://asg.example/")
    assert profile.names == ("Acme Sensors GmbH", "Acme", "ASG")
    assert profile.name == "Acme Sensors GmbH"


def test_own_domains_are_noticed_as_they_come_by() -> None:
    profile = TargetProfile("Acme Sensors GmbH")
    assert profile.own_domains() == []
    assert profile.observe("https://www.acme-sensors.com/about")
    assert profile.observe("https://shop.acme-sensors.com/")
    assert not profile.observe("https://registry.example/acme")
    assert profile.observe("https://www.acme-sensors.com/press")
    assert profile.own_domains() == ["shop.acme-sensors.com", "www.acme-sensors.com"]


@pytest.mark.parametrize("name", ["", "   ", "Target", "target", "GmbH", "The Company"])
def test_without_a_real_name_nothing_is_known(name: str) -> None:
    profile = TargetProfile(name)
    assert not profile.known
    assert not profile.is_own("https://target.com/")
    assert not profile.is_own("https://company.example/")
    assert profile.scrub("Target has 140 employees.") == "Target has 140 employees."


def test_the_placeholder_is_never_taken_for_a_name() -> None:
    profile = TargetProfile("Target", ["Acme"])
    assert profile.names == ("Acme",)
    assert not profile.is_own("https://www.target.com/")


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Acme Sensors GmbH employs 140 people.", "Target employs 140 people."),
        ("In 2025 acme sensors gmbh grew; ACME did well.", "In 2025 Target grew; Target did well."),
        ("Acme's revenue and Acme Sensors GmbH's staff", "Target's revenue and Target's staff"),
        ("Acme\N{RIGHT SINGLE QUOTATION MARK}s market", "Target's market"),
        ("The Acmeville plant is not Acme.", "The Acmeville plant is not Target."),
        ("Nothing to replace here.", "Nothing to replace here."),
    ],
)
def test_generated_prose_says_target(text: str, expected: str) -> None:
    assert TargetProfile("Acme Sensors GmbH", ["Acme"]).scrub(text) == expected


def test_a_text_also_writes_a_name_without_its_legal_form() -> None:
    profile = TargetProfile("Acme Sensors GmbH", ["Acme Optik Holding GmbH & Co. KG", "Acme"])
    assert profile.written == (
        "Acme Sensors GmbH",
        "Acme Sensors",
        "Acme Optik Holding GmbH & Co. KG",
        "Acme Optik",
        "Acme",
    )
    assert TargetProfile("GmbH").written == ("GmbH",), "a name is never emptied"
    assert TargetProfile("", []).written == ()


def test_the_sites_a_search_is_told_to_leave_out_are_settled_once() -> None:
    """Milestone D4. The company's own sites are found before the sentences are
    researched, and the searches for the sentences leave them out. They are fixed then:
    sentences are researched side by side, and a query must not depend on which of them
    came first."""
    target = TargetProfile("Acme Sensors GmbH", ["Acme"])
    assert target.excluded == ()
    for address in (
        "https://www.acme-sensors.com/about",
        "https://investors.acme-sensors.com/reports",
        "https://acme-sensors.de/karriere",
        "https://registry.example/acme",  # not its own: the name is in the path only
    ):
        target.observe(address)
    assert target.settle() == ("acme-sensors.com", "acme-sensors.de"), "the most seen first"
    assert target.excluded == ("acme-sensors.com", "acme-sensors.de")
    target.observe("https://acme.io/")
    assert target.excluded == ("acme-sensors.com", "acme-sensors.de"), "settled is settled"
    assert "acme.io" in target.own_domains(), "but still known as its own, and never cited"


def test_no_more_than_four_sites_are_left_out_of_a_search() -> None:
    target = TargetProfile("Acme")
    for country in ("com", "de", "at", "ch", "fr", "it"):
        target.observe(f"https://www.acme.{country}/")
    target.observe("https://shop.acme.it/")
    assert target.settle() == ("acme.it", "acme.at", "acme.ch", "acme.com")


# --- What is known of the company beyond its names (stage S2) ---------------------------------


def test_a_profile_keeps_what_is_known_of_the_company() -> None:
    target = TargetProfile("Acme Sensors GmbH")
    assert target.description == Description()
    known = Description("Acme Sensors GmbH", "DE", ("de", "en"), "sensors", ("Beta Sensorik",))
    target.describe(known)
    assert target.description == known


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (
            "Acme Sensors GmbH, Amtsgericht Musterstadt HRB 123456, Sitz",
            {"Handelsregister": "HRB 123456"},
        ),
        ("Amtsgericht Charlottenburg, HRB 12345 B", {"Handelsregister": "HRB 12345 B"}),
        # However a page spaces it: a number is written one way.
        ("Musterstadt HRB\N{NO-BREAK SPACE}123456", {"Handelsregister": "HRB 123456"}),
        ("ACME SENSORS LTD - Company number 01234567", {"Companies House": "01234567"}),
        ("Acme Sensors Inc (CIK: 0001234567) SEC filings", {"SEC": "0001234567"}),
        (
            "Acme Sensors AG, CHE-123.456.789, Musterstadt",
            {"Handelsregister CH": "CHE-123.456.789"},
        ),
        ("Acme Sensors GmbH, FN 123456a, Handelsgericht", {"Firmenbuch": "FN 123456a"}),
        ("LEI: 529900ABCDEFGHIJKL12 Acme Sensors", {"LEI": "529900ABCDEFGHIJKL12"}),
        ("In 2025 the firm employed 140 people. HRB is a register, FN a number.", {}),
    ],
)
def test_register_numbers_are_read_off_a_text(text: str, expected: dict[str, str]) -> None:
    assert identifiers_in(text) == expected


def test_the_first_number_that_a_register_gives_stands() -> None:
    target = TargetProfile("Acme Sensors GmbH")
    assert target.identifiers == {}
    target.note("Acme Sensors GmbH, Amtsgericht Musterstadt HRB 123456")
    target.note("ACME SENSORS GMBH (HRB 99999), and CHE-123.456.789")
    assert target.identifiers == {
        "Handelsregister": "HRB 123456",
        "Handelsregister CH": "CHE-123.456.789",
    }


def test_a_number_counts_only_where_the_company_is_named_in_full() -> None:
    """Found with the first recorded profile: the search for a company's register number
    listed a sister company of the same group first, and its number was taken. A wrong
    number is worse than none."""
    target = TargetProfile("Acme Sensors", ["Acme"])
    target.describe(Description(legal_entity="Acme Sensors SE + Co. KG", country="DE"))
    target.note("Acme International Holding SE, Musterstadt, Commercial register HRB 794421")
    target.note("Acme Sensors Machines SE + Co. KG, Register HRB 778168")
    target.note("Acme Sensors is a company in Musterstadt. HRB 55555")
    assert target.identifiers == {}, "the name alone is not the legal entity"
    target.note("ACME SENSORS SE + CO. KG, Amtsgericht Musterstadt HRA 12345")
    assert target.identifiers == {"Handelsregister": "HRA 12345"}
    # Without a legal entity, the name the story gives has to stand in the text.
    plain = TargetProfile("Acme Sensors GmbH")
    plain.note("Another firm, HRB 99999")
    assert plain.identifiers == {}


@pytest.mark.parametrize(
    "url",
    [
        "https://www.getacmesensors.com/",
        "https://investor.oneacmesensors.com/static-files/1",
        "https://www.weareacme-sensors.example/about",
        "https://joinacmesensors.example/",
    ],
)
def test_a_short_word_before_the_name_is_still_the_companys_own_site(url: str) -> None:
    """A company's site is often its name behind a short word (get, one, join, we are).
    A run of dev gave a fifth of its search results to such a site of the Target's,
    none of which may be cited: the queries did not leave it out (3 December)."""
    profile = TargetProfile("Acme Sensors GmbH")
    assert profile.is_own(url)
    assert profile.observe(url)


@pytest.mark.parametrize(
    ("name", "url"),
    [
        # A long word before the name is another site's name.
        ("Acme Sensors GmbH", "https://www.friendsofacmesensors.example/"),
        # A short name is a part of too many words.
        ("Acme", "https://www.macme.example/"),
        ("Orbit", "https://www.suborbit.example/"),
        # In the path it says nothing, as before.
        ("Acme Sensors GmbH", "https://news.example/getacmesensors"),
    ],
)
def test_a_word_before_the_name_is_not_always_the_company(name: str, url: str) -> None:
    assert not TargetProfile(name).is_own(url)
