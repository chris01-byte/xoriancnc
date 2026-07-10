# XorianCNC

Moderne, aufgeräumte CNC-Steuerungsoberfläche auf Basis des
LinuxCNC-Echtzeitkerns. Zielplattform: Ubuntu + Mesa-Karten (Ethernet).

**Status: Konzeptphase.** Es existiert noch kein Produktivcode — dieses
Repository enthält die vollständige Architektur- und Konzeptdokumentation
sowie das Verzeichnisgerüst.

## Idee in einem Absatz

LinuxCNC besteht aus zwei Welten: einem ausgereiften Echtzeitkern (Motion,
Trajektorienplanung, HAL, hostmot2-Treiber für Mesa) und einer historisch
gewachsenen GUI-/Konfigurationsschicht. XorianCNC übernimmt den Kern
unverändert und ersetzt die obere Schicht durch eine klare, moderne
Architektur: ein Machine-Service kapselt LinuxCNC vollständig, ein
Web-Frontend (Kiosk + Remote) spricht ausschließlich dessen API, und
lesbare TOML-Maschinenprofile ersetzen die INI/HAL-Handarbeit — inklusive
geführtem Einrichtungsassistenten.

## Aufbau

| Pfad        | Inhalt |
|-------------|--------|
| `AGENTS.md` | Verbindliche Arbeitsregeln und Konventionen (zuerst lesen) |
| `docs/adr/` | Architekturentscheidungen (ADR-0001 … ADR-0007) |
| `docs/api/` | API-Vertrag (JSON-Schema) — die einzige Wahrheit zwischen Service und UI |
| `docs/ui/`  | Bildschirmstruktur und Bedienkonzept |
| `docs/glossar.md` | Verbindliche Fachbegriffe (UI deutsch / API englisch) |
| `service/`  | Machine-Service (Python) — einziger Ort mit LinuxCNC-Bezug |
| `ui/`       | Web-Frontend (TypeScript) — kennt nur die API |
| `profiles/` | TOML-Maschinenprofile (`sim.toml`, maschinenspezifisch) |
| `deploy/`   | Kiosk-Setup, systemd |
| `tools/`    | Entwicklungsskripte |

## Stufenplan

1. **Stufe 1 (aktuell):** Fräsen, eigene Maschine, Entwicklung gegen den
   LinuxCNC-Simulator; Architektur so geschnitten, dass Stufe 2 ein Ausbau
   ist, kein Neubau.
2. **Stufe 2:** kuratierte Distribution mit Einrichtungsassistent für
   weitere Mesa-Hardware.

## Lizenzhinweis

XorianCNC baut auf LinuxCNC (GPLv2) auf. Bei Übernahme oder Verlinkung von
LinuxCNC-Komponenten gelten die Pflichten der GPLv2, insbesondere die
Offenlegung des Quellcodes bei Weitergabe.
