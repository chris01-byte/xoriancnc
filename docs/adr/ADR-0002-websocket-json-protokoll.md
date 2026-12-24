# ADR-0002: WebSocket/JSON als Protokoll zwischen UI und Service

- Status: angenommen, ergänzt durch ADR-0034 (lesbare Felder, Warteschlangen, Alter der Werte)
- Datum: 2026-07-10

## Kontext

UI und Machine-Service (ADR-0001) brauchen ein Protokoll: laufende
Statusaktualisierung (~10–20 Hz fürs DRO), Kommandos mit Bestätigung,
asynchrone Ereignisse, Dateiübertragung. Kandidaten: WebSocket/JSON, gRPC,
REST-Polling.

## Entscheidung

**WebSocket mit JSON-Nachrichten** als Hauptkanal, ergänzt um **HTTP** für
Dateien und Vorschau-Geometrie (ADR-0006). Kein gRPC (Browser-Unterstützung
nur über Umwege, schwerer zu debuggen), kein Polling (Latenz, Last).

Vier Nachrichtenkategorien, jede Nachricht trägt `v` (Protokollversion):

1. **Status-Stream** (Service→UI, Push): nach Verbindungsaufbau einmal
   Vollzustand, danach Deltas. Positionen, Maschinen-/Programmstatus,
   aktives WCS, Werkzeug, Overrides, aktive G-/M-Codes.
2. **Kommandos** (UI→Service, Request/Response): jede Anfrage trägt eine
   `id`; Antwort ist `accepted` oder `rejected` mit maschinenlesbarem
   Grund. Validierung gegen die Zustandsmaschine erfolgt im Service.
3. **Ereignisse** (Service→UI, asynchron): Fehler, Antast-Ergebnis, Programmende.
   Worauf die Maschine wartet, steht seit ADR-0034 im Status.
4. **Dateien/Geometrie** (HTTP): Programm-Upload/-Download,
   Vorschau-Geometrie.

Alle Nachrichten-Schemata liegen als JSON-Schema in `docs/api/` und sind
dort die einzige Wahrheit (AGENTS.md §2.5).

## Konsequenzen

- Browser-nativ, remote-fähig, gut mit Standardwerkzeugen zu debuggen.
- Mehrere gleichzeitige UI-Clients werden vom Service bedient und bleiben
  konsistent (alle sehen denselben Stream).
- JSON-Overhead ist bei 10–20 Hz und lokalem Netz vernachlässigbar; sollte
  es je knapp werden, ist eine Binärkodierung eine Protokollversion, kein
  Architekturbruch.
