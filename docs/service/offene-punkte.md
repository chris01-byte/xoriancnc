# Offene Punkte für die Hardware-Phase

> **Diese Liste ist vom Juli 2026 und unvollständig.** Sie nennt keinen der 65
> Mängel aus dem [Prüfbericht](../../audit/2026-12-23/pruefbericht.md) vom
> 23. Dezember 2026. Was zu tun ist und in welcher Reihenfolge, steht im
> [Lösungskonzept](../loesungskonzept/loesungskonzept.md), Abschnitt 7.

Diese Liste inventarisiert absichtlich offene TODO- und SAFETY-Stellen. Sie
ist kein Ersatz für die vollständige
[Hardware-Inbetriebnahme](hardware-inbetriebnahme.md).

## Profilvorlage `uhpc-mill.toml`

- Alle Achswege, Dynamik, HOME_SEQUENCE, Richtung, Step/Dir- oder
  Servo-Parameter und Endschalter-Pegel tragen noch TODO-Markierungen.
- Mesa-IP, E-Stop-Rückmeldung, analoge Spindelfreigabe und der Probelauf-
  Z-Abstand sind am Zielsystem zu messen und zu dokumentieren.
- RS485-Gerätepfad, Umrichterregister, Skalierung sowie Fehlertexte sind mit
  dem S3a-Handbuch und bei stehender Maschine zu verifizieren.

## Sicherheitsmarkierungen im Code

- Einschalten, Totmann, Stopp-Leiter, Referenz und Werkzeugbestätigung sind im
  Maschinenprozess mit `# SAFETY:` markiert. Ihre Simulator-Tests ersetzen keine
  Prüfung an der Hardware.
- Wer bedienen darf, prüft der Service vor jeder Anfrage (ADR-0028), belegt durch die
  Angriffe aus dem Prüfbericht. Offen bis LP-15: Wer das Konto `xorian` übernimmt,
  bekommt über den Echtzeitteil von LinuxCNC den ganzen Rechner.
- Beim Betreiber bleiben ein starkes Kennwort für das Zusehen, Aktualisierungen des
  Betriebssystems und ein Rechner, auf dem niemand nebenbei im Internet surft.
- Die Profilaktivierung und der Update-Pfad dürfen weiterhin nur bei
  sicherem Leerlauf erfolgen; reale Realtime-Eigenschaften müssen auf Ubuntu
  und der Ziel-Mesa geprüft werden.

## Löschbare Feature-Branches nach bestätigtem Merge

Die folgenden bereits gemergten Remote-Branches können nach organisatorischer
Prüfung gelöscht werden; diese Aufgabe löscht sie ausdrücklich nicht:

`agent/meilenstein-1-service`, `agent/meilenstein-2-state-machine`,
`agent/meilenstein-3-ui`, `agent/meilenstein-4-program-preview`,
`agent/meilenstein-5-tool-table`, `agent/meilenstein-6-diagnostics`,
`agent/meilenstein-7-modbus-telemetry`, `agent/meilenstein-8-kiosk-deployment`,
`agent/meilenstein-9-configuration-wizard`, `agent/meilenstein-10-probing` und
`agent/meilenstein-11-program-comfort`.
