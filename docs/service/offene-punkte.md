# Offene Punkte für die Hardware-Phase

> **Diese Liste ist vom Juli 2026 und unvollständig.** Sie nennt keinen der 65
> Mängel aus dem [Prüfbericht](../../audit/2026-12-23/pruefbericht.md) vom
> 23. Dezember 2026. Was zu tun ist und in welcher Reihenfolge, steht im
> [Lösungskonzept](../loesungskonzept/loesungskonzept.md), Abschnitt 7.

Diese Liste inventarisiert absichtlich offene TODO- und SAFETY-Stellen. Sie
ist kein Ersatz für die vollständige
[Hardware-Inbetriebnahme](hardware-inbetriebnahme.md).

## Profilvorlage `vorlage-mesa.toml`

- Alle Werte, die von der Maschine abhängen, tragen eine TODO-Markierung. Bis die letzte weg ist,
  startet die Vorlage nicht. Wie man sie ausfüllt, steht im
  [Wiki](../wiki/maschinenprofil.md#ein-profil-anlegen).
- RS485-Gerätepfad, Umrichterregister, Skalierung sowie Fehlertexte sind mit
  dem Handbuch des Umrichters und bei stehender Maschine zu verifizieren.

## Sicherheitsmarkierungen im Code

- Einschalten, Totmann, Stopp-Leiter, Referenz und Werkzeugbestätigung sind im
  Maschinenprozess mit `# SAFETY:` markiert. Ihre Simulator-Tests ersetzen keine
  Prüfung an der Hardware.
- Wer bedienen darf, prüft der Service vor jeder Anfrage (ADR-0028), belegt durch die
  Angriffe aus dem Prüfbericht. Seit LP-15 laufen Service und LinuxCNC unter getrennten Konten (ADR-0033). Wer den Service
  übernimmt, kann die Maschine bedienen, aber nicht den Rechner.
- Beim Betreiber bleiben ein starkes Kennwort für das Zusehen, Aktualisierungen des
  Betriebssystems und ein Rechner, auf dem niemand nebenbei im Internet surft.
- Die Profilaktivierung und der Update-Pfad dürfen weiterhin nur bei
  sicherem Leerlauf erfolgen; reale Realtime-Eigenschaften müssen auf Ubuntu
  und der Ziel-Mesa geprüft werden.

## Am Rechner der Maschine

- Installation, Update und Bildschirm liefen nur in virtuellen Maschinen. Was ein echter Rechner zeigen muss, steht in der
  [Anleitung](installation.md#am-echten-rechner-zu-prüfen).
- Eine Tastatur auf dem Bildschirm gibt es nicht. Wer Zahlen eingibt, braucht eine echte.
- Für zwei Bildschirme zugleich ist das Fenster nicht gedacht.

## Löschbare Feature-Branches nach bestätigtem Merge

Die folgenden bereits gemergten Remote-Branches können nach organisatorischer
Prüfung gelöscht werden; diese Aufgabe löscht sie ausdrücklich nicht:

`agent/meilenstein-1-service`, `agent/meilenstein-2-state-machine`,
`agent/meilenstein-3-ui`, `agent/meilenstein-4-program-preview`,
`agent/meilenstein-5-tool-table`, `agent/meilenstein-6-diagnostics`,
`agent/meilenstein-7-modbus-telemetry`, `agent/meilenstein-8-kiosk-deployment`,
`agent/meilenstein-9-configuration-wizard`, `agent/meilenstein-10-probing` und
`agent/meilenstein-11-program-comfort`.
