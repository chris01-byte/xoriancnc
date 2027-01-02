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
| [`machine.park_and_disable`](#machinepark_and_disable) | `idle` | ja | nein | verfällt |
| [`control.restart`](#controlrestart) | `failed` | nein | nein | verfällt |
| [`axis.home`](#axishome) | `idle`, `setup` | nein | nein | verfällt |
| [`axis.leave_limit`](#axisleave_limit) | `estop`, `off` | nein | nein | verfällt |
| [`jog.start`](#jogstart) | `idle`, `jogging` | ja | nein | verfällt |
| [`jog.renew`](#jogrenew) | `jogging` | nein | nein | gilt weiter |
| [`jog.stop`](#jogstop) | immer, solange die Steuerung bereit ist | nein | nein | gilt weiter |
| [`jog.increment`](#jogincrement) | `idle` | ja | nein | verfällt |
| [`setup.enter`](#setupenter) | `idle` | nein | nein | verfällt |
| [`setup.step`](#setupstep) | `setup` | nein | nein | verfällt |
| [`setup.leave`](#setupleave) | `estop`, `homing`, `idle`, `jogging`, `moving`, `off`, `probing`, `program`, `program_paused`, `setup`, `tool_change` | nein | nein | verfällt |
| [`spindle.try`](#spindletry) | `idle` | ja | nein | verfällt |
| [`wcs.set_active`](#wcsset_active) | `idle` | ja | nein | verfällt |
| [`wcs.zero_axis`](#wcszero_axis) | `idle` | ja | nein | verfällt |
| [`wcs.history.get`](#wcshistoryget) | immer | nein | nein | gilt weiter |
| [`wcs.take_back`](#wcstake_back) | `idle` | ja | nein | verfällt |
| [`position.measure_from_here`](#positionmeasure_from_here) | `idle` | ja | nein | gilt weiter |
| [`mdi.execute`](#mdiexecute) | `idle` | ja | nein | verfällt |
| [`override.set`](#overrideset) | immer, wenn die Maschine eingeschaltet ist | nein | nein | gilt weiter |
| [`program.load`](#programload) | `estop`, `idle`, `off` | nein | nein | verfällt |
| [`program.check`](#programcheck) | `idle` | ja | ja | gilt neu |
| [`program.forget_parts`](#programforget_parts) | `idle` | ja | ja | gilt weiter |
| [`program.start`](#programstart) | `idle` | ja | ja | verfällt |
| [`program.pause`](#programpause) | `program` | nein | nein | gilt weiter |
| [`program.resume`](#programresume) | `program_paused` | nein | nein | gilt weiter |
| [`program.stop`](#programstop) | immer, solange die Steuerung bereit ist | nein | nein | verfällt |
| [`program.set_single_block`](#programset_single_block) | `idle`, `program_paused` | nein | nein | gilt weiter |
| [`tool.table.get`](#tooltableget) | immer | nein | nein | gilt weiter |
| [`tool.table.update`](#tooltableupdate) | `estop`, `idle`, `off` | nein | nein | verfällt |
| [`tool.set_in_spindle`](#toolset_in_spindle) | `idle` | ja | nein | verfällt |
| [`tool.length_reference.set`](#toollength_referenceset) | `idle` | ja | nein | gilt weiter |
| [`tool.length_from_position`](#toollength_from_position) | `idle` | ja | nein | gilt weiter |
| [`tool_change.confirm`](#tool_changeconfirm) | `tool_change` | nein | nein | gilt weiter |
| [`probe.edge`](#probeedge) | `idle` | ja | nein | verfällt |
| [`probe.surface`](#probesurface) | `idle` | ja | nein | verfällt |
| [`probe.corner_outside`](#probecorner_outside) | `idle` | ja | nein | verfällt |
| [`probe.corner_inside`](#probecorner_inside) | `idle` | ja | nein | verfällt |
| [`probe.bore`](#probebore) | `idle` | ja | nein | verfällt |
| [`probe.tool_length`](#probetool_length) | `idle` | ja | nein | verfällt |
| [`probe.calibrate_length`](#probecalibrate_length) | `idle` | ja | nein | verfällt |
| [`probe.calibrate_tip`](#probecalibrate_tip) | `idle` | ja | nein | verfällt |
| [`probe.calibrate_toolsetter`](#probecalibrate_toolsetter) | `idle` | ja | nein | verfällt |
| [`probe.apply`](#probeapply) | `idle` | ja | nein | verfällt |
| [`commissioning.get`](#commissioningget) | immer | nein | nein | gilt weiter |
| [`commissioning.begin`](#commissioningbegin) | immer, solange die Steuerung bereit ist | nein | nein | gilt weiter |
| [`commissioning.answer`](#commissioninganswer) | immer | nein | nein | gilt weiter |
| [`commissioning.skip`](#commissioningskip) | immer | nein | nein | gilt weiter |
| [`commissioning.discard`](#commissioningdiscard) | immer | nein | nein | gilt weiter |
| [`commissioning.end`](#commissioningend) | immer | nein | nein | gilt weiter |

„Verfällt“ heißt: `program.start` braucht danach eine neue `program.check`.

## `machine.enable`

Not-Aus zurücksetzen, alte Referenz verwerfen, Freigabekette schärfen, einschalten. Meldet ein Antrieb eine Störung oder ist Z noch vom Probelauf gesperrt, lehnt er mit `not_executed` ab. Konnte sich die Freigabekette beim Start der Steuerung noch nicht beweisen, holt er das vorher nach (ADR-0029).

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

## `machine.park_and_disable`

Die Spindel ausschalten, Z ganz nach oben fahren, X und Y zur Parkstelle, warten, bis die Spindel sicher steht, Z langsam hinunter und erst dann ausschalten (ADR-0043). Mit `wrong_tool` lehnt er ab, wenn ein Werkzeug steckt, das dort keinen Platz hat oder dessen Länge niemand gemessen hat, oder wenn niemand weiß, was steckt. Mit `not_available`, solange ein Regler auf 0 % steht. Gelingt es nicht ganz, oder kommt ein „Stopp“, bleibt die Maschine an.

Angenommen heißt: Sie fährt.

```json
{"v": 1, "type": "command", "id": "<zufällig>", "action": "machine.park_and_disable", "params": {}}
```

## `control.restart`

Steuerung mit demselben Profil neu starten. Gab es noch keines oder steht nicht fest, welches gilt, sieht der Service auch in der Datei aus `--profile` neu nach.

Angenommen heißt: Sie startet. Danach gilt Not-Aus, nichts ist referenziert, kein Programm geladen.

```json
{"v": 1, "type": "command", "id": "<zufällig>", "action": "control.restart", "params": {}}
```

## `axis.home`

Referenzfahrt in der Reihenfolge des Profils. `on_switch` muss genau die Achsen nennen, deren Referenzschalter schon ausgelöst ist, sonst `confirmation_required`. Achsen ohne Referenzschalter setzt er dort, wo sie stehen, wenn `at_mark` sie nennt, sonst `confirmation_required`. Ist Taster oder Messtaster ausgelöst, und eine Achse führe zur Seite oder nach unten, bevor Z oben ist, muss `untouched` ihn nennen, sonst `confirmation_required` (ADR-0031). Hat ein anderes Gerät den Einrichtbetrieb eingeschaltet, lehnt er mit `busy` ab (ADR-0041). Klemmt ein Schalter, löst er zu früh aus oder findet die Achse ihn nicht, bricht der Maschinenprozess ab (ADR-0025).

Angenommen heißt: Sie hat begonnen.

| Parameter | Werte | Pflicht | Bedeutung |
|---|---|---|---|
| `axis` | `"x"`, `"y"`, `"z"`, `"all"` | ja | Eine Achse oder all für alle, in der Reihenfolge aus dem Profil. |
| `on_switch` | Liste aus: `"x"`, `"y"`, `"z"` | nein | Achsen, die nach Augenschein des Bedieners wirklich auf ihrem ausgelösten Referenzschalter stehen (io.limits.*.home). Nennt es andere als die ausgelösten, folgt confirmation_required: Eine Achse fährt von einem ausgelösten Schalter zuerst weg, entgegen der Richtung im Profil, und ein Schalter, der trotz Achse nicht auslöst, ist defekt. Achsen, die nicht fahren, zählen nicht. |
| `at_mark` | Liste aus: `"x"`, `"y"`, `"z"` | nein | Achsen mit Referenz von Hand (axes.*.homing.method), die der Bediener an ihre Marke gestellt hat. Fehlt eine davon, folgt confirmation_required. |
| `untouched` | Liste aus: `"probe"`, `"toolsetter"` | nein | Taster und Messtaster, die nach Augenschein des Bedieners nichts berühren, obwohl sie ausgelöst sind, etwa weil ein Kabel ab ist. Fehlt einer, folgt confirmation_required, sobald eine Achse zur Seite oder nach unten fährt, bevor Z oben ist: LinuxCNC hält nur an, wo eine Berührung beginnt. Der Taster zählt nur, wenn er in der Spindel steckt oder stecken kann. |

```json
{"v": 1, "type": "command", "id": "<zufällig>", "action": "axis.home", "params": {"axis": "all"}}
```

## `axis.leave_limit`

Schaltet ein wie `machine.enable`, fährt eine Achse mit 2 mm/s von ihrem ausgelösten Endschalter weg und lässt die Maschine an: 5 mm, oder 1 mm, wenn mehr als ein Endschalter ausgelöst ist, denn sie können an einem Eingang hängen. Auch nur 1 mm, solange niemand nachgewiesen hat, wohin sie fährt und an welchen Enden ihre Schalter sitzen (ADR-0042). Gelingt es nicht ganz, geht sie wieder aus. Braucht das Einschalten länger als 1 s, fährt sie gar nicht: Dann ist der Knopf längst losgelassen. Weiter auf den Schalter zu lehnt er mit `limit_violation` ab, ohne ausgelösten Schalter mit `not_available` (ADR-0029).

Angenommen heißt: Sie fährt.

Fährt eine Achse langsam von ihrem ausgelösten Endschalter weg (io.limits.*). Geht nur bei ausgeschalteter Maschine, danach ist sie ein und nicht referenziert.

| Parameter | Werte | Pflicht | Bedeutung |
|---|---|---|---|
| `axis` | `"x"`, `"y"`, `"z"` | ja | Achse. |
| `direction` | `"plus"`, `"minus"` | ja | Weg vom Schalter. Ist nur einer der beiden Endschalter ausgelöst, lehnt der Service die falsche Richtung ab, und die Achse fährt 5 mm. Hängen beide an einem Eingang, oder ist noch nicht nachgewiesen, wohin die Achse fährt und wo ihre Endschalter sitzen (commissioning.unproven_axes), weiß nur der Bediener die Richtung, und sie fährt 1 mm. |

```json
{"v": 1, "type": "command", "id": "<zufällig>", "action": "axis.leave_limit", "params": {"axis": "x", "direction": "plus"}}
```

## `jog.start`

Achse fährt, bis `jog.stop` kommt oder die Frist von 0,5 s abläuft. In die Richtung, in der gerade etwas gegen Taster oder Messtaster drückt, lehnt er mit `not_available` ab, ebenso bei `jog.increment`. Nach oben geht es immer (ADR-0031).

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

## `setup.enter`

Einrichtbetrieb einschalten: LinuxCNC führt ab jetzt einzelne Gelenke, auch ohne Referenz (ADR-0041). Mit `busy` lehnt er ab, solange die Spindel eingeschaltet ist. Er endet mit jedem Anhalten, jeder Referenzfahrt, der Verbindung, von der er kam, und nach fünf Minuten ohne Schritt.

Angenommen heißt: Er ist eingeschaltet.

```json
{"v": 1, "type": "command", "id": "<zufällig>", "action": "setup.enter", "params": {}}
```

## `setup.step`

Genau eine Achse fährt 0,01, 0,1 oder 1 mm, mit höchstens 2 mm/s. Solange ein Schritt fährt, folgt auf den nächsten `busy`, ebenso, wenn ein anderes Gerät den Einrichtbetrieb eingeschaltet hat. In die Richtung, in der gerade etwas gegen den Taster drückt, lehnt er mit `not_available` ab.

Angenommen heißt: Die Achse fährt.

Ein Schritt im Einrichtbetrieb, auch ohne Referenz (ADR-0041): genau eine Achse, mit 2 mm/s oder langsamer, wenn sie laut Profil nicht so schnell kann. Solange einer fährt, folgt auf den nächsten busy. Nur die Verbindung, die den Einrichtbetrieb eingeschaltet hat, darf darin fahren.

| Parameter | Werte | Pflicht | Bedeutung |
|---|---|---|---|
| `axis` | `"x"`, `"y"`, `"z"` | ja | Achse. |
| `direction` | `"plus"`, `"minus"` | ja | In Maschinenkoordinaten. |
| `distance_mm` | `0.01`, `0.1`, `1` | ja | Schrittweite in mm. |

```json
{"v": 1, "type": "command", "id": "<zufällig>", "action": "setup.step", "params": {"axis": "x", "direction": "plus", "distance_mm": 0.1}}
```

## `setup.leave`

Einrichtbetrieb beenden. Ein Schritt, der noch fährt, kommt an sein Ende.

Angenommen heißt: Er ist aus.

```json
{"v": 1, "type": "command", "id": "<zufällig>", "action": "setup.leave", "params": {}}
```

## `spindle.try`

Die Spindel läuft mit `M3` oder `M4` und der genannten Drehzahl, nach dem Hochlauf noch 5 s, und geht von selbst wieder aus (ADR-0042). Der Service lehnt mit `wrong_tool` ab, solange nicht feststeht, dass kein Werkzeug steckt, und mit `limit_violation`, was sie laut Profil nicht kann: Hängt sie nur an einem Relais, geht nur ihre eine Drehzahl.

Angenommen heißt: Sie ist eingeschaltet.

Lässt die Spindel zur Probe laufen, ohne Werkzeug: nach dem Hochlauf noch 5 s, dann geht sie von selbst wieder aus. Steckt ein Werkzeug oder weiß niemand, was steckt, lehnt der Service mit wrong_tool ab.

| Parameter | Werte | Pflicht | Bedeutung |
|---|---|---|---|
| `direction` | `"cw"`, `"ccw"` | ja | cw = rechts herum wie mit M3, von oben gesehen im Uhrzeigersinn; ccw = links herum wie mit M4. |
| `rpm` | Zahl über 0 | ja | Drehzahl in U/min, im Bereich aus dem Profil. Kann die Steuerung die Spindel nur ein- und ausschalten, genau deren Drehzahl (commissioning.get, spindle.highest_rpm). |

```json
{"v": 1, "type": "command", "id": "<zufällig>", "action": "spindle.try", "params": {"direction": "cw", "rpm": 6000}}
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

Die Achse bekommt an ihrer jetzigen Lage im genannten Koordinatensystem den genannten Wert, meist 0. Gilt ein anderes, wählt er dieses zuerst. Keine Bewegung. Eine Verschiebung dieser Achse (`G52`, `G92`) nimmt er vorher zurück. Mit `not_executed` lehnt er ab, solange nicht sicher der Versatz des Werkzeugs gilt, das in der Spindel steckt, etwa nach einem abgebrochenen Wechsel.

Angenommen heißt: Der Nullpunkt gilt.

Legt den Nullpunkt so, dass die Achse hier einen bestimmten Wert hat. Vorher nimmt der Service die Verschiebung dieser Achse zurück (G52, G92), denn Programme starten nur ohne (ADR-0037). Er lehnt ab, solange nicht sicher der Versatz des Werkzeugs gilt, das in der Spindel steckt.

| Parameter | Werte | Pflicht | Bedeutung |
|---|---|---|---|
| `axis` | `"x"`, `"y"`, `"z"` | ja | Achse. |
| `wcs` | `"g54"`, `"g55"`, `"g56"`, `"g57"`, `"g58"`, `"g59"`, `"g59.1"`, `"g59.2"`, `"g59.3"` | ja | In diesem Nullpunktsystem. Gilt ein anderes, wird es zuerst gewählt. Nach jedem Programm gilt G54: Wer nur die Achse nennte, verstellte es leicht aus Versehen (B-176). |
| `position_mm` | Zahl von -10000 bis 10000 | nein | Diesen Wert hat die Achse danach an der jetzigen Stelle. Ohne Angabe 0. An einer Kante ist es etwa -3 mit einem Fräser von 6 mm. |

```json
{"v": 1, "type": "command", "id": "<zufällig>", "action": "wcs.zero_axis", "params": {"axis": "x", "wcs": "g54", "position_mm": 0}}
```

## `wcs.history.get`

```json
{"v": 1, "type": "command", "id": "<zufällig>", "action": "wcs.history.get", "params": {}}
```

Die Antwort trägt in `data`:

| Feld | Werte | Bedeutung |
|---|---|---|
| `changes` | Liste | Die letzten Änderungen, die neueste zuerst. |
| `changes[].id` | ganze Zahl ab 1 | Damit nimmt wcs.take_back sie zurück. |
| `changes[].at` | Text |  |
| `changes[].cause` | Abschnitt | Wodurch sich ein Nullpunkt geändert hat. |
| `changes[].cause.kind` | `"button"`, `"probe"`, `"mdi"`, `"program"`, `"taken_back"`, `"unknown"` | button: an der Oberfläche gesetzt. probe: angetastet. mdi: von einer getippten Zeile. program: von einem Programmlauf, alles zusammen eine Änderung. taken_back: eine andere Änderung ist zurückgenommen. unknown: Beim Start der Steuerung stand schon etwas anderes da, als der Service zuletzt gesehen hat. |
| `changes[].cause.detail` | Text oder `null` | Die Zeile in MDI oder der Name des Programms, sonst null. |
| `changes[].place` | `"g54"`, `"g55"`, `"g56"`, `"g57"`, `"g58"`, `"g59"`, `"g59.1"`, `"g59.2"`, `"g59.3"`, `"g28"`, `"g30"` | Das Nullpunktsystem oder die feste Stelle. |
| `changes[].before` | Abschnitt | Lage einer Stelle. Eine feste Stelle (G28, G30) hat keine Drehung. |
| `changes[].before.x, y, z` | Zahl |  |
| `changes[].before.rotation_deg` | Zahl | Drehung des Nullpunktsystems um Z. |
| `changes[].after` | Abschnitt | Lage einer Stelle. Eine feste Stelle (G28, G30) hat keine Drehung. |
| `changes[].after.x, y, z` | Zahl |  |
| `changes[].after.rotation_deg` | Zahl | Drehung des Nullpunktsystems um Z. |
| `changes[].can_be_taken_back` | `true`, `false` | true, solange noch gilt, was sie gesetzt hat, und die Achsen im Profil dieselben sind. |
| `problem` | Text oder `null` | Warum sich Nullpunkte gerade nicht festhalten oder nicht auf die Platte bringen lassen, etwa weil sie voll ist. Dann fehlt hier vielleicht etwas, oder es fehlt nach dem nächsten Ausschalten. |

## `wcs.take_back`

An einer Stelle gelten wieder die Werte von vor einer Änderung, keine Bewegung. Welche das sind, sagt der Service aus seinem Verlauf (ADR-0030). Er lehnt mit `not_available` ab, sobald dort nicht mehr gilt, was die Änderung gesetzt hat, oder die Achsen im Profil andere sind.

Angenommen heißt: Sie gelten.

Nimmt eine Änderung aus dem Verlauf zurück (ADR-0030). An ihrer Stelle gelten danach wieder die Werte von davor. Geht nur, solange noch gilt, was sie gesetzt hat.

| Parameter | Werte | Pflicht | Bedeutung |
|---|---|---|---|
| `change` | ganze Zahl ab 1 | ja | id aus wcs.history.get. |

```json
{"v": 1, "type": "command", "id": "<zufällig>", "action": "wcs.take_back", "params": {"change": 17}}
```

## `position.measure_from_here`

Die jetzige Stelle merken. Danach nennt `position.measured` den Weg von dort. Ohne Referenz einer Achse ist sie vergessen.

Angenommen heißt: Sie ist gemerkt.

```json
{"v": 1, "type": "command", "id": "<zufällig>", "action": "position.measure_from_here", "params": {}}
```

## `mdi.execute`

Eine G-Code-Zeile in der Betriebsart MDI, danach zurück auf Manuell. Zu lange Zeilen, `M99` und Zeilen, die Dateien schreiben oder Befehle des Rechners ausführen, lehnt er mit `invalid_params` ab, was die Spindel laut Profil nicht kann (ADR-0029), mit `not_available`. Ebenso, solange Taster oder Messtaster ausgelöst ist, jede Zeile, die eine Achse zur Seite oder nach unten bewegen kann (ADR-0031).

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

Laufkopie von dort aus prüfen, wo sie in der genannten Laufart beginnt, keine Bewegung.

Angenommen heißt: Das Ergebnis steht in `data`, auch wenn es den Start sperrt.

| Parameter | Werte | Pflicht | Bedeutung |
|---|---|---|---|
| `mode` | `"normal"`, `"z_locked"`, `"safe_approach"` | ja | So soll es laufen. Davon hängt ab, wo es beginnt und wonach die Prüfung fragt. |

```json
{"v": 1, "type": "command", "id": "<zufällig>", "action": "program.check", "params": {"mode": "normal"}}
```

Die Antwort trägt in `data`:

| Feld | Werte | Bedeutung |
|---|---|---|
| `check_id` | Text bis 64 Zeichen | Kennung für program.start. |
| `program` | Text | Sicherer Dateiname eines gespeicherten Programms ohne Pfadbestandteile. |
| `mode` | `"normal"`, `"z_locked"`, `"safe_approach"` | Für diese Laufart gilt die Prüfung. |
| `first_cut` | Abschnitt oder `null` | Hier schneidet das Programm zum ersten Mal, in X und Y des Nullpunktsystems aus origin. Dorthin führt safe_approach. null, wenn das nicht feststeht. |
| `first_cut.x_mm` | Zahl | Lage in X. |
| `first_cut.y_mm` | Zahl | Lage in Y. |
| `findings` | Liste | Sperrende zuerst. Leer, wenn nichts auffiel. |
| `findings[].code` | `"travel_exceeded"`, `"tool_missing"`, `"unsafe_code"`, `"unsupported_code"`, `"spindle_unable"`, `"probe_in_spindle"`, `"tool_length_zero"`, `"tool_length_mismatch"`, `"tool_length_unused"`, `"tool_data_differs"`, `"tool_length_changed"`, `"tool_table_changed"`, `"tool_change_aborted"`, `"low_start"`, `"zero_from_position"`, `"slanting_move"`, `"slanting_move_in_air"`, `"wcs_changed"`, `"shift_active"`, `"shift_ignored"`, `"shift_changed"`, `"origin_changed"`, `"commissioning_open"`, `"probing"`, `"tapping"`, `"tapping_cycle"`, `"spindle_off"`, `"spindle_speed_unset"`, `"spindle_speed_limited"`, `"unset_parameter"`, `"preview_failed"`, `"corners_rounded"`, `"depends_on_start"` | Befund der Startprüfung. travel_exceeded = die Bahn verlässt den Verfahrweg; tool_missing = ein Werkzeug steht nicht in der Tabelle, im Probelauf auch das in der Spindel; unsafe_code = das Programm schreibt Dateien oder führt Befehle des Rechners aus; unsupported_code = ein Befehl, den es hier nicht gibt oder mit dem die Maschine anders fährt als die Vorschau; spindle_unable = so läuft die Spindel nicht: Laut Profil kann sie nicht links herum laufen oder keine Achse in ihrem Takt führen, das Programm schneidet mit S0, oder es rechnet die Drehzahl mit G96 aus dem Abstand zu X0; probe_in_spindle = die Spindel dreht sich, während der Taster darin steckt oder noch stecken kann, oder das Programm fährt mit ihm im Vorschub und tastet nirgends mit ihm an, oder ein Probelauf oder „Sicher anfahren“ führe mit ihm zur Seite; tool_length_zero = LinuxCNC rechnet mit der Werkzeuglänge 0, und es kommt auf sie an; tool_length_mismatch = ein Werkzeug arbeitet mit einer Länge, die nicht seine ist oder nicht die, mit der das Programm seinen Nullpunkt gesetzt hat, oder die Längenkorrektur verschiebt es zur Seite; tool_length_unused = das Programm rechnet ohne Werkzeuglänge, obwohl das Werkzeug laut Tabelle eine hat oder laut Steuerung gar keines in der Spindel steckt; tool_data_differs = LinuxCNC rechnet bei einem benutzten Werkzeug mit anderen Maßen, als in der Werkzeugtabelle stehen; tool_length_changed = Z ist in einem Nullpunktsystem, das das Programm benutzt, mit einem Werkzeug genullt, mit dem LinuxCNC jetzt um mehr als 0,5 mm kürzer rechnet; tool_table_changed = das Programm ändert Werkzeuglängen; tool_change_aborted = der letzte Werkzeugwechsel wurde abgebrochen, und das Programm fährt mit dem Werkzeug los, das LinuxCNC noch in der Spindel vermutet, oder mit einer leeren; low_start = das Programm fährt zuerst zur Seite, in der Höhe, in der das Werkzeug gerade steht, und will danach selbst höher sein. Ist der letzte Lauf abgebrochen und war Z seither nicht ganz oben, genügt es, dass es Z nicht zuerst dorthin fährt. Ebenso, wenn es irgendwo tiefer an einer Stelle vorbeifährt, an der ein anderes Programm gefräst oder jemand genullt hat, als dort Luft war, oder am Anfang tiefer über sein eigenes Teil als später zwischen den Schnitten. Weiß der Service nicht, was auf dem Tisch steht, genügt es, dass es nicht zuerst ganz oben über sein eigenes Teil fährt. In jeder Laufart auch, wenn ein Werkzeug selbst ganz oben noch in ein bekanntes oder das eigene Teil hineinreicht und darüber fährt; zero_from_position = das Programm legt seinen Nullpunkt dorthin, wo das Werkzeug beim Start steht; slanting_move = X und Y fahren mit, obwohl der Satz keine von beiden nennt, während der Fräser noch am Teil stehen kann; slanting_move_in_air = dasselbe, aber nach den Schnitten davor über dem Werkstück; wcs_changed = das Programm arbeitet in einem anderen Nullpunktsystem, als der Bediener erwartet; shift_active = es gilt eine Verschiebung durch G52 oder G92, oder das Programm holt eine ausgesetzte zurück, und es führe damit woandershin als ohne sie; shift_ignored = es gilt eine, und das Programm fährt trotzdem ohne sie; shift_changed = seit der Bediener den Nullpunkt zuletzt gesehen hat, hat jemand in MDI eine Verschiebung eingegeben oder zurückgenommen, oder ein Programm hat selbst genullt oder am Ende eine stehen lassen; origin_changed = ein Nullpunkt, eine Drehung oder eine Stelle für G28 oder G30 liegt anders, als der Bediener sie zuletzt gesehen hat, oder das ist unklar; commissioning_open = an dieser Maschine ist noch nicht alles nachgewiesen, was ein Programm voraussetzt (ADR-0042); probing = das Programm tastet an, die Bahn danach ist unbekannt; tapping = Gewindebohren mit G33.1, bei dem die Achse tiefer fährt als programmiert; tapping_cycle = Gewindebohren mit G74 oder G84, bei dem Spindel und Achse nichts voneinander wissen; spindle_off = das Programm fährt im Vorschub zur Seite oder nach unten, während die Spindel steht: vor dem ersten M3 oder M4, nach M5, nach einem Werkzeugwechsel oder weil M72 oder M73 sie ausgeschaltet hat; spindle_speed_unset = die Spindel läuft, ohne dass das Programm eine Drehzahl genannt hat, oder nach einem Werkzeugwechsel mit der Drehzahl oder in der Richtung des Werkzeugs davor; spindle_speed_limited = das Programm verlangt eine Drehzahl, die es laut Profil an dieser Spindel nicht gibt oder in der wohl ein Punkt die Tausender trennen sollte (S12.000 sind 12 U/min), oder es rechnet eine erst aus, und niemand erfährt, welche; unset_parameter = das Programm liest einen Wert, den es nicht selbst gesetzt hat; preview_failed = ohne Vorschau ist nichts davon geprüft; corners_rounded = das Programm schaltet die Bahntoleranz ab, LinuxCNC rundet Ecken dann beliebig weit, und die Vorschau zeigt das nicht; depends_on_start = in dieser Laufart geht es nicht: Das Programm zählt oder tastet von dort aus, wo das Werkzeug beim Start steht, und sei es erst bei einem späteren Schnitt, es steht nicht fest, wo es zum ersten Mal schneidet, oder es tastet an, und im Probelauf berührt der Taster nichts. Im Probelauf fehlt alles, was nur die Werkzeuglänge, die Höhe oder die Spindel betrifft. Danach fragt erst der echte Start. |
| `findings[].severity` | `"block"`, `"confirm"`, `"note"` | block = der Start ist gesperrt; confirm = er verlangt eine ausdrückliche Bestätigung; note = nur ein Hinweis. |
| `findings[].message` | Text | Ein deutscher Satz für den Bediener. |
| `findings[].line` | ganze Zahl ab 1 oder `null` | Zeile, die den Befund auslöst; null, wenn es keine einzelne ist. |
| `other_parts` | Liste | Was der Service außer dem Teil dieses Programms noch auf dem Tisch vermutet, das Neueste zuerst. Leer, solange kein Befund von einem davon handelt. Was davon nicht mehr dasteht, vergisst er mit program.forget_parts. |
| `other_parts[].number` | ganze Zahl ab 1 | So nennt es program.forget_parts. Gilt nur zusammen mit dieser check_id. |
| `other_parts[].program` | Text oder `null` | Dieses hat dort zuletzt gefräst; null, wenn dort zuletzt jemand genullt hat. |
| `other_parts[].wcs` | `"g54"`, `"g55"`, `"g56"`, `"g57"`, `"g58"`, `"g59"`, `"g59.1"`, `"g59.2"`, `"g59.3"` | Koordinatensystem für das Werkstück. |
| `other_parts[].region` | Abschnitt | SAFETY: Hier muss jemand nachsehen, bevor der Service diesen Eintrag vergisst, denn hier warnt er danach nicht mehr. Der Bereich reicht von allem, was dort gefräst oder beim Nullen berührt ist, bis zum Nullpunkt und 50 mm weiter, höchstens bis ans Ende des Verfahrwegs. Darin können mehrere Teile stehen, auch eines gleich daneben, das ein anderes Programm gefräst hat. Solange dort noch ein früheres steht, darf er nichts vergessen. |
| `other_parts[].region.x` | Abschnitt | Ein Stück einer Achse, in Maschinenkoordinaten. |
| `other_parts[].region.x.min_mm` | Zahl |  |
| `other_parts[].region.x.max_mm` | Zahl |  |
| `other_parts[].region.y` | Abschnitt | Ein Stück einer Achse, in Maschinenkoordinaten. |
| `other_parts[].region.y.min_mm` | Zahl |  |
| `other_parts[].region.y.max_mm` | Zahl |  |
| `other_parts[].may_be_own` | `true`, `false` | SAFETY: In diesem Bereich fräst auch dieses Programm. Vielleicht steht dort noch dasselbe Teil, und es arbeitet von einem anderen Nullpunkt aus daran weiter. Der Eintrag trägt dann den Namen des Programms davor. Die UI kreuzt ihn deshalb von sich aus an, und weg ist er erst, wenn jemand den Haken wegnimmt. |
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
| `origin.changed_at` | Text oder `null` | Letzte Änderung dieses Nullpunkts, soweit sie im Verlauf steht, sonst null. |
| `origin.changed_by` | Abschnitt oder `null` | Wodurch er sich da geändert hat; null, wenn es nicht im Verlauf steht. |
| `origin.changed_by.kind` | `"button"`, `"probe"`, `"mdi"`, `"program"`, `"taken_back"`, `"unknown"` | button: an der Oberfläche gesetzt. probe: angetastet. mdi: von einer getippten Zeile. program: von einem Programmlauf, alles zusammen eine Änderung. taken_back: eine andere Änderung ist zurückgenommen. unknown: Beim Start der Steuerung stand schon etwas anderes da, als der Service zuletzt gesehen hat. |
| `origin.changed_by.detail` | Text oder `null` | Die Zeile in MDI oder der Name des Programms, sonst null. |
| `tool_changes` | ganze Zahl ab 0 oder `null` | So oft wartet das Programm darauf, dass jemand das Werkzeug wechselt; null ohne Vorschau. Steckt es schon in der Spindel, wartet es nicht. Im Probelauf wechselt niemand, es wartet also nie. |
| `estimated_seconds` | Zahl ab 0 oder `null` | Geschätzte Laufzeit mit den jetzigen Overrides, ohne Werkzeugwechsel; null ohne Vorschau. |

## `program.forget_parts`

Die genannten Teile aus `other_parts` dieser Prüfung vergessen, keine Bewegung.

Angenommen heißt: Der Service kann nicht nachsehen, ob sie wirklich weg sind. Das Teil dieses Programms bleibt (ADR-0030).

Diese Teile aus other_parts stehen nicht mehr auf dem Tisch. Der Service vergisst sie, und danach fragt die nächste Prüfung nicht mehr nach ihnen (ADR-0030). Was er sonst vom Tisch weiß, bleibt, auch das Teil dieses Programms. Dass irgendwo Luft sei, folgt daraus nie.

| Parameter | Werte | Pflicht | Bedeutung |
|---|---|---|---|
| `check_id` | Text bis 64 Zeichen | ja | Kennung der Prüfung, die sie nennt. Ist sie überholt, folgt check_outdated. |
| `parts` | Liste aus: ganze Zahl ab 1 | ja | Die Nummern der Teile, die weg sind, aus other_parts. Steht eine dort nicht, folgt invalid_params. |

```json
{"v": 1, "type": "command", "id": "<zufällig>", "action": "program.forget_parts", "params": {"check_id": "<aus program.check>", "parts": [1]}}
```

## `program.start`

Grundzustand herstellen, Nullpunkt und Werkzeuglängen mit der Prüfung vergleichen, je nach Laufart zum Anfang fahren, dann das Programm von vorn, im Einzelsatz zuerst angehalten. Solange Taster oder Messtaster ausgelöst ist, lehnt er mit `not_available` ab (ADR-0031).

Angenommen heißt: Es läuft, oder die Fahrt zu seinem Anfang beginnt.

Startet nur, was program.check zuletzt geprüft hat (ADR-0026). Laufart und Bestätigungen stehen in jedem Start ausdrücklich, nie still aus einer UI-Voreinstellung.

| Parameter | Werte | Pflicht | Bedeutung |
|---|---|---|---|
| `check_id` | Text bis 64 Zeichen | ja | Kennung aus program_check. Sie verfällt, sobald sich Lage, Nullpunkt, Werkzeug oder Programm ändern können. |
| `mode` | `"normal"`, `"z_locked"`, `"safe_approach"` | ja | Muss dieselbe sein wie bei der Prüfung, sonst folgt check_outdated. |
| `confirmed` | Liste aus: `"travel_exceeded"`, `"tool_missing"`, `"unsafe_code"`, `"unsupported_code"`, `"spindle_unable"`, `"probe_in_spindle"`, `"tool_length_zero"`, `"tool_length_mismatch"`, `"tool_length_unused"`, `"tool_data_differs"`, `"tool_length_changed"`, `"tool_table_changed"`, `"tool_change_aborted"`, `"low_start"`, `"zero_from_position"`, `"slanting_move"`, `"slanting_move_in_air"`, `"wcs_changed"`, `"shift_active"`, `"shift_ignored"`, `"shift_changed"`, `"origin_changed"`, `"commissioning_open"`, `"probing"`, `"tapping"`, `"tapping_cycle"`, `"spindle_off"`, `"spindle_speed_unset"`, `"spindle_speed_limited"`, `"unset_parameter"`, `"preview_failed"`, `"corners_rounded"`, `"depends_on_start"` | ja | Befunde, die der Bediener bestätigt hat. Fehlt einer, folgt confirmation_required. |

```json
{"v": 1, "type": "command", "id": "<zufällig>", "action": "program.start", "params": {"check_id": "<aus program.check>", "mode": "normal", "confirmed": []}}
```

## `program.pause`

Das Programm hält an, die Spindel dreht weiter. Fährt die Maschine erst dorthin, wo es beginnt, hält sie dort an, und es beginnt nicht.

Angenommen heißt: LinuxCNC hat das Kommando.

```json
{"v": 1, "type": "command", "id": "<zufällig>", "action": "program.pause", "params": {}}
```

## `program.resume`

Das Programm fährt weiter, im Einzelsatz nur einen Satz. Auf dem Weg zu seinem Anfang geht dieser weiter.

Angenommen heißt: LinuxCNC hat das Kommando.

```json
{"v": 1, "type": "command", "id": "<zufällig>", "action": "program.resume", "params": {}}
```

## `program.stop`

Stopp-Leiter ab Stufe 2. Danach rechnet LinuxCNC wieder mit dem angezeigten Nullpunkt (ADR-0025).

Angenommen heißt: Alle Achsen stehen, nichts steht mehr aus. Im Probelauf ist Z dann noch gesperrt, bis LinuxCNC sie wieder oben vermutet.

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
| `checksum` | Text | SHA-256 der Tabelle samt deviations. Dieselbe steht im Statusfeld tool_table_checksum, und tool.table.update nennt sie als based_on. |
| `tools` | Liste | Werkzeuge der Tabelle. |
| `tools[].tool` | ganze Zahl von 1 bis 9999 | Nummer, wie im Programm hinter T. |
| `tools[].pocket` | ganze Zahl von 1 bis 9999 | Platz im Magazin. Jeder darf nur einmal vorkommen. |
| `tools[].type` | `"end_mill"`, `"drill"`, `"face_mill"`, `"probe"`, `"other"` | Geschlossener Satz von Werkzeugarten; die UI übersetzt diese Werte gemäß Glossar. probe ist der Taster (ADR-0031): Sein Durchmesser ist der seiner Kugel. |
| `tools[].length_mm` | Zahl von -1000 bis 1000 | Länge in mm. Ihr Bezugspunkt muss für alle Werkzeuge derselbe sein. |
| `tools[].diameter_mm` | Zahl über 0, höchstens 500 | Durchmesser in mm. |
| `tools[].comment` | Text bis 120 Zeichen | Freier Text. |
| `deviations` | Liste | Mit diesen Werkzeugen rechnet LinuxCNC anders als diese Tabelle, etwa nach G10 L1 in einem Programm. Auch solche, die hier gar nicht stehen. Speichern macht beide gleich. |
| `deviations[].tool` | ganze Zahl ab 1 | Nummer des Werkzeugs. |
| `deviations[].length_mm` | Zahl | Länge. |
| `deviations[].diameter_mm` | Zahl | Durchmesser. |
| `deviations[].x_mm` | Zahl | Versatz in X. In der Tabelle ist er immer 0. |
| `deviations[].y_mm` | Zahl | Versatz in Y. In der Tabelle ist er immer 0. |

## `tool.table.update`

Tabelle speichern und in LinuxCNC laden. Ein Stopp hält das nicht mehr auf, sobald es begonnen hat. Mit `table_outdated` lehnt der Service ab, wenn sie sich geändert hat, seit der Bediener sie vor sich hatte, und mit `confirmation_required`, wenn dabei Maße verschwänden, mit denen nur LinuxCNC rechnet. Hat das Werkzeug in der Spindel danach eine andere Länge, gilt sie sofort, außer sie ist kürzer und die Spitze stünde damit vielleicht tiefer, als Z anzeigt (ADR-0031).

Angenommen heißt: LinuxCNC rechnet mit ihr.

Ersetzt die ganze Tabelle. Was fehlt, ist danach gelöscht. Hat das Werkzeug in der Spindel danach eine andere Länge, und galt bisher seine alte, gilt sofort die neue. Nur wenn Z im geltenden Nullpunktsystem mit ihm und dieser alten Länge genullt ist, bleibt sie, bis jemand das Werkzeug neu nennt: Beide gehören zusammen. Eine Meldung sagt, was gilt. Rechnet LinuxCNC ein Werkzeug mit anderen Maßen, und es geht nebenbei so mit, wie es in der Tabelle steht, lehnt der Service mit confirmation_required ab: Zuerst entscheidet jemand, welche gelten.

| Parameter | Werte | Pflicht | Bedeutung |
|---|---|---|---|
| `tools` | Liste | ja | Werkzeuge der Tabelle. |
| `tools[].tool` | ganze Zahl von 1 bis 9999 | ja | Nummer, wie im Programm hinter T. |
| `tools[].pocket` | ganze Zahl von 1 bis 9999 | ja | Platz im Magazin. Jeder darf nur einmal vorkommen. |
| `tools[].type` | `"end_mill"`, `"drill"`, `"face_mill"`, `"probe"`, `"other"` | ja | Geschlossener Satz von Werkzeugarten; die UI übersetzt diese Werte gemäß Glossar. probe ist der Taster (ADR-0031): Sein Durchmesser ist der seiner Kugel. |
| `tools[].length_mm` | Zahl von -1000 bis 1000 | ja | Länge in mm. Ihr Bezugspunkt muss für alle Werkzeuge derselbe sein. |
| `tools[].diameter_mm` | Zahl über 0, höchstens 500 | ja | Durchmesser in mm. |
| `tools[].comment` | Text bis 120 Zeichen | ja | Freier Text. |
| `based_on` | Text | ja | checksum der Tabelle, die der Bediener vor sich hatte. Hat inzwischen ein anderes Gerät oder ein Programm etwas geändert, lehnt der Service mit table_outdated ab: Sonst ginge das still verloren. |

```json
{"v": 1, "type": "command", "id": "<zufällig>", "action": "tool.table.update", "params": {"tools": [{"tool": 1, "pocket": 1, "type": "end_mill", "length_mm": 45.2, "diameter_mm": 6.0, "comment": "Schaftfräser"}], "based_on": "0f3c5a7e9b1d2f4a6c8e0b2d4f6a8c0e1d3b5f7a9c2e4d6f8b0a1c3e5d7f9b2a"}}
```

Die Antwort trägt in `data`:

| Feld | Werte | Bedeutung |
|---|---|---|
| `revision` | ganze Zahl ab 0 | Steigt mit jedem Speichern um 1. |
| `checksum` | Text | SHA-256 der Tabelle samt deviations. Dieselbe steht im Statusfeld tool_table_checksum, und tool.table.update nennt sie als based_on. |
| `tools` | Liste | Werkzeuge der Tabelle. |
| `tools[].tool` | ganze Zahl von 1 bis 9999 | Nummer, wie im Programm hinter T. |
| `tools[].pocket` | ganze Zahl von 1 bis 9999 | Platz im Magazin. Jeder darf nur einmal vorkommen. |
| `tools[].type` | `"end_mill"`, `"drill"`, `"face_mill"`, `"probe"`, `"other"` | Geschlossener Satz von Werkzeugarten; die UI übersetzt diese Werte gemäß Glossar. probe ist der Taster (ADR-0031): Sein Durchmesser ist der seiner Kugel. |
| `tools[].length_mm` | Zahl von -1000 bis 1000 | Länge in mm. Ihr Bezugspunkt muss für alle Werkzeuge derselbe sein. |
| `tools[].diameter_mm` | Zahl über 0, höchstens 500 | Durchmesser in mm. |
| `tools[].comment` | Text bis 120 Zeichen | Freier Text. |
| `deviations` | Liste | Mit diesen Werkzeugen rechnet LinuxCNC anders als diese Tabelle, etwa nach G10 L1 in einem Programm. Auch solche, die hier gar nicht stehen. Speichern macht beide gleich. |
| `deviations[].tool` | ganze Zahl ab 1 | Nummer des Werkzeugs. |
| `deviations[].length_mm` | Zahl | Länge. |
| `deviations[].diameter_mm` | Zahl | Durchmesser. |
| `deviations[].x_mm` | Zahl | Versatz in X. In der Tabelle ist er immer 0. |
| `deviations[].y_mm` | Zahl | Versatz in Y. In der Tabelle ist er immer 0. |

## `tool.set_in_spindle`

LinuxCNC sagen, welches Werkzeug steckt, mit Nummer und Länge. Nichts bewegt sich. Steht die Spindel, und ist es ein anderes als bisher, gilt danach keine Drehzahl mehr. Passt seine Länge nicht zu der, mit der Z genullt ist, sagt es eine Warnung, und im Status steht `position.z_doubt`.

Angenommen heißt: Beides gilt.

Jemand hat nachgesehen, welches Werkzeug steckt. LinuxCNC rechnet danach mit ihm und mit seiner Länge aus der Tabelle, bei 0 ohne Länge.

| Parameter | Werte | Pflicht | Bedeutung |
|---|---|---|---|
| `tool` | ganze Zahl von 0 bis 9999 | ja | Nummer des Werkzeugs, 0 = die Spindel ist leer. |

```json
{"v": 1, "type": "command", "id": "<zufällig>", "action": "tool.set_in_spindle", "params": {"tool": 3}}
```

## `tool.length_reference.set`

Die jetzige Höhe merken. Dagegen rechnet der Service Werkzeuglängen (ADR-0030). Mit `wrong_tool` lehnt er ab, solange nicht feststeht, was in der Spindel steckt, oder der Bediener etwas anderes nennt.

Angenommen heißt: Sie ist gemerkt.

Merkt sich die jetzige Höhe als Bezug für Werkzeuglängen. Die leere Spindelnase oder ein Werkzeug mit bekannter Länge berührt dabei einen festen Punkt, etwa ein Endmaß auf dem Tisch. Sie gilt, bis die Achsen im Profil anders zählen, jemand die Länge dieses Werkzeugs berichtigt oder Z von Hand neu referenziert.

| Parameter | Werte | Pflicht | Bedeutung |
|---|---|---|---|
| `tool` | ganze Zahl von 0 bis 9999 | ja | Was laut Bediener steckt, 0 = nichts. Sagt die Steuerung etwas anderes, lehnt der Service mit wrong_tool ab. |

```json
{"v": 1, "type": "command", "id": "<zufällig>", "action": "tool.length_reference.set", "params": {"tool": 0}}
```

## `tool.length_from_position`

Die Länge des Werkzeugs nennen, das jetzt denselben Punkt berührt. An der Tabelle ändert das nichts. Steckt das Werkzeug, mit dem die Bezugshöhe gemerkt ist, merkt sich der Service, dass auch diese Länge zu ihr passt. Mit `not_available` lehnt er ab, solange es keine Bezugshöhe gibt, die Länge ihres Werkzeugs berichtigt ist oder die Länge keine sein kann.

Angenommen heißt: Die Antwort nennt sie.

```json
{"v": 1, "type": "command", "id": "<zufällig>", "action": "tool.length_from_position", "params": {}}
```

Die Antwort trägt in `data`:

| Feld | Werte | Bedeutung |
|---|---|---|
| `length_mm` | Zahl über 0, höchstens 1000 | So lang ist das Werkzeug, das jetzt denselben Punkt berührt wie beim Merken der Bezugshöhe. |
| `reference` | Abschnitt | Die gemerkte Höhe, gegen die der Service Werkzeuglängen aus der Z-Position rechnet (ADR-0030). |
| `reference.tool` | ganze Zahl ab 0 | Damit ist sie gesetzt, 0 = mit der leeren Spindel. |
| `reference.set_at` | Text |  |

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

Eine Kante in der genannten Richtung suchen (ADR-0031), so wie jeder Antastablauf: schnell suchen, abheben, langsam suchen, abheben. Die Regler für Vorschub und Eilgang wirken dabei nicht.

Angenommen heißt: Er fährt.

Sucht eine Kante. Der Taster steht daneben, die Kugel tiefer als die Oberkante.

| Parameter | Werte | Pflicht | Bedeutung |
|---|---|---|---|
| `axis` | `"x"`, `"y"` | ja |  |
| `direction` | `"plus"`, `"minus"` | ja | In diese Richtung sucht der Taster, also zum Teil hin. |

```json
{"v": 1, "type": "command", "id": "<zufällig>", "action": "probe.edge", "params": {"axis": "x", "direction": "plus"}}
```

## `probe.surface`

Eine Oberfläche suchen, senkrecht nach unten. Hat der Taster in der Werkzeugtabelle keine Länge, lehnt er mit `not_available` ab.

Angenommen heißt: Er fährt.

```json
{"v": 1, "type": "command", "id": "<zufällig>", "action": "probe.surface", "params": {}}
```

## `probe.corner_outside`

Zuerst die Kante in X suchen, dann um die Ecke herum und die Kante in Y suchen. Reicht der Platz für den Bogen nicht, lehnt er mit `limit_violation` ab.

Angenommen heißt: Er fährt.

Sucht eine Außenecke: zuerst die Kante in X, dann um die Ecke herum die in Y. Der Taster steht neben der Kante in X.

| Parameter | Werte | Pflicht | Bedeutung |
|---|---|---|---|
| `x_direction` | `"plus"`, `"minus"` | ja | In diese Richtung sucht der Taster, also zum Teil hin. |
| `y_direction` | `"plus"`, `"minus"` | ja | In diese Richtung sucht der Taster, also zum Teil hin. |
| `distance_mm` | Zahl von 2 bis 100 | ja | So weit steht der Taster höchstens von der Ecke weg, in Y gemessen. So weit neben ihr berührt er danach auch die zweite Kante. |

```json
{"v": 1, "type": "command", "id": "<zufällig>", "action": "probe.corner_outside", "params": {"x_direction": "plus", "y_direction": "plus", "distance_mm": 10}}
```

## `probe.corner_inside`

Von innen zuerst die Kante in X suchen, dann die in Y.

Angenommen heißt: Er fährt.

Sucht eine Innenecke: zuerst die Wand in X, dann die in Y. Der Taster steht in der Ecke.

| Parameter | Werte | Pflicht | Bedeutung |
|---|---|---|---|
| `x_direction` | `"plus"`, `"minus"` | ja | In diese Richtung sucht der Taster, also zum Teil hin. |
| `y_direction` | `"plus"`, `"minus"` | ja | In diese Richtung sucht der Taster, also zum Teil hin. |

```json
{"v": 1, "type": "command", "id": "<zufällig>", "action": "probe.corner_inside", "params": {"x_direction": "plus", "y_direction": "plus"}}
```

## `probe.bore`

In einer Bohrung oder Tasche nach rechts, links, hinten und vorn suchen. Danach steht der Taster in ihrer Mitte.

Angenommen heißt: Er fährt.

```json
{"v": 1, "type": "command", "id": "<zufällig>", "action": "probe.bore", "params": {}}
```

## `probe.tool_length`

Z ganz nach oben, bis kurz vor den Messtaster, im Suchgang darüber, ihn nach unten suchen und wieder ganz nach oben. Gesucht wird nur bis 5 mm über seine Bezugshöhe. Ist er nicht eingerichtet, ist das Werkzeug laut Tabelle zu lang, um darüberzufahren, oder ist es breiter als die Tastfläche und niemand sagt, wo es am tiefsten ist, lehnt er mit `not_available` ab.

Angenommen heißt: Er fährt.

Vermisst dieses Werkzeug am Messtaster. Z fährt zuerst ganz nach oben und dann darüber, das letzte Stück im Suchgang. Bei probe.calibrate_toolsetter muss seine Länge in der Werkzeugtabelle stimmen: Aus ihr folgt die Bezugshöhe. Hängt das Werkzeug laut Tabelle auch ganz oben noch tiefer als der Messtaster hoch ist, lehnt der Service mit not_available ab.

| Parameter | Werte | Pflicht | Bedeutung |
|---|---|---|---|
| `tool` | ganze Zahl von 1 bis 9999 | ja | Nummer des Werkzeugs in der Spindel. Sagt die Steuerung etwas anderes, lehnt der Service mit wrong_tool ab. |
| `lowest_point` | `"center"`, `"edge"` | nein | Wo die tiefste Stelle eines Werkzeugs liegt, das breiter ist als die Tastfläche. center: in der Mitte, etwa bei Bohrer, Senker und V-Nutfräser, dann steht es genau über dem Messtaster. edge: außen an den Schneiden, etwa bei einem Planfräser, der in der Mitte hohl ist. Dann steht es daneben, und eine Schneide muss in tooth_direction zeigen. Ohne diese Angabe lehnt der Service bei einem breiten Werkzeug mit not_available ab: An der falschen Stelle gemessen, käme es zu kurz heraus. Bei einem schmaleren ist sie ohne Bedeutung. |

```json
{"v": 1, "type": "command", "id": "<zufällig>", "action": "probe.tool_length", "params": {"tool": 1}}
```

## `probe.calibrate_length`

Die Länge des Tasters messen: Er sucht nach unten, über der Fläche, an der die Bezugshöhe gemerkt ist. Gibt es keine, lehnt er mit `not_available` ab.

Angenommen heißt: Er fährt.

```json
{"v": 1, "type": "command", "id": "<zufällig>", "action": "probe.calibrate_length", "params": {}}
```

## `probe.calibrate_tip`

In einem Ring von bekanntem Durchmesser messen, wie groß die Kugel wirkt.

Angenommen heißt: Er fährt.

Misst in einem Ring, wie groß die Kugel wirkt. Der Taster steht darin, ungefähr in der Mitte. Übernommen wird der Wert über die Werkzeugtabelle.

| Parameter | Werte | Pflicht | Bedeutung |
|---|---|---|---|
| `diameter_mm` | Zahl von 5 bis 200 | ja | Innendurchmesser des Rings. Er muss genau bekannt sein, der Innenring eines Kugellagers genügt. |

```json
{"v": 1, "type": "command", "id": "<zufällig>", "action": "probe.calibrate_tip", "params": {"diameter_mm": 30}}
```

## `probe.calibrate_toolsetter`

Wie `probe.tool_length`, mit einem Werkzeug von bekannter Länge. Heraus kommt die Bezugshöhe des Messtasters, und sie gilt sofort.

Angenommen heißt: Er fährt.

```json
{"v": 1, "type": "command", "id": "<zufällig>", "action": "probe.calibrate_toolsetter", "params": {"tool": 1}}
```

## `probe.apply`

Aus dem Ergebnis einen Nullpunkt machen, keine Bewegung. Mit `not_found` lehnt er ab, wenn es nicht mehr gilt, und mit `not_available`, wenn das Nullpunktsystem gedreht ist.

Angenommen heißt: Der Nullpunkt gilt.

Macht aus dem letzten Ergebnis einen Nullpunkt, gleich wo die Achsen jetzt stehen. Vorher nimmt der Service die Verschiebung dieser Achsen zurück (G52, G92).

| Parameter | Werte | Pflicht | Bedeutung |
|---|---|---|---|
| `result_id` | Text bis 64 Zeichen | ja | Kennung des Ergebnisses, das der Bediener vor sich hatte. Gilt inzwischen ein anderes oder keines, lehnt der Service mit not_found ab. |
| `wcs` | `"g54"`, `"g55"`, `"g56"`, `"g57"`, `"g58"`, `"g59"`, `"g59.1"`, `"g59.2"`, `"g59.3"` | ja | In diesem Nullpunktsystem. Gilt ein anderes, wird es dabei gewählt. |
| `position_mm` | Abschnitt | nein | Diesen Wert hat die Achse danach an der gemessenen Stelle, ohne Angabe 0. Nur für Achsen, die gemessen sind. |
| `position_mm.x, y, z` | Zahl von -10000 bis 10000 | nein |  |

```json
{"v": 1, "type": "command", "id": "<zufällig>", "action": "probe.apply", "params": {"result_id": "<aus probing.result>", "wcs": "g54", "position_mm": {"x": 0}}}
```

## `commissioning.get`

```json
{"v": 1, "type": "command", "id": "<zufällig>", "action": "commissioning.get", "params": {}}
```

Die Antwort trägt in `data`:

| Feld | Werte | Bedeutung |
|---|---|---|
| `revision` | ganze Zahl ab 0 |  |
| `machine` | Text | machine.name aus dem Profil. Zu ihr gehören die Nachweise. |
| `proofs` | Liste | Alle Punkte dieser Maschine in der Reihenfolge, in der sie an der Reihe sind. |
| `proofs[].id` | Text | Ein Punkt der Inbetriebnahme. card = die Karte aus dem Profil antwortet; cable = ihr Netzwerkkabel; estop = Not-Aus samt Draht; switch.* = Endschalter, Referenzschalter, Taster; fault.* = Störungsmeldung; wire.N = der Draht an Eingang N; drive.* = Rechnung und Datenblatt; rest.z = Z ohne Strom; direction.* = Drehrichtung; scale.* = Maßstab; stop.* = mit der Achse langsam auf diesen Endschalter oder Referenzschalter gefahren; reference.* = Referenz gefunden; spindle.* = Spindel rechts und links herum. |
| `proofs[].page` | `"card"`, `"estop"`, `"switches"`, `"drives"`, `"direction"`, `"scale"`, `"homing"`, `"spindle"`, `"probes"` | Seite der Inbetriebnahme, in dieser Reihenfolge. card = Karte; estop = Not-Aus; switches = Schalter und Störungsmeldungen; drives = Antriebe; direction = Drehrichtung; scale = Maßstab; homing = Referenzfahrt; spindle = Spindel; probes = Taster und Messtaster. Eine Seite geht erst auf, wenn alle davor fertig sind. |
| `proofs[].state` | `"open"`, `"proven"`, `"outdated"`, `"skipped"` | open = fehlt noch; proven = nachgewiesen; outdated = nachgewiesen, aber das Profil nennt inzwischen andere Werte; skipped = übergangen. |
| `proofs[].waits` | `true`, `false` | true: Mit diesem Profil ist er nicht mehr nachzuweisen. Eine Berichtigung wartet, und mit ihr hängt er von anderen Werten ab, etwa der Draht an einer Klemme, die danach eine andere Aufgabe hat. Auch eine Referenz wartet, wenn ihrer Achse so lange etwas fehlt. commissioning.begin ohne proof übergeht ihn. |
| `proofs[].can_skip` | `true`, `false` | Lässt sich mit commissioning.skip übergehen. |
| `proofs[].terminals` | Liste aus: ganze Zahl von 0 bis 31 | Eingänge, um die es geht. |
| `proofs[].side` | `"min"`, `"max"`, `null` | An diesem Ende des Wegs sitzt der Schalter laut Profil: min = dorthin fährt die Achse nach minus, max = nach plus. null, wenn es um kein Ende geht. |
| `proofs[].about` | Text oder `null` | Was dazu im Profil steht oder sich daraus ergibt, auf Deutsch, etwa die Rechnung zu einem Antrieb. |
| `proofs[].result` | Text oder `null` | Was gesehen oder gemessen wurde, auf Deutsch, oder der Grund, aus dem jemand es übergangen hat. |
| `proofs[].by` | Text bis 40 Zeichen oder `null` | null, wenn die Steuerung es selbst festgestellt hat oder es noch fehlt. |
| `proofs[].at` | Text oder `null` | ISO 8601, UTC. |
| `corrections` | Liste | Was sich bisher als falsch herausgestellt hat. Bleibt auch nach einem Neustart, bis im Profil andere Werte stehen oder jemand den Punkt neu beginnt oder verwirft. Wird die Drehrichtung einer Achse angezweifelt, fällt auch weg, was sich aus ihrer Fahrt über ihre Enden ergab. |
| `corrections[].proof` | Text | Dabei hat es sich gezeigt. commissioning.discard dazu verwirft alle Berichtigungen mit dieser Angabe. |
| `corrections[].path` | Text bis 100 Zeichen | Stelle im Profil nach profile.schema.json, etwa axes.x.drive.steps_per_mm. |
| `corrections[].value` | Zahl oder `true`, `false` oder Text |  |
| `corrections[].before` | Zahl oder `true`, `false` oder Text oder `null` | null, wenn dort bisher nichts stand. |
| `corrections[].text` | Text | Was das bedeutet, auf Deutsch. |
| `spindle` | Abschnitt | Womit die Spindel laut Profil laufen kann. |
| `spindle.lowest_rpm` | Zahl ab 0 |  |
| `spindle.highest_rpm` | Zahl über 0 |  |
| `spindle.is_fixed` | `true`, `false` | true: Die Steuerung kann sie nur ein- und ausschalten. Sie läuft sofort mit highest_rpm. |

## `commissioning.begin`

```json
{"v": 1, "type": "command", "id": "<zufällig>", "action": "commissioning.begin", "params": {"page": "switches", "by": "AB"}}
```

## `commissioning.answer`

```json
{"v": 1, "type": "command", "id": "<zufällig>", "action": "commissioning.answer", "params": {"proof": "direction.x", "answer": "as_shown"}}
```

## `commissioning.skip`

```json
{"v": 1, "type": "command", "id": "<zufällig>", "action": "commissioning.skip", "params": {"proof": "fault.x", "by": "AB", "reason": "Kein Testknopf am Antrieb"}}
```

## `commissioning.discard`

```json
{"v": 1, "type": "command", "id": "<zufällig>", "action": "commissioning.discard", "params": {"proof": "switch.x.min"}}
```

## `commissioning.end`

```json
{"v": 1, "type": "command", "id": "<zufällig>", "action": "commissioning.end", "params": {}}
```
