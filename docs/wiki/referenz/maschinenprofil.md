# Felder im Maschinenprofil

<!-- Erzeugt von tools/build_wiki.py aus docs/api/profile.schema.json. Nicht von Hand ändern. -->

*Erzeugt aus `docs/api/profile.schema.json`. [Zur Startseite des Wikis](../README.md)*

Ein Profil ist eine TOML-Datei. Wie man eines anlegt, steht in
[Maschinenprofil](../maschinenprofil.md). Diese Seite nennt jedes Feld.

Für `[axes.y]` und `[axes.z]` gilt dasselbe wie für `[axes.x]`, bei Z kommt eine Regel
dazu: travel_max_mm muss 0 sein: Die Null der Z-Achse liegt oben. Vor jedem Werkzeugwechsel und bei G53 G0 Z0 fährt Z dorthin (ADR-0027).

| Feld | Werte | Pflicht | Bedeutung |
|---|---|---|---|
| `profile_version` | `2` | ja | Fassung dieses Formats. |

## `[machine]`

Pflicht: ja. Name der Maschine.

| Feld | Werte | Pflicht | Bedeutung |
|---|---|---|---|
| `name` | Text bis 64 Zeichen | ja | Daran erkennt der Service die Maschine: Nullpunkte und Werkzeuge gehören zu diesem Namen. Zwei Profile mit demselben Namen sind dieselbe Maschine. Nur druckbare Zeichen, auch kein geschütztes Leerzeichen. |

## `[controller]`

Pflicht: ja. Was die Achsen und die Spindel ansteuert.

| Feld | Werte | Pflicht | Bedeutung |
|---|---|---|---|
| `type` | `"sim"`, `"mesa"` | ja | sim = LinuxCNC-Simulator ohne Hardware; mesa = Mesa-Karte am Netzwerkkabel. |
| `board` | `"7i76e"`, `"7i95"`, `"7i96s"` | nein | Kartentyp. Nur bei mesa, dort Pflicht. |
| `ip` | Text | nein | Feste Adresse der Karte im eigenen Netz. Sie beginnt mit 10., 172.16. bis 172.31., 192.168. oder 169.254. Nur bei mesa, dort Pflicht. |

## `[safety]`

Pflicht: nein. Eingänge, die mit der Sicherheit zu tun haben. Den Not-Aus selbst schaltet immer die Hardware. Bei mesa Pflicht.

| Feld | Werte | Pflicht | Bedeutung |
|---|---|---|---|
| `estop_feedback` | [Eingang](#eingang) | ja | Rückmeldung der Not-Aus-Kette: Hier fließt Strom, solange sie geschlossen ist. Nur als Öffner erlaubt, sonst bliebe ein abgerissener Draht unbemerkt. |

## `[axes]`

Pflicht: ja. Genau die drei Achsen X, Y und Z, jede mit einem Motor.

### `[axes.x]`

Pflicht: ja.

| Feld | Werte | Pflicht | Bedeutung |
|---|---|---|---|
| `travel_min_mm` | Zahl ab -20000 | ja | Untere Grenze des Verfahrwegs in Maschinenkoordinaten, in mm. |
| `travel_max_mm` | Zahl | ja | Obere Grenze des Verfahrwegs in Maschinenkoordinaten, in mm. |
| `max_velocity_mm_min` | Zahl über 0, höchstens 200000 | ja | Höchste Geschwindigkeit der Achse in mm/min, auch im Eilgang. |
| `max_accel_mm_s2` | Zahl von 20 bis 50000 | ja | Beschleunigung beim Anfahren und Bremsen in mm/s², 20 bis 50000. Unter 20 bremste die Achse länger, als die Steuerung auf ihren Stillstand wartet. Einzelne Zeilen und Eilgänge bremst LinuxCNC nur mit der halben, der Bremsweg ist dann länger als berechnet. |
| `holds_without_power` | `true`, `false` | nein | Nur bei Z. true: Ohne Strom bleibt sie stehen, etwa durch eine Bremse, einen Gewichtsausgleich oder eine flache Steigung. false: Sie sinkt ab, und davor warnt die Prüfung. Die Inbetriebnahme misst es. Ohne Angabe weiß es niemand (ADR-0043). |

#### `[axes.x.homing]`

Pflicht: ja. Wie die Achse ihre Maschinenposition findet.

| Feld | Werte | Pflicht | Bedeutung |
|---|---|---|---|
| `method` | `"switch"`, `"manual"` | ja | switch = sie sucht ihren Referenzschalter. manual = jemand stellt sie an ihre Marke und sagt es der Steuerung. Davor warnt die Prüfung, denn von der Marke hängt ab, ob der Verfahrweg stimmt. |
| `sequence` | ganze Zahl von 0 bis 3 | nein | Nur bei switch. Die kleinste Nummer fährt zuerst, gleiche fahren zusammen. Die Nummern beginnen bei 0 oder 1 und haben keine Lücke, sonst ließe LinuxCNC Achsen aus. |
| `direction` | `"plus"`, `"minus"` | nein | Nur bei switch. In diese Richtung sucht die Achse ihren Schalter. |
| `velocity_mm_min` | Zahl über 0 | nein | Nur bei switch. Geschwindigkeit beim Suchen in mm/min. Nachgemessen wird mit einem Viertel davon. |
| `backoff_mm` | Zahl über 0, höchstens 20 | nein | Nur bei switch. So weit fährt die Achse danach vom Schaltpunkt weg, dort beginnt ihr Verfahrweg. Mehr als der Schalter braucht, um wieder frei zu werden. Ohne Angabe 1 mm. |
| `at_mm` | Zahl | nein | Nur bei manual. Diese Maschinenposition hat die Achse an ihrer Marke, in mm. |

#### `[axes.x.drive]`

Pflicht: nein. Bei mesa Pflicht.

| Feld | Werte | Pflicht | Bedeutung |
|---|---|---|---|
| `type` | `"step_dir"` | ja | Bisher die einzige Art. |
| `channel` | ganze Zahl von 0 bis 5 | ja | Nummer des Schrittkanals auf der Karte, ab 0. |
| `steps_per_mm` | Zahl ab 1 | ja | Schritte je mm, nicht mm je Schritt. Bei 1600 Schritten je Umdrehung und 5 mm Steigung sind es 320. |
| `reverse` | `true`, `false` | ja | true kehrt die Fahrtrichtung um. |
| `pulse_ns` | ganze Zahl von 100 bis 160000 | ja | So lange bleibt ein Schrittimpuls mindestens an, in Nanosekunden. Aus dem Datenblatt des Antriebs, 2,5 µs sind 2500. Unter 100 ns erkennt ihn kein Antrieb. |
| `pause_ns` | ganze Zahl von 100 bis 160000 | ja | So lange bleibt er danach mindestens aus. |
| `dir_setup_ns` | ganze Zahl von 100 bis 160000 | ja | So lange steht das Richtungssignal vor einem Schritt schon fest. |
| `dir_hold_ns` | ganze Zahl von 100 bis 160000 | ja | So lange bleibt es nach einem Schritt noch stehen. Nennt das Datenblatt nichts, den Wert davor nehmen. |
| `fault` | [Eingang](#eingang) | nein | Störungsmeldung des Antriebs. Kommt sie, halten alle Achsen an. |

#### `[axes.x.drive.enable]`

Pflicht: nein. Ausgang, der den Antrieb freigibt. Mehrere Antriebe dürfen am selben hängen. Fehlt er, behält der Motor Strom, solange der Antrieb welchen hat, und hält seine Achse fest.

| Feld | Werte | Pflicht | Bedeutung |
|---|---|---|---|
| `output` | ganze Zahl von 0 bis 31 oder `"spinena"`, `"spindir"` | ja | Nummer des Ausgangs, wie sie im Handbuch der Karte an der Klemme steht, ab 0. An der 7i76E gibt es dazu die beiden Klemmen für die Spindel, spinena und spindir. |
| `inverted` | `true`, `false` | ja | true, wenn der Antrieb gerade ohne Strom am Freigabeeingang läuft, wie bei vielen Schrittmotortreibern. |

#### `[axes.x.switches]`

Pflicht: nein. Bei mesa Pflicht.

| Feld | Werte | Pflicht | Bedeutung |
|---|---|---|---|
| `min` | [Eingang](#eingang) | nein | Endschalter am unteren Ende. |
| `max` | [Eingang](#eingang) | nein | Endschalter am oberen Ende. |
| `home` | [Eingang](#eingang) | nein | Referenzschalter. Pflicht, wenn die Achse an einem Schalter referenziert. |

## `[spindle]`

Pflicht: ja. Drehzahlbereich und Ansteuerung der Spindel. Im Simulator zählt nur der Drehzahlbereich.

| Feld | Werte | Pflicht | Bedeutung |
|---|---|---|---|
| `rpm_min` | Zahl ab 0 | ja | Kleinste Drehzahl in U/min. |
| `rpm_max` | Zahl über 0 | ja | Größte Drehzahl in U/min. Bei analog entspricht sie dem vollen Sollwert, bei on_off ist es die einzige: Mit ihr läuft die Spindel, gleich welches S im Programm steht. |
| `output` | `"analog"`, `"step_dir"`, `"on_off"` | nein | Bei mesa Pflicht. analog = Spannung am Analogausgang der Karte, etwa 0 bis 10 V für einen Umrichter; step_dir = Takt an einem Schrittkanal; on_off = nur ein und aus, die Drehzahl stellt man an der Spindel ein. |
| `spinup_s` | Zahl über 0, höchstens 120 | nein | Bei mesa Pflicht. So lange braucht die Spindel höchstens vom Stillstand bis zur größten Drehzahl. So lange wartet auch der Vorschub, bei kleineren Drehzahlen entsprechend kürzer, beim Umkehren doppelt so lang. |
| `at_speed` | [Eingang](#eingang) | nein | Meldung des Umrichters, dass die Drehzahl erreicht ist. Der Vorschub wartet dann auch auf sie. |
| `fault` | [Eingang](#eingang) | nein | Störungsmeldung des Umrichters. Kommt sie, halten alle Achsen an. |

### `[spindle.enable]`

Pflicht: nein. Bei mesa Pflicht. Schaltet die Spindel ein und folgt der Freigabekette.

| Feld | Werte | Pflicht | Bedeutung |
|---|---|---|---|
| `output` | ganze Zahl von 0 bis 31 oder `"spinena"`, `"spindir"` | ja | Nummer des Ausgangs, wie sie im Handbuch der Karte an der Klemme steht, ab 0. An der 7i76E gibt es dazu die beiden Klemmen für die Spindel, spinena und spindir. |

### `[spindle.reverse]`

Pflicht: nein. Schaltet zusätzlich ein, wenn sie links herum laufen soll. Fehlt er, lehnt die Steuerung M4 ab.

| Feld | Werte | Pflicht | Bedeutung |
|---|---|---|---|
| `output` | ganze Zahl von 0 bis 31 oder `"spinena"`, `"spindir"` | ja | Nummer des Ausgangs, wie sie im Handbuch der Karte an der Klemme steht, ab 0. An der 7i76E gibt es dazu die beiden Klemmen für die Spindel, spinena und spindir. |

### `[spindle.step_dir]`

Pflicht: nein. Pflicht bei output = step_dir, sonst nicht erlaubt.

| Feld | Werte | Pflicht | Bedeutung |
|---|---|---|---|
| `channel` | ganze Zahl von 0 bis 5 | ja | Nummer des Schrittkanals auf der Karte, ab 0. |
| `steps_per_rev` | Zahl ab 1 | ja | Schritte je Umdrehung der Spindel, nicht Umdrehungen je Schritt. |
| `pulse_ns` | ganze Zahl von 100 bis 160000 | ja | So lange bleibt ein Schrittimpuls mindestens an, in Nanosekunden. Aus dem Datenblatt des Antriebs, 2,5 µs sind 2500. Unter 100 ns erkennt ihn kein Antrieb. |
| `pause_ns` | ganze Zahl von 100 bis 160000 | ja | So lange bleibt er danach mindestens aus. |
| `dir_setup_ns` | ganze Zahl von 100 bis 160000 | ja | So lange steht das Richtungssignal vor einem Schritt schon fest. |
| `dir_hold_ns` | ganze Zahl von 100 bis 160000 | ja | So lange bleibt es nach einem Schritt noch stehen. Nennt das Datenblatt nichts, den Wert davor nehmen. |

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

## `[coolant]`

Pflicht: nein. Kühlung. Was fehlt, schaltet beim Befehl nichts.

### `[coolant.flood]`

Pflicht: nein. Kühlmittel, M8.

| Feld | Werte | Pflicht | Bedeutung |
|---|---|---|---|
| `output` | ganze Zahl von 0 bis 31 oder `"spinena"`, `"spindir"` | ja | Nummer des Ausgangs, wie sie im Handbuch der Karte an der Klemme steht, ab 0. An der 7i76E gibt es dazu die beiden Klemmen für die Spindel, spinena und spindir. |

### `[coolant.mist]`

Pflicht: nein. Nebel oder Sperrluft, M7.

| Feld | Werte | Pflicht | Bedeutung |
|---|---|---|---|
| `output` | ganze Zahl von 0 bis 31 oder `"spinena"`, `"spindir"` | ja | Nummer des Ausgangs, wie sie im Handbuch der Karte an der Klemme steht, ab 0. An der 7i76E gibt es dazu die beiden Klemmen für die Spindel, spinena und spindir. |

## `[probe]`

Pflicht: nein. Der Taster, der wie ein Werkzeug in der Spindel steckt (ADR-0031). Länge und Durchmesser der Kugel stehen in der Werkzeugtabelle, nicht hier. Ohne den Abschnitt gibt es kein Antasten.

| Feld | Werte | Pflicht | Bedeutung |
|---|---|---|---|
| `tool` | ganze Zahl von 1 bis 9999 | ja | Unter dieser Nummer steht er in der Werkzeugtabelle, etwa 99. Mit ihm in der Spindel lässt sie sich nicht einschalten. |
| `input` | [Eingang](#eingang) | ja | Eingang, an dem er hängt. Im Simulator ohne Bedeutung. |
| `overtravel_mm` | Zahl von 0.5 bis 50 | ja | So weit gibt er nach der Berührung nach, ohne Schaden zu nehmen. Steht im Datenblatt, bei verschiedenen Werten zählt der kleinste. |
| `fast_feed_mm_min` | Zahl ab 5 | ja | Vorschub der ersten Suche und auf dem Weg um eine Ecke. Danach muss die Achse innerhalb von overtravel_mm stehen. |
| `fine_feed_mm_min` | Zahl ab 5 | ja | Vorschub der zweiten, genauen Suche. Bei 60 mm/min misst sie auf etwa 0,002 mm genau. |
| `max_search_distance_mm` | Zahl von 5 bis 500 | ja | Weiter sucht er in keiner Richtung. Nur um eine Außenecke herum fährt er so weit, wie der Bediener es dort angibt. |
| `retract_distance_mm` | Zahl von 0.5 bis 50 | ja | So weit hebt er nach jeder Berührung ab. |

## `[toolsetter]`

Pflicht: nein. Der Messtaster: ein fester Schalter auf dem Tisch, der Werkzeuglängen misst (ADR-0031). Seine Höhe steht nicht hier, sie wird an der Maschine eingerichtet.

| Feld | Werte | Pflicht | Bedeutung |
|---|---|---|---|
| `x_mm` | Zahl | ja | Mitte seiner Tastfläche in Maschinenkoordinaten. |
| `y_mm` | Zahl | ja | Mitte seiner Tastfläche in Maschinenkoordinaten. |
| `plate_diameter_mm` | Zahl von 2 bis 200 | ja | So breit ist seine Tastfläche. Bei breiteren Werkzeugen kommt es darauf an, wo ihre tiefste Stelle liegt: in der Mitte oder außen an den Schneiden. Danach fragt die Bedienoberfläche. |
| `input` | [Eingang](#eingang) | ja | Eingang, an dem er hängt. Hängt er mit dem Taster an einem, steht hier derselbe. |
| `overtravel_mm` | Zahl von 0.5 bis 50 | ja | So weit gibt er nach der Berührung nach, ohne Schaden zu nehmen. Steht im Datenblatt, bei verschiedenen Werten zählt der kleinste. |
| `fast_feed_mm_min` | Zahl ab 5 | ja | Vorschub der ersten Suche und auf dem letzten Stück zu ihm hin. Danach muss die Achse innerhalb von overtravel_mm stehen. |
| `fine_feed_mm_min` | Zahl ab 5 | ja | Vorschub der zweiten, genauen Suche. |
| `retract_distance_mm` | Zahl von 0.5 bis 50 | ja | So weit hebt Z nach der ersten Berührung ab. |

## `[parking]`

Pflicht: nein. Wohin „Parken und ausschalten“ fährt (ADR-0043): Z ganz nach oben, dann X und Y, dann Z hinunter, und erst dann geht die Maschine aus. Ohne den Abschnitt gibt es diese Taste nicht.

| Feld | Werte | Pflicht | Bedeutung |
|---|---|---|---|
| `x_mm` | Zahl | nein | Stelle in Maschinenkoordinaten, an der unter der Spindel Platz ist oder ihre Stütze steht. Mit y_mm zusammen. Ohne beide bleiben X und Y, wo sie sind. |
| `y_mm` | Zahl | nein | Ebenso für Y. |
| `z_mm` | Zahl | ja | Höhe der leeren Spindel beim Ausschalten, in Maschinenkoordinaten. 0 ist ganz oben. |
| `max_tool_mm` | Zahl von 0 bis 500 | ja | So lang darf ein Werkzeug dabei höchstens sein. 0: nur mit leerer Spindel. Ein längeres träfe zuerst auf, dann lehnt die Steuerung ab. |

## Bausteine

### Eingang

Ein Eingang der Karte und was daran hängt.

| Feld | Werte | Pflicht | Bedeutung |
|---|---|---|---|
| `input` | ganze Zahl von 0 bis 31 | ja | Nummer des Eingangs, wie sie im Handbuch der Karte an der Klemme steht, ab 0. |
| `contact` | `"normally_closed"`, `"normally_open"` | ja | normally_closed = Öffner: Es fließt Strom, solange nichts ausgelöst ist. Ein abgerissener Draht wirkt dann wie ausgelöst. normally_open = Schließer: Ein abgerissener Draht bleibt unbemerkt, davor warnt die Prüfung. |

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
