# API-Vertrag XorianCNC (v1, Entwurf)

Dieser Ordner ist die **einzige Wahrheit** für die Kommunikation zwischen
`xoriand` (Machine-Service) und `xorian-ui` (AGENTS.md §2.5). Nachrichten
laufen als JSON über WebSocket (ADR-0002); Dateien und Vorschau-Geometrie
über HTTP (siehe Abschnitt „HTTP-Schnittstelle", ADR-0006).

## Dateien

| Datei                 | Inhalt |
|-----------------------|--------|
| `common.schema.json`  | Gemeinsame Definitionen (Achsen, Position, WCS, Zustände) |
| `status.schema.json`  | Status-Stream Service→UI (Vollzustand + Deltas) |
| `command.schema.json` | Kommandos UI→Service und Antwortformat |
| `event.schema.json`   | Asynchrone Ereignisse Service→UI |
| `profile.schema.json` | Schema der TOML-Maschinenprofile (ADR-0003) |
| `preview.schema.json` | Vorschau-Geometrie für die 3D-Bahndarstellung (ADR-0006) |
| `examples/`           | Validierbare Beispieldokumente als Referenz |

## HTTP-Schnittstelle

Basis: `http://<host>:8400/api/v1`. Antworten sind JSON; Fehler haben die
Form `{ "error": "<reason>", "message": "…" }` mit den Ablehnungsgründen
aus `command.schema.json`.

| Methode & Pfad | Zweck |
|----------------|-------|
| `GET /programs` | Programmliste (Name, Größe, geändert) |
| `PUT /programs/{name}` | Programm hochladen/ersetzen (Body: G-Code, UTF-8) |
| `GET /programs/{name}` | Programm herunterladen |
| `DELETE /programs/{name}` | Programm löschen |
| `GET /programs/{name}/preview?max_deviation_mm=0.05` | Vorschau-Geometrie gemäß `preview.schema.json` |

Regeln zur Vorschau (ADR-0006): Die Geometrie erzeugt ausschließlich der
Service über den LinuxCNC-Interpreter im Vorschau-Modus — Bögen werden
serverseitig mit der Sehnentoleranz `max_deviation_mm` (Standard 0,05 mm)
tesselliert, Koordinaten sind Werkstückkoordinaten des aktiven WCS in mm.
`points` ist ein flaches Koordinatenfeld und wird in der UI direkt als
`Float32Array` in eine Three.js-`BufferGeometry` übernommen. Der
Fortschritt („gefahrener Weg") entsteht durch Vergleich von `paths[].line`
mit `program.line` aus dem Status-Stream. Die Vorschau ist ein
Schnappschuss: Nach Änderungen an Offsets oder Werkzeugtabelle fordert die
UI eine neue an.

## Regeln

1. **Schema zuerst.** Neue Nachrichten oder Felder werden erst hier
   definiert, dann implementiert — nie umgekehrt.
2. **Versionierung.** Jede Nachricht trägt `v` (ganzzahlig, aktuell 1).
   Additive Änderungen (neue optionale Felder, neue Aktionen, neue
   Ereignisarten) erhöhen `v` nicht; Empfänger ignorieren unbekannte Felder
   tolerant. Entfernte oder umgedeutete Felder erhöhen `v` und erfordern
   einen ADR-Eintrag.
3. **Validierung.** Service-Ausgaben und UI-Eingaben werden in Tests gegen
   diese Schemata geprüft (JSON Schema Draft 2020-12). Das Profilschema
   wird nach dem TOML-Parsen auf die entstandene Struktur angewendet.
4. **Benennung & Einheiten.** Feldnamen englisch, `snake_case`, Begriffe
   gemäß `docs/glossar.md`. Einheiten: mm, mm/min, mm/s², U/min, Sekunden —
   keine impliziten Umrechnungen.
5. **Status: Entwurf.** v1 deckt den Umfang der Bildschirmstruktur
   (docs/ui) ab und wird in der Prototypphase geschärft; ab dem ersten
   nutzbaren Stand gilt Regel 2 strikt.

## Meilenstein 2: Kommandofehler

Ein syntaktisch korrektes `command` mit lesbarer `id`, das das
Kommando-Schema verletzt, erhält eine `command.response` mit
`status: "rejected"` und `reason: "invalid_params"`. Ein nicht als JSON
lesbarer Frame oder ein Frame ohne gültige `id` ist kein korrelierbares
Kommando; der Service schließt diese Verbindung mit einem Protokollfehler,
statt eine fremde oder erfundene `id` zu antworten.

LinuxCNC kann eine schema-valide MDI-Zeile später ablehnen. Das Kommando
wird dann angenommen und die LinuxCNC-Meldung folgt als nicht quittierbares
`event` mit `name: "error"` und `requires_ack: false`.

## Meilenstein 3: Status-Synchronisierung

Die UI akzeptiert Status-Deltas nur nach einem Vollzustand und bei lückenloser
`seq`. Bei einer Lücke oder einem Verbindungsverlust verwirft sie ihren lokalen
Schnappschuss und baut die WebSocket-Verbindung neu auf; der Service liefert
danach wieder `full: true` mit `seq: 0`. Es gibt kein `status.resync`-Kommando.

Das Statusfeld `busy` spiegelt, ob der Service derzeit keinen weiteren
bewegungsrelevanten Setup-Befehl zulässt. Es umfasst Interpreter-Aktivität und
einen vom Service überwachten kontinuierlichen Jog und ermöglicht damit nur
eine Komfortanzeige der Zustandsmaschine; die verbindliche Entscheidung bleibt
immer im Service.
