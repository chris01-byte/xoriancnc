# Meilenstein 5: Werkzeugtabelle, Werkzeuge-Ansicht und Werkzeugwechsel

> **Überholt, kein Auftrag mehr.** Dieser Text ist vom Juli 2026 und bleibt nur als Zeitdokument stehen. Was heute
> gilt, steht im [Wiki](../wiki/README.md) und in den [Entscheidungen](../wiki/referenz/entscheidungen.md), was noch
> kommt, im [Lösungskonzept](../loesungskonzept/loesungskonzept.md).

Aufgabe für einen KI-Agenten (Claude Code). Vorher verbindlich lesen:
`AGENTS.md`, ADR-0001–0013, `docs/api/` (README + Schemata),
`docs/ui/bildschirmstruktur.md`, `docs/service/zustandsmaschine.md`,
`docs/glossar.md`. Aufbauend auf Meilenstein 1–4.

## Ziel

Werkzeuge werden verwaltet, wirken auf Vorschau und Ausführung, und ein
Programm mit `M6`-Werkzeugwechsel läuft am Simulator durch — mit
quittierbarer Wechselaufforderung an den Bediener. Dazu die Ansicht
**„Werkzeuge"** in der UI.

## Anforderungen — Service

1. **Vertragserweiterung** (Muster ADR-0010/0013, separater Commit + ADR):
   Aktionen `tool.table.get` und `tool.table.update` mit engen
   Parameterschemata. Werkzeugfelder gemäß Bildschirmstruktur: `tool`
   (Nummer), `pocket` (Magazinplatz, für den späteren ATC), `type`
   (geschlossene Liste, z. B. Schaftfräser/Bohrer/Planfräser/Sonstige),
   `length_mm`, `diameter_mm`, `comment`. Erstmals auch der
   `requires_ack`-Workflow im Ereignisschema: `tool_change_request`
   mit `event.ack`.
2. **Werkzeugtabelle als eigene Wahrheit:** Der Service besitzt die
   Tabelle (persistent über Neustarts, Ablage im Laufzeitverzeichnis),
   generiert daraus die LinuxCNC-Werkzeugdatei und lädt sie nach
   Änderungen neu. Entwurf und Ablageformat begründet der Agent im ADR.
   Änderungen an der Tabelle erscheinen als Ereignis im Status-Stream
   bzw. lösen die Schnappschuss-Regel der Vorschau aus.
3. **Werkzeugwechsel am Simulator:** `M6 Tn` im Programm oder MDI hält
   die Ausführung an, der Service sendet `tool_change_request`
   (`requires_ack: true`, Werkzeugnummer + Kommentar). Erst nach
   `event.ack` des Bedieners wird fortgesetzt; `program.stop` bricht
   auch im Wartezustand sauber ab (# SAFETY). Zustandsmaschinen-Doku um
   den Wartezustand erweitern (Doku-Test-Kopplung deckt ihn ab).
4. **Werkzeuglängenkorrektur:** Nach Wechsel und `G43` zeigt der
   Status-Stream Werkzeugnummer und wirksame Korrektur; die Vorschau
   berücksichtigt die Tabelle des Anforderungszeitpunkts.
5. **Nachtrag aus dem M4-Review:** Ein Test validiert die Antwort des
   Vorschau-Endpunkts explizit gegen `docs/api/preview.schema.json`.
6. **Tests:** Tabellen-CRUD mit Persistenz über Service-Neustart,
   Ablehnungen (unbekannte Werkzeugnummer, ungültige Werte),
   M6-Workflow (Anforderung → Ack → Fortsetzung; Stop im Wartezustand),
   Integrationstest (Marker `linuxcnc`): Programm mit zwei Werkzeugen
   läuft mit zwei Quittungen bis `program_finished`.

## Anforderungen — UI

7. **Ansicht „Werkzeuge":** Tabelle (Nummer, Magazinplatz, Typ, Länge,
   Durchmesser, Kommentar), aktives Werkzeug hervorgehoben. Anlegen,
   Bearbeiten, Löschen mit Validierung und Bestätigung; Übernehmen
   sendet `tool.table.update` und zeigt Ablehnungen übersetzt.
   Touch-off-Hilfe: „Länge aus aktueller Z-Position übernehmen"
   (Dialog mit Anzeige der aktuellen Position; die eigentliche geführte
   Vermessung mit Taster folgt mit den Antast-Funktionen).
8. **Wechseldialog:** `tool_change_request` erscheint als modale,
   unübersehbare Aufforderung (Werkzeugnummer, Typ, Kommentar) mit
   „Werkzeug eingesetzt — fortsetzen" (`event.ack`) und „Programm
   stoppen". Tastenkürzel dokumentiert; Dialog überlebt einen
   UI-Reload (Zustand kommt aus dem Stream, nicht aus UI-Gedächtnis).
9. **Vorschau-Frische:** Tabellenänderung ⇒ Vorschau der Ausführen-
   Ansicht wird neu angefordert (Regel aus M4, jetzt mit Test).
10. **Tests:** Tabellen-Editierpfad mit Fake-Backend, Wechseldialog
    (Anzeige, Ack, Stop), Frische-Trigger.

## Rahmenbedingungen

Wie etabliert: `ui/` kennt nur den Vertrag; Texte über `i18n/de.ts` und
Glossar (neue Begriffe zuerst ins Glossar); neue Abhängigkeiten je mit
ADR; Branch `agent/meilenstein-5-*`, PR „Ready for review",
`package-lock.json` aktuell halten; beide Testsuiten, Linting, Format
und `tsc --strict` ohne Befunde.

## Abnahmekriterien

- Manuelle Sequenz am Simulator: Werkzeug 1 und 2 mit unterschiedlichen
  Längen anlegen → Programm mit `T1 M6 … T2 M6 …` laden → Vorschau
  berücksichtigt beide → Start → Wechseldialog erscheint, Ack setzt
  fort → zweiter Wechsel ebenso → `program_finished`; DRO zeigt nach
  `G43` die wirksame Korrektur.
- Tabellenänderung bei geladenem Programm ⇒ Vorschau aktualisiert sich.
- `program.stop` während wartendem Wechseldialog beendet sauber.
- Beide Testsuiten grün, Linting/Format/tsc ohne Befunde.

## Ausdrücklich außerhalb des Umfangs

ATC-Automatik (Pneumatik/Magazinsteuerung — der Magazinplatz wird nur
verwaltet), Antasten/geführte Vermessung mit Taster, Diagnose- und
Konfigurationsansicht, Werkzeugradiuskorrektur-Assistenz (G41/G42 läuft,
wird aber nicht gesondert unterstützt), Kiosk-Deployment, Echthardware.
