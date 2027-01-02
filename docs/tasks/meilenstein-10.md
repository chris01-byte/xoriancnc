# Meilenstein 10: Antasten und geführte Werkzeugvermessung

> **Überholt, kein Auftrag mehr.** Dieser Text ist vom Juli 2026 und bleibt nur als Zeitdokument stehen. Was heute
> gilt, steht im [Wiki](../wiki/README.md) und in den [Entscheidungen](../wiki/referenz/entscheidungen.md), was noch
> kommt, im [Lösungskonzept](../loesungskonzept/loesungskonzept.md).

Aufgabe für einen KI-Agenten (Claude Code). Vorher verbindlich lesen:
`AGENTS.md`, ADR-0001–0018, `docs/api/`, `docs/ui/bildschirmstruktur.md`,
`docs/service/zustandsmaschine.md`, `docs/glossar.md`.

## Ziel

Werkstück-Nullpunkte werden angetastet statt angekratzt: geführte
Antast-Zyklen (Kante, Ecke, Bohrung) in der Ansicht „Einrichten" und eine
geführte Werkzeuglängenvermessung am festen Messtaster in „Werkzeuge".
Vollständig am Simulator entwickelbar über einen simulierten
Tastereingang.

## Anforderungen — Profil & Service

1. **Profilerweiterung `[probe]`** (Vertrag zuerst, separater Commit +
   ADR): Tastspitzen-Durchmesser, Eingangssignal (Verweis auf io),
   Antastvorschub schnell/fein, maximaler Suchweg, Abhebeweg; optional
   `[probe.toolsetter]` mit Position (Maschinenkoordinaten) und
   Referenzhöhe für die Längenvermessung. Alle Bewegungswerte sind
   Pflichtfelder ohne Defaults (# SAFETY, Muster ADR-0015).
2. **Antast-Zyklen im Service** (Aktionen `probe.edge`, `probe.corner`,
   `probe.bore`, `probe.tool_length`): intern über G38-Zyklen des
   Interpreters; Ablauf schnell antasten → abheben → fein antasten.
   Ergebnis als vorhandenes Ereignis `probe_result` (Position,
   berechnetes Ergebnis, verwendete Parameter). Zustandsmaschine:
   Antasten nur referenziert, eingeschaltet, kein Programmlauf; während
   des Zyklus `busy`; `program.stop`-Äquivalent (`probe.abort`) bricht
   jederzeit sauber mit Abheben ab (# SAFETY).
3. **Fehlerpfade:** kein Kontakt innerhalb des Suchwegs ⇒ definierter
   Fehler (kein Weiterfahren), Tastersignal bereits beim Start aktiv ⇒
   Ablehnung mit klarer Meldung, Endschalter während Zyklus ⇒ Abbruch.
4. **Ergebnis-Anwendung im Service:** Kante ⇒ Achse im gewählten WCS
   nullen inklusive Tastspitzen-Radiuskompensation nach Antastrichtung;
   Ecke ⇒ zwei Achsen; Bohrung ⇒ Mitte aus vier Antastungen;
   Werkzeuglänge ⇒ Eintrag in der Werkzeugtabelle (M5-Pfad). Die
   Anwendung erfolgt erst nach expliziter Bestätigung des Bedieners —
   Messung und Übernahme sind getrennte Schritte.
5. **Simulierter Taster:** `sim.toml` erhält einen simulierten
   Tastereingang, der bei konfigurierbarer Position auslöst — damit sind
   alle Zyklen und Fehlerpfade (auch „kein Kontakt") testbar.
6. **io-Stream:** Tastersignal als Live-Signal ergänzen (Diagnose und
   Dialoge zeigen es).

## Anforderungen — UI

7. **Antast-Dialoge in „Einrichten":** geführte Abläufe für Kante
   (Achse + Richtung wählen), Ecke (Quadrant), Bohrung — jeweils:
   Parameter mit Profil-Vorbelegung, Live-Tastersignal sichtbar,
   expliziter Start mit Bestätigung (Hinweis Not-Aus), Fortschritt,
   Ergebnisanzeige mit „In WCS übernehmen"-Schritt. Abbrechen-Knopf
   ist während des gesamten Zyklus der prominenteste (# SAFETY).
8. **Geführte Längenvermessung in „Werkzeuge":** nur sichtbar, wenn
   `[probe.toolsetter]` im Profil vorhanden; führt Werkzeugwahl →
   Bestätigung → Zyklus → Ergebnis → Tabellenübernahme. Der
   Touch-off-Weg aus M5 bleibt als Alternative erhalten.
9. **Voraussetzungs-Hinweise:** Dialoge erklären fehlende
   Voraussetzungen konkret („Nicht referenziert", „Kein Tastereingang im
   Profil") statt nur zu sperren.

## Tests

- Service: Ergebnis-Mathematik (Radiuskompensation je Richtung,
  Bohrungsmitte, Längenberechnung gegen Referenzhöhe) als reine
  Unit-Tests; Zyklus-Zustandsmaschine (busy, abort mit Abheben,
  kein-Kontakt, Signal-schon-aktiv); Schema-Fehlfälle des Profils;
  Integrationsmarker: Kantenzyklus am Sim setzt WCS korrekt.
- UI: Dialogfluss mit Fake-Stream (Start-Bestätigung, Live-Signal,
  Ergebnis-Übernahme getrennt), Voraussetzungs-Hinweise, Abbruchpfad.

## Rahmenbedingungen

Wie etabliert (Vertrag zuerst als eigener Commit; ADR je Entscheidung;
Glossar zuerst für neue Begriffe — Antasten, Tastspitze, Messtaster,
Suchweg, Abheben; Branch `agent/meilenstein-10-*`; PR „Ready for
review"; Lockfile; beide Suiten + Linting/Format/tsc/shellcheck grün).
`docs/service/hardware-inbetriebnahme.md` um einen Taster-Abschnitt
erweitern (Polarität prüfen, Auslösetest von Hand VOR erstem Zyklus,
Tastspitzen-Durchmesser vermessen statt Nennmaß).

## Abnahmekriterien

- Simulator: Kante X− antasten ⇒ WCS-Null sitzt um den
  Tastspitzenradius versetzt korrekt; Bohrungszyklus findet die Mitte;
  Längenvermessung schreibt die Tabelle nach Bestätigung.
- Fehlerpfade sichtbar: kein Kontakt ⇒ verständliche Meldung, kein
  Weiterfahren; Abbruch mitten im Zyklus hebt ab und endet sauber.
- Beide Testsuiten grün, alle Prüfwerkzeuge ohne Befunde.

## Ausdrücklich außerhalb des Umfangs

Tasterkalibrierung (Rundlauf/Vorspannung), 3D-Taster-Protokolle über
einen einfachen Schalteingang hinaus, Werkstück-Messreports,
Radiuskorrektur-Assistenz, ATC, Echthardware-Verifikation.
