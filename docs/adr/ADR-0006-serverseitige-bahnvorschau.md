# ADR-0006: Serverseitige Bahnvorschau über den LinuxCNC-Interpreter

- Status: angenommen, ergänzt durch ADR-0026 (eigener Prozess, Startlage, Startprüfung)
- Datum: 2026-07-10

## Kontext

Die Ausführen-Ansicht zeigt eine 3D-Bahnvorschau (Three.js). Naheliegend,
aber gefährlich wäre ein eigener G-Code-Parser im Frontend: Er würde den
LinuxCNC-Interpreter (rs274ngc) zwangsläufig nur unvollständig nachbilden
(Modalzustände, Kompensationen, Unterprogramme) — die Vorschau könnte etwas
anderes zeigen, als die Maschine fährt.

## Entscheidung

Die Bahngeometrie wird **ausschließlich serverseitig** erzeugt: Der
Machine-Service lässt das Programm vom LinuxCNC-Interpreter im
Vorschau-/Simulationsmodus durchlaufen und liefert die fertige Geometrie
(Polylinien/Bögen mit Bewegungsart Eilgang/Vorschub, Ebenen- und
Werkzeuginformation) über HTTP an die UI. `ui/src/viz/` rendert nur.

Kein G-Code-Parsing in JavaScript/TypeScript — auch nicht „nur für die
Anzeige" (AGENTS.md §2.7).

## Konsequenzen

- Die Vorschau zeigt garantiert die Interpretation, die auch die Maschine
  ausführt; Offsets und Werkzeugkompensation sind automatisch korrekt.
- Fortschrittsanzeige („gefahrener Weg") entsteht durch Verknüpfung der Bahnpfade mit
  Zeile und gefahrenem Weg der Maschine (ADR-0026).
- Kosten: Vorschau erfordert einen Service-Roundtrip beim Laden eines
  Programms; bei großen Programmen wird die Geometrie ggf. ausgedünnt
  (Detailstufen) — Optimierung, kein Architekturthema.
