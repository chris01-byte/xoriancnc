# XorianCNC

Moderne, aufgeräumte CNC-Steuerungsoberfläche auf Basis des
LinuxCNC-Echtzeitkerns. Zielplattform: Ubuntu + Mesa-Karten (Ethernet).

**Status: Meilenstein 2.** Der Machine-Service `xoriand` erzeugt eine
LinuxCNC-Simulator-Konfiguration aus `profiles/sim.toml`, liefert den
validierten Status-Stream und nimmt über dieselbe WebSocket-Verbindung
zustandsgeprüfte M2-Kommandos entgegen.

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
| `docs/adr/` | Architekturentscheidungen (ADR-0001 … ADR-0010) |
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

## Entwicklung

Voraussetzungen sind Python 3.11 oder neuer sowie eine LinuxCNC-Installation
auf Ubuntu für den echten Simulator. Der Python-Interpreter muss das
LinuxCNC-Modul sehen können. Mit dem LinuxCNC-System-Python ist ein virtuelles
Environment mit Systempaketen der einfachste Weg:

```bash
python3 -m venv --system-site-packages .venv
.venv/bin/python -m pip install "./service[dev]"
```

Der Service wird aus dem Repository-Wurzelverzeichnis gegen das
Simulatorprofil gestartet. Er erzeugt seine INI- und HAL-Dateien
deterministisch unter `~/.xoriancnc/runtime/sim/` und stellt den Status unter
`ws://localhost:8400/ws` bereit:

```bash
.venv/bin/python -m xoriand --profile profiles/sim.toml
.venv/bin/python tools/watch_status.py
```

`watch_status.py` zeigt die DRO-Positionen an und beendet sich mit einer
Fehlermeldung, falls eine empfangene Nachricht den API-Vertrag verletzt.

## Meilenstein-2-Kommandos

Der Service prüft jedes Kommando in seiner Zustandsmaschine und sendet die
korrelierte Antwort auf derselben WebSocket-Verbindung. Kontinuierliches
Joggen endet beim Verbindungsabbruch seines Clients oder nach dem
Totmann-Timeout; dieser ist beim Start konfigurierbar (Standard eine Sekunde):

```bash
.venv/bin/python -m xoriand --profile profiles/sim.toml --jog-timeout-seconds 1
```

Für die manuelle Simulator-Abnahme steht ein CLI zur Verfügung. Die Reihenfolge
ist: einschalten, Referenzfahrt abwarten, dann verfahren oder MDI verwenden.

```bash
.venv/bin/python tools/send_command.py machine.enable
.venv/bin/python tools/send_command.py axis.home all
.venv/bin/python tools/send_command.py jog.increment x plus 10 500
.venv/bin/python tools/send_command.py wcs.zero_axis x
.venv/bin/python tools/send_command.py mdi.execute "G0 X20"
.venv/bin/python tools/send_command.py machine.disable
```

Die vollständigen Formen und Grenzen stehen in
[`docs/api/command.schema.json`](docs/api/command.schema.json); die
verbindliche Zulässigkeitsmatrix in
[`docs/service/zustandsmaschine.md`](docs/service/zustandsmaschine.md).

Die normalen Tests laufen ohne Hardware. Der echte LinuxCNC-Integrationstest
trägt den Marker `linuxcnc` und wird übersprungen, wenn Executable oder
Python-Modul nicht installiert sind:

```bash
(cd service && ../.venv/bin/python -m pytest)
(cd service && ../.venv/bin/python -m pytest -m linuxcnc)
(cd service && ../.venv/bin/python -m ruff check .)
(cd service && ../.venv/bin/python -m ruff format --check .)
```

## Lizenzhinweis

XorianCNC baut auf LinuxCNC (GPLv2) auf. Bei Übernahme oder Verlinkung von
LinuxCNC-Komponenten gelten die Pflichten der GPLv2, insbesondere die
Offenlegung des Quellcodes bei Weitergabe.
