# ADR-0020: Arbeitskopie und expliziter Probelauf

**Status:** angenommen; Probelauf seit 2026-12-23 gesperrt (`not_available`),
Neubau mit LP-12 des [Lösungskonzepts](../loesungskonzept/loesungskonzept.md).
Die alte Umsetzung ist mit ADR-0025 gelöscht. Die Arbeitskopie und `dry_run` sind durch
Laufkopie, Startprüfung und `mode` abgelöst (ADR-0026)

**Datum:** 2026-07-11

## Kontext

Ein geladenes Programm ist eine vom Interpreter verwendete Datei. Gleichzeitiges
Bearbeiten würde Vorschau, Bedienoberfläche und die reale Ausführung entkoppeln.
Ein Probelauf darf außerdem weder unabsichtlich gewählt werden noch die Spindel
oder die reale Z-Bahn unklar behandeln.

## Entscheidung

Die UI erzeugt zum Bearbeiten eines geladenen Programms eine **Arbeitskopie**.
Das geladene Original bleibt dadurch bis zu einem bewussten Laden der Kopie
unverändert. Der Service blockiert ein Überschreiben der aktuell laufenden Datei
unabhängig von der UI mit `busy`; ein gleichnamiges, nur geladenes Programm wird
nach atomischem Speichern kontrolliert neu geladen.

Jeder `program.start` trägt `dry_run` explizit. Bei `true` verwendet der
Service den profilierten, verpflichtenden Z-Abstand, sperrt die Spindel im
Laufzeitadapter und kennzeichnet den Status als Probelauf. Nach Ende, Stopp oder
Abbruch ist kein Probelauf mehr aktiv. Der Browser interpretiert weder G-Code
noch Sicherheitszustände selbst.

Die Probelauf-Vorschau wird als explizite `dry_run=true`-Anfrage beim
Vorschau-Endpunkt angefordert. Der Service hebt die bereits interpreterseitig
erzeugte Geometrie um den Profilabstand an; damit bleiben Syntax, Bögen und
Koordinatenhoheit vollständig beim LinuxCNC-Interpreter.

Es entstehen keine neuen Laufzeitabhängigkeiten.

## Konsequenzen

- Ein Probelauf ist im Status und in der Statusleiste unübersehbar.
- Vorschau und Syntaxprüfung bleiben vollständig beim LinuxCNC-Interpreter.
- Der reale Spindel- und Z-Abstandspfad muss vor dem ersten Hardwareeinsatz
  zusätzlich geprüft werden.
