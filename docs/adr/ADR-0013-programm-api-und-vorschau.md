# ADR-0013: Programm-API, Vorschau-Frische und gemeinsamer HTTP/WS-Server

- Status: angenommen, ergänzt durch ADR-0026 (Laufkopie, `program.check`, eigener Prozess)
- Datum: 2026-07-10

## Kontext

Meilenstein 4 ergänzt neben dem bestehenden WebSocket-Statuskanal eine
Programmablage mit Uploads und eine serverseitige Vorschau. Der bisherige
WebSocket-Server kann HTTP-Request-Bodies nicht verarbeiten und kann daher
keine `PUT`-Uploads auf demselben API-Port anbieten. Zugleich muss die UI eine
Vorschau zuverlässig erneuern können, ohne Maschinenzustand selbst abzuleiten.

## Entscheidung

Der Service verwendet `aiohttp` (Apache-2.0) als gemeinsame asynchrone
Laufzeit für `/ws` und `/api/v1/programs…` auf Port 8400. Die HTTP-Antworten,
Programm-Metadaten und Fehlerformen werden in `program.schema.json`
schema-first festgelegt.

Die Vorschau entsteht ausschließlich in `service/src/core/` über den
LinuxCNC-Interpreter und dessen Vorschau-Canon. Der Browser rendert die
gelieferten Punkte nur. Der Status erhält `preview_revision`; der Service
erhöht sie für ein geladenes Programm sowie Änderungen am WCS-Kontext. So
fordert jede UI bei einem neuen Schnappschuss-Kontext eine frische Vorschau an.

Für die Web-UI kommt `three` (MIT) mit dem nativen `OrbitControls`-Modul zum
Einsatz. Es gibt keinen G-Code-Parser und keinen React-Three-Wrapper; die
Darstellung verwendet direkt die API-Geometrie in `BufferGeometry`.

## Konsequenzen

Programmkommandos bleiben vollständig durch die Zustandsmaschine geprüft;
insbesondere ist `program.stop` als schneller, in jedem Zustand erlaubter
Sicherheitsweg verfügbar. `program_finished` wird als Ereignis an alle
verbundenen Clients verteilt. Die neue HTTP-Laufzeit bleibt in `service/src/api/`,
während LinuxCNC-spezifische Vorschau- und Laufbefehle weiterhin ausschließlich
in `service/src/core/` liegen.
