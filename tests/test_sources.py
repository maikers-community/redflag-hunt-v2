"""The source policy (brief 6.4, features F-059 and F-060).

Which pages may be cited, and for what. The rules live in a data file with one line of
rationale each. Every rule has cases here, in English and in German, and a rule that is
added to the file without a case fails a test.
"""

from __future__ import annotations

import re
from datetime import date

import pytest

from redflag.interfaces import FetchedPage
from redflag.sources import ADMISSIBLE, Admissibility, Assessment, SourcePolicy
from redflag.target import TargetProfile

UE = "\N{LATIN SMALL LETTER U WITH DIAERESIS}"
AE = "\N{LATIN SMALL LETTER A WITH DIAERESIS}"
OE = "\N{LATIN SMALL LETTER O WITH DIAERESIS}"
TODAY = date(2026, 12, 6)
POLICY = SourcePolicy.load(today=lambda: TODAY)
#: The policy with the rule for estimate aggregators switched on (experiment E-07).
STRICT = SourcePolicy.load(today=lambda: TODAY, cite_estimates=False)
TARGET = TargetProfile("Acme Sensors GmbH", ["Acme Sensors"])
NEWS = "https://www.tagblatt.example/wirtschaft/sensoren-2025"
FULL, CONTRA, NONE = Admissibility.FULL, Admissibility.CONTRADICTION_ONLY, Admissibility.NONE


def page(text: str, url: str = NEWS, *, published: str | None = None) -> FetchedPage:
    return FetchedPage(url, url, ok=True, text=text, status=200, published=published)


ARTICLE = (
    "Tagblatt\n"
    "Wirtschaft\n"
    "Sensorhersteller w" + AE + "chst\n"
    "Der Markt f" + UE + "r Industriesensoren ist 2025 um elf Prozent gewachsen. Das zeigen die"
    " Zahlen des Verbands der Sensorhersteller, die der Redaktion vorliegen.\n"
)

# --- The file ----------------------------------------------------------------------------


def test_every_rule_says_in_one_line_why_it_exists() -> None:
    assert POLICY.version == 1
    assert len(POLICY.rules) >= 9
    for name, rule in POLICY.rules.items():
        assert re.fullmatch(r"[a-z_]+", name)
        assert rule.admissibility in (CONTRA, NONE), name
        assert len(rule.rationale.split()) >= 8 and "\n" not in rule.rationale, name
        assert rule.rationale.endswith("."), name


def test_the_cutoff_is_the_day_the_brief_names() -> None:
    assert POLICY.cutoff == date(2026, 11, 30)


def test_no_company_is_named_in_the_file() -> None:
    """Invariant I3. The lists hold services, and ``{name}`` stands for the Target."""
    text = SourcePolicy.path().read_text(encoding="utf-8")
    assert "{name}" in text
    for company in ("acme", "fielmann", "apollo", "greggs"):
        assert company not in text.casefold()


def test_a_file_with_an_unknown_admissibility_or_without_a_rationale_is_refused() -> None:
    good = {"version": 1, "cutoff": date(2026, 11, 30), "rules": {}}
    assert SourcePolicy(good).rules == {}
    for rule in (
        {"admissibility": "sometimes", "rationale": "Because."},
        {"admissibility": "none"},
    ):
        with pytest.raises(ValueError, match="source policy"):
            SourcePolicy({**good, "rules": {"odd": rule}})
    with pytest.raises(ValueError, match="source policy"):
        SourcePolicy({**good, "rules": {"odd": "not a table"}})
    with pytest.raises(ValueError, match="cutoff"):
        SourcePolicy({"version": 1, "rules": {}})


def test_a_file_that_lacks_a_rule_still_lets_no_such_page_through() -> None:
    """The refusals are in the code. The file says why, and holds the lists."""
    bare = SourcePolicy({"version": 1, "cutoff": date(2026, 11, 30), "rules": {}})
    own = bare.assess_url("https://www.acme-sensors.com/", TARGET)
    assert (own.admissibility, own.rule) == (NONE, "target_domain")
    late = bare.assess_page(page(ARTICLE, published="2026-12-24"), TARGET)
    assert (late.admissibility, late.rule) == (NONE, "after_cutoff")
    assert bare.assess_page(page(ARTICLE), TARGET) == ADMISSIBLE
    assert bare.assess_passage("Laut Unternehmen stieg der Umsatz.", TARGET) == ADMISSIBLE


# --- Addresses -----------------------------------------------------------------------------

BY_ADDRESS: dict[str, list[tuple[str, Admissibility]]] = {
    "target_domain": [
        ("https://www.acme-sensors.com/about", NONE),
        ("https://investors.acmesensors.de/annual-report-2025.pdf", NONE),
        ("https://registry.example/companies/acme-sensors", FULL),
    ],
    "social_profile": [
        ("https://www.linkedin.com/company/acme-sensors/", NONE),
        ("https://de.linkedin.com/company/acme-sensors-gmbh", NONE),
        ("https://x.com/acmesensors", NONE),
        ("https://www.youtube.com/@AcmeSensors", NONE),
        ("https://www.xing.com/pages/acme-sensors", NONE),
        ("https://www.kununu.com/de/acme-sensors", NONE),
        ("https://www.facebook.com/acmesensors/about", NONE),
        ("https://www.linkedin.com/company/acme-sensors/posts/?feedView=all", NONE),
        ("https://x.com/acmesensors/status/123456", NONE),
        ("https://www.youtube.com/c/AcmeSensors/videos", NONE),
        ("https://www.instagram.com/acmesensors/", NONE),
        ("https://www.linkedin.com/company/verband-der-sensorhersteller/", FULL),
        ("https://www.linkedin.com/posts/acme-sensors_activity-123-abc", NONE),
        # What someone else posts about the Target is not the Target's profile.
        ("https://www.facebook.com/Tagblatt/posts/acme-sensors-has-more-plants-than-ever", FULL),
        ("https://www.linkedin.com/posts/janedoe_acme-sensors-grows-activity-123", FULL),
        ("https://www.linkedin.com/in/jane-doe/", FULL),
        # Where the address does not say whose page it is, it may be the Target's.
        ("https://www.facebook.com/100063703086121/posts/acme-sensors-overtakes/1234/", NONE),
        ("https://www.facebook.com/profile.php?id=123", NONE),
        ("https://www.instagram.com/p/Cabc123/", NONE),
        ("https://www.youtube.com/watch?v=abc", NONE),
        ("https://www.linkedin.com/pulse/sensors-are-growing-jane-doe", NONE),
        ("https://www.linkedin.com/posts/", NONE),
        ("https://www.kununu.com/de", NONE),
        ("https://notlinkedin.com/company/acme-sensors", FULL),
    ],
    "job_ads": [
        ("https://www.stepstone.de/stellenangebote--Ingenieur-Muenchen--123.html", NONE),
        ("https://boards.greenhouse.io/sensorfirma/jobs/123", NONE),
        ("https://de.indeed.com/viewjob?jk=abc", NONE),
        ("https://www.glassdoor.co.in/Location/All-Sensorfirma-Office-Locations-E1.htm", NONE),
        ("https://www.glassdoor.de/Bewertungen/Sensorfirma-Bewertungen-E1.htm", NONE),
        ("https://www.linkedin.com/jobs/view/sensor-engineer-123", NONE),
        ("https://www.maschinenbau.example/stellenangebote/ingenieur-sensorik", NONE),
        ("https://www.maschinenbau.example/en/vacancies/engineer", NONE),
        ("https://jobs.maschinenbau.example/ingenieur", NONE),
        ("https://karriere.maschinenbau.example/", NONE),
        # A news site files its reports on staff cuts under "Karriere" or "jobs".
        ("https://www.tagblatt.example/karriere/sensorhersteller-baut-stellen-ab/123", FULL),
        ("https://www.daily.example/business/jobs/sensor-maker-cuts-staff/", FULL),
        ("https://www.maschinenbau.example/en/careers/", FULL),
        ("https://www.tagblatt.example/wirtschaft/jobs-report-2025", FULL),
        ("https://www.tagblatt.example/wirtschaft/karrieren-in-der-sensorik", FULL),
    ],
    "press_release": [
        (
            "https://www.prnewswire.com/news-releases/acme-sensors-reports-record-year-301.html",
            NONE,
        ),
        ("https://www.presseportal.de/pm/12345/acme-sensors-gmbh-waechst", NONE),
        ("https://www.businesswire.com/news/home/2026/en/Acme-Sensors-Opens-Plant", NONE),
        ("https://www.investegate.co.uk/announcement/rns/acme-sensors--acs/q3-update/91418", NONE),
        ("https://finance.example/press-release/acme-sensors-opens-plant", NONE),
        ("https://finance.example/markets/pressemitteilungen/acme-sensors-gmbh-waechst", NONE),
        ("https://finance.example/markets/acme-sensors-opens-plant", FULL),
        ("https://www.londonstockexchange.com/news-article/ACS/q3-update/16700000", FULL),
        ("https://www.presseportal.de/pm/12345/6789", FULL),
        ("https://www.prnewswire.com/news-releases/sensor-association-publishes-report.html", FULL),
        ("https://www.prnewswire.com/news-releases/acme-sensorsystems-inc-opens-plant.html", FULL),
    ],
    "estimate_aggregator": [
        ("https://www.zoominfo.com/c/acme-sensors-gmbh/123456", NONE),
        ("https://rocketreach.co/acme-sensors-profile_b5c1", NONE),
        ("https://growjo.com/company/Acme_Sensors", NONE),
        ("https://www.reveliolabs.com/companies/acme-sensors/employees", NONE),
        ("https://www.owler.com/company/acmesensors", NONE),
        # A page that looks alike in its address and is another service.
        ("https://www.zoominfo.com.example/c/acme-sensors", FULL),
        ("https://www.tagblatt.example/wirtschaft/zoominfo-schaetzt-umsatz", FULL),
    ],
}


@pytest.mark.parametrize(
    ("rule", "url", "expected"),
    [(rule, url, expected) for rule, cases in BY_ADDRESS.items() for url, expected in cases],
)
def test_what_an_address_says_about_a_page(rule: str, url: str, expected: Admissibility) -> None:
    assessment = STRICT.assess_url(url, TARGET)
    assert assessment.admissibility is expected
    if expected is NONE:
        assert assessment.rule == rule
        assert assessment.reason.startswith(POLICY.rules[rule].rationale)
    else:
        assert assessment == ADMISSIBLE


def test_a_page_is_judged_by_where_its_text_came_from() -> None:
    """A short link that leads to the company's own site."""
    redirected = FetchedPage(
        "https://short.example/x", "https://www.acme-sensors.com/news", ok=True, text=ARTICLE
    )
    assessment = POLICY.assess_page(redirected, TARGET)
    assert (assessment.admissibility, assessment.rule) == (NONE, "target_domain")


def test_a_blocklist_names_sites_and_addresses() -> None:
    policy = SourcePolicy.load(
        blocklist=["Blocked.example", " ", "https://news.example/forbidden/", "www.also.example"]
    )
    assert policy.assess_url("https://also.example/x", TARGET).rule == "blocklist"
    for url in (
        "https://blocked.example/",
        "https://www.blocked.example/a/b",
        "https://news.example/forbidden/page.html",
        "HTTPS://NEWS.example/forbidden/",
    ):
        assessment = policy.assess_url(url, TARGET)
        assert (assessment.admissibility, assessment.rule) == (NONE, "blocklist"), url
    for url in (
        "https://news.example/allowed",
        "https://notblocked.example/",
        "https://blocked.example.org/",
    ):
        assert policy.assess_url(url, TARGET) == ADMISSIBLE, url
    assert POLICY.assess_url("https://blocked.example/", TARGET) == ADMISSIBLE, "no list, no block"


def test_an_address_that_is_none_is_not_cited() -> None:
    for url in ("", "not an address", "ftp://files.example/report.pdf", "mailto:press@x.example"):
        assert POLICY.assess_url(url, TARGET).admissibility is NONE, url


# --- The text of a page --------------------------------------------------------------------

OTS = (
    "Presseportal\n"
    "Acme Sensors GmbH\n"
    "Acme Sensors steigert Umsatz auf 12,4 Millionen Euro\n"
    f"M{UE}nchen (ots)\n"
    "Die Acme Sensors GmbH hat im Gesch" + AE + "ftsjahr 2025 ihren Umsatz gesteigert.\n"
    "Pressekontakt:\n"
    "Erika Mustermann\n"
    "presse@acme-sensors.com\n"
    f"Original-Content von: Acme Sensors GmbH, {UE}bermittelt durch news aktuell\n"
)
PRN = (
    "MUNICH, Feb. 12, 2026 /PRNewswire/ -- Acme Sensors today announced record revenue.\n"
    "The company employs 200 people.\n"
    "About Acme Sensors\n"
    "Acme Sensors is a leading maker of industrial sensors.\n"
    "SOURCE Acme Sensors GmbH\n"
)
CARRIED = (
    "Tagblatt\n"
    "Pressemitteilung\n"
    "Acme Sensors w" + AE + "chst weiter\n"
    "Die Acme Sensors GmbH hat ihren Umsatz gesteigert.\n"
    f"{UE}ber Acme Sensors\n"
    "Acme Sensors ist ein f" + UE + "hrender Hersteller von Industriesensoren.\n"
)
CONTACT = (
    "Press release\n"
    "Sensors for the factory of tomorrow\n"
    "A new line of sensors reaches the market this spring.\n"
    "Media contact\n"
    "Jane Doe, Head of Communications\n"
    "jane.doe@acmesensors.de\n"
)
ASSOCIATION = (
    "Presseportal\n"
    "Verband der Sensorhersteller\n"
    f"Branche w{AE}chst um elf Prozent - Acme Sensors bleibt Nummer zwei\n"
    "Berlin (ots)\n"
    "Der Markt ist 2025 um elf Prozent gewachsen, wie der Verband mitteilt.\n"
    "Pressekontakt:\n"
    "presse@sensorverband.example\n"
    f"Original-Content von: Verband der Sensorhersteller, {UE}bermittelt durch news aktuell\n"
)
PROFILE = (
    "Company database\n"
    "About Acme Sensors\n"
    "Acme Sensors GmbH is registered in Munich. The register gives 140 employees for 2025.\n"
)
JOB_DE = (
    "Entwicklungsingenieur Sensorik (m/w/d)\n"
    "Ihre Aufgaben\n"
    "Sie entwickeln Sensoren f" + UE + "r die Industrie.\n"
    "Ihr Profil\n"
    "Abgeschlossenes Studium der Elektrotechnik.\n"
    "Jetzt bewerben\n"
)
JOB_EN = (
    "Sensor engineer\n"
    "Your responsibilities\n"
    "You design sensors for industry.\n"
    "What we offer\n"
    "A team of 200 colleagues.\n"
    "Apply now\n"
)
ONE_SIGNAL = (
    "Tagblatt\n"
    "Wir bieten unseren Lesern jeden Morgen die Nachrichten aus der Region, und heute den"
    " Bericht " + UE + "ber den Markt f" + UE + "r Sensoren.\n"
)
# A newspaper prints a box of vacancies beside its report: the marker of an advertised
# position in three spellings, and nothing else of an advertisement.
JOB_BOX = (
    ARTICLE + "Stellenmarkt\nIngenieur Sensorik (m/w/d)\nLeitung Einkauf (w/m/d)\n"
    "Sales Manager (m/f/d)\n"
)
SHORT_JOB = "Ingenieur Sensorik (m/w/d)\nJetzt bewerben\n"
SPONSORED = "Tagblatt\nSponsored Content\nWie Sensoren die Fabrik ver" + AE + "ndern\n" + ARTICLE
ADVERTORIAL = "Daily News\nAdvertorial:\nHow sensors change the factory\nThe market grew.\n"
INTERVIEW = "Tagblatt\nInterview\nDie Chefin der Acme Sensors GmbH " + UE + "ber das Jahr 2025.\n"
MENTIONS_INTERVIEW = "Tagblatt\nIn einem Interview mit der Redaktion nannte der Verband Zahlen.\n"
AD_SLOT = "Tagblatt\nAnzeige\n" + ARTICLE

WIRE = "https://www.presseportal.de/pm/12345/6789"
BY_TEXT: dict[str, list[tuple[str, str, Admissibility]]] = {
    "press_release": [
        (OTS, WIRE, NONE),
        (PRN, "https://www.prnewswire.com/news-releases/record-year-301.html", NONE),
        (CARRIED, NEWS, NONE),
        (CONTACT, NEWS, NONE),
        (ASSOCIATION, WIRE, FULL),
        (PROFILE, "https://database.example/companies/1234", FULL),
        (ARTICLE, NEWS, FULL),
    ],
    "job_ads": [
        (JOB_DE, "https://www.maschinenbau.example/unternehmen/ingenieur", NONE),
        (JOB_EN, "https://www.maschinenbau.example/company/engineer", NONE),
        (ONE_SIGNAL, NEWS, FULL),
        (JOB_BOX, NEWS, FULL),
        (SHORT_JOB, "https://www.maschinenbau.example/unternehmen/ingenieur", NONE),
    ],
    "repeats_target": [
        (SPONSORED, NEWS, CONTRA),
        (ADVERTORIAL, "https://daily.example/factory", CONTRA),
        (INTERVIEW, NEWS, CONTRA),
        (MENTIONS_INTERVIEW, NEWS, FULL),
        (AD_SLOT, NEWS, FULL),
    ],
    "not_fetched": [("", NEWS, NONE)],
}


@pytest.mark.parametrize(
    ("rule", "text", "url", "expected"),
    [(rule, *case) for rule, cases in BY_TEXT.items() for case in cases],
)
def test_what_the_text_says_about_a_page(
    rule: str, text: str, url: str, expected: Admissibility
) -> None:
    fetched = (
        page(text, url)
        if text
        else FetchedPage(url, url, ok=False, text="", status=404, error="HTTP 404")
    )
    assessment = POLICY.assess_page(fetched, TARGET)
    assert assessment.admissibility is expected
    if expected is FULL:
        assert assessment == ADMISSIBLE
    else:
        assert assessment.rule == rule
        assert assessment.reason.startswith(POLICY.rules[rule].rationale)


def test_a_release_on_a_wire_needs_less_to_be_recognised_than_one_elsewhere() -> None:
    """A press portal prints releases. The company's own paragraph is enough there."""
    assert POLICY.assess_page(page(PROFILE, WIRE), TARGET).rule == "press_release"
    assert POLICY.assess_page(page(PROFILE, NEWS), TARGET) == ADMISSIBLE


def test_a_contact_block_of_someone_else_does_not_make_it_the_targets_release() -> None:
    text = CONTACT.replace("jane.doe@acmesensors.de", "jane.doe@agency.example")
    assert POLICY.assess_page(page(text), TARGET) == ADMISSIBLE
    named = text.replace("Jane Doe, Head of Communications", "Jane Doe, Acme Sensors GmbH")
    assert POLICY.assess_page(page(named), TARGET).rule == "press_release"


def test_the_targets_press_contact_makes_a_release_also_where_nothing_calls_it_one() -> None:
    """Nobody but the sender prints a block that sends journalists to the company."""
    text = CONTACT.replace("Press release\n", "Newsroom\n")
    assert "press release" not in text.casefold()
    assert POLICY.assess_page(page(text), TARGET).rule == "press_release"


def test_the_contact_stands_right_below_its_heading() -> None:
    def block(lines_between: int) -> str:
        between = "".join(f"Office {n}\n" for n in range(lines_between))
        return f"Newsroom\nMedia contact\n{between}jane.doe@acmesensors.de\n"

    assert POLICY.assess_page(page(block(6)), TARGET).rule == "press_release", "the eighth line"
    assert POLICY.assess_page(page(block(7)), TARGET) == ADMISSIBLE, "the ninth line"


def test_the_companys_own_paragraph_starts_a_line() -> None:
    text = "Press release\nA new register opens.\nRead more about Acme Sensors in the register.\n"
    assert POLICY.assess_page(page(text), TARGET) == ADMISSIBLE
    own = "Press release\nA new register opens.\nAbout Acme Sensors\nA maker of sensors.\n"
    assert POLICY.assess_page(page(own), TARGET).rule == "press_release"


def test_a_release_calls_itself_one_in_its_first_lines() -> None:
    """Far down, the words are part of a text that tells about a release."""
    long = "Company database\n" + "".join(f"Entry number {n}.\n" for n in range(20))
    quoted = long + "The figures come from a press release of last year.\n" + PROFILE
    assert POLICY.assess_page(page(quoted), TARGET) == ADMISSIBLE
    headed = "Press release\n" + long + PROFILE
    assert POLICY.assess_page(page(headed), TARGET).rule == "press_release"


def test_the_line_that_names_the_sender_settles_it() -> None:
    text = "Press release\nNew sensors for factories reach the market.\nSOURCE Acme Sensors GmbH\n"
    assessment = POLICY.assess_page(page(text), TARGET)
    assert assessment.rule == "press_release" and "source acme sensors gmbh" in assessment.reason
    german = "Pressemitteilung\nNeue Sensoren kommen auf den Markt.\nQuelle: Acme Sensors\n"
    assert POLICY.assess_page(page(german), TARGET).rule == "press_release"
    ots = f"Nachrichten\nNeue Sensoren.\nOriginal-Content von: Acme Sensors GmbH, {UE}bermittelt\n"
    assert POLICY.assess_page(page(ots), TARGET).rule == "press_release", "says it anywhere"
    inside = "Press release\nThe open source Acme Sensors driver is maintained by volunteers.\n"
    assert POLICY.assess_page(page(inside), TARGET) == ADMISSIBLE, "not at the start of a line"
    other = "Press release\nThe market grew by eleven percent.\nSOURCE Sensor Association\n"
    assert POLICY.assess_page(page(other), TARGET) == ADMISSIBLE


def test_a_caption_that_names_the_target_as_the_source_of_a_chart_makes_no_release() -> None:
    """Review of D2: "Quelle: ..." under a chart of a newspaper is not the line of a sender."""
    for caption in (
        "Quelle: Acme Sensors, eigene Berechnung",
        "Source: Acme Sensors filings, Reuters",
        "SOURCE Acme Sensors GmbH",
    ):
        assert POLICY.assess_page(page(ARTICLE + caption + "\n"), TARGET) == ADMISSIBLE, caption


RNS = (
    "Q3 Trading Update | Acme Sensors GmbH reported a 6.1% increase in total sales\n"
    "The company opened 13 new plants and closed 7, bringing the total to 26.\n"
    "RNS Number : 1234A\n"
)
EXCHANGE = "https://www.londonstockexchange.com/news-article/ACS/q3-update/16700000"


def test_an_announcement_of_the_target_on_a_service_that_prints_only_such_is_its_release() -> None:
    """Review of D2, from a live run: a trading update on a site that passes on what
    companies announce to the stock exchange. No line names a sender and nothing calls it
    a release. The page names the company at its top, and nothing says it is anyone else's."""
    assessment = POLICY.assess_page(page(RNS, EXCHANGE), TARGET)
    assert (assessment.admissibility, assessment.rule) == (NONE, "press_release")
    assert POLICY.assess_page(page(RNS, NEWS), TARGET) == ADMISSIBLE, "a newspaper may write so"
    section = "https://finance.example/press-releases/2026/q3-update"
    assert POLICY.assess_page(page(RNS, section), TARGET).rule == "press_release"


def test_on_such_a_service_a_release_of_someone_else_that_mentions_the_target_is_admitted() -> None:
    """A third party's own statement is independent evidence (brief 6.4)."""
    late = (
        "Sensor market report 2026\n"
        "The association publishes its yearly figures.\n"
        + "".join(f"Line {n} of the report.\n" for n in range(20))
        + "Acme Sensors GmbH remains number two by revenue.\n"
    )
    assert POLICY.assess_page(page(late, EXCHANGE), TARGET) == ADMISSIBLE, "named far down"
    sent = "Sensor market: Acme Sensors remains number two\nBerlin\nSOURCE Sensor Association\n"
    assert POLICY.assess_page(page(sent, EXCHANGE), TARGET) == ADMISSIBLE, "the sender is named"


# --- The day of publication ----------------------------------------------------------------


def test_a_page_published_after_the_cutoff_is_refused() -> None:
    """Feature F-060: a fixture page dated after the cutoff."""
    late = page(ARTICLE, published="2026-12-01")
    assessment = POLICY.assess_page(late, TARGET)
    assert (assessment.admissibility, assessment.rule) == (NONE, "after_cutoff")
    assert "2026-12-01" in assessment.reason
    assert POLICY.assess_page(page(ARTICLE, published="2026-11-30"), TARGET) == ADMISSIBLE
    assert POLICY.assess_page(page(ARTICLE, published=None), TARGET) == ADMISSIBLE


def test_the_day_comes_from_the_page_or_from_the_search_engine() -> None:
    byline = "Tagblatt\nVer" + OE + "ffentlicht am 2. Dezember 2026\n" + ARTICLE
    assert POLICY.published(page(byline)) == date(2026, 12, 2)
    assert POLICY.assess_page(page(byline), TARGET).rule == "after_cutoff"
    assert POLICY.published(page(ARTICLE), listed="Dec 3, 2026") == date(2026, 12, 3)
    assert POLICY.assess_page(page(ARTICLE), TARGET, listed="vor 2 Tagen").rule == "after_cutoff"
    assert POLICY.assess_page(page(ARTICLE), TARGET, listed="vor 2 Wochen") == ADMISSIBLE
    assert POLICY.published(page(ARTICLE)) is None
    assert POLICY.published(page(ARTICLE), listed="recently") is None


def test_what_the_page_states_is_believed_before_what_the_search_engine_shows() -> None:
    stated = page(ARTICLE, published="2026-11-20")
    assert POLICY.published(stated, listed="Dec 3, 2026") == date(2026, 11, 20)
    byline = page("Tagblatt\n20. November 2026\n" + ARTICLE, published="not a date")
    assert POLICY.published(byline, listed="Dec 3, 2026") == date(2026, 11, 20)


def test_a_day_to_come_in_a_headline_is_not_the_day_of_publication() -> None:
    """Review of D2. The policy knows what day it is, and a page cannot have been
    published on a day that has not come."""
    announced = "Daily News\nAcme Sensors to report its results on January 28, 2027\n" + ARTICLE
    assert POLICY.published(page(announced)) is None
    assert POLICY.assess_page(page(announced), TARGET) == ADMISSIBLE
    past = "Daily News\nAcme Sensors reported its results on December 3, 2026\n" + ARTICLE
    assert POLICY.assess_page(page(past), TARGET).rule == "after_cutoff", "cautious: it may be it"


def test_the_cutoff_can_be_another_day() -> None:
    early = SourcePolicy.load(cutoff=date(2026, 11, 15))
    assert early.assess_page(page(ARTICLE, published="2026-11-20"), TARGET).rule == "after_cutoff"


# --- A passage -----------------------------------------------------------------------------

REPORTED = [
    "According to the company, it employs 200 people at its two plants in Bavaria.",
    "The company said in a statement that revenue had risen to 12.4 million euros.",
    "Revenue rose to 12.4 million euros, the CEO said on Thursday in Munich.",
    "Acme Sensors said revenue had risen to 12.4 million euros in the past year.",
    "The firm employs 200 people, according to Acme Sensors GmbH, and plans to hire more.",
    f"Nach eigenen Angaben besch{AE}ftigt das Unternehmen 200 Mitarbeiter an zwei Standorten.",
    "Der Umsatz stieg laut Unternehmen im vergangenen Jahr auf 12,4 Millionen Euro.",
    "Der Umsatz sei auf 12,4 Millionen Euro gestiegen, teilte das Unternehmen mit.",
    "Laut Acme Sensors stieg der Umsatz im Jahr 2025 auf 12,4 Millionen Euro.",
    "Wie Acme Sensors mitteilte, arbeiten inzwischen 200 Menschen f" + UE + "r die Firma.",
    "Selon l'entreprise, le chiffre d'affaires a atteint 12,4 millions d'euros en 2025.",
]
OWN_VOICE = [
    "Laut Unternehmensberatung Roland Berger erzielte die Branche 2025 ein Plus von elf Prozent.",
    "Das ist also das Unternehmen mit den meisten Filialen im ganzen Land, sagt die Statistik.",
    "The research company said that the market for sensors grew by eleven percent in 2025.",
    "The register of companies gives 140 employees for the financial year 2025.",
    "According to the trade association, the market grew by eleven percent in 2025.",
    "Laut dem Verband der Sensorhersteller wuchs der Markt 2025 um elf Prozent.",
    "Der Umsatz der Acme Sensors GmbH lag 2025 bei 12,4 Millionen Euro, wie der Jahresabschluss"
    " im Bundesanzeiger zeigt.",
    "Costa Coffee remains the largest chain with 2,671 outlets, the market researcher said.",
]


@pytest.mark.parametrize("quote", REPORTED)
def test_a_passage_that_reports_what_the_target_says_can_only_contradict(quote: str) -> None:
    assessment = POLICY.assess_passage(quote, TARGET)
    assert (assessment.admissibility, assessment.rule) == (CONTRA, "repeats_target")
    assert assessment.reason.startswith(POLICY.rules["repeats_target"].rationale)


@pytest.mark.parametrize("quote", OWN_VOICE)
def test_a_passage_in_the_voice_of_its_page_can_support(quote: str) -> None:
    assert POLICY.assess_passage(quote, TARGET) == ADMISSIBLE


def test_without_a_name_the_target_is_recognised_by_nothing_that_needs_one() -> None:
    nobody = TargetProfile("", [])
    assert POLICY.assess_passage("Laut Acme Sensors stieg der Umsatz.", nobody) == ADMISSIBLE
    assert (
        POLICY.assess_passage("Laut Unternehmen stieg der Umsatz.", nobody).rule == "repeats_target"
    )
    assert POLICY.assess_page(page(CARRIED), nobody) == ADMISSIBLE
    assert POLICY.assess_url("https://www.linkedin.com/company/acme-sensors/", nobody) == ADMISSIBLE


# --- Registers -----------------------------------------------------------------------------

EDGAR = "https://www.sec.gov/Archives/edgar/data/1234567/000119312526000001/d123456d20f.htm"
FILING = (
    "FORM 20-F\n"
    "ANNUAL REPORT PURSUANT TO SECTION 13 OR 15(d) OF THE SECURITIES EXCHANGE ACT OF 1934\n"
    "Acme Sensors employed 140 people on average in the financial year 2025.\n"
)


def test_what_a_company_files_with_a_register_is_cited_to_contradict_only() -> None:
    """Brief 6.4 puts registers and filed accounts first among the sources. What stands
    there is still the company's own statement: it can show that a pitch says more than
    the company told the register, and it cannot confirm the company."""
    for url in (
        EDGAR,
        "https://find-and-update.company-information.service.gov.uk/company/01234567",
        "https://www.bundesanzeiger.de/pub/de/suchergebnis?12",
    ):
        by_address = POLICY.assess_url(url, TARGET)
        assert (by_address.admissibility, by_address.rule) == (CONTRA, "official_register")
        assert by_address.reason.startswith(POLICY.rules["official_register"].rationale)
    filed = POLICY.assess_page(page(FILING, EDGAR), TARGET)
    assert (filed.admissibility, filed.rule) == (CONTRA, "official_register")
    assert filed.may_contradict and not filed.may_support
    assert POLICY.assess_url("https://www.sec.gov.example/Archives/1", TARGET) == ADMISSIBLE


def test_a_register_page_is_still_refused_for_what_any_page_is_refused_for() -> None:
    """A release that was filed as an exhibit is a release. A filing of a later day is late."""
    release = POLICY.assess_page(page(CARRIED, EDGAR), TARGET)
    assert (release.admissibility, release.rule) == (NONE, "press_release")
    late = POLICY.assess_page(page(FILING, EDGAR, published="2026-12-24"), TARGET)
    assert (late.admissibility, late.rule) == (NONE, "after_cutoff")


# --- Tiers ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("url", "tier"),
    [
        # 1: primary and official. Registers, regulators, exchanges, statistics and patent offices.
        (EDGAR, 1),
        ("https://www.bundesanzeiger.de/pub/de/suchergebnis?12", 1),
        ("https://www.destatis.de/DE/Themen/Branchen-Unternehmen/_inhalt.html", 1),
        ("https://www.ons.gov.uk/businessindustryandtrade", 1),
        ("https://www.bundesnetzagentur.de/DE/Fachthemen/Eisenbahnen/start.html", 1),
        ("https://register.epo.org/application?number=EP1234567", 1),
        ("https://www.census.gov/retail/index.html", 1),
        ("https://www.bfs.admin.ch/bfs/de/home/statistiken.html", 1),
        ("https://ec.europa.eu/eurostat/web/main/data", 1),
        # 2: independent, with data or reporting of their own.
        ("https://en.wikipedia.org/wiki/Sensor", 2),
        ("https://de.wikipedia.org/wiki/Sensor", 2),
        ("https://www.reuters.com/business/sensors-2025/", 2),
        ("https://www.handelsblatt.com/unternehmen/industrie/sensoren/123.html", 2),
        ("https://www.nzz.ch/wirtschaft/sensoren-ld.123", 2),
        ("https://www.ft.com/content/abc", 2),
        ("https://de.statista.com/themen/1234/sensoren/", 2),
        # 3: everything nobody listed. Trade press, local press, blogs.
        (NEWS, 3),
        ("https://www.maschinenbau.example/news/sensoren", 3),
        ("https://sensorblog.example/2025/markt", 3),
        ("https://www.reuters.com.example/business", 3),
        ("https://notwikipedia.org/wiki/Sensor", 3),
        ("https://www.sec.gov.example/Archives/1", 3),
        # 4: estimate aggregators and data brokers.
        ("https://www.zoominfo.com/c/acme-sensors-gmbh/123456", 4),
        ("https://www.reveliolabs.com/companies/acme-sensors/employees", 4),
    ],
)
def test_the_tier_of_a_source_is_read_off_its_address(url: str, tier: int) -> None:
    """Brief 6.4. The lists are in the policy file; a site nobody listed is tier 3."""
    assert POLICY.tier(url) == tier


def test_every_tier_says_why_and_no_site_is_in_two() -> None:
    assert set(POLICY.tiers) == {1, 2, 4}
    seen: dict[str, int] = {}
    for number, listed in POLICY.tiers.items():
        assert len(listed.rationale.split()) >= 8 and listed.rationale.endswith("."), number
        assert listed.hosts or listed.suffixes, number
        for host in listed.hosts:
            assert host not in seen, f"{host} is in tier {seen.get(host)} and in tier {number}"
            seen[host] = number
    # A register is primary, and what the rule for registers lists is not written twice.
    for host in POLICY.rules["official_register"].lists["hosts"]:
        assert POLICY.tier(f"https://{host}/x") == 1
        assert host not in seen
    # The same for the estimate aggregators.
    assert POLICY.tiers[4].hosts == POLICY.rules["estimate_aggregator"].lists["hosts"]


def test_a_modelled_figure_is_never_cited() -> None:
    """Brief 6.4, tier 4: "Their numbers are guesses. Do not use them to contradict or to
    support." Feature F-103."""
    url = "https://www.zoominfo.com/c/acme-sensors-gmbh/123456"
    by_address = STRICT.assess_url(url, TARGET)
    assert not by_address.may_contradict and not by_address.may_support
    estimate = "Acme Sensors has 95 employees and an estimated annual revenue of $8.1 million.\n"
    as_page = STRICT.assess_page(page(estimate, url), TARGET)
    assert (as_page.admissibility, as_page.rule) == (NONE, "estimate_aggregator")
    assert STRICT.counted_tier(url) == 4
    # A newspaper that quotes such an estimate is a newspaper.
    assert STRICT.assess_page(page(estimate, NEWS), TARGET) == ADMISSIBLE


def test_the_rule_for_modelled_figures_is_off_until_it_is_measured() -> None:
    """Experiment E-07 and question Q-026: a recorded run cites such a page, and the
    entry it gives would be lost. Until then the page counts like any unlisted site."""
    url = "https://www.zoominfo.com/c/acme-sensors-gmbh/123456"
    assert POLICY.cite_estimates and not STRICT.cite_estimates
    assert POLICY.assess_url(url, TARGET) == ADMISSIBLE
    assert POLICY.tier(url) == 4
    assert POLICY.counted_tier(url) == 3
    for other in (EDGAR, NEWS, "https://en.wikipedia.org/wiki/Sensor"):
        assert POLICY.counted_tier(other) == STRICT.counted_tier(other) == POLICY.tier(other)


def test_an_address_that_is_none_has_the_tier_of_the_unknown() -> None:
    assert POLICY.tier("not an address") == 3
    assert POLICY.tier("") == 3


# --- Every rule ----------------------------------------------------------------------------


def test_every_rule_of_the_file_has_cases_here() -> None:
    covered = set(BY_ADDRESS) | set(BY_TEXT) | {"blocklist", "after_cutoff", "repeats_target"}
    covered |= {"official_register"}
    assert covered == set(POLICY.rules)


def test_an_assessment_says_what_a_page_is_good_for() -> None:
    assert ADMISSIBLE.may_support and ADMISSIBLE.may_contradict
    reported = POLICY.assess_passage(REPORTED[0], TARGET)
    assert reported.may_contradict and not reported.may_support
    own = POLICY.assess_url("https://www.acme-sensors.com/", TARGET)
    assert not own.may_contradict and not own.may_support
    assert isinstance(own, Assessment)


def test_no_page_stalls_the_policy() -> None:
    """Review of D2, invariant I2: the pattern for a mail address in a press contact took
    a second for one long line."""
    import time

    hostile = [
        "Press contact\n" + "a" * 300_000 + "\n",
        "Press contact\n" + ("a@" * 50_000) + "\n",
        "Press release\n" + "about " * 100_000,
        ("source " * 20 + "\n") * 5_000,
        "apply now " * 50_000,
    ]
    started = time.perf_counter()
    for text in hostile:
        POLICY.assess_page(page(text, WIRE), TARGET)
        POLICY.assess_passage(text[:20_000], TARGET)
    assert time.perf_counter() - started < 2.0


def test_the_report_of_a_trade_association_on_a_mailing_service_is_not_the_targets_release() -> (
    None
):
    """Found when the corrected rules were tried on the live runs of 2026-11-26: the text
    of a PDF is one line per page, so that "its first lines" were fifteen pages, and
    somewhere in fifteen pages an industry report names every company of the industry.
    The page is one that a live run fetched (``tests/fixtures/pages``)."""
    import json

    from tests.conftest import FIXTURES

    kept = next(
        json.loads(path.read_text(encoding="utf-8"))
        for path in sorted((FIXTURES / "pages").glob("*.json"))
        if "pressmailing.net" in path.read_text(encoding="utf-8")[:400]
    )
    company = json.loads((FIXTURES / "stories" / "fx-de-2.key.json").read_text(encoding="utf-8"))
    target = TargetProfile(company["company"]["name"], company["company"]["aliases"])
    assert any(name.casefold() in kept["text"].casefold() for name in target.names)
    report = FetchedPage(kept["url"], kept["url"], ok=True, text=kept["text"], status=200)
    assert POLICY.assess_page(report, target) == ADMISSIBLE


def test_the_top_of_a_page_is_short_in_letters_too() -> None:
    late = "Sensor market report 2026. " + "The figures of the year. " * 60 + "Acme Sensors grew."
    assert len(late) > 1000 and "\n" not in late
    assert POLICY.assess_page(page(late, EXCHANGE), TARGET) == ADMISSIBLE
    early = "Acme Sensors GmbH: Q3 trading update. " + "The figures of the year. " * 60
    assert POLICY.assess_page(page(early, EXCHANGE), TARGET).rule == "press_release"
    label_late = (
        "A report. " + "The figures of the year. " * 60 + "Press release\nAbout Acme Sensors\n"
    )
    assert POLICY.assess_page(page(label_late, NEWS), TARGET) == ADMISSIBLE


# --- Two false alarms that the authors of benchmark stories ran into (2026-11-30) ---------------


def test_a_long_article_with_a_recruiting_box_beside_it_is_no_job_advertisement() -> None:
    """A trade paper prints "Jetzt bewerben" and "Wir suchen" in a box beside every
    article. Two signals make a short page a job advertisement; a long text needs what
    an advertisement has: the tasks, the profile, the offer."""
    body = "".join(
        f"Der Hersteller hat im Jahr {2000 + n} mehr Sensoren verkauft als im Jahr davor, wie "
        "die Zahlen des Verbands zeigen, die der Redaktion vorliegen.\n"
        for n in range(25)
    )
    box = (
        "Stellenmarkt\nWir suchen Verst" + AE + "rkung f" + UE + "r die Redaktion\nJetzt bewerben\n"
    )
    article = ARTICLE + body + box
    assert len(article.split()) > 400
    assert POLICY.assess_page(page(article), TARGET) == ADMISSIBLE
    short = ARTICLE + box
    assert POLICY.assess_page(page(short), TARGET).rule == "job_ads", "a short page: as before"
    advertisement = (
        article + "Ihre Aufgaben\nSie betreuen Kunden.\nIhr Profil\nSie kennen Sensoren.\n"
    )
    assert POLICY.assess_page(page(advertisement), TARGET).rule == "job_ads"


def test_a_contact_line_far_from_the_companys_name_on_one_long_line_is_no_press_contact() -> None:
    """A PDF is one line a page. An audit office's report names the company it examined
    at the top of a page and its own press office at the bottom: that is not a block
    that sends journalists to the company."""
    filler = "The department paid the supplier in instalments over three years. " * 12
    report = (
        "Report by the audit office\n"
        f"Acme Sensors GmbH supplied the sensors. {filler}"
        "For further information about the audit office please contact the press office, "
        "telephone 020 7798 7400.\n"
    )
    assert POLICY.assess_page(page(report), TARGET) == ADMISSIBLE
    release = (
        "Newsroom\nAcme Sensors opens a hall. " + filler + "For further information: "
        "Jane Doe, Acme Sensors GmbH, jane.doe@acmesensors.de\n"
    )
    assert POLICY.assess_page(page(release), TARGET).rule == "press_release"
    far = "Newsroom\nFor further information: the press office. " + filler + "Acme Sensors GmbH\n"
    assert POLICY.assess_page(page(far), TARGET) == ADMISSIBLE, "the name is far down the line"


def test_a_contact_at_the_end_of_a_long_line_is_found_past_the_same_words_in_the_body() -> None:
    """Review of D6: a release as a PDF says "for further information see ..." in its
    body, and its press contact stands at the bottom of the same line."""
    filler = "The new hall doubles the capacity of the site and opens in the spring. " * 12
    release = (
        "Newsroom\nAcme Sensors opens a hall. For further information see the annex. "
        + filler
        + "For further information: Jane Doe, jane.doe@acmesensors.de\n"
    )
    assert POLICY.assess_page(page(release), TARGET).rule == "press_release"
    short = "Newsroom\nJane Doe, Acme Sensors GmbH, is the press contact for this text.\n"
    assert POLICY.assess_page(page(short), TARGET).rule == "press_release", "the name before it"


def test_a_long_advertisement_with_three_signals_is_one() -> None:
    body = "".join(
        f"Unser Werk {n} fertigt Sensoren f" + UE + "r die Industrie.\n" for n in range(90)
    )
    three = ARTICLE + body + "Wir suchen Verst" + AE + "rkung\nIhre Aufgaben\nJetzt bewerben\n"
    assert len(three.split()) > 400
    assert POLICY.assess_page(page(three), TARGET).rule == "job_ads"
