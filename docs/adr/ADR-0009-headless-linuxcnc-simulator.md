# ADR-0009: Kopflose LinuxCNC-Simulator-Sitzung mit HALUI

- Status: abgelöst durch [ADR-0023](ADR-0023-maschinenprozess-als-display-programm.md)
- Datum: 2026-07-10

## Kontext

`xoriand` ist der alleinige Adapter zum LinuxCNC-Kern. Für den
schreibgeschützten Status-Stream braucht der Simulator keinen zweiten,
grafischen LinuxCNC-Desktop. Ein AXIS- oder Werkzeugwechsel-Dialog würde den
Start in einer automatisierten oder Kiosk-nahen Umgebung unnötig an einen
X-Server binden.

## Entscheidung

Die generierte Simulator-INI nutzt `halui` als kopflose LinuxCNC-Bedienung.
Sie lädt `LIB:basic_sim.tcl` mit `-no_use_hal_manualtoolchange`; die dortige
Simulationsbasis stellt weiterhin Motion, Referenzschalter, Spindel und die
werkzeugbezogenen HAL-Rückmeldungen bereit. M1 bietet keine Kommandos und
keinen Werkzeugwechsel über die Service-API.

## Konsequenzen

Der Simulator kann ohne Legacy-GUI gestartet werden, während die WebSocket-UI
den Status exklusiv über den API-Vertrag erhält. Ein interaktiver
Werkzeugwechsel wird erst zusammen mit einer validierten Kommando-Route in
einem späteren Meilenstein ergänzt.
