# Maschinenprofil

*[Zur Startseite des Wikis](README.md)*

Ein Maschinenprofil beschreibt eine Maschine: Verfahrwege, Geschwindigkeiten, Spindel, Schalter und Klemmen.
XorianCNC baut daraus die Einstellungen für LinuxCNC. Von Hand schreibt sie niemand mehr.

> [!WARNING]
> Mit LP-9 kommt eine neue Fassung („Profil 2“) mit Klemmenbezeichnungen statt GPIO-Nummern. Profile für echte Karten sollten bis dahin nur
> Entwürfe bleiben.

- [Aufbau](#aufbau)
- [Ein Profil anlegen](#ein-profil-anlegen)
- [Welche Angaben man braucht](#welche-angaben-man-braucht)
- [Regeln, die der Service prüft](#regeln-die-der-service-prüft)
- [Was nicht ins Profil gehört](#was-nicht-ins-profil-gehört)

## Aufbau

Ein Profil ist eine Textdatei im Format TOML. Dieser Ausschnitt beschreibt eine Achse:

```toml
[axes.x]
travel_min_mm = 0.0
travel_max_mm = 400.0
max_velocity_mm_min = 3000.0
max_accel_mm_s2 = 300.0

[axes.x.homing]
sequence = 1
direction = "minus"
velocity_mm_min = 600.0
```

| Abschnitt | Inhalt | Pflicht |
|---|---|---|
| `[machine]` | Name, Art, Einheit | ja |
| `[controller]` | Simulator oder Mesa-Karte mit Adresse | ja |
| `[axes.x]`, `[axes.y]`, `[axes.z]` | Verfahrweg, Geschwindigkeit, Beschleunigung, Referenzfahrt, Antrieb, Schalter | ja |
| `[spindle]` | Drehzahlen, Ansteuerung, Messwerte vom Umrichter | ja |
| `[program]` | Werte für den Probelauf, zurzeit ohne Wirkung | ja |
| `[safety]` | Rückmeldung des Not-Aus | bei einer Mesa-Karte |
| `[probe]` | Taster und Messtaster, zurzeit ohne Wirkung | nein |

**Jedes Feld mit Grenzen und Bedeutung** nennt die [Nachschlageseite](referenz/maschinenprofil.md).

Zwei Vorlagen liegen bei: [`sim.toml`](../../profiles/sim.toml) für den Simulator und
[`uhpc-mill.toml`](../../profiles/uhpc-mill.toml) als Muster für eine Maschine mit Mesa-Karte. Das Muster
startet absichtlich nicht, solange noch ein `TODO` darin steht.

## Ein Profil anlegen

1. Ansicht **„Konfiguration“** öffnen und die Rückfrage bestätigen.
2. **„Entwurf aus Profil erstellen“** kopiert ein vorhandenes Profil. Das aktive Profil selbst lässt sich
   nicht ändern.
3. Der **„Assistent“** führt in sechs Schritten durch die wichtigsten Werte. Im **„Expertenmodus“** bearbeitet
   man den Text selbst.
4. **„Entwurf speichern“** geht auch, wenn noch etwas fehlt.
5. **„Prüfen“** nennt jeden Fehler mit Stelle, erwartetem und gefundenem Wert.
6. Maschine ausschalten, dann **„Validiertes Profil aktivieren“**. Die Steuerung startet neu. Scheitert das,
   läuft das vorige Profil weiter.

Danach einschalten, neu referenzieren und die Nullpunkte prüfen.

## Welche Angaben man braucht

| Angabe | Woher |
|---|---|
| Verfahrwege | messen. Lieber einige Millimeter weniger als bis zum Anschlag |
| Schritte je Millimeter | Schritte je Umdrehung × Mikroschritte ÷ Spindelsteigung. Danach mit der Messuhr prüfen |
| Höchstgeschwindigkeit, Beschleunigung | Datenblatt des Antriebs, dann vorsichtig herantasten |
| Richtung und Reihenfolge der Referenzfahrt | **Z zuerst und nach oben,** damit das Werkzeug frei ist |
| Eingänge und Ausgänge | Handbuch der Karte und eigener Schaltplan |
| Drehzahlen der Spindel | Datenblatt |

## Regeln, die der Service prüft

- **Die Null der Z-Achse liegt oben:** `travel_max_mm = 0`, `travel_min_mm` ist negativ. Vor jedem
  Werkzeugwechsel fährt Z dorthin.
- **Die Reihenfolge der Referenzfahrt hat keine Lücke** und beginnt bei 0 oder 1. Sonst ließe LinuxCNC Achsen
  aus.
- **Eine Mesa-Karte braucht** Kartentyp, Adresse, Antriebe für alle Achsen, Spindel und die Rückmeldung des
  Not-Aus.
- **Fehlende Endschalter** sperren nichts, aber die Oberfläche warnt davor.
- **Fehlende Referenzschalter** sperren an einer Karte die Referenzfahrt und damit jedes Fahren.

## Was nicht ins Profil gehört

- **Eigene HAL-Zeilen,** etwa für eine Bremse. Sie stehen in `/etc/xoriancnc/custom.hal` und gehören root,
  siehe [Kiosk-Betrieb](../service/kiosk-betrieb.md#eigene-hal-zeilen). LinuxCNC führt sie mit Systemrechten
  aus, und ein Profil, das jemand weitergibt, soll das nicht können. Ein altes Profil mit dem Abschnitt
  `[custom_hal]` lehnt der Service ab und nennt diesen Grund.
- **Zugang aus dem Netz.** Er gehört zum Rechner, nicht zur Maschine.
- **Nullpunkte und Werkzeuge.** Die stellt man an der Oberfläche ein.
