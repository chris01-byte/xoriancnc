# ADR-0010: Präzisierung des Kommandovertrags vor Meilenstein 2

- Status: angenommen, geändert durch
  [ADR-0025](ADR-0025-zustandsmodell-und-kommandos-im-maschinenprozess.md): Die
  Zulässigkeit prüft der Maschinenprozess gegen `activity`
- Datum: 2026-07-10

## Kontext

Der v1-API-Vertrag ist ausdrücklich ein Entwurf. Sein bisheriges
`command.schema.json` enthielt ausschließlich ungebundene Definitionen:
eine Validierung an der Wurzel akzeptierte damit jedes Dokument, und die
Parameter waren nicht an ihre Aktion gebunden. Zusätzlich unterschieden sich
Aktionsnamen und Antwortform vom verbindlichen Umfang von Meilenstein 2.

## Entscheidung

Vor der Service-Implementierung wird der Entwurf schema-first präzisiert.
Der Vertrag verwendet die M2-Aktionen, `command.response`, das Feld
`reason` und eine geschlossene Menge von Ablehnungsgründen. Die Wurzel des
Schemas unterscheidet Anfrage und Antwort; jede Anfrage bindet `action` an
ein enges Parameterschema. Die für M2 nicht implementierte Ereignis- und
Quittierungsreserve bleibt im Ereignisschema erhalten, wird aber nicht
ausgeliefert.

`machine.enable` ist die einzige freigegebene Anforderung, die den
LinuxCNC-Simulator aus dem Software-Not-Aus in den eingeschalteten Zustand
überführen darf. Sie kann keinen Hardware-Not-Aus übersteuern: bleibt dessen
Signal aktiv, bleibt der gemeldete Maschinenzustand `estop`.

## Konsequenzen

Der Service kann eingehende und ausgehende Kommandos exakt validieren und
immer einen der dokumentierten, maschinenlesbaren Gründe senden. Da v1 bis
zu diesem Commit noch ein Entwurf ohne nutzbaren Kommando-Client ist, ist
keine Protokollversions-Erhöhung nötig. Spätere Entfernung oder Umdeutung
dieser Felder folgt der Versionierungsregel in `docs/api/README.md`.
