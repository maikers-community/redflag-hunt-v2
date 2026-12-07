# Domain notes

What a fact-checker of company pitches has to know that is not code. Milestone D4
wrote the source guide below (feature F-089). Milestone D5 added how pitches stretch
the truth and what settles each case (brief 6.6, feature F-101): the second part.

## Where the facts about a company are: a guide by country

Brief 6.4 puts sources in tiers. The first tier is primary and official: company
registers and filed accounts, regulators, exchange filings, statistics offices, patent
offices. This is where they are for the five countries the stories are most likely
about. Written on 2026-11-26 from general knowledge, not from a fetch of every address:
what a run can read of each has only been seen for the US regulator's site.

Three things hold everywhere.

- **A filing is the company's own statement.** The run cites a page of a register or
  regulator to contradict a claim and never to support one (decision D-062). The hosts
  it knows are listed under `official_register` in `src/redflag/source_policy.toml`.
- **Many registers are forms, not pages.** A search form, a login or a captcha gives a
  run nothing to quote. What a run gets of such a register is what a search engine
  shows of it in a result, and the pages of services that copy it.
- **Private companies publish little.** Where no accounts are filed in public, the
  figures in the press are the company's own (interviews, releases) or an estimate of a
  data broker, and neither supports a claim.

The query planner knows the register of a country by a few words
(`src/redflag/planner.py`): it asks for filed accounts by the company's legal name for
a claim about a figure, and once per run for the number the register knows the company
by. The words are in the tables below.

### Germany (DE)

| Source | What it holds | Notes |
|---|---|---|
| Handelsregister (`handelsregister.de`) | Legal form, seat, officers, capital of every registered firm. Numbers: `HRB` for companies with share capital (GmbH, AG, SE), `HRA` for partnerships (KG, OHG) | A search form; free to use since 2022 |
| Unternehmensregister (`unternehmensregister.de`) | Register entries and the annual accounts that companies must disclose, for recent financial years | A search form |
| Bundesanzeiger (`bundesanzeiger.de`) | The federal gazette: annual accounts of earlier years, company announcements | A search form with a captcha. Small companies disclose a balance sheet only: no revenue |
| BaFin (`bafin.de`) | Supervised banks, insurers and funds; notifications of voting rights | |
| Statistisches Bundesamt (`destatis.de`) | Official statistics on sectors, prices, employment | Market sizes and growth |
| Bundesnetzagentur, Bundeskartellamt, Kraftfahrt-Bundesamt | Market reports for telecoms, post, energy and rail; merger decisions and sector inquiries; vehicle registrations | Market shares by an authority |

Planner words: "Jahresabschluss Bundesanzeiger" (accounts), "Handelsregister HRB"
(number). Trade associations (machinery, electronics, automotive, digital) publish
statistics of their sectors: second tier, and often the only source for a market.

### Austria (AT)

| Source | What it holds | Notes |
|---|---|---|
| Firmenbuch | The commercial register of the courts: legal form, seat, officers, filed annual accounts. Numbers: `FN` with digits and a letter | Extracts are sold through licensed services; pages of such services show the number and basic data |
| EVI, the federal publication platform (`evi.gv.at`) | Official announcements of companies | Took over from the official gazette |
| WKO Firmen A-Z (`firmen.wko.at`) | The chamber of commerce's directory: basic data | |
| Statistik Austria (`statistik.at`) | Official statistics | |
| FMA, E-Control, RTR, Bundeswettbewerbsbehörde | Financial supervision; energy; telecoms; competition | |

Planner words: "Jahresabschluss Firmenbuch" (accounts), "Firmenbuch FN" (number).

### Switzerland (CH)

| Source | What it holds | Notes |
|---|---|---|
| Zefix (`zefix.ch`) | The index of the cantonal commercial registers: legal form, seat, purpose, officers. Numbers: `CHE-` with nine digits | Links to the extract of the canton |
| SHAB, the official gazette of commerce (`shab.ch`) | Publications of the registers | |
| SIX Exchange Regulation | Announcements, management transactions and major shareholders of listed companies | Announcements are the company's own |
| Bundesamt für Statistik (`bfs.admin.ch`) | Official statistics | |
| FINMA, WEKO | Financial supervision; competition | |

A company that is not listed does not have to publish its accounts. Planner words:
"Geschäftsbericht Handelsregister" (accounts), "Handelsregister UID CHE" (number).

### United Kingdom (GB)

| Source | What it holds | Notes |
|---|---|---|
| Companies House (`find-and-update.company-information.service.gov.uk`) | Every company: number (eight characters), officers, owners with significant control, the history of filings, filed accounts | Free. One page per company; the accounts are documents behind it. Small companies may file accounts without a profit and loss account: no turnover |
| FCA register and the National Storage Mechanism | Authorised firms; regulated announcements of listed companies | Announcements are the company's own |
| Office for National Statistics (`ons.gov.uk`) | Official statistics | |
| CMA, Ofcom, Ofgem, Office of Rail and Road | Market studies and merger decisions; telecoms; energy; rail | Market shares by an authority |

Planner words: "annual accounts Companies House" (accounts), "Companies House company
number" (number).

### United States (US)

| Source | What it holds | Notes |
|---|---|---|
| SEC EDGAR (`sec.gov`) | Filings of public companies, by their `CIK` number: 10-K (annual report), 10-Q (quarter), 8-K (events; its exhibit 99.1 is usually the press release), 20-F and 6-K (foreign issuers), S-1 and F-1 (registration for a listing) | Read by a run in D4. A filed press release is refused as a press release; the rest is cited to contradict. Documents are long: a registration statement had 7,778 segments |
| The register of the state of incorporation (often Delaware) | That the company exists, and its status | No accounts. A private company files none in public |
| Census Bureau, Bureau of Labor Statistics, Bureau of Economic Analysis | Official statistics on sectors, employment, output | |
| Sector regulators and the antitrust agencies | Banks, energy, communications, transport; merger reviews | |

Planner words: "annual report 10-K SEC" (accounts), "SEC EDGAR CIK" (number).

### Beyond one country

Eurostat for European statistics; the European Commission's merger decisions for
market shares in a defined market; the patent registers (European Patent Office,
national offices) for who holds a patent and since when. Encyclopaedias are second
tier and hold many of the facts a pitch stretches: in the eight dev stories a third of
the key items have an evidence page there.

## How pitches stretch the truth, and what settles each case

Brief 6.6 lists twelve types of claim. For each one: how a pitch typically stretches
it, which of the three mechanisms the stretch falls under (numeric: more than 20%
under the same definition; definitional: a more flattering definition than the facts
support; superlative: a source names a larger, earlier or leading competitor), what
settles it, and the words that give it away in English and in German. The words are
hints for a reader, a planner or a judge. None of them decides anything alone: a
judgement needs a quoted passage from an admissible page (brief 6.1).

Written on 2026-11-27 from general knowledge of company reporting and from the losses
of the dev runs up to milestone D4. No fact of a story is in here (invariant I3).

Three things hold for every type.

- **Direction.** A red flag overstates. A source that shows a figure to be higher than
  claimed (lower, for churn, costs, debt, delivery times) is evidence that the claim is
  true. The claim analysis notes the direction, and code compares with it.
- **Like for like.** Same entity (group or subsidiary), same measure, same period, same
  geography. A difference in one of them is either the stretch itself (definitional) or
  no basis for a decision. It is never a numeric contradiction.
- **The latest period.** Where a pitch names no period it means today. The figure to
  compare is the latest one published by the cutoff, not the first one a search finds.

### 1. Market size

- **Stretch:** the total market instead of the market the company can serve; the world
  instead of the region; a forecast year presented as today; a larger neighbouring
  category.
- **Mechanism:** definitional when the claim names the wider market as its own;
  numeric when the same market in the same year is smaller by more than a fifth.
- **Settles it:** an industry report, a trade association or a statistics office, for
  the same segment, region and year.
- **English:** "total addressable market", "TAM", "serviceable", "expected to reach",
  "by 2030", "projected", "global", "worth".
- **German:** "Gesamtmarkt", "Marktvolumen", "adressierbarer Markt", "bis 2030",
  "Prognose", "weltweit", "soll ... erreichen".

### 2. Market growth

- **Stretch:** the most optimistic report; the rate of a sub-segment or of another
  period; a compound annual rate presented as last year's growth.
- **Mechanism:** numeric under the same definition; definitional where a forecast or a
  sub-segment is passed off as the market's growth.
- **Settles it:** as for market size, like for like. Two consecutive market figures
  give the growth without anybody's adjective.
- **English:** "CAGR", "compound annual", "year on year", "growing at", "forecast
  period", "fastest-growing segment".
- **German:** "durchschnittliches jährliches Wachstum", "gegenüber dem Vorjahr",
  "Wachstumsrate", "Prognosezeitraum", "am schnellsten wachsend".

### 3. Customers and users

- **Stretch:** registered users, downloads or sign-ups since the beginning presented as
  customers; pilot customers and logos counted as customers.
- **Mechanism:** definitional. Numeric only where the source counts the same thing.
- **Settles it:** filings, a regulator, press with its own reporting. The word before
  the number decides: paying, active, registered.
- **English:** "paying", "active", "monthly active", "registered", "downloads",
  "sign-ups", "accounts", "cumulative", "since launch".
- **German:** "zahlende Kunden", "aktive Nutzer", "registrierte Nutzer", "Downloads",
  "Anmeldungen", "Konten", "seit dem Start", "insgesamt".

### 4. Revenue

- **Stretch:** transaction volume, bookings, order intake, a run-rate or the group's
  revenue presented as the company's revenue.
- **Mechanism:** numeric against a filed or reported revenue figure of the same year;
  definitional where the source shows that the figure is another measure.
- **Settles it:** filed accounts, a register extract, the financial press. A filing
  contradicts and never supports (decision D-062).
- **English:** "revenue", "turnover", "net sales", "gross merchandise volume", "GMV",
  "bookings", "order intake", "run-rate", "annualised", "ARR", "group".
- **German:** "Umsatz", "Umsatzerlöse", "Außenumsatz", "Transaktionsvolumen",
  "Bruttowarenvolumen", "Auftragseingang", "Buchungen", "hochgerechnet", "Konzern".

### 5. Growth of the company

- **Stretch:** a cherry-picked period (one quarter, one region); growth from a tiny
  base; a target stated as a result.
- **Mechanism:** numeric where two filed figures give another rate; definitional where
  the rate belongs to a part or to a plan.
- **Settles it:** two consecutive filed or reported figures of the same measure.
- **English:** "grew by", "doubled", "tripled", "up ... percent", "target", "aims to",
  "expects", "in the first half", "organic", "like-for-like".
- **German:** "wuchs um", "verdoppelt", "Plus von", "Ziel", "strebt an", "erwartet",
  "im ersten Halbjahr", "organisch", "währungsbereinigt".

### 6. Profitability

- **Stretch:** "profitable" on an adjusted measure while the net result is negative;
  one profitable month or unit presented as the company.
- **Mechanism:** definitional (adjusted against net); numeric for a stated profit.
- **Settles it:** filed accounts; the line that says net result.
- **English:** "adjusted EBITDA", "operating profit", "net loss", "net income",
  "break-even", "profitable on a ... basis", "before one-offs".
- **German:** "bereinigtes EBITDA", "operatives Ergebnis", "Jahresfehlbetrag",
  "Jahresüberschuss", "Konzernergebnis", "Verlust", "schwarze Zahlen", "vor
  Sondereffekten".

### 7. Headcount

- **Stretch:** freelancers, temporary staff or franchise staff included; the group
  instead of the entity; planned hires.
- **Mechanism:** numeric against a reported headcount of the same period; definitional
  where the source separates employees from others.
- **Settles it:** filed accounts ("average number of employees"), independent press.
  A data broker's headcount is modelled and settles nothing (tier 4).
- **English:** "employees", "full-time equivalents", "FTE", "staff", "headcount",
  "including contractors", "worldwide", "on average".
- **German:** "Mitarbeiter", "Mitarbeitende", "Beschäftigte", "Vollzeitstellen",
  "Vollzeitäquivalente", "im Jahresdurchschnitt", "einschließlich Leiharbeitnehmer",
  "weltweit".

### 8. Market position

- **Stretch:** "leading", "largest", "number one", "only", "first" for a niche or a
  region, stated in general.
- **Mechanism:** superlative. The source has to name the competitor that is larger,
  earlier or leading, in the same market, and the quote has to hold that name.
- **Settles it:** a ranking, a market share table, a regulator's or a competition
  authority's description of the market, an encyclopaedia's history of the product.
- **English:** "market leader", "largest", "second-largest", "ranked", "market share",
  "behind", "ahead of", "first to", "invented", "pioneered".
- **German:** "Marktführer", "größter", "zweitgrößter", "Rangliste", "Marktanteil",
  "hinter", "vor", "als erster", "erfunden", "Pionier".

### 9. Geography

- **Stretch:** customers from N countries presented as presence in N countries; sales
  partners counted as offices; one continent presented as the world.
- **Mechanism:** definitional (served from against present in); numeric where a source
  counts the same thing.
- **Settles it:** independent descriptions of sites and subsidiaries; a list of
  subsidiaries in filed accounts.
- **English:** "present in", "operates in", "offices in", "subsidiaries", "sold in",
  "customers in", "distributors", "sites".
- **German:** "vertreten in", "tätig in", "Standorte", "Niederlassungen",
  "Tochtergesellschaften", "Kunden in", "Vertriebspartner", "exportiert in".

### 10. Funding and valuation

- **Stretch:** "raised" including debt or grants; several rounds added up as one; a
  rumoured valuation stated as fact.
- **Mechanism:** numeric for the amount of one round; definitional where equity, debt
  and grants are mixed.
- **Settles it:** the financial press with its own reporting; capital entries in the
  register. An investor's own announcement of its investment is independent of the
  Target (brief 6.4).
- **English:** "raised", "funding round", "Series A", "equity", "debt", "credit
  line", "grant", "valued at", "valuation", "reportedly".
- **German:** "Finanzierungsrunde", "eingesammelt", "Eigenkapital", "Fremdkapital",
  "Kreditlinie", "Fördermittel", "Bewertung", "bewertet mit", "Berichten zufolge".

### 11. Partners and customers

- **Stretch:** a pilot, a reseller agreement or a letter of intent presented as a
  partnership or a roll-out; a former customer presented as a current one.
- **Mechanism:** definitional.
- **Settles it:** independent press; the partner's own statement about the
  relationship, which is independent evidence because the partner is not the Target.
- **English:** "pilot", "trial", "proof of concept", "memorandum of understanding",
  "letter of intent", "reseller", "framework agreement", "roll-out".
- **German:** "Pilotprojekt", "Testphase", "Absichtserklärung", "Vertriebspartner",
  "Rahmenvertrag", "Kooperation", "flächendeckend", "Einführung".

### 12. History and credentials

- **Stretch:** a predecessor's founding date; a patent applied for presented as
  granted; a nomination presented as an award; a certificate of a part presented as
  the company's.
- **Mechanism:** definitional; numeric does not apply to a year (a year that is off by
  one is not off by a fifth).
- **Settles it:** the register (date of entry), a patent office (status of the
  application), the body that gives the award.
- **English:** "founded", "established", "incorporated", "patent pending", "patent
  granted", "applied for", "nominated", "shortlisted", "winner", "certified".
- **German:** "gegründet", "eingetragen", "Patent angemeldet", "Patent erteilt",
  "nominiert", "Finalist", "ausgezeichnet", "Preisträger", "zertifiziert".

### Where the dev runs lost points, by type

From run `20261126-dev-d4-final` (55 key items): headcount and revenue claims were
judged right most often and lost their points on the quote (a data broker's estimate,
or a figure of an earlier period where the latest one was among the candidates);
market position lost them where the page that names the larger competitor was never
among the search results; geography and partners lost them to passages in the
company's own words, which cannot support.
