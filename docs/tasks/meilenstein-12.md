# Meilenstein 12: Feinschliff, abgesicherter LAN-Zugriff, Projektabschluss

> **Überholt, kein Auftrag mehr.** Dieser Text ist vom Juli 2026 und bleibt nur als Zeitdokument stehen. Was heute
> gilt, steht im [Wiki](../wiki/README.md) und in den [Entscheidungen](../wiki/referenz/entscheidungen.md), was noch
> kommt, im [Lösungskonzept](../loesungskonzept/loesungskonzept.md).

Aufgabe für einen KI-Agenten (Claude Code). Vorher verbindlich lesen:
`AGENTS.md`, ADR-0004/0017, `docs/api/`, `docs/ui/bildschirmstruktur.md`.
Letzter Software-Meilenstein vor der Hardware-Phase — danach wird nur
noch gegen echte Maschinenbefunde gearbeitet.

## Teil A — Gestaltungs-Feinschliff (seit M3 aufgeschoben)

1. **Stilleitfaden zuerst:** `docs/ui/gestaltung.md` mit den Gestaltungs-
   Tokens (Farbpalette dunkles Industriethema, Zustandsfarben —
   Eilgang/Vorschub/Warnung/Fehler/Probelauf konsistent mit der
   3D-Vorschau —, Typografie-Skala, Abstände, Radien) und den Regeln
   aus ADR-0004. Danach ALLE Ansichten gegen den Leitfaden vereinheitlicht;
   Tokens zentral (CSS-Variablen/Theme), keine Streuwerte in Komponenten.
2. **Zustands-Politur:** Lade-, Leer- und Fehlerzustände jeder Ansicht
   (kein weißes Nichts, keine springenden Layouts), Verbindungsverlust-
   Banner einheitlich, Fokusreihenfolge und sichtbarer Tastaturfokus
   durchgängig, Kontraste für Werkstattlicht (WCAG-AA-Orientierung),
   Lesbarkeit auf Armlänge im Kiosk (Mindestschriftgrößen prüfen).
3. **Keine Funktionsänderungen** in Teil A — reine Darstellung. Wo
   Politur eine Logikänderung erfordern würde: notieren, nicht umsetzen.

## Teil B — Abgesicherter LAN-Zugriff (Aufschub aus M8)

4. **Vertrag + ADR:** Optionale LAN-Freigabe bleibt eine bewusste
   Konfigurationsentscheidung (M8-Prinzip). Wenn aktiv: Anmeldung mit
   PIN und zwei Rollen — **Beobachten** (Status/Vorschau, keinerlei
   Kommandos) und **Bedienen** (voller Umfang). Durchsetzung
   AUSSCHLIESSLICH im Service: Verbindungen tragen eine Rolle, Kommandos
   von Beobachter-Verbindungen werden serverseitig abgelehnt
   (`forbidden` als neuer Ablehnungsgrund) — UI-Ausblendung ist nur
   Spiegelung (# SAFETY, AGENTS.md §2.4 sinngemäß). PIN-Ablage nur als
   Hash in der Deploy-Konfiguration, nie im Profil, nie im Repo;
   Brute-Force-Bremse (Verzögerung nach Fehlversuchen).
5. **Kiosk bleibt unberührt:** localhost-Verbindungen sind weiterhin
   ohne Anmeldung Bedienen-Rolle (das Gerät an der Maschine). Doku in
   `kiosk-betrieb.md` inkl. unveränderter Warnung, dass LAN-Freigabe
   Maschinensteuerung bedeutet und TLS/Netztrennung Sache des Betreibers
   ist.

## Teil C — Projektabschluss

6. **LIZENZ:** `LICENSE`-Datei ergänzen — Entscheidung per ADR unter
   Würdigung der GPLv2-Bindung durch die LinuxCNC-Anbindung (ADR-0001,
   README-Lizenzhinweis); Drittlizenzen der Laufzeitabhängigkeiten in
   `docs/lizenzen.md` zusammengeführt (aus den ADR-Angaben).
7. **README-Endstand:** Funktionsüberblick mit den sechs Ansichten,
   Schnellstart (Simulator + Kiosk), Verweis auf Checklisten und
   Meilenstein-Historie in `docs/tasks/`.
8. **Aufräumen:** erledigte Feature-Branches als löschbar auflisten
   (nicht löschen), offene TODO-/SAFETY-Kommentare inventarisieren in
   `docs/service/offene-punkte.md` — das wird die Arbeitsliste der
   Hardware-Phase.

## Tests

- Service: Rollen-Durchsetzung (Beobachter-Kommando ⇒ `forbidden`,
  localhost ⇒ Bedienen ohne PIN, falsche PIN ⇒ Verzögerung wächst),
  Schema des Anmelde-Handshakes.
- UI: Anmeldedialog-Fluss, Beobachter-Modus blendet Stellteile aus und
  zeigt die Rolle sichtbar, Tokens-Konsistenztest (kein Komponentenstil
  außerhalb des Themes — Lint-Regel oder Testheuristik, Entscheidung
  dem Agenten überlassen und dokumentieren).

## Rahmenbedingungen

Wie etabliert (Vertrag zuerst, ADRs, Glossar — Beobachten, Bedienen,
Freigabe —, Branch `agent/meilenstein-12-*`, PR „Ready for review",
Lockfile, beide Suiten + alle Prüfwerkzeuge grün).

## Abnahmekriterien

- Optischer Durchgang: alle sechs Ansichten folgen erkennbar demselben
  Leitfaden; Probelauf-, Warn- und Fehlerfarben stimmen zwischen
  Statusleiste, Dialogen und 3D-Vorschau überein.
- LAN-Modus am Simulator: Beobachter sieht live, kann nichts stellen
  (auch nicht per direktem WebSocket-Kommando); Bedienen erst nach PIN;
  Kiosk lokal unverändert ohne Anmeldung.
- LICENSE und `docs/lizenzen.md` vorhanden; `offene-punkte.md` gefüllt.
- Beide Testsuiten grün, alle Prüfwerkzeuge ohne Befunde.

## Ausdrücklich außerhalb des Umfangs

TLS/Zertifikate, Mehrbenutzer mit Konten, Fernzugriff übers LAN hinaus,
neue Funktionen jeder Art, Echthardware.
