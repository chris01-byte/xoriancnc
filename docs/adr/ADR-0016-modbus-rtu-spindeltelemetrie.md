# ADR-0016: Lesender Modbus-RTU-Poller für Spindeltelemetrie

**Status:** angenommen, geändert durch ADR-0034 (jeder Messwert wird geprüft)

**Datum:** 2026-07-11

## Kontext

Der S3a-AC-Servoumrichter stellt über RS485 an CN3 nützliche Messwerte bereit.
Diese Werte dürfen weder die Bewegungsfreigabe beeinflussen noch als Ersatz
für die hartverdrahtete E-Stop- und Spindelfreigabekette wirken. Eine Lösung
muss ohne Hardware testbar sein, einzelne Ausfälle klar kennzeichnen und
Umrichterfehler einmalig melden.

## Entscheidung

Der Service erhält einen eigenen lesenden Poller in `service/src/core/`.
Seine austauschbare Registerquelle erlaubt eine simulierte Quelle in Tests und
einen seriellen `pymodbus`-Client für RS485. `pymodbus` (BSD-3-Clause) und
`pyserial` (BSD-3-Clause) ergänzen die Service-Laufzeit; sie kapseln RTU-
Rahmen, Parität und Antwortfehler. Der Poller läuft unabhängig vom
LinuxCNC-Statuspoll und liefert nur einen threadsicheren Telemetrie-
Schnappschuss sowie asynchrone Ereignisse.

Die Registerkarte samt Skalierung sowie Byte- und Wortreihenfolge ist
vollständig Teil von `[spindle.modbus]`. Nach `failure_threshold`
aufeinanderfolgenden Fehlversuchen bleibt der letzte Messwert sichtbar, wird
aber `stale: true`; eine Warnung wird genau einmal erzeugt. Eine erfolgreiche
Abfrage setzt den Zustand ohne Bedienaktion zurück. Ein neuer Fehlercode ungleich
Null erzeugt einmalig `spindle_drive_fault`; Modbus schreibt nie Register.

## Konsequenzen

- Ein getrenntes oder fehlerhaftes Modbus-Kabel blockiert keine LinuxCNC-
  Bewegung, kein Joggen und keinen Programmlauf.
- Die Diagnose zeigt Link und Messwertfrische, kann aber keine Spindel oder
  Sicherheitskette bedienen.
- Die S3a-UHPC-Vorlage enthält keine behaupteten Registeradressen; eine
  qualifizierte Person überprüft sie am Handbuch und anschließend an der
  Maschine gemäß der erweiterten Checkliste.
