# Felder im Maschinenprofil

<!-- Erzeugt von tools/build_wiki.py aus docs/api/profile.schema.json. Nicht von Hand ändern. -->

*Erzeugt aus `docs/api/profile.schema.json`. [Zur Startseite des Wikis](../README.md)*

Ein Profil ist eine TOML-Datei. Wie man eines anlegt, steht in
[Maschinenprofil](../maschinenprofil.md). Diese Seite nennt jedes Feld.

Für `[axes.y]` und `[axes.z]` gilt dasselbe wie für `[axes.x]`, bei Z kommt eine Regel
dazu: travel_max_mm muss 0 sein: Die Null der Z-Achse liegt oben. Vor jedem Werkzeugwechsel und bei G53 G0 Z0 fährt Z dorthin (ADR-0027).

## `[machine]`

Pflicht: ja. Name und Art der Maschine.

| Feld | Werte | Pflicht | Bedeutung |
|---|---|---|---|
| `name` | Text bis 64 Zeichen | ja | Frei wählbar, nur druckbare Zeichen, auch kein geschütztes Leerzeichen. |
| `type` | `"mill"` | ja | Bisher gibt es nur Fräsmaschinen. |
| `units` | `"mm"` | ja | Das Profil rechnet in Millimetern. Ein Programm darf trotzdem in Zoll geschrieben sein (G20). |

## `[controller]`

Pflicht: ja. Was die Achsen und die Spindel ansteuert.

| Feld | Werte | Pflicht | Bedeutung |
|---|---|---|---|
| `type` | `"sim"`, `"mesa"` | ja | sim = LinuxCNC-Simulator ohne Hardware; mesa = Mesa-Karte am Netzwerkkabel. |
| `board` | `"7i95"`, `"7i76e"` | nein | Kartentyp. Nur bei mesa, dort Pflicht. |
| `ip` | Text | nein | Feste Adresse der Karte. Nur bei mesa, dort Pflicht. |

## `[network]`

Veraltet. Ohne Wirkung seit ADR-0028: Ob andere Geräte zusehen dürfen, legt der Rechner fest, nicht das Profil. Ältere Profile dürfen den Abschnitt noch enthalten, mit Profil 2 entfällt er.

| Feld | Werte | Pflicht | Bedeutung |
|---|---|---|---|
| `bind_address` | Text | ja | Ohne Wirkung. |

## `[axes]`

Pflicht: ja. Genau die drei Achsen X, Y und Z.

### `[axes.x]`

Pflicht: ja.

| Feld | Werte | Pflicht | Bedeutung |
|---|---|---|---|
| `travel_min_mm` | Zahl | ja | Untere Grenze des Verfahrwegs in Maschinenkoordinaten, in mm. |
| `travel_max_mm` | Zahl | ja | Obere Grenze des Verfahrwegs in Maschinenkoordinaten, in mm. |
| `max_velocity_mm_min` | Zahl über 0 | ja | Höchste Geschwindigkeit der Achse in mm/min, auch im Eilgang. |
| `max_accel_mm_s2` | Zahl über 0 | ja | Beschleunigung beim Anfahren und Bremsen in mm/s². Einzelne Zeilen und Eilgänge bremst LinuxCNC nur mit der halben, der Bremsweg ist dann länger als berechnet. |

#### `[axes.x.homing]`

Pflicht: ja. Referenzfahrt dieser Achse.

| Feld | Werte | Pflicht | Bedeutung |
|---|---|---|---|
| `sequence` | ganze Zahl von 0 bis 3 | ja | Die kleinste Nummer fährt zuerst, gleiche fahren zusammen. Die Nummern beginnen bei 0 oder 1 und haben keine Lücke, sonst ließe LinuxCNC Achsen aus. |
| `direction` | `"plus"`, `"minus"` | ja | In diese Richtung sucht die Achse ihren Referenzschalter. |
| `velocity_mm_min` | Zahl über 0 | ja | Geschwindigkeit beim Suchen in mm/min. Nachgemessen wird mit einem Viertel davon. |

#### `[axes.x.drive]` mit `type = "step_dir"`

Pflicht: nein. Antrieb mit Schritt- und Richtungssignal, etwa ein Schrittmotor.

| Feld | Werte | Pflicht | Bedeutung |
|---|---|---|---|
| `type` | `"step_dir"` | ja | Antrieb mit Takt und Richtung, etwa ein Schrittmotor. |
| `channel` | ganze Zahl von 0 bis 31 | ja | Nummer des Schrittgenerators auf der Karte, ab 0. |
| `position_scale` | Zahl über 0 | ja | Schritte je mm. |
| `step_gpio` | ganze Zahl von 0 bis 255 | ja | GPIO-Nummer des Schrittsignals. |
| `dir_gpio` | ganze Zahl von 0 bis 255 | ja | GPIO-Nummer des Richtungssignals. |
| `invert_step` | `true`, `false` | ja | true kehrt den Pegel des Schrittsignals um. |
| `invert_dir` | `true`, `false` | ja | true kehrt die Fahrtrichtung um. |

#### `[axes.x.drive]` mit `type = "servo"`

Pflicht: nein. Servoantrieb mit Drehgeber. LinuxCNC regelt die Lage und gibt den Sollwert als PWM aus.

| Feld | Werte | Pflicht | Bedeutung |
|---|---|---|---|
| `type` | `"servo"` | ja | Servo mit Drehgeber, die Lage regelt LinuxCNC. |
| `encoder_channel` | ganze Zahl von 0 bis 31 | ja | Nummer des Drehgebereingangs, ab 0. |
| `pwm_channel` | ganze Zahl von 0 bis 31 | ja | Nummer des PWM-Ausgangs für den Sollwert, ab 0. |
| `position_scale` | Zahl über 0 | ja | Zählschritte des Drehgebers je mm. |
| `enable_gpio` | ganze Zahl von 0 bis 255 | ja | GPIO-Nummer der Reglerfreigabe. |
| `invert_enable` | `true`, `false` | ja | true kehrt den Pegel der Freigabe um. |

#### `[axes.x.drive.pid]`

Pflicht: ja. Werte des Lagereglers in LinuxCNC (Baustein pid).

| Feld | Werte | Pflicht | Bedeutung |
|---|---|---|---|
| `p` | Zahl ab 0 | ja | Proportionalanteil (Pgain). |
| `i` | Zahl ab 0 | ja | Integralanteil (Igain). |
| `d` | Zahl ab 0 | ja | Differenzialanteil (Dgain). |
| `ff0` | Zahl ab 0 | ja | Vorsteuerung mit der Solllage (FF0), bei einem Lageregler meist 0. |
| `deadband` | Zahl ab 0 | ja | Abweichung in mm, unter der der Regler nichts tut. |
| `max_output` | Zahl über 0 | ja | Größter Betrag des Stellwerts (maxoutput). |

#### `[axes.x.limits]`

Pflicht: nein. Schalter dieser Achse. Was fehlt, gilt als nicht angeschlossen, und der Service warnt davor.

| Feld | Werte | Pflicht | Bedeutung |
|---|---|---|---|
| `min` | [Eingang](#eingang) | nein | Endschalter am unteren Ende. |
| `max` | [Eingang](#eingang) | nein | Endschalter am oberen Ende. |
| `home` | [Eingang](#eingang) | nein | Referenzschalter. Ohne ihn gibt es für diese Achse keine Referenzfahrt. |

## `[spindle]`

Pflicht: ja. Drehzahlbereich und Ansteuerung der Spindel.

| Feld | Werte | Pflicht | Bedeutung |
|---|---|---|---|
| `control` | `"sim"`, `"analog"` | ja | sim = nachgebildet; analog = Sollwert über einen PWM-Ausgang der Karte. |
| `rpm_min` | Zahl ab 0 | ja | Kleinste Drehzahl in U/min. |
| `rpm_max` | Zahl über 0 | ja | Größte Drehzahl in U/min. Bei analog entspricht sie dem vollen Sollwert. |

### `[spindle.analog]`

Pflicht: nein. Sollwert und Freigabe der Spindel an der Karte. Die Freigabe folgt der Freigabekette. Bei mesa Pflicht.

| Feld | Werte | Pflicht | Bedeutung |
|---|---|---|---|
| `pwm_channel` | ganze Zahl von 0 bis 31 | ja | Nummer des PWM-Ausgangs für die Drehzahl, ab 0. |
| `enable_gpio` | ganze Zahl von 0 bis 255 | ja | GPIO-Nummer der Spindelfreigabe. |
| `invert_enable` | `true`, `false` | ja | true kehrt den Pegel der Freigabe um. |

### `[spindle.modbus]`

Pflicht: nein. Lesende Spindeltelemetrie. Modbus kann weder E-Stop noch Spindelfreigabe ersetzen.

| Feld | Werte | Pflicht | Bedeutung |
|---|---|---|---|
| `transport` | `"sim"`, `"rtu"` | ja | sim = erfundene Messwerte für Tests; rtu = serielle Leitung, etwa RS485. |
| `device` | Text | nein | Serielle Schnittstelle unter /dev/serial/by-id, damit der Name nach dem Umstecken gleich bleibt. |
| `baudrate` | ganze Zahl von 1200 bis 1000000 | nein | Geschwindigkeit der Leitung, wie am Umrichter eingestellt. |
| `parity` | `"N"`, `"E"`, `"O"` | nein | N = keine, E = gerade, O = ungerade. |
| `slave_id` | ganze Zahl von 1 bis 247 | ja | Adresse des Umrichters am Modbus. |
| `timeout_ms` | ganze Zahl über 0, höchstens 10000 | ja | So lange wartet eine Abfrage auf die Antwort. |
| `poll_interval_ms` | ganze Zahl über 0, höchstens 60000 | ja | Abstand der Abfragen. |
| `failure_threshold` | ganze Zahl von 1 bis 100 | ja | Nach so vielen gescheiterten Abfragen nacheinander gelten die Messwerte als veraltet. |
| `fault_texts` | Abschnitt | ja | Klartext zu den Fehlernummern des Umrichters. |

#### `[spindle.modbus.registers]`

Pflicht: ja. Wo der Umrichter seine Messwerte ablegt.

| Feld | Werte | Pflicht | Bedeutung |
|---|---|---|---|
| `rpm_actual` | Abschnitt | ja | Gemessene Drehzahl. |
| `current_a` | Abschnitt | ja | Motorstrom. |
| `temp_c` | Abschnitt | ja | Temperatur des Umrichters. |
| `drive_fault` | Abschnitt | ja | Fehlernummer, 0 = kein Fehler. |

## `[program]`

Pflicht: ja. Explizite Sicherheitswerte für den Probelauf; der Service erfindet keinen Z-Abstand.

| Feld | Werte | Pflicht | Bedeutung |
|---|---|---|---|
| `dry_run_z_lift_mm` | Zahl über 0 | ja | Abstand in mm, den Z im Probelauf halten soll. Ohne Wirkung, solange der Probelauf gesperrt ist (bis LP-12). |

## `[probe]`

Pflicht: nein. Antastparameter. Jeder Bewegungswert ist explizit, damit der Generator keine Sicherheitswerte erfindet.

| Feld | Werte | Pflicht | Bedeutung |
|---|---|---|---|
| `tip_diameter_mm` | Zahl über 0, höchstens 100 | ja | Durchmesser der Tastkugel in mm. |
| `input` | [Eingang](#eingang) | ja | Eingang, an dem der Taster hängt. |
| `fast_feed_mm_min` | Zahl über 0 | ja | Geschwindigkeit der ersten Suche in mm/min. |
| `fine_feed_mm_min` | Zahl über 0 | ja | Geschwindigkeit des zweiten, genauen Antastens in mm/min. |
| `max_search_distance_mm` | Zahl über 0 | ja | Weiter als so viel mm sucht der Taster nicht. |
| `retract_distance_mm` | Zahl über 0 | ja | So weit hebt er nach jeder Berührung ab, in mm. |

### `[probe.toolsetter]`

Pflicht: nein. Fester Messtaster für die Werkzeuglängenvermessung.

| Feld | Werte | Pflicht | Bedeutung |
|---|---|---|---|
| `position_machine_mm` | [Lage](#lage) | ja | Explizite Maschinenkoordinaten in mm; sie sind nie WCS-Koordinaten. |
| `reference_height_mm` | Zahl | ja | Bezugshöhe der Tastfläche in mm. Wie sie in die Länge eingeht, legt LP-11 neu fest. |

### `[probe.simulation]`

Pflicht: nein. Deterministischer Kontaktpunkt des Simulator-Tasters; ein weiter entfernter Punkt erzeugt den No-contact-Pfad.

| Feld | Werte | Pflicht | Bedeutung |
|---|---|---|---|
| `trigger_position_machine_mm` | [Lage](#lage) | ja | Explizite Maschinenkoordinaten in mm; sie sind nie WCS-Koordinaten. |

## `[safety]`

Pflicht: nein. Eingänge, die mit der Sicherheit zu tun haben. Den Not-Aus selbst schaltet immer die Hardware. Bei mesa Pflicht.

| Feld | Werte | Pflicht | Bedeutung |
|---|---|---|---|
| `estop_feedback` | [Eingang](#eingang) | ja | Rückmeldung der Not-Aus-Kette: Hier liegt ein Signal an, solange sie geschlossen ist. |

## `[diagnostics]`

Pflicht: nein. Hinweise für die Anzeige.

| Feld | Werte | Pflicht | Bedeutung |
|---|---|---|---|
| `simulated_io` | `true`, `false` | ja | Kennzeichnet reine Simulationssignale; es wird keine Hardware abgeleitet. |

## Bausteine

### Eingang

Ein Eingang der Karte.

| Feld | Werte | Pflicht | Bedeutung |
|---|---|---|---|
| `gpio` | ganze Zahl von 0 bis 255 | ja | GPIO-Nummer der Karte. |
| `invert` | `true`, `false` | ja | true benutzt das umgekehrte Signal, etwa bei einem Öffner. |

### Lage

Explizite Maschinenkoordinaten in mm; sie sind nie WCS-Koordinaten.

| Feld | Werte | Pflicht | Bedeutung |
|---|---|---|---|
| `x, y, z` | Zahl | ja | In mm. |

### Register

Ein Messwert aus Holding-Registern. Byte- und Wortreihenfolge sind Teil des Profils, damit der Generator keine Umrichterannahmen trifft.

| Feld | Werte | Pflicht | Bedeutung |
|---|---|---|---|
| `address` | ganze Zahl von 0 bis 65535 | ja | Adresse des Holding-Registers, ab 0. |
| `data_type` | `"int16"`, `"uint16"`, `"int32"`, `"uint32"`, `"float32"` | ja | Zahlenformat. 32 Bit belegen zwei Register. |
| `scale` | Zahl über 0 | ja | Faktor vom Rohwert zur Einheit. |
| `unit` | `"rpm"`, `"A"`, `"C"`, `"code"` | ja | Einheit nach dem Umrechnen. |
| `byte_order` | `"big"`, `"little"` | ja | Reihenfolge der Bytes in einem Register. |
| `word_order` | `"big"`, `"little"` | ja | Reihenfolge der beiden Register bei 32 Bit. |
