# Runbook für den Veranstaltungstag (7. Dezember 2026)

Für Johannes, zum Abhaken unter Zeitdruck. Dieses Dokument ist mit Absicht auf Deutsch
(Brief, Abschnitt 11); alle Befehle stehen so da, wie sie getippt werden. Ausführlicher
und auf Englisch: `docs/OPERATIONS.md`. Die Firma heißt überall "Target".

**Die drei Sätze, die immer gelten**

1. `./run <story>` endet immer mit einer gültigen `output.json`. Ein zweiter Lauf nur,
   wenn der erste fehlgeschlagen oder in die Zeitgrenze gelaufen ist.
2. Nach dem Tag `event` ändern sich nur noch Schlüssel.
3. Abgegeben wird, was der eine Befehl geschrieben hat, unverändert.

## 1. Am Abend davor

- [ ] Laptop geladen, Netzteil eingepackt, Hotspot am Telefon getestet (einmal
      `./run` über den Hotspot).
- [ ] Ruhezustand beim Zuklappen bedenken: Ein schlafender Rechner sieht für einen Lauf
      aus wie ein Netzausfall. Deckel während eines Laufs offen lassen.
- [ ] Repository frisch geklont und eingerichtet:
      `git clone <url> && cd redflag-hunt && make setup`
- [ ] Schlüssel in die Datei `.env` eingetragen: Anthropic und **beide** Suchanbieter
      (Serper, Brave). Kein Schlüssel eines zweiten Modellanbieters (D-087). `make doctor` muss mit "READY for a real run" enden.
- [ ] Guthaben geprüft: Anthropic, Serper, Brave. `make spend`.
- [ ] Probelauf: `make smoke` (ohne Netz, ohne Kosten), dann ein echter Lauf:
      `./run bench/dev/dev-03.json`, danach
      `make validate OUT=out/dev-03 && make audit OUT=out/dev-03`
- [ ] Bericht geöffnet: `open out/dev-03/latest/report.html`
- [ ] Offline-Kopie der Dokumente auf dem Rechner: `README.md`, dieses Runbook,
      `docs/OPERATIONS.md`, `docs/DEMO_SCRIPT.md` (liegen im Klon).
- [ ] `git status` ist sauber, `git log -1` zeigt den Stand, der abgegeben werden soll.

## 2. Check-in und Kickoff

- [ ] Angesagte Zeiten notieren: Ende des Build-Fensters ______ · Start des
      unbekannten Laufs ______ · Abgabe bis ______ · Demo ______
- [ ] Ausgegebene Schlüssel einsammeln und in `.env` eintragen (nie in einen Chat).
- [ ] Fragen: **Hat sich das Kit seit der Version in `vendor/kit/` geändert?**
      Antwort: ______
- [ ] Fragen, falls unklar: Wie wird die Story übergeben (Pfad, Format)? Wohin werden
      die Dateien abgegeben?

## 3. Build-Fenster

- [ ] **Kit geändert?** Dann eine Claude-Code-Sitzung starten und sagen: "Das Kit hat
      sich geändert, führe kit-intake aus." Es werden nur Adapter geändert. Danach:
      `make test-all` (muss mit 0 enden).
- [ ] **Kit unverändert?** Nichts am Code ändern.
- [ ] `make doctor` → "READY for a real run", mit den Schlüsseln und dem Netz des Tages.
- [ ] Übungsstory mit den Schlüsseln des Tages laufen lassen:
      `./run <pfad zur übungsstory>`
- [ ] Prüfen: `make validate OUT=out/<story>` und `make audit OUT=out/<story>`
- [ ] Wenn das Kit einen Scorer hat: Ergebnis bewerten und notieren: ______
- [ ] Bericht öffnen: `open out/<story>/latest/report.html`
- [ ] Festschreiben: `git add -A && git commit -m "event" && git tag event && git push && git push --tags`
      (nur wenn es etwas zu committen gibt; den Tag in jedem Fall setzen)
- [ ] Repository-URL und Commit-Hash abgeben: `git rev-parse event` → ______
- [ ] **Ab jetzt: nur noch Schlüssel ändern.**

## 4. Der unbekannte Lauf

- [ ] Deckel offen, Netzteil dran, Netz steht (`make doctor`).
- [ ] **Der eine Befehl:** `./run <pfad zur story>`
- [ ] Was das Terminal zeigt: zuerst das Verzeichnis des Laufs und Warnungen (zum
      Beispiel, welcher zweite Anbieter bereitsteht), dann einige Minuten nichts, am
      Ende drei Zeilen: `output: ...`, `run_log: ...`, `report: ...`.
      **Üblich sind etwa vier Minuten.** Spätestens nach 17 Minuten schreibt das System
      von selbst, was es hat, und endet. Nicht abbrechen.
- [ ] Wer doch abbrechen muss: einmal Strg-C. Der Lauf endet sofort mit dem bisherigen
      Stand und gültiger Ausgabe.
- [ ] Wo die Dateien liegen: `out/<story>/latest/`
- [ ] Prüfen: `make validate OUT=out/<story>` → beginnt mit "valid:";
      `make audit OUT=out/<story>` → "invalid_quotes == 0, inadmissible_citations == 0".
- [ ] `make inspect OUT=out/<story>`: Sind Urteile da, oder ist alles
      `not_verifiable`? Wenn alles leer ist: Tabelle in Abschnitt 7.
- [ ] Zweite Story genauso. **Ein zweiter Lauf derselben Story nur nach einem
      Fehlschlag oder einem Lauf in die Zeitgrenze** (Status `deadline` oder `error`
      in `run_log.json`). Zwei Läufe unterscheiden sich in etwa jedem zehnten Urteil;
      der zweite ist nicht der bessere.

## 5. Abgabe

Für jede Story, unverändert, aus `out/<story>/latest/`:

- [ ] `output.json`
- [ ] `run_log.json` (Kosten, Laufzeit, Text jeder zitierten Seite)
- [ ] dazu, wenn gewünscht: `report.html` und `trace.jsonl`

Nichts von Hand ändern, auch keinen Tippfehler.

## 6. Demo (zwei Minuten)

Ablauf und Wortlaut: `docs/DEMO_SCRIPT.md`. Kurz:

- [ ] `report.html` des abgegebenen Laufs im Vollbild, vorher die Behauptung aussuchen:
      widersprochen, Kerngeschäft, Zitat mit der Zahl in einem Satz, bekannte Quelle.
- [ ] Sagen, was behauptet wurde → das Zitat in seiner Seite zeigen → sagen, warum die
      Quelle zählt → das Urteil nennen.
- [ ] Offen sagen: gebaut in den zwei Wochen vor der Veranstaltung, was der Veranstalter
      erlaubt hat. Die Firma heißt "Target".

## 7. Wenn etwas schiefgeht

Zuerst die Warnungen lesen: `make inspect OUT=out/<story>` oder das Feld `warnings` in
`run_log.json`. Sie sagen im Klartext, was fehlte.

| Was passiert | Was es bedeutet | Was tun |
|---|---|---|
| **Das Kit hat sich geändert** | Schema, Matcher, Fetch-Helfer oder Scorer sind anders | Im Build-Fenster: Claude-Code-Sitzung, "kit-intake". Nur Adapter. Danach `make test-all`. Reicht die Zeit nicht: mit dem alten Stand abgeben und es sagen |
| **Schlüssel wird abgelehnt** (Warnung `REFUSED:` oder `make doctor` meldet es) | Schlüssel falsch, Guthaben leer oder Limit erreicht | Schlüssel in `.env` prüfen, Guthaben prüfen. Mit zweitem Schlüssel übernimmt der andere Anbieter von selbst (`MODEL PROVIDER REPLACED`, `SEARCH PROVIDER REPLACED`). Danach neu starten ist erlaubt: der Lauf ist fehlgeschlagen |
| **Alles `not_verifiable`**, Warnung "no key of a model provider is set" | `.env` fehlt oder ist leer | `make doctor`, Schlüssel eintragen, neu starten |
| Warnung beginnt mit `OFFLINE:`, `REPLAY:` oder `FAULT INJECTION ACTIVE` | Ein Testschalter steht noch in der Shell | Neues Terminal öffnen, neu starten |
| **Das Netz fällt aus** | Suchen und Seiten schlagen fehl; der Lauf endet trotzdem gültig, aber leer | Auf den Hotspot wechseln, `make doctor`, neu starten (der Lauf ist fehlgeschlagen) |
| **Der Lauf endet mit Status `deadline`** | Nicht fertig geworden in 17 Minuten | Die Ausgabe ist gültig und unvollständig. Bleibt Zeit im Zeitfenster: einmal neu starten. Sonst abgeben |
| **"the supervisor ended the Python process"** | Der Prozess hing fest | Die Ausgabe ist die letzte gültige. Einmal neu starten |
| **"writing the emergency output"** | Python ist nicht gestartet | `make setup`, `make doctor`, neu starten |
| **`make audit` meldet ein Zitat, das nicht auf seiner Seite steht** | Darf nicht vorkommen | Diese Ausgabe nicht abgeben. Neu starten; den Ordner des Laufs aufheben |
| **`make validate` sagt "invalid"** | Darf nicht vorkommen | Neu starten. Hilft das nicht: die Notfall-Ausgabe (leere Einträge) ist gültig und besser als ein Absturz |
| Der Bericht lässt sich nicht öffnen | Nur die Anzeige ist betroffen, nicht die Abgabe | `make report RUN=out/<story>`; sonst `make inspect OUT=out/<story>` zeigen |

**Im Zweifel:** Eine gültige, vorsichtige Ausgabe abgeben. Ein Absturz zählt null; eine
falsche Widerlegung kostet mehr als Schweigen.
