# Kommandos

<!-- Erzeugt von tools/build_wiki.py aus docs/api/command.schema.json, service/src/core/state_machine.py. Nicht von Hand ändern. -->

*Erzeugt aus `docs/api/command.schema.json, service/src/core/state_machine.py`. [Zur Startseite des Wikis](../README.md)*

Jedes Kommando geht als JSON über die WebSocket-Verbindung an den Service und bekommt
eine Antwort mit derselben `id`. Vorher ist eine Anmeldung nötig, siehe
[Schnittstelle](../schnittstelle.md). Namen für das, was die Maschine tut (`activity`),
stehen in [Status](status.md#activity), Gründe für eine Ablehnung in
[Ablehnungen und Meldungen](ablehnungen-und-meldungen.md).

SAFETY: Ein Programm, das Kommandos schickt, bewegt eine echte Maschine. Nur am Simulator
ausprobieren.

| Kommando | Erlaubt bei | referenziert | Programm geladen | Startprüfung danach |
|---|---|---|---|---|
| [`machine.enable`](#machineenable) | immer, solange die Steuerung bereit ist | nein | nein | verfällt |
| [`machine.disable`](#machinedisable) | immer, solange die Steuerung bereit ist | nein | nein | verfällt |
| [`control.restart`](#controlrestart) | `failed` | nein | nein | verfällt |
| [`axis.home`](#axishome) | `idle` | nein | nein | verfällt |
| [`axis.leave_limit`](#axisleave_limit) | `estop`, `off` | nein | nein | verfällt |
| [`jog.start`](#jogstart) | `idle`, `jogging` | ja | nein | verfällt |
| [`jog.renew`](#jogrenew) | `jogging` | nein | nein | gilt weiter |
| [`jog.stop`](#jogstop) | immer, solange die Steuerung bereit ist | nein | nein | gilt weiter |
| [`jog.increment`](#jogincrement) | `idle` | ja | nein | verfällt |
| [`wcs.set_active`](#wcsset_active) | `idle` | ja | nein | verfällt |
| [`wcs.zero_axis`](#wcszero_axis) | `idle` | ja | nein | verfällt |
| [`mdi.execute`](#mdiexecute) | `idle` | ja | nein | verfällt |
| [`override.set`](#overrideset) | immer, wenn die Maschine eingeschaltet ist | nein | nein | gilt weiter |
| [`program.load`](#programload) | `estop`, `idle`, `off` | nein | nein | verfällt |
| [`program.check`](#programcheck) | `idle` | ja | ja | gilt neu |
| [`program.start`](#programstart) | `idle` | ja | ja | verfällt |
| [`program.pause`](#programpause) | `program` | nein | nein | gilt weiter |
| [`program.resume`](#programresume) | `program_paused` | nein | nein | gilt weiter |
| [`program.stop`](#programstop) | immer, solange die Steuerung bereit ist | nein | nein | verfällt |
| [`program.set_single_block`](#programset_single_block) | `idle`, `program_paused` | nein | nein | gilt weiter |
| [`tool.table.get`](#tooltableget) | immer | nein | nein | gilt weiter |
| [`tool.table.update`](#tooltableupdate) | `estop`, `idle`, `off` | nein | nein | verfällt |
| [`tool_change.confirm`](#tool_changeconfirm) | `tool_change` | nein | nein | gilt weiter |
| [`probe.edge`](#probeedge) | nie, gesperrt | – | – | – |
| [`probe.corner`](#probecorner) | nie, gesperrt | – | – | – |
| [`probe.bore`](#probebore) | nie, gesperrt | – | – | – |
| [`probe.tool_length`](#probetool_length) | nie, gesperrt | – | – | – |
| [`probe.apply`](#probeapply) | nie, gesperrt | – | – | – |
| [`probe.abort`](#probeabort) | immer, solange die Steuerung bereit ist | nein | nein | verfällt |

„Verfällt“ heißt: `program.start` braucht danach eine neue `program.check`.

## `machine.enable`

Not-Aus zurücksetzen, alte Referenz verwerfen, Freigabekette schärfen, einschalten. Meldet ein Antrieb eine Störung, lehnt er mit `not_executed` ab. Konnte sich die Freigabekette beim Start der Steuerung noch nicht beweisen, holt er das vorher nach (ADR-0029).

Angenommen heißt: Die Maschine ist ein.

```json
{"v": 1, "type": "command", "id": "<zufällig>", "action": "machine.enable", "params": {}}
```

## `machine.disable`

Alles abbrechen, bremsen, ausschalten, auch wenn eine Achse nicht zum Stehen kommt.

Angenommen heißt: Die Maschine ist aus.

```json
{"v": 1, "type": "command", "id": "<zufällig>", "action": "machine.disable", "params": {}}
```

## `control.restart`

Steuerung mit demselben Profil neu starten. Gab es noch keines oder steht nicht fest, welches gilt, sieht der Service auch in der Datei aus `--profile` neu nach.

Angenommen heißt: Sie startet. Danach gilt Not-Aus, nichts ist referenziert, kein Programm geladen.

```json
{"v": 1, "type": "command", "id": "<zufällig>", "action": "control.restart", "params": {}}
```

## `axis.home`

Referenzfahrt in der Reihenfolge des Profils. `on_switch` muss genau die Achsen nennen, deren Referenzschalter schon ausgelöst ist, sonst `confirmation_required`. Achsen ohne Referenzschalter setzt er dort, wo sie stehen, wenn `at_mark` sie nennt, sonst `confirmation_required`. Klemmt ein Schalter, löst er zu früh aus oder findet die Achse ihn nicht, bricht der Maschinenprozess ab (ADR-0025).

Angenommen heißt: Sie hat begonnen.

| Parameter | Werte | Pflicht | Bedeutung |
|---|---|---|---|
| `axis` | `"x"`, `"y"`, `"z"`, `"all"` | ja | Eine Achse oder all für alle, in der Reihenfolge aus dem Profil. |
| `on_switch` | Liste aus: `"x"`, `"y"`, `"z"` | nein | Achsen, die nach Augenschein des Bedieners wirklich auf ihrem ausgelösten Referenzschalter stehen (io.limits.*.home). Nennt es andere als die ausgelösten, folgt confirmation_required: Eine Achse fährt von einem ausgelösten Schalter zuerst weg, entgegen der Richtung im Profil, und ein Schalter, der trotz Achse nicht auslöst, ist defekt. Achsen, die nicht fahren, zählen nicht. |
| `at_mark` | Liste aus: `"x"`, `"y"`, `"z"` | nein | Achsen mit Referenz von Hand (axes.*.homing.method), die der Bediener an ihre Marke gestellt hat. Fehlt eine davon, folgt confirmation_required. |

```json
{"v": 1, "type": "command", "id": "<zufällig>", "action": "axis.home", "params": {"axis": "all"}}
```

## `axis.leave_limit`

Schaltet ein wie `machine.enable`, fährt eine Achse mit 2 mm/s von ihrem ausgelösten Endschalter weg und lässt die Maschine an: 5 mm, oder 1 mm, wenn mehr als ein Endschalter ausgelöst ist, denn sie können an einem Eingang hängen. Gelingt es nicht ganz, geht sie wieder aus. Braucht das Einschalten länger als 1 s, fährt sie gar nicht: Dann ist der Knopf längst losgelassen. Weiter auf den Schalter zu lehnt er mit `limit_violation` ab, ohne ausgelösten Schalter mit `not_available` (ADR-0029).

Angenommen heißt: Sie fährt.

Fährt eine Achse langsam von ihrem ausgelösten Endschalter weg (io.limits.*). Geht nur bei ausgeschalteter Maschine, danach ist sie ein und nicht referenziert.

| Parameter | Werte | Pflicht | Bedeutung |
|---|---|---|---|
| `axis` | `"x"`, `"y"`, `"z"` | ja | Achse. |
| `direction` | `"plus"`, `"minus"` | ja | Weg vom Schalter. Ist nur einer der beiden Endschalter ausgelöst, lehnt der Service die falsche Richtung ab, und die Achse fährt 5 mm. Hängen beide an einem Eingang, weiß nur der Bediener die Richtung, und sie fährt 1 mm. |

```json
{"v": 1, "type": "command", "id": "<zufällig>", "action": "axis.leave_limit", "params": {"axis": "x", "direction": "plus"}}
```

## `jog.start`

Achse fährt, bis `jog.stop` kommt oder die Frist von 0,5 s abläuft.

Angenommen heißt: Die Achse fährt.

Beginnt einen gehaltenen Jog mit einer Frist von 0,5 s. Ohne jog.renew hält ihn der Totmann danach an.

| Parameter | Werte | Pflicht | Bedeutung |
|---|---|---|---|
| `axis` | `"x"`, `"y"`, `"z"` | ja | Achse. |
| `direction` | `"plus"`, `"minus"` | ja | In Maschinenkoordinaten. |
| `velocity_mm_min` | Zahl über 0 | ja | Höchstens die Geschwindigkeit der Achse im Profil. |

```json
{"v": 1, "type": "command", "id": "<zufällig>", "action": "jog.start", "params": {"axis": "x", "direction": "plus", "velocity_mm_min": 300}}
```

## `jog.renew`

Frist verlängern, startet nie eine Bewegung.

Angenommen heißt: Der Jog läuft noch.

Verlängert die Frist eines laufenden eigenen Jogs, die Oberfläche tut das alle 0,15 s. Startet nie eine Bewegung: Ist der Jog schon beendet, folgt jog_ended.

| Parameter | Werte | Pflicht | Bedeutung |
|---|---|---|---|
| `axis` | `"x"`, `"y"`, `"z"` | ja | Achse. |

```json
{"v": 1, "type": "command", "id": "<zufällig>", "action": "jog.renew", "params": {"axis": "x"}}
```

## `jog.stop`

Stopp-Leiter ab Stufe 1.

Angenommen heißt: Die Achse bremst, das wird überwacht.

| Parameter | Werte | Pflicht | Bedeutung |
|---|---|---|---|
| `axis` | `"x"`, `"y"`, `"z"` | ja | Achse. |

```json
{"v": 1, "type": "command", "id": "<zufällig>", "action": "jog.stop", "params": {"axis": "x"}}
```

## `jog.increment`

Ein Schritt. Ob er ganz gefahren wurde, wird geprüft.

Angenommen heißt: Er hat begonnen.

| Parameter | Werte | Pflicht | Bedeutung |
|---|---|---|---|
| `axis` | `"x"`, `"y"`, `"z"` | ja | Achse. |
| `direction` | `"plus"`, `"minus"` | ja | In Maschinenkoordinaten. |
| `distance_mm` | Zahl über 0 | ja | Weg in mm. Das Ziel muss im Verfahrweg liegen. |
| `velocity_mm_min` | Zahl über 0 | ja | Höchstens die Geschwindigkeit der Achse im Profil. |

```json
{"v": 1, "type": "command", "id": "<zufällig>", "action": "jog.increment", "params": {"axis": "z", "direction": "minus", "distance_mm": 0.1, "velocity_mm_min": 60}}
```

## `wcs.set_active`

Koordinatensystem wählen, keine Bewegung.

Angenommen heißt: Es gilt.

| Parameter | Werte | Pflicht | Bedeutung |
|---|---|---|---|
| `wcs` | `"g54"`, `"g55"`, `"g56"`, `"g57"`, `"g58"`, `"g59"`, `"g59.1"`, `"g59.2"`, `"g59.3"` | ja | Koordinatensystem für das Werkstück. |

```json
{"v": 1, "type": "command", "id": "<zufällig>", "action": "wcs.set_active", "params": {"wcs": "g54"}}
```

## `wcs.zero_axis`

Die jetzige Lage der Achse wird im gewählten Koordinatensystem zu 0, keine Bewegung. Eine Verschiebung dieser Achse (`G52`, `G92`) nimmt er vorher zurück. Mit `not_executed` lehnt er ab, solange nicht sicher der Versatz des Werkzeugs gilt, das in der Spindel steckt, etwa nach einem abgebrochenen Wechsel.

Angenommen heißt: Der Nullpunkt gilt.

| Parameter | Werte | Pflicht | Bedeutung |
|---|---|---|---|
| `axis` | `"x"`, `"y"`, `"z"` | ja | Achse. |

```json
{"v": 1, "type": "command", "id": "<zufällig>", "action": "wcs.zero_axis", "params": {"axis": "x"}}
```

## `mdi.execute`

Eine G-Code-Zeile in der Betriebsart MDI, danach zurück auf Manuell. Zu lange Zeilen, `M99` und Zeilen, die Dateien schreiben oder Befehle des Rechners ausführen, lehnt er mit `invalid_params` ab, was die Spindel laut Profil nicht kann (ADR-0029), mit `not_available`.

Angenommen heißt: LinuxCNC hat die Zeile angenommen.

| Parameter | Werte | Pflicht | Bedeutung |
|---|---|---|---|
| `line` | Text bis 254 Zeichen | ja | Eine Zeile G-Code. Sie darf höchstens 254 Byte lang sein, Umlaute zählen doppelt. |

```json
{"v": 1, "type": "command", "id": "<zufällig>", "action": "mdi.execute", "params": {"line": "G0 X10 Y20"}}
```

## `override.set`

Vorschub, Eilgang oder Spindeldrehzahl in Prozent ändern, auch mitten in der Fahrt.

Angenommen heißt: LinuxCNC hat den Wert.

| Parameter | Werte | Pflicht | Bedeutung |
|---|---|---|---|
| `target` | `"feed"`, `"rapid"`, `"spindle"` | ja | feed = Vorschub; rapid = Eilgang; spindle = Spindeldrehzahl. |
| `value` | Zahl von 0 bis 200 | ja | In Prozent. Beim Eilgang höchstens 100, bei der Spindel mindestens 50: Bei 0 bliebe sie mitten im Schnitt stehen, und der Vorschub liefe weiter. |

```json
{"v": 1, "type": "command", "id": "<zufällig>", "action": "override.set", "params": {"target": "feed", "value": 80}}
```

## `program.load`

Laufkopie anlegen und öffnen, keine Bewegung.

Angenommen heißt: LinuxCNC hat die Laufkopie.

| Parameter | Werte | Pflicht | Bedeutung |
|---|---|---|---|
| `name` | Text | ja | Sicherer Dateiname eines gespeicherten Programms ohne Pfadbestandteile. |

```json
{"v": 1, "type": "command", "id": "<zufällig>", "action": "program.load", "params": {"name": "nut.ngc"}}
```

## `program.check`

Laufkopie vom jetzigen Stand aus prüfen, keine Bewegung.

Angenommen heißt: Das Ergebnis steht in `data`, auch wenn es den Start sperrt.

```json
{"v": 1, "type": "command", "id": "<zufällig>", "action": "program.check", "params": {}}
```

Die Antwort trägt in `data`:

| Feld | Werte | Bedeutung |
|---|---|---|
| `check_id` | Text bis 64 Zeichen | Kennung für program.start. |
| `program` | Text | Sicherer Dateiname eines gespeicherten Programms ohne Pfadbestandteile. |
| `findings` | Liste | Sperrende zuerst. Leer, wenn nichts auffiel. |
| `findings[].code` | `"travel_exceeded"`, `"tool_missing"`, `"unsafe_code"`, `"unsupported_code"`, `"spindle_unable"`, `"tool_length_zero"`, `"tool_length_mismatch"`, `"tool_length_unused"`, `"tool_data_differs"`, `"tool_table_changed"`, `"tool_change_aborted"`, `"low_start"`, `"zero_from_position"`, `"slanting_move"`, `"slanting_move_in_air"`, `"wcs_changed"`, `"shift_active"`, `"shift_ignored"`, `"shift_changed"`, `"origin_changed"`, `"probing"`, `"tapping"`, `"tapping_cycle"`, `"spindle_off"`, `"spindle_speed_unset"`, `"spindle_speed_limited"`, `"unset_parameter"`, `"preview_failed"`, `"corners_rounded"` | Befund der Startprüfung. travel_exceeded = die Bahn verlässt den Verfahrweg; tool_missing = ein Werkzeug steht nicht in der Tabelle; unsafe_code = das Programm schreibt Dateien oder führt Befehle des Rechners aus; unsupported_code = ein Befehl, den es hier nicht gibt oder mit dem die Maschine anders fährt als die Vorschau; spindle_unable = so läuft die Spindel nicht: Laut Profil kann sie nicht links herum laufen oder keine Achse in ihrem Takt führen, das Programm schneidet mit S0, oder es rechnet die Drehzahl mit G96 aus dem Abstand zu X0; tool_length_zero = LinuxCNC rechnet mit der Werkzeuglänge 0, und es kommt auf sie an; tool_length_mismatch = ein Werkzeug arbeitet mit einer Länge, die nicht seine ist oder nicht die, mit der das Programm seinen Nullpunkt gesetzt hat, oder die Längenkorrektur verschiebt es zur Seite; tool_length_unused = das Programm rechnet ohne Werkzeuglänge, obwohl das Werkzeug laut Tabelle eine hat oder laut Steuerung gar keines in der Spindel steckt; tool_data_differs = LinuxCNC rechnet bei einem benutzten Werkzeug mit anderen Maßen, als in der Werkzeugtabelle stehen; tool_table_changed = das Programm ändert Werkzeuglängen; tool_change_aborted = der letzte Werkzeugwechsel wurde abgebrochen, und das Programm fährt mit dem Werkzeug los, das LinuxCNC noch in der Spindel vermutet, oder mit einer leeren; low_start = das Programm fährt zuerst zur Seite, in der Höhe, in der das Werkzeug gerade steht, und will danach selbst höher sein. Ist der letzte Lauf abgebrochen und war Z seither nicht ganz oben, genügt es, dass es Z nicht zuerst dorthin fährt; zero_from_position = das Programm legt seinen Nullpunkt dorthin, wo das Werkzeug beim Start steht; slanting_move = X und Y fahren mit, obwohl der Satz keine von beiden nennt, während der Fräser noch am Teil stehen kann; slanting_move_in_air = dasselbe, aber nach den Schnitten davor über dem Werkstück; wcs_changed = das Programm arbeitet in einem anderen Nullpunktsystem, als der Bediener erwartet; shift_active = es gilt eine Verschiebung durch G52 oder G92, oder das Programm holt eine ausgesetzte zurück, und es führe damit woandershin als ohne sie; shift_ignored = es gilt eine, und das Programm fährt trotzdem ohne sie; shift_changed = seit der Bediener den Nullpunkt zuletzt gesehen hat, hat jemand in MDI eine Verschiebung eingegeben oder zurückgenommen, oder ein Programm hat selbst genullt oder am Ende eine stehen lassen; origin_changed = ein Nullpunkt, eine Drehung oder eine Stelle für G28 oder G30 liegt anders, als der Bediener sie zuletzt gesehen hat, oder das ist unklar; probing = das Programm tastet an, die Bahn danach ist unbekannt; tapping = Gewindebohren mit G33.1, bei dem die Achse tiefer fährt als programmiert; tapping_cycle = Gewindebohren mit G74 oder G84, bei dem Spindel und Achse nichts voneinander wissen; spindle_off = das Programm fährt im Vorschub zur Seite oder nach unten, während die Spindel steht: vor dem ersten M3 oder M4, nach M5, nach einem Werkzeugwechsel oder weil M72 oder M73 sie ausgeschaltet hat; spindle_speed_unset = die Spindel läuft, ohne dass das Programm eine Drehzahl genannt hat, oder nach einem Werkzeugwechsel mit der Drehzahl oder in der Richtung des Werkzeugs davor; spindle_speed_limited = das Programm verlangt eine Drehzahl, die es laut Profil an dieser Spindel nicht gibt oder in der wohl ein Punkt die Tausender trennen sollte (S12.000 sind 12 U/min), oder es rechnet eine erst aus, und niemand erfährt, welche; unset_parameter = das Programm liest einen Wert, den es nicht selbst gesetzt hat; preview_failed = ohne Vorschau ist nichts davon geprüft; corners_rounded = das Programm schaltet die Bahntoleranz ab, LinuxCNC rundet Ecken dann beliebig weit, und die Vorschau zeigt das nicht. |
| `findings[].severity` | `"block"`, `"confirm"`, `"note"` | block = der Start ist gesperrt; confirm = er verlangt eine ausdrückliche Bestätigung; note = nur ein Hinweis. |
| `findings[].message` | Text | Ein deutscher Satz für den Bediener. |
| `findings[].line` | ganze Zahl ab 1 oder `null` | Zeile, die den Befund auslöst; null, wenn es keine einzelne ist. |
| `axes` | Abschnitt oder `null` | Bereich je Achse; null, wenn die Vorschau nicht möglich war. |
| `axes.x, y, z` | Abschnitt | Bereich, den eine Achse vom jetzigen Stand an fährt, in Maschinenkoordinaten der Achse. Anders als in der Vorschau ist die Werkzeuglänge eingerechnet. |
| `axes.x, y, z.min_mm` | Zahl | Kleinster Wert, den das Programm anfährt. |
| `axes.x, y, z.max_mm` | Zahl | Größter Wert, den das Programm anfährt. |
| `axes.x, y, z.travel_min_mm` | Zahl | Untere Grenze des Verfahrwegs aus dem Profil. |
| `axes.x, y, z.travel_max_mm` | Zahl | Obere Grenze des Verfahrwegs aus dem Profil. |
| `tools` | Liste | Werkzeuge, mit denen das Programm fährt, in dieser Reihenfolge, auch das schon eingesetzte. |
| `tools[].tool` | ganze Zahl ab 0 | Nummer des Werkzeugs, 0 ist die leere Spindel. |
| `tools[].length_mm` | Zahl oder `null` | Länge aus der Werkzeugtabelle; null, wenn es dort fehlt. |
| `origin` | Abschnitt | Der Nullpunkt, in dem das Programm zuerst fräst, auch wenn es davor in einem anderen hochfährt. Fräst es nirgends, der, in dem es zuerst fährt. |
| `origin.wcs` | `"g54"`, `"g55"`, `"g56"`, `"g57"`, `"g58"`, `"g59"`, `"g59.1"`, `"g59.2"`, `"g59.3"` | Koordinatensystem für das Werkstück. |
| `origin.position` | Abschnitt | Lage in Maschinenkoordinaten. Eine Verschiebung durch G52 oder G92 zählt nicht mit: Mit einer von vorher fährt kein Programm. |
| `origin.position.x, y, z` | Zahl | Wert der Achse in mm. |
| `origin.rotation_deg` | Zahl | Drehung des Nullpunktsystems um Z. |
| `origin.changed_at` | Text oder `null` | Letzte Änderung dieses Nullpunkts; null, wenn sie vor dem Start der Steuerung lag. |
| `tool_changes` | ganze Zahl ab 0 oder `null` | So oft wartet das Programm darauf, dass jemand das Werkzeug wechselt; null ohne Vorschau. Steckt es schon in der Spindel, wartet es nicht. |
| `estimated_seconds` | Zahl ab 0 oder `null` | Geschätzte Laufzeit mit den jetzigen Overrides, ohne Werkzeugwechsel; null ohne Vorschau. |

## `program.start`

Grundzustand herstellen, Nullpunkt und Werkzeuglängen mit der Prüfung vergleichen, dann das Programm von vorn, im Einzelsatz zuerst angehalten.

Angenommen heißt: Es läuft.

Startet nur, was program.check zuletzt geprüft hat (ADR-0026). Laufart und Bestätigungen stehen in jedem Start ausdrücklich, nie still aus einer UI-Voreinstellung.

| Parameter | Werte | Pflicht | Bedeutung |
|---|---|---|---|
| `check_id` | Text bis 64 Zeichen | ja | Kennung aus program_check. Sie verfällt, sobald sich Lage, Nullpunkt, Werkzeug oder Programm ändern können. |
| `mode` | `"normal"`, `"z_locked"` | ja | z_locked = Probelauf mit festgehaltener Z-Achse, bis LP-12 immer not_available. |
| `confirmed` | Liste aus: `"travel_exceeded"`, `"tool_missing"`, `"unsafe_code"`, `"unsupported_code"`, `"spindle_unable"`, `"tool_length_zero"`, `"tool_length_mismatch"`, `"tool_length_unused"`, `"tool_data_differs"`, `"tool_table_changed"`, `"tool_change_aborted"`, `"low_start"`, `"zero_from_position"`, `"slanting_move"`, `"slanting_move_in_air"`, `"wcs_changed"`, `"shift_active"`, `"shift_ignored"`, `"shift_changed"`, `"origin_changed"`, `"probing"`, `"tapping"`, `"tapping_cycle"`, `"spindle_off"`, `"spindle_speed_unset"`, `"spindle_speed_limited"`, `"unset_parameter"`, `"preview_failed"`, `"corners_rounded"` | ja | Befunde, die der Bediener bestätigt hat. Fehlt einer, folgt confirmation_required. |

```json
{"v": 1, "type": "command", "id": "<zufällig>", "action": "program.start", "params": {"check_id": "<aus program.check>", "mode": "normal", "confirmed": []}}
```

## `program.pause`

Das Programm hält an, die Spindel dreht weiter.

Angenommen heißt: LinuxCNC hat das Kommando.

```json
{"v": 1, "type": "command", "id": "<zufällig>", "action": "program.pause", "params": {}}
```

## `program.resume`

Das Programm fährt weiter, im Einzelsatz nur einen Satz.

Angenommen heißt: LinuxCNC hat das Kommando.

```json
{"v": 1, "type": "command", "id": "<zufällig>", "action": "program.resume", "params": {}}
```

## `program.stop`

Stopp-Leiter ab Stufe 2. Danach rechnet LinuxCNC wieder mit dem angezeigten Nullpunkt (ADR-0025).

Angenommen heißt: Alle Achsen stehen, nichts steht mehr aus.

```json
{"v": 1, "type": "command", "id": "<zufällig>", "action": "program.stop", "params": {}}
```

## `program.set_single_block`

Einzelsatz ein- oder ausschalten, keine Bewegung.

Angenommen heißt: Er gilt ab dem nächsten Start oder Fortsetzen.

| Parameter | Werte | Pflicht | Bedeutung |
|---|---|---|---|
| `enabled` | `true`, `false` | ja | true hält nach jedem Satz an. |

```json
{"v": 1, "type": "command", "id": "<zufällig>", "action": "program.set_single_block", "params": {"enabled": true}}
```

## `tool.table.get`

Werkzeugtabelle lesen.

Angenommen heißt: Sie steht in `data`.

```json
{"v": 1, "type": "command", "id": "<zufällig>", "action": "tool.table.get", "params": {}}
```

Die Antwort trägt in `data`:

| Feld | Werte | Bedeutung |
|---|---|---|
| `revision` | ganze Zahl ab 0 | Steigt mit jedem Speichern um 1. |
| `tools` | Liste | Werkzeuge der Tabelle. |
| `tools[].tool` | ganze Zahl von 1 bis 9999 | Nummer, wie im Programm hinter T. |
| `tools[].pocket` | ganze Zahl von 1 bis 9999 | Platz im Magazin. Jeder darf nur einmal vorkommen. |
| `tools[].type` | `"end_mill"`, `"drill"`, `"face_mill"`, `"other"` | Geschlossener Satz von Werkzeugarten; die UI übersetzt diese Werte gemäß Glossar. |
| `tools[].length_mm` | Zahl von -1000 bis 1000 | Länge in mm. Ihr Bezugspunkt muss für alle Werkzeuge derselbe sein. |
| `tools[].diameter_mm` | Zahl über 0, höchstens 500 | Durchmesser in mm. |
| `tools[].comment` | Text bis 120 Zeichen | Freier Text. |

## `tool.table.update`

Tabelle speichern und in LinuxCNC laden. Ein Stopp hält das nicht mehr auf, sobald es begonnen hat.

Angenommen heißt: LinuxCNC rechnet mit ihr.

Ersetzt die ganze Tabelle. Was fehlt, ist danach gelöscht.

| Parameter | Werte | Pflicht | Bedeutung |
|---|---|---|---|
| `tools` | Liste | ja | Werkzeuge der Tabelle. |
| `tools[].tool` | ganze Zahl von 1 bis 9999 | ja | Nummer, wie im Programm hinter T. |
| `tools[].pocket` | ganze Zahl von 1 bis 9999 | ja | Platz im Magazin. Jeder darf nur einmal vorkommen. |
| `tools[].type` | `"end_mill"`, `"drill"`, `"face_mill"`, `"other"` | ja | Geschlossener Satz von Werkzeugarten; die UI übersetzt diese Werte gemäß Glossar. |
| `tools[].length_mm` | Zahl von -1000 bis 1000 | ja | Länge in mm. Ihr Bezugspunkt muss für alle Werkzeuge derselbe sein. |
| `tools[].diameter_mm` | Zahl über 0, höchstens 500 | ja | Durchmesser in mm. |
| `tools[].comment` | Text bis 120 Zeichen | ja | Freier Text. |

```json
{"v": 1, "type": "command", "id": "<zufällig>", "action": "tool.table.update", "params": {"tools": [{"tool": 1, "pocket": 1, "type": "end_mill", "length_mm": 45.2, "diameter_mm": 6.0, "comment": "Schaftfräser"}]}}
```

Die Antwort trägt in `data`:

| Feld | Werte | Bedeutung |
|---|---|---|
| `revision` | ganze Zahl ab 0 | Steigt mit jedem Speichern um 1. |
| `tools` | Liste | Werkzeuge der Tabelle. |
| `tools[].tool` | ganze Zahl von 1 bis 9999 | Nummer, wie im Programm hinter T. |
| `tools[].pocket` | ganze Zahl von 1 bis 9999 | Platz im Magazin. Jeder darf nur einmal vorkommen. |
| `tools[].type` | `"end_mill"`, `"drill"`, `"face_mill"`, `"other"` | Geschlossener Satz von Werkzeugarten; die UI übersetzt diese Werte gemäß Glossar. |
| `tools[].length_mm` | Zahl von -1000 bis 1000 | Länge in mm. Ihr Bezugspunkt muss für alle Werkzeuge derselbe sein. |
| `tools[].diameter_mm` | Zahl über 0, höchstens 500 | Durchmesser in mm. |
| `tools[].comment` | Text bis 120 Zeichen | Freier Text. |

## `tool_change.confirm`

Werkzeugwechsel bestätigen, nur mit der Kennung der offenen Anforderung und der verlangten Nummer (ADR-0027).

Angenommen heißt: LinuxCNC setzt fort.

Das verlangte Werkzeug ist eingesetzt, Spindel und Achsen dürfen wieder anlaufen (ADR-0027).

| Parameter | Werte | Pflicht | Bedeutung |
|---|---|---|---|
| `event_id` | Text bis 64 Zeichen | ja | Aus dem Eintrag in pending. Eine verspätete Bestätigung gilt nie für den nächsten Wechsel. |
| `tool` | ganze Zahl von 0 bis 9999 | ja | Nummer des eingesetzten Werkzeugs, 0 = die Spindel ist leer. Eine andere als die verlangte wird mit wrong_tool abgelehnt. |

```json
{"v": 1, "type": "command", "id": "<zufällig>", "action": "tool_change.confirm", "params": {"event_id": "<aus pending>", "tool": 1}}
```

## `probe.edge`

**Gesperrt.** Der Service lehnt es immer mit `not_available` ab.

| Parameter | Werte | Pflicht | Bedeutung |
|---|---|---|---|
| `axis` | `"x"`, `"y"`, `"z"` | ja | Achse. |
| `direction` | `"plus"`, `"minus"` | ja | In diese Richtung sucht der Taster. |
| `wcs` | `"g54"`, `"g55"`, `"g56"`, `"g57"`, `"g58"`, `"g59"`, `"g59.1"`, `"g59.2"`, `"g59.3"` | ja | Koordinatensystem für das Werkstück. |

```json
{"v": 1, "type": "command", "id": "<zufällig>", "action": "probe.edge", "params": {"axis": "x", "direction": "plus", "wcs": "g54"}}
```

## `probe.corner`

**Gesperrt.** Der Service lehnt es immer mit `not_available` ab.

| Parameter | Werte | Pflicht | Bedeutung |
|---|---|---|---|
| `x_direction` | `"plus"`, `"minus"` | ja | In diese Richtung sucht der Taster die Kante in X. |
| `y_direction` | `"plus"`, `"minus"` | ja | In diese Richtung sucht der Taster die Kante in Y. |
| `wcs` | `"g54"`, `"g55"`, `"g56"`, `"g57"`, `"g58"`, `"g59"`, `"g59.1"`, `"g59.2"`, `"g59.3"` | ja | Koordinatensystem für das Werkstück. |

```json
{"v": 1, "type": "command", "id": "<zufällig>", "action": "probe.corner", "params": {"x_direction": "plus", "y_direction": "plus", "wcs": "g54"}}
```

## `probe.bore`

**Gesperrt.** Der Service lehnt es immer mit `not_available` ab.

| Parameter | Werte | Pflicht | Bedeutung |
|---|---|---|---|
| `wcs` | `"g54"`, `"g55"`, `"g56"`, `"g57"`, `"g58"`, `"g59"`, `"g59.1"`, `"g59.2"`, `"g59.3"` | ja | Koordinatensystem für das Werkstück. |

```json
{"v": 1, "type": "command", "id": "<zufällig>", "action": "probe.bore", "params": {"wcs": "g54"}}
```

## `probe.tool_length`

**Gesperrt.** Der Service lehnt es immer mit `not_available` ab.

| Parameter | Werte | Pflicht | Bedeutung |
|---|---|---|---|
| `tool` | ganze Zahl von 1 bis 9999 | ja | Nummer des Werkzeugs in der Spindel. |

```json
{"v": 1, "type": "command", "id": "<zufällig>", "action": "probe.tool_length", "params": {"tool": 1}}
```

## `probe.apply`

**Gesperrt.** Der Service lehnt es immer mit `not_available` ab.

| Parameter | Werte | Pflicht | Bedeutung |
|---|---|---|---|
| `result_id` | Text bis 64 Zeichen | ja | Kennung des Antastergebnisses, das der neue Nullpunkt oder die neue Länge werden soll. |

```json
{"v": 1, "type": "command", "id": "<zufällig>", "action": "probe.apply", "params": {"result_id": "<aus probe_result>"}}
```

## `probe.abort`

Stopp-Leiter ab Stufe 2. Danach rechnet LinuxCNC wieder mit dem angezeigten Nullpunkt (ADR-0025).

Angenommen heißt: Alle Achsen stehen, nichts steht mehr aus.

```json
{"v": 1, "type": "command", "id": "<zufällig>", "action": "probe.abort", "params": {}}
```
