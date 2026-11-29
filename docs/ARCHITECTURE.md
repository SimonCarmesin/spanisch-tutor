# Architektur und Plan

Stand: 2026-11-27. Ergänzt die [Anforderungen](REQUIREMENTS.md). Entscheidungen sind als kurze ADRs (Architecture Decision Records) festgehalten.

## 1. Serviceübersicht

```
Frontend (PWA) ──► backend (FastAPI) ──► litellm (Gateway) ──► AI Hub (Modell "gemini-3.5-flash")
                      │   └──► Sprach-Dienste (später)
                      ├──► mcp-learner (später): Tools für Lerndaten
                      └──► postgres (pgvector)
```

| Service | Port | Aufgabe | Technik | Etappe |
|---|---|---|---|---|
| `backend` | 8000 | Tutor-API: Gespräche, Korrekturen, Lerndaten, Auth | Python 3.13, FastAPI, SQLAlchemy 2 (async), Alembic | 1 |
| `litellm` | 4000 | Modell-Gateway: ein Format für alle Modelle, Limits, Budgets, Kosten | LiteLLM-Proxy | 1 |
| `postgres` | 5432 (nur lokal) | Lerndaten, später Grammatikwissen als Vektoren | PostgreSQL 17 mit pgvector | 1 |
| `migrate` | – | Einmaliger Job: Datenbankmigrationen | Alembic (Image des Backends) | 1 |
| `mcp-learner` | 8001 | Tools für Fehlerlog, Vokabeln, Lernplan, gedacht für den Agenten | Python, FastMCP | 2 |
| `frontend` | 5173 / 80 | PWA: Karte, Gespräch mit Korrekturen und Übersetzung, Einstellungen; Trainer und Fehler folgen | React, TypeScript, Vite | 3 (vorgezogen), Mikrofon in 4 |
| `langfuse` | 3000 | Tracing und Kosten der Modellaufrufe | Langfuse | 2 bis 5 |
| Sprach-Dienste | – | Sprache zu Text, Text zu Sprache | offen (O-3) | 4 |

## 2. Entscheidungen

### ADR-1: Modularer Monolith statt Microservices für die Anwendungslogik
**Entscheidung:** Das Backend ist **ein** Dienst mit klar getrennten Modulen. Eigene Prozesse gibt es nur dort, wo ein Grund besteht: fremde Software (Gateway, Datenbank), eine eigene Rechtegrenze (MCP-Server mit Tools für den Agenten) und das Frontend.

**Begründung:**
- Ein Nutzer, ein Team: Microservices lösen Skalierungs- und Teamprobleme, die hier nicht existieren, und kosten Betrieb (Netzwerkfehler, verteilte Transaktionen, mehr Deployments).
- Saubere Modulgrenzen im Code (API, Services, Daten, LLM-Anbindung) erlauben später eine Abspaltung, falls ein Teil einen eigenen Rhythmus oder eine eigene Skalierung braucht (zum Beispiel die Sprachpipeline).
- Das entspricht der gängigen Praxis: erst modularer Monolith, dann gezielt herauslösen.

### ADR-2: Das Backend kennt nur den Modell-Alias `tutor`
Das Backend ruft immer das Modell `tutor` im Gateway auf. Das Gateway ordnet den Alias dem echten Modell zu (derzeit `gemini-3.5-flash` über den AI Hub, vorher `gpt-6-luna`). Ein Modellwechsel ist damit eine Konfigurationsänderung ohne Codeänderung, und das Eval-Set entscheidet, ob der Wechsel sicher ist.

### ADR-3: Strukturierte Ausgaben mit Validierung und einem Wiederholungsversuch
Jede Antwort des Modells besteht aus `reply` und `corrections` und wird gegen ein Schema geprüft (unter anderem: Erklärung höchstens zwei Sätze). Besteht die Ausgabe die Prüfung nicht, gibt es **einen** Wiederholungsversuch mit der Fehlermeldung als Rückmeldung. Danach bricht der Aufruf mit einem klaren Fehler ab. So erfüllt die App die Anforderung FR-6 nicht nur "meistens".

### ADR-4: Schreiben erst nach erfolgreichem Modellaufruf
Der Modellaufruf passiert **ohne** offene Datenbanktransaktion. Nachricht, Antwort und Fehlerlog werden erst danach in einer Transaktion gespeichert. Schlägt der Aufruf fehl, bleibt kein halber Zustand zurück.

### ADR-5: Migrationen als eigener Schritt
Datenbankmigrationen laufen als getrennter Job (`migrate`) und nicht beim Start des Backends. In Kubernetes wird daraus ein Job oder ein Init-Container, damit mehrere Backend-Instanzen nicht gleichzeitig migrieren.

### ADR-6: Konfiguration über Umgebungsvariablen, Geheimnisse nie im Repository
Zwölf-Faktoren-Konfiguration. Lokal liegt alles in der `.env` (ignoriert, Vorlage in `.env.example`), im Cluster kommen Geheimnisse aus Kubernetes-Secrets.

### ADR-7: Übersetzung auf Abruf statt in jedem Beitrag
**Entscheidung:** Die Übersetzung (FR-22) ist ein eigener Endpunkt mit eigenem Modellaufruf über den Alias `tutor-translate`. Das Ergebnis wird am Beitrag gespeichert (`message.translation`, `message.translation_keywords`).

**Begründung:** Eine Übersetzung in jeder Antwort würde jeden Beitrag teurer und langsamer machen (Latenz ist bereits knapp, siehe O-5) und sie würde sofort sichtbar das eigene Verstehen vorwegnehmen. Auf Abruf zahlt man nur, wenn man sie braucht. Gespeichert wird sie, damit ein zweiter Abruf ohne Modellaufruf auskommt. Der eigene Alias erlaubt später ein kleineres, schnelleres Modell nur für Übersetzungen, ohne Codeänderung. Zwei gleichzeitige erste Abrufe lösen zwei Modellaufrufe aus; das wird bewusst hingenommen (seltener Fall, Ergebnis bleibt korrekt).

### ADR-8: Frontend als PWA mit generierten API-Typen und Vite-Proxy
**Entscheidung:** React mit TypeScript und Vite, als PWA (vite-plugin-pwa). Die TypeScript-Typen der API werden aus dem OpenAPI-Schema des Backends erzeugt (`make api-types`), die CI prüft, dass sie aktuell sind. In der Entwicklung leitet der Vite-Server `/api` an das Backend weiter. Der Zustand eines Gesprächs ist ein reiner Reducer und wird im Gerät gespeichert.

**Begründung:**
- Eine Quelle der Wahrheit für die Schnittstelle: Ändert sich das Backend, bricht der Typecheck des Frontends statt der App zur Laufzeit.
- Der Proxy macht Frontend und API für den Browser zur selben Origin (kein CORS) und erlaubt dem Handy im WLAN, über den Vite-Server zu arbeiten. Produktiv übernimmt das der Ingress.
- Ein reiner Reducer ist ohne React und Netz testbar. Das Speichern im Gerät verhindert, dass ein Gespräch verloren geht, wenn das Handy die App im Hintergrund beendet (FR-21).
- TypeScript bleibt bei Version 6, weil Werkzeuge wie openapi-typescript den nativen Compiler (Version 7) noch nicht unterstützen.

### ADR-9: Satztrainer erzeugt eine ganze Runde mit einem Modellaufruf
**Entscheidung:** Beim Start einer Runde erzeugt **ein** Aufruf alle Sätze (Standard 8, höchstens 12) mit Musterlösung, gleichwertigen Varianten, Hinweis und grammatischem Schwerpunkt. Alles wird gespeichert. Damit nichts doppelt kommt, bekommt das Modell die zuletzt geübten Sätze mit.

**Alternativen:** ein Aufruf pro Satz (passt sich der letzten Antwort an, kostet aber vor jedem Satz Wartezeit und mehr Tokens), fester Satzkatalog (schnell und vorhersagbar, aber Pflegeaufwand und wenig Abwechslung).

**Begründung:** Einmal kurz warten, danach geht es ohne Wartezeit weiter. Ein Aufruf mit festem Systemprompt ist günstiger als zehn. Die gespeicherten Sätze sind zugleich das Material für Rückübersetzung (FR-24) und Fehler-Training (FR-27). Liefert das Modell weniger Sätze als bestellt, wird die Runde kürzer, statt einen zweiten Aufruf zu bezahlen.

### ADR-10: Hybride Bewertung mit Schnellpfad ohne Modell
**Entscheidung:** Eine Antwort wird zuerst im Code mit Musterlösung und Varianten verglichen. Ignoriert werden nur Groß- und Kleinschreibung, Satzzeichen und Leerraum; **Akzente zählen**. Bei einem Treffer ist die Antwort sofort richtig (`graded_by: "rule"`). Sonst bewertet das Modell über den eigenen Alias `tutor-grade` mit niedriger Temperatur (`graded_by: "model"`).

**Begründung:** Richtige Antworten sind der häufigste Fall und brauchen dann weder Wartezeit noch Kosten. Der Vergleich ist bewusst streng: Ein falsches „richtig“ wäre schlimmer als ein unnötiger Modellaufruf. Das Feld `graded_by` macht sichtbar, wie oft der Schnellpfad greift, und dient später als Metrik im Eval-Set (1b).

### ADR-11: Ein Fehlerlog für alle Quellen („Exclusive Arc“)
**Entscheidung:** `error_log` bekommt die Spalte `source` (`conversation` oder `drill`) und einen Verweis entweder auf Gespräch und Nachricht oder auf die Aufgabe im Satztrainer. Ein CHECK-Constraint `exactly_one_source` erzwingt in der Datenbank, dass genau eine Quelle gesetzt ist. Bestehende Einträge erhalten bei der Migration `conversation`.

**Alternativen:** eine getrennte Tabelle je Quelle (Statistik, Fehler-Screen und Wiederholungsplan müssten zusammenführen), eine generische Ereignistabelle mit JSON (flexibel, aber die Datenbank kann kaum etwas prüfen).

**Begründung:** Fehlerstatistik, Fehler-Screen und Wiederholungsplan (FR-14, FR-27) lesen aus einer Tabelle. Die Integrität sichert die Datenbank, nicht nur der Code. Weitere Quellen (Zeitformen-Trainer) kommen mit einer weiteren Spalte und einer Erweiterung des Constraints dazu.

### ADR-12: Lösungen und Hilfen bleiben auf dem Server
**Entscheidung:** Ans Gerät gehen nur die Aufgabensätze. Die Lösung kommt erst, wenn die Aufgabe abgeschlossen ist (richtig, fast richtig, alle Versuche verbraucht oder Lösung als Hilfe angefordert). Die Hilfestufen (FR-25) gibt der Server frei: Stufe 1 ist der vorab erzeugte Hinweis, Stufe 2 (Satzanfang) und 3 (Lösung) entstehen im Code aus der Lösung. Die Stufe wird mit einem atomaren `UPDATE … SET hint_level = hint_level + 1 … RETURNING` hochgezählt.

**Begründung:** Die Bewertung ist nur ehrlich, wenn der Server weiß, welche Hilfe genutzt wurde. Die genutzte Stufe wird an jedem Versuch gespeichert und senkt die Punkte (je Stufe ein Viertel, mit Lösung null; Funktion `drill_points`). Das atomare Hochzählen verhindert bei schnellen Doppelklicks übersprungene oder doppelt vergebene Stufen. Der Hinweis wird zusätzlich geprüft: Er darf keine der beiden Satzfassungen enthalten.

### ADR-13: Trainer im Frontend: Server führt, Reducer und Ladeansicht
**Entscheidung:** Im Gerät liegt nur die ID der laufenden Runde (`tutor.drill.roundId.v1`). Beim Öffnen des Trainers lädt die App den Stand per `GET /drills/{id}` und setzt bei der ersten offenen Aufgabe fort; eine beendete oder auf dem Server verschwundene Runde wird vergessen. Der Zustand im Bildschirm ist wie beim Gespräch ein reiner Reducer (`drill/state.ts`) mit einem Hook für die API (`drill/useDrill.ts`). Während die Runde erzeugt wird, zeigt die App eine Ladeansicht mit Platzhaltern.

**Alternativen:** ganzer Zustand im Gerät (wie beim Gespräch, kann aber vom Server abweichen), beides mit Abgleich (am komplexesten); TanStack Query (stark bei Listen und Caching, hier ein zweites Muster ohne großen Gewinn); Vorladen der nächsten Runde oder Streaming per SSE (weniger Wartezeit, aber Kosten für ungenutzte Runden oder deutlich mehr Aufwand).

**Begründung:** Der Server kennt ohnehin den verbindlichen Stand (Versuche, Hilfen, Lösungen, ADR-12). Eine zweite Kopie im Gerät wäre nur eine Quelle für Abweichungen. Der Unterschied zum Gespräch ist bewusst: Dort muss ein noch nicht gesendeter Beitrag einen Neustart überleben, hier gibt es keinen solchen Zwischenstand. Die Rückmeldung zum letzten Versuch lebt nur im Speicher und fehlt nach einem Neustart; abgeschlossene Aufgaben zeigen dann Ergebnis und Lösung vom Server. TanStack Query wird beim Fehler-Bildschirm (Listen, Filter) erneut geprüft. Vorladen steht im Backlog.

Weitere Details: Sonderzeichen-Leiste (á é í ó ú ñ ü ¿ ¡) für die Eingabe am Rechner, Rechtschreibprüfung im Eingabefeld aus (sie würde Fehler vor dem Prüfen verraten), der grammatische Schwerpunkt erscheint erst nach Abschluss (er wäre sonst ein Hinweis).

### ADR-14: Adaptive Runden mit Spaced Repetition (FSRS): erst derselbe Satz, dann Varianten
**Entscheidung:** Jede abgeschlossene Aufgabe wird als Wiederholung einer Lernkarte (`review_card`) verbucht; ein neuer Satz bekommt dabei seine Karte. Wann die Karte wieder fällig ist, berechnet FSRS (Bibliothek `fsrs`). Bewertung → FSRS-Rating: Lösung angezeigt oder am Ende falsch = Again, fast richtig oder richtig nur mit Hilfe bzw. erst im zweiten Versuch = Hard, richtig im ersten Versuch ohne Hilfe = Good; Easy wird nie vergeben. Eine Runde besteht aus höchstens `DRILL_MAX_REVIEW_SHARE` (Standard die Hälfte) fälligen Karten, der Rest sind neue Sätze. Nach Again kommt der Satz exakt wieder (Kopie aus der Karte, ohne Modellaufruf), sonst bestellt die Runde beim Modell eine Variante zum selben Thema; die Variante übernimmt die Karte, wenn ihr Schwerpunkt passt. Besteht eine Runde nur aus exakten Wiederholungen, gibt es gar keinen Modellaufruf.

**Alternativen:** Leitner-Boxen (einfach, passt sich kaum an), SM-2 (bewährt, ungenauer, straft Fehler hart ab); immer derselbe Satz (lädt zum Auswendiglernen ein) oder nur Themen ohne konkrete Sätze (kein echtes Spaced Repetition).

**Begründung:** FSRS ist das heute genaueste offene Verfahren (seit 2023 in Anki) und schätzt pro Karte, wie gut der Satz sitzt. Die exakte Wiederholung nach einem Fehler gibt die direkte Chance, es richtig zu machen; Varianten danach prüfen, ob die Grammatik verstanden ist und nicht nur die Antwort.

**Umsetzung:** Die Karte hält ihren aktuellen Satz als Kopie, so verweist nur `drill_item.review_card_id` auf die Karte (keine zyklischen Fremdschlüssel, exakte Wiederholung ohne Join). Die FSRS-Werte liegen in eigenen Spalten statt als JSON, damit ein Index `(user_id, direction, due)` die fälligen Karten findet. Eine Karte, die in einer offenen Runde steckt (höchstens 12 Stunden alt), wird per `NOT EXISTS` nicht ein zweites Mal eingeplant. Karten gelten pro Richtung, weil Hin- und Rückübersetzung verschiedene Fähigkeiten sind. Die reine Logik steht in `drills/planning.py` und ist ohne Datenbank getestet.

### ADR-15: Fester Themenkatalog pro Niveau
**Entscheidung:** Die Themen für die Gewichtung sind die stabilen Schlüssel aus `ErrorCategory`, eingeschränkt pro Niveau in `drills/catalog.py` (A1: Präsens, ser/estar, Artikel, Konkordanz, Präpositionen, Wortschatz; A2 zusätzlich Vergangenheitsformen, Futur, Imperativ, Pronomen; ab B1 alles außer `otro` und `ortografia`). Jedes Niveau enthält die Themen darunter. Das Modell bekommt für jeden Satz den Schwerpunkt aus dem Katalog vorgegeben; das Schema lässt nur Werte aus `ErrorCategory` zu, und eine Variante mit anderem Schwerpunkt zählt nicht zur Karte.

**Alternative:** freie Themen vom Modell mit nachträglicher Zusammenfassung (flexibler, aber „ser vs estar“ und „ser/estar“ landen leicht getrennt, die Statistik wird unzuverlässig).

**Begründung:** Gewichten kann man nur, was man verlässlich zählt. Fehlerlog und Satztrainer verwenden dieselben Schlüssel, deshalb fließen beide in dieselbe Statistik.

### ADR-16: Gewichtung der Themen aus Trainer und Gespräch
**Entscheidung:** Pro Thema wird die Beherrschung im Zeitraum `DRILL_MASTERY_WINDOW_DAYS` (Standard 60 Tage) geschätzt: `(Punkte + 1) / (Aufgaben + 0,5 × Gesprächsfehler + 2)`. Das Vorwissen von zwei halb gelösten Sätzen verhindert Sprünge auf 0 oder 1 nach einem einzigen Ergebnis. Gewicht = 0,15 + (1 − Beherrschung). Neue Sätze ziehen ihre Themen gewichtet, jedes höchstens zweimal pro Runde. Ein Fehler im Gespräch zählt wie ein halber falsch gelöster Satz.

**Alternativen:** Gesprächsfehler gleich gewichten (überschätzt Schwächen, weil richtige Verwendungen im Gespräch nicht gezählt werden) oder ganz ignorieren (verschenkt Information).

**Begründung:** Was oft falsch ist, kommt deutlich öfter; was sitzt, behält mit dem Mindestgewicht von 0,15 eine kleine Chance und kommt so weiter vor. Die Datenbank gruppiert nach Thema, Bewertung und Hilfestufe, Python rechnet nur die wenigen Gruppen in Punkte um. Der Zufallsgenerator wird in den Service gegeben, damit Tests reproduzierbar sind.

### Querschnitt Satztrainer: Sicherheit und Effizienz
- **Besitz:** Jede Abfrage enthält die Nutzer-ID. Aufgaben werden per Join über die Runde geladen, fremde und nicht vorhandene IDs ergeben dasselbe 404 (keine Erkundung fremder IDs).
- **Prompt Injection:** Die Antwort steht im Prompt zwischen `<text>`-Markierungen und gilt ausdrücklich als Inhalt. Eine Antwort, die keine Übersetzung ist, ist „wrong“.
- **Kostenschutz:** höchstens `DRILL_ROUNDS_PER_HOUR` neue Runden pro Stunde (Standard 20), Rundengröße 1 bis 12, Antworten höchstens 300 Zeichen, höchstens `DRILL_MAX_ATTEMPTS` Versuche pro Aufgabe (Standard 3). Die Prüfung des Stundenlimits ist nicht gegen gleichzeitige Anfragen gesichert; das genügt für einen Nutzer, die harte Grenze setzt das Budget im Gateway (Etappe 2).
- **Nebenläufigkeit:** Eindeutige Versuchsnummer pro Aufgabe; zwei gleichzeitige Antworten ergeben für die zweite ein 409 statt einer doppelten Bewertung.
- **Abfragen:** Sätze einer Runde per `selectinload` (eine Abfrage statt einer pro Satz), Auswertung per `GROUP BY` in der Datenbank, Index auf `(user_id, created_at)` für Limit und Wiederholungsliste.

## 3. Aufbau des Backends

```
backend/
  src/tutor/
    main.py            App-Fabrik, Lebenszyklus, Middleware
    domain.py          Grundbegriffe: CefrLevel, ErrorCategory, Role
    scenarios.py       Katalog der Gesprächsszenarien
    core/              Konfiguration, Logging, Sicherheit
    db/                Basisklasse, Modelle, Engine und Sessions
    llm/               Schemas (Ausgabeformat), Client, Prompts
    drills/            Reine Logik des Satztrainers: Vergleich, Satzanfang, Themenkatalog,
                       Planung adaptiver Runden mit FSRS (ohne DB und Modell)
    services/          Fachlogik: Gespräch, Satztrainer, Profil
    api/               Router, Abhängigkeiten, Fehlerbehandlung, Health
  migrations/          Alembic
  tests/               Unit- und API-Tests
```
Abhängigkeitsrichtung: `api` → `services` → (`db`, `llm`). Services hängen vom Schnittstellentyp `LLMClient` ab, nicht von der konkreten Implementierung, und lassen sich so ohne Netz testen.

### Aufbau des Frontends

```
frontend/
  src/
    api/               client.ts (einzige Stelle mit fetch), schema.d.ts (generiert)
    conversation/      state.ts (Reducer), useConversation.ts (API und Speicherung)
    drill/             state.ts (Reducer), useDrill.ts (API, nur die Runden-ID im Gerät)
    screens/           Karte, Gespräch, Trainer, Einstellungen, Platzhalter
    components/        Navigation, Avatar, Korrekturkarte, Icons
  public/              Icons und Manifest-Grafiken der PWA
```

## 4. API (Etappe 1)

| Methode und Pfad | Zweck |
|---|---|
| `GET /health/live`, `GET /health/ready` | Lebendigkeits- und Bereitschaftsprüfung (Datenbank) |
| `GET /api/v1/scenarios` | Verfügbare Szenarien, an erster Stelle das freie Gespräch (`frei`) |
| `POST /api/v1/sessions` | Gespräch starten (ohne Angabe: freies Gespräch), liefert die Eröffnung des Gesprächspartners |
| `POST /api/v1/sessions/{id}/turns` | Eigenen Beitrag senden, liefert Antwort und Korrekturen |
| `POST /api/v1/sessions/{id}/end` | Gespräch beenden, liefert die Auswertung |
| `GET /api/v1/profile`, `PATCH /api/v1/profile` | Niveau und Einstellungen |
| `POST /api/v1/sessions/{id}/messages/{message_id}/translation` | Übersetzung eines Beitrags der Gegenseite ins Deutsche (FR-22). Die IDs liefern `opening_message_id` und `reply_message_id` |

### Satztrainer (FR-23, FR-25)

| Methode und Pfad | Zweck |
|---|---|
| `POST /api/v1/drills` | Runde starten (`direction`: `de_es` Standard oder `es_de`, optional `size`, `cefr_level`). Liefert die Aufgaben ohne Lösungen |
| `GET /api/v1/drills/{round_id}` | Stand der Runde zum Fortsetzen (Versuche, freigegebene Hilfen, Lösungen abgeschlossener Aufgaben) |
| `POST /api/v1/drills/{round_id}/items/{item_id}/attempts` | Antwort prüfen: `verdict` (`correct`, `almost`, `wrong`), `graded_by`, Korrekturen im Format aus FR-6, verbleibende Versuche, Lösung sobald abgeschlossen |
| `POST /api/v1/drills/{round_id}/items/{item_id}/hints` | Nächste Hilfestufe: 1 Hinweis, 2 Satzanfang, 3 Lösung (schließt die Aufgabe ab) |
| `POST /api/v1/drills/{round_id}/end` | Runde beenden, Auswertung mit Punkten und Fehlerkategorien (wiederholbar) |

Authentifizierung: statisches Bearer-Token aus der Umgebung (Einzelnutzer). Ein richtiges Anmeldeverfahren ist bei Mehrbenutzerbetrieb vorgesehen.

## 5. Qualitätsstandards

- **Typisierung:** `mypy --strict`
- **Lint und Format:** `ruff`
- **Tests:** `pytest`, Modellaufrufe in Tests gegen einen simulierten HTTP-Server, keine echten Aufrufe
- **Migrationen:** `alembic upgrade head` und `alembic check` in der CI (erkennt Abweichungen zwischen Modellen und Migration)
- **Container:** Multi-Stage-Build, Nutzer ohne Root-Rechte, feste Abhängigkeiten über `uv.lock`
- **CI:** GitHub Actions, Abhängigkeitsupdates über Dependabot
- **Datenschutz im Log:** Texte der Lernenden werden nicht geloggt, nur IDs, Dauer und Tokenzahlen

## 6. Plan

| Etappe | Inhalt | Status |
|---|---|---|
| **1** | Text-Tutor: Backend, Gateway, Datenbank, Compose, Korrekturformat, Tests, CI | fertig: 64 Tests, Compose und Gateway mit dem AI Hub getestet (2026-11-26), freies Gespräch, Übersetzung (FR-22); CI läuft beim ersten Pull Request |
| 1b | Eval-Set für das Korrekturformat und erste Qualitätsmetriken | offen |
| **3a** | Satztrainer Backend: FR-23 (Übersetzungstrainer, beide Richtungen) und FR-25 (Hilfestufen), Fehlerlog aus mehreren Quellen | fertig (2026-11-27): Backend mit 128 Tests, Migration 0003 mit Bestandsdaten gegen PostgreSQL 17 (PGlite) geprüft; Trainer-Bildschirm mit 11 neuen Frontend-Tests (ADR-13). Offen: FR-24, FR-26, FR-28 |
| **3b** | Adaptive Runden: FR-14 und FR-18 für den Satztrainer, FR-27 teilweise (eigene Fehlsätze kommen wieder) | fertig (2026-11-27): Lernkarten mit FSRS (ADR-14), Themenkatalog (ADR-15), Gewichtung aus Trainer und Gespräch (ADR-16); 152 Backend-Tests, Migration 0004 gegen PGlite geprüft |
| **2** | Lerngedächtnis: Fehlerlog auswerten, Learner-MCP-Server, Grammatik-RAG, Niveauberechnung, Langfuse | offen |
| **3** | Zeitformen-Trainer, Lernplan-Agent, Frontend (PWA) | offen |
| **4** | Sprache: Pipeline, Telefon-Modus, Netzrobustheit | offen |
| **5** | Kubernetes, Deployment per GitHub Actions, Observability, Guardrails härten | offen |

Das Gateway-Limit (Anfragen pro Minute, Budget) wird in Etappe 2 mit virtuellen Schlüsseln pro Dienst eingerichtet. Bis dahin nutzt das Backend lokal den Hauptschlüssel des Gateways.
