# Operations

How to run the system, and what to do when something is wrong. The runbook for the day
of the event itself arrives with milestone D10 (`docs/RUNBOOK_EVENT_DAY.md`).

## Zusammenfassung (Deutsch)

- **Einrichten:** `make setup`, dann die Schlüssel in die Datei `.env` eintragen (ein
  Modellanbieter: Anthropic; zwei Suchanbieter, der zweite springt ein).
  `make doctor` sagt, ob die Maschine bereit ist, und nennt nur die Namen der Schlüssel.
- **Laufen lassen:** `./run pfad/zur/story.json`. Der Befehl endet immer mit Exit-Code 0
  und einer gültigen `output.json`, auch bei Absturz, Netzausfall oder Zeitablauf. Eine
  Story braucht etwa vier Minuten und kostet etwa 0,55 USD; erlaubt sind 20 Minuten.
- **Ergebnis ansehen:** `out/<story>/latest/report.html` im Browser öffnen (geht ohne
  Netz). `make inspect OUT=out/<story>` zeigt dasselbe im Terminal.
- **Prüfen vor der Abgabe:** `make validate OUT=out/<story>` (Schema) und
  `make audit OUT=out/<story>` (jedes Zitat steht auf seiner Seite, jede Quelle ist
  zulässig).
- **Wenn etwas schiefgeht:** zuerst die Warnungen in `run_log.json` lesen. Sie sagen in
  Klartext, was fehlte (Schlüssel, Guthaben, Netz, Zeit). Die Tabelle unten nennt die
  häufigsten Fälle.
- **Kosten:** `make spend` zeigt Tages- und Gesamtausgaben. Ein einzelner Lauf hört bei
  5 USD auf, Modelle zu fragen.
- **Nach dem Freeze** ändern sich nur noch Schlüssel. Welche Anbieter antworten, ergibt
  sich allein aus den vorhandenen Schlüsseln.

## Set up

```sh
make setup      # locked dependencies into .venv, the key file from its example, git hooks
make doctor     # interpreter, kit, which keys are set (names only), ready or not and why
make smoke      # one story end to end from recordings: no key, no network, no cost
```

Keys go into the file `.env` in the repository's root, one per line, as
`.env.example` shows. A run needs a key of one model provider and of one search
provider. With keys of two, the second stands by: it takes over when the first keeps
failing or refuses for its key or its credit, and the run log says so. A provider that
only failed to answer comes back when its successor fails in its turn. The second
model provider has never answered a live call: if it fails three times before it has
answered once, it is sent away again.

| role | first | standing by |
|---|---|---|
| models | Anthropic (`ANTHROPIC_API_KEY`) | none, by decision (D-087): no key of another model provider is set |
| search | Serper (`SERPER_API_KEY`) | Brave (`BRAVE_API_KEY`) |

## Run

```sh
./run path/to/story.json
```

It prints where its files are and always exits 0. They are in
`out/<story>/<UTC time>-<pid>/`, and `out/<story>/latest` points at the newest run:

| file | for whom |
|---|---|
| `output.json` | the organiser: the answer in the schema |
| `run_log.json` | the organiser: cost, runtime, the fetched text of each cited page |
| `trace.jsonl` | us: every step with its reason |
| `report.html` | a reader: the story, the evidence, the verdict |

Measured on 3 December 2026 (fresh, four stories at a time): 223 s at the median, 263 s
at most; 0.54 USD a story on average for the eight stories that ran with the provider's
cache. The first dress rehearsal, one story alone from a fresh clone: 352 s, 0.63 USD.

## Check a run

```sh
make validate OUT=out/<story>    # is the output valid against the schema?
make audit OUT=out/<story>       # is every quote on its logged page, every source admissible?
make inspect OUT=out/<story>     # what was decided, sentence by sentence
make report RUN=out/<story>      # build the report again
```

## The clock

| second | what happens |
|---|---|
| 0 | a valid placeholder output is on disk |
| 780 | no new research starts |
| 900 | the run finalises with what it has |
| 1,020 | the watchdog writes the best output and exits 0 |
| 1,050 | the wrapper ends a process that is stuck |
| 1,200 | the limit of the rules |

A run that is told to stop (Ctrl-C, SIGTERM) finishes at once with the answer as it
stands and exits 0.

## When something is wrong

Read the `warnings` of `run_log.json` first. Each is a sentence that says what happened.

| what you see | what it means | what to do |
|---|---|---|
| every sentence `not_verifiable`, warning "no key of a model provider is set" | the key file is missing or empty | `make doctor`; fill in the keys |
| warning starting `OFFLINE:` or `REPLAY:` or `FAULT INJECTION ACTIVE` | a switch of the tests is set in the shell | open a new shell, or unset every `REDFLAG_*` variable |
| warning starting `REFUSED:` | the model provider does not accept the calls: key, credit or usage limit | check the account; with a second key the other provider has taken over (`MODEL PROVIDER REPLACED`) |
| warning `SEARCH PROVIDER REPLACED` | the first search provider failed three queries in a row or refused | nothing: the other one answers. Check the first one's credit afterwards |
| warning `BREAKER:` | the model provider failed five calls in a row; calls to it wait for 15 s, then one tries again | nothing if it is rare. If every run shows it, the provider is down |
| status `deadline` in the run log | the run did not finish in 1,020 s | the output is valid and partial. Look at the stage timings in the log |
| "the supervisor ended the Python process" on the terminal | the process was stuck in native code | the output is the last valid one. Run again |
| "writing the emergency output" | Python did not start or wrote nothing | `make setup`; `make doctor` |
| `make audit` reports a quote that is not on its page | should not happen (invariant I1) | do not submit that output; keep the run directory and report it |

## Spend

`make spend` shows today's and the total spend from `evals/ledger.jsonl`. A run stops
asking models at 5 USD (`REDFLAG_MAX_RUN_COST_USD`). An evaluation refuses to start live
within 3 EUR of the day's cap of 25 EUR or the total cap of 300 EUR.

## After the freeze

Only keys change (invariant I9). Which provider answers follows from the keys that are
set and from `src/redflag/providers/providers.toml`, which is part of the frozen code.
If the organiser's kit differs on the day from the one in `vendor/kit/`, the
`kit-intake` skill changes adapters only.
