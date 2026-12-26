# Meilenstein 4: Programmlauf und 3D-Vorschau

> **Überholt, kein Auftrag mehr.** Dieser Text ist vom Juli 2026 und bleibt nur als Zeitdokument stehen. Was heute
> gilt, steht im [Wiki](../wiki/README.md) und in den [Entscheidungen](../wiki/referenz/entscheidungen.md), was noch
> kommt, im [Lösungskonzept](../loesungskonzept/loesungskonzept.md).

Aufgabe für einen KI-Agenten (Claude Code). Vorher verbindlich lesen:
`AGENTS.md`, ADR-0001–0012 (insbesondere ADR-0006), `docs/api/README.md`,
`docs/api/preview.schema.json` samt Beispiel in `docs/api/examples/`,
`docs/ui/bildschirmstruktur.md`, `docs/glossar.md`. Aufbauend auf
Meilenstein 1–3 (Service mit Kommandos, UI mit Rahmen und „Einrichten").

## Ziel

Ein Programm kann hochgeladen, als 3D-Bahn geprüft und am Simulator
ausgeführt werden: HTTP-Schnittstelle im Service, Ansicht **„Ausführen"**
mit Three.js-Vorschau und Laufsteuerung in der UI, dazu die Ansicht
**„Programm"** in Grundausbau (Dateiliste, G-Code-Anzeige, MDI-Historie).

## Anforderungen — Service

1. **HTTP-Endpunkte** exakt gemäß `docs/api/README.md`
   (`GET/PUT/GET/DELETE /api/v1/programs…`): Programmablage in
   `~/.xoriancnc/programs/`, Namensvalidierung (kein Pfad-Escape),
   Fehlerform `{ "error": …, "reason" aus Vertrag }`.
2. **Vorschau-Endpunkt** (ADR-0006): LinuxCNC-Interpreter im
   Vorschau-Modus, Bögen serverseitig mit `max_deviation_mm`
   (Standard 0,05) tesselliert, Antwort validiert gegen
   `preview.schema.json`. Interpreterfehler (Syntax, unbekannter Code)
   liefern eine verständliche Fehlermeldung mit Zeilennummer.
3. **Programmlauf-Kommandos:** `program.load`, `program.start`,
   `program.pause`, `program.resume`, `program.stop`,
   `program.set_single_block`. Zustandsmaschine und
   `docs/service/zustandsmaschine.md` entsprechend erweitern
   (Doku-Test-Kopplung aus M2 bleibt bestehen und muss die neuen Zeilen
   abdecken). Status-Stream liefert `program`-Teilbaum (Datei, Zeile,
   Fortschritt) gemäß Statusschema.
4. **Ereignisse:** `program_finished` sowie `error` bei Laufabbruch.
5. **Tests:** HTTP-Endpunkte (Gutfälle, Pfad-Escape-Abwehr, not_found),
   Vorschau gegen Schema + Beispielprogramm, Zustandsmaschinen-Erweiterung,
   Integrationstests (Marker `linuxcnc`): kurzes Programm laden → starten →
   `program_finished`; Pause/Resume verändert Ausführungszustand.

## Anforderungen — UI

6. **Ansicht „Ausführen":** Three.js-Vorschau aus dem Preview-Endpunkt
   (`points` direkt als `Float32Array` in `BufferGeometry`; Eilgang und
   Vorschub visuell unterscheidbar; Kamera-Fit aus `bounds`; Orbit/Zoom
   mit Touch und Maus). Gefahrener Weg wird über `paths[].line` gegen
   `program.line` aus dem Status-Stream hervorgehoben, aktuelle Zeile
   markiert. Steuerleiste: Start/Pause/Fortsetzen/Stopp, Einzelsatz,
   Fortschritt und Programmname; Spiegelung der Zulässigkeit wie in M3.
   Stopp-Bestätigung nur bei laufendem Programm NICHT erforderlich —
   Stopp muss der schnellste Klick der Ansicht sein (# SAFETY-Kommentar).
7. **Ansicht „Programm":** Programmliste (hochladen per Dateiauswahl,
   löschen mit Bestätigung), G-Code-Anzeige mit Zeilennummern und
   Mitlauf-Markierung der aktiven Zeile, MDI-Eingabe mit Historie
   (Pfeiltasten). Kein Editor in diesem Meilenstein — nur Anzeige.
8. **Vorschau-Frische:** Nach Nullpunkt- oder Werkzeugtabellenänderung
   und nach `program.load` fordert die UI die Vorschau neu an
   (Schnappschuss-Regel aus dem Vertrag).
9. **Tests:** Vorschau-Datenpfad (Beispiel-JSON → Geometrieaufbau),
   Fortschritts-Hervorhebung (line-Vergleich), Upload-/Fehlerpfade mit
   HTTP-Fake, MDI-Historie.

## Rahmenbedingungen

- Wie gehabt: `ui/` kennt nur den Vertrag; keine G-Code-Interpretation
  im Frontend — die UI darf G-Code-Text anzeigen, aber nie deuten.
- Vertragslücken: separater Commit + ADR (Muster ADR-0010/0011).
- Neue Abhängigkeiten (three, ggf. HTTP-Client) je mit ADR (Lizenz).
- Branch `agent/meilenstein-4-*`, PR „Ready for review",
  `package-lock.json` committen (Lehre aus M3).

## Abnahmekriterien

- Manuelle Sequenz am Simulator: Testprogramm (liegt bei:
  `profiles/beispiele/nut.ngc`, vom Agenten zu erstellen — einfache Nut
  mit G0/G1/G2) hochladen → Vorschau erscheint mit korrekten Bögen →
  enable, home, start → Bahn färbt sich mit dem Fortschritt, DRO läuft →
  Pause/Fortsetzen → Ende zeigt `program_finished`-Meldung.
- Einzelsatz: Programm hält nach jedem Satz, Fortsetzen springt einen
  Satz weiter.
- Vorschaufehler sichtbar: Programm mit Syntaxfehler zeigt Meldung mit
  Zeilennummer statt leerer Szene.
- Beide Testsuiten grün, Linting/Format/tsc ohne Befunde.

## Ausdrücklich außerhalb des Umfangs

Werkzeugtabelle und -vermessung, Antasten, Diagnose- und
Konfigurationsansicht, G-Code-Editor, Restzeitschätzung über die
Vorschau-Statistik hinaus, Kiosk-Deployment, Mesa-/Echthardware.
