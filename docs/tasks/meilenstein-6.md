# Meilenstein 6: Mesa-Grundlagen und Diagnose-Ansicht

> **Überholt, kein Auftrag mehr.** Dieser Text ist vom Juli 2026 und bleibt nur als Zeitdokument stehen. Was heute
> gilt, steht im [Wiki](../wiki/README.md) und in den [Entscheidungen](../wiki/referenz/entscheidungen.md), was noch
> kommt, im [Lösungskonzept](../loesungskonzept/loesungskonzept.md).

Aufgabe für einen KI-Agenten (Claude Code). Vorher verbindlich lesen:
`AGENTS.md`, ADR-0001–0014 (besonders ADR-0003), `docs/api/`,
`docs/ui/bildschirmstruktur.md`, `docs/glossar.md`.

## Leitgedanke dieses Meilensteins (SICHERHEIT)

Erstmals gerät echte Hardware in Reichweite. Es gilt strikt:
**Erst sehen, dann bewegen.** Dieser Meilenstein liefert Konfiguration
und Sichtbarkeit (Diagnose); er fügt KEINE neue Bewegungsfunktion hinzu.
Der Agent entwickelt und testet ausschließlich am Simulator. Jeder erste
Test an echter Hardware wird vom Menschen nach der in diesem Meilenstein
zu erstellenden Checkliste durchgeführt — niemals vom Agenten
vorweggenommen oder als „sicher" deklariert.

## Anforderungen — Profil & Generator

1. **Profilschema-Erweiterung** (`controller.type = "mesa"`), separater
   Commit + ADR: Karte (zunächst geschlossene Liste: `7i95`, `7i76e`),
   IP-Adresse, je Achse Anschlusszuordnung (Step/Dir bzw. Servo),
   Skalierung, invertierbare Endschalter-Eingänge, Referenzfahrt-Parameter,
   Not-Aus-Ketten-Eingang (nur Rückmeldung — die Kette selbst ist
   Hardware), Spindel zunächst nur Freigabe + Analogsollwert (Modbus
   folgt in einem eigenen Meilenstein). Alle Bewegungsgrenzen im Profil
   sind Pflichtfelder ohne Standardwerte — der Generator erfindet nie
   Geschwindigkeiten oder Beschleunigungen (# SAFETY).
2. **Generator:** erzeugt aus einem Mesa-Profil deterministisch INI/HAL
   mit hostmot2-Treiber. Endschalter und Not-Aus-Rückmeldung sind in der
   generierten Konfiguration IMMER verdrahtet, wenn im Profil vorhanden;
   ein Profil ohne Endschalter erzeugt eine deutliche Warnung im Log und
   im Status. `[custom_hal]`-Escape-Hatch aus ADR-0003 wird angehängt,
   niemals vermischt.
3. **UHPC-Vorlage:** `profiles/uhpc-mill.toml` als auskommentierte,
   ausführlich dokumentierte Vorlage mit `# TODO:`-Platzhaltern für alle
   maschinenspezifischen Werte (Pins, Skalierungen, Verfahrwege). Keine
   erfundenen Werte — Platzhalter müssen das Laden absichtlich
   verhindern, bis sie ausgefüllt sind.
4. **Inbetriebnahme-Checkliste:** `docs/service/hardware-inbetriebnahme.md`
   — schrittweise Mensch-Checkliste: Not-Aus-Kette zuerst prüfen,
   Endschalter von Hand betätigen und in der Diagnose beobachten,
   erste Achsbewegung mit minimaler Geschwindigkeit und Hand am Not-Aus,
   Richtungsprüfung, Referenzfahrt einzeln, erst dann normale Werte.

## Anforderungen — Sichtbarkeit

5. **Status-Stream-Erweiterung** (Vertrag + ADR): `io`-Teilbaum mit den
   kuratierten Signalen aus dem Profil (Endschalter je Achse, Not-Aus-
   Rückmeldung, Spindel-Freigabe) und `link`-Teilbaum (Verbindung
   Service↔LinuxCNC sowie hostmot2-Paketstatus zur Mesa-Karte, am
   Simulator als `sim` gekennzeichnet).
6. **Ansicht „Diagnose":** Live-Anzeige der `io`-Signale (Endschalter
   leuchten beim Betätigen — das ist der zentrale Bring-up-Test),
   Verbindungsstatus aller Glieder, Ereignis-/Fehlerlog (letzte N aus
   dem Stream, mit Zeitstempel). Reine Anzeige, keine Stellfunktionen.
7. **Simulator-Abdeckung:** `sim.toml` erhält simulierte `io`-Signale,
   damit Diagnose-Ansicht und Tests ohne Hardware funktionieren.

## Tests

- Schema: Mesa-Profil Gutfall + Fehlfälle (fehlende Pflicht-Grenzwerte,
  unbekannte Karte, doppelte Pin-Belegung ⇒ Ablehnung mit klarem Pfad).
- Generator: Determinismus; Endschalter-/Not-Aus-Verdrahtung nachweisbar
  in der Ausgabe; Warnungspfad bei fehlenden Endschaltern.
- UHPC-Vorlage: Laden schlägt mit verständlicher Meldung fehl, solange
  TODO-Platzhalter enthalten sind.
- UI: Diagnose-Ansicht mit Fake-Stream (Signalwechsel sichtbar, Log
  rolliert), Verbindungsverlust-Anzeige.
- Beide Suiten, Linting, Format, `tsc --strict` ohne Befunde.

## Rahmenbedingungen

Wie etabliert (Vertrag zuerst, ADR je Entscheidung/Abhängigkeit, Branch
`agent/meilenstein-6-*`, PR „Ready for review", Lockfile aktuell).
Zusätzlich: Der Agent formuliert nirgends, eine Hardware-Funktion sei
„getestet" — am Simulator Verifiziertes wird als solches gekennzeichnet.

## Abnahmekriterien

- Simulator: Diagnose zeigt `io`-Signale und Linkstatus live; Log füllt
  sich bei Ereignissen.
- `xoriand --profile` mit einem vollständigen Mesa-Testprofil (Fixture)
  generiert INI/HAL; Inhalte für Endschalter/Not-Aus im Generat belegt.
- UHPC-Vorlage verweigert das Laden mit hilfreicher Meldung.
- Checkliste liegt vor und deckt mindestens Not-Aus, Endschalter,
  Erstbewegung, Richtung, Referenzfahrt ab.

## Ausdrücklich außerhalb des Umfangs

Modbus-RTU-Spindelanbindung (eigener Meilenstein; Vorarbeit aus den
S3a-Recherchen fließt dort ein), Konfigurations-Assistent (ADR-0007,
Stufe 2), ATC-Pneumatik, Antasten, Kiosk-Deployment, jede Form von
automatisiertem Hardware-Test.
