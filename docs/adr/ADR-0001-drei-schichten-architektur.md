# ADR-0001: Drei-Schichten-Architektur

- Status: angenommen
- Datum: 2026-07-10

## Kontext

XorianCNC soll eine moderne Oberfläche für den LinuxCNC-Echtzeitkern werden
(Ubuntu, Mesa-Karten). Stufe 1 bedient die eigene Fräsmaschine; Stufe 2 soll
eine kuratierte Distribution mit Einrichtungsassistent werden — ohne Neubau.
Bestehende LinuxCNC-GUIs verweben UI, Logik und Konfiguration; genau das
wollen wir vermeiden.

## Entscheidung

Drei strikt getrennte Schichten:

1. **Machine-Service** (`service/`, Python): einzige Komponente mit
   LinuxCNC-Bezug (Python-Interface, Status-Kanal, HAL). Kapselt alles
   LinuxCNC-Spezifische in `service/src/core/` und bietet nach außen die
   API aus ADR-0002 an. Enthält die verbindliche Zustandsmaschine
   (Sicherheitsprüfungen).
2. **UI** (`ui/`, Web-Frontend): kennt ausschließlich die API. Kein
   LinuxCNC-Import, keine eigene Zustandsableitung, keine Sicherheitslogik.
3. **Konfiguration** (`profiles/` + `service/src/config/`): lesbare
   TOML-Maschinenprofile (ADR-0003); der Service generiert daraus die
   LinuxCNC-INI/HAL-Konfiguration.

## Konsequenzen

- UI ist austauschbar/erweiterbar (Kiosk, Tablet, Remote) ohne Eingriff in
  den Unterbau; mehrere gleichzeitige UIs sind konsistent.
- Stufe 2 (Einrichtungsassistent, fremde Hardware) ist ein Ausbau der
  Konfigurationsschicht, kein Umbau.
- Mehraufwand: API-Vertrag muss gepflegt werden (bewusst in Kauf genommen,
  siehe AGENTS.md §2.5).
- Der LinuxCNC-Echtzeitkern (Motion, Trajektorienplanung, hostmot2) wird
  unverändert übernommen und niemals dupliziert.
