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
| [`control.restart`](#controlrestart) | `failed` | nein | nein | – |
| [`axis.home`](#axishome) | `idle` | nein | nein | verfällt |
| [`jog.start`](#jogstart) | `idle`, `jogging` | ja | nein | verfällt |
| [`jog.renew`](#jogrenew) | `jogging` | nein | nein | gilt weiter |
| [`jog.stop`](#jogstop) | immer, solange die Steuerung bereit ist | nein | nein | gilt weiter |
| [`jog.increment`](#jogincrement) | `idle` | ja | nein | verfällt |
| [`wcs.set_active`](#wcsset_active) | `idle` | ja | nein | verfällt |
| [`wcs.zero_axis`](#wcszero_axis) | `idle` | ja | nein | verfällt |
| [`mdi.execute`](#mdiexecute) | `idle` | ja | nein | verfällt |
| [`override.set`](#overrideset) | immer, wenn die Maschine eingeschaltet ist | nein | nein | gilt weiter |
| [`program.load`](#programload) | `estop`, `idle`, `off` | nein | nein | verfällt |
| [`program.check`](#programcheck) | `idle` | ja | ja | – |
| [`program.start`](#programstart) | `idle` | ja | ja | verfällt |
| [`program.pause`](#programpause) | `program` | nein | nein | gilt weiter |
| [`program.resume`](#programresume) | `program_paused` | nein | nein | gilt weiter |
| [`program.stop`](#programstop) | immer, solange die Steuerung bereit ist | nein | nein | verfällt |
| [`program.set_single_block`](#programset_single_block) | `idle`, `program_paused` | nein | nein | gilt weiter |
| [`tool.table.get`](#tooltableget) | immer | nein | nein | – |
| [`tool.table.update`](#tooltableupdate) | `estop`, `idle`, `off` | nein | nein | verfällt |
| [`tool_change.confirm`](#tool_changeconfirm) | `tool_change` | nein | nein | gilt weiter |
| [`probe.edge`](#probeedge) | nie, gesperrt | – | – | – |
| [`probe.corner`](#probecorner) | nie, gesperrt | – | – | – |
| [`probe.bore`](#probebore) | nie, gesperrt | – | – | – |
| [`probe.tool_length`](#probetool_length) | nie, gesperrt | – | – | – |
| [`probe.apply`](#probeapply) | nie, gesperrt | – | – | – |
| [`probe.abort`](#probeabort) | immer, solange die Steuerung bereit ist | nein | nein | – |

## `machine.enable`

Not-Aus zurücksetzen, alte Referenz verwerfen, Freigabekette schärfen, einschalten.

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

Steuerung mit demselben Profil neu starten.

Angenommen heißt: Sie startet. Danach gilt Not-Aus, nichts ist referenziert, kein Programm geladen.

```json
{"v": 1, "type": "command", "id": "<zufällig>", "action": "control.restart", "params": {}}
```

## `axis.home`

Referenzfahrt in der Reihenfolge des Profils. `on_switch` muss genau die Achsen nennen, deren Referenzschalter schon ausgelöst ist, sonst `confirmation_required`. Ohne Referenzschalter im Profil einer Karte `not_available`. Klemmt einer, löst er zu früh aus oder findet die Achse ihn nicht, bricht der Maschinenprozess ab (ADR-0025).

Angenommen heißt: Sie hat begonnen.

| Parameter | Werte | Bedeutung |
|---|---|---|
| `axis` | `"x"`, `"y"`, `"z"`, `"all"` | Eine Achse oder all für alle, in der Reihenfolge aus dem Profil. |
| `on_switch` | Liste | Achsen, die nach Augenschein des Bedieners wirklich auf ihrem ausgelösten Referenzschalter stehen (io.limits.*.home). Nennt es andere als die ausgelösten, folgt confirmation_required: Eine Achse fährt von einem ausgelösten Schalter zuerst weg, entgegen der Richtung im Profil, und ein Schalter, der trotz Achse nicht auslöst, ist defekt. Achsen, die nicht fahren, zählen nicht. |

```json
{"v": 1, "type": "command", "id": "<zufällig>", "action": "axis.home", "params": {"axis": "all"}}
```

## `jog.start`

Achse fährt, bis `jog.stop` kommt oder die Frist von 0,5 s abläuft.

Angenommen heißt: Die Achse fährt.

Beginnt einen gehaltenen Jog mit einer Frist von 0,5 s. Ohne jog.renew hält ihn der Totmann danach an.

| Parameter | Werte | Bedeutung |
|---|---|---|
| `axis` | `"x"`, `"y"`, `"z"` | Achse. |
| `direction` | `"plus"`, `"minus"` | In Maschinenkoordinaten. |
| `velocity_mm_min` | Zahl über 0 | Höchstens die Geschwindigkeit der Achse im Profil. |

```json
{"v": 1, "type": "command", "id": "<zufällig>", "action": "jog.start", "params": {"axis": "x", "direction": "plus", "velocity_mm_min": 300}}
```

## `jog.renew`

Frist verlängern, startet nie eine Bewegung.

Angenommen heißt: Der Jog läuft noch.

Verlängert die Frist eines laufenden eigenen Jogs, die Oberfläche tut das alle 0,15 s. Startet nie eine Bewegung: Ist der Jog schon beendet, folgt jog_ended.

| Parameter | Werte | Bedeutung |
|---|---|---|
| `axis` | `"x"`, `"y"`, `"z"` | Achse. |

```json
{"v": 1, "type": "command", "id": "<zufällig>", "action": "jog.renew", "params": {"axis": "x"}}
```

## `jog.stop`

Stopp-Leiter ab Stufe 1.

Angenommen heißt: Die Achse bremst, das wird überwacht.

| Parameter | Werte | Bedeutung |
|---|---|---|
| `axis` | `"x"`, `"y"`, `"z"` | Achse. |

```json
{"v": 1, "type": "command", "id": "<zufällig>", "action": "jog.stop", "params": {"axis": "x"}}
```

## `jog.increment`

Ein Schritt. Ob er ganz gefahren wurde, wird geprüft.

Angenommen heißt: Er hat begonnen.

| Parameter | Werte | Bedeutung |
|---|---|---|
| `axis` | `"x"`, `"y"`, `"z"` | Achse. |
| `direction` | `"plus"`, `"minus"` | In Maschinenkoordinaten. |
| `distance_mm` | Zahl über 0 | Weg in mm. Das Ziel muss im Verfahrweg liegen. |
| `velocity_mm_min` | Zahl über 0 | Höchstens die Geschwindigkeit der Achse im Profil. |

```json
{"v": 1, "type": "command", "id": "<zufällig>", "action": "jog.increment", "params": {"axis": "z", "direction": "minus", "distance_mm": 0.1, "velocity_mm_min": 60}}
```

## `wcs.set_active`

Dasselbe mit einer Zeile, die sich nicht bewegt.

Angenommen heißt: Der Nullpunkt gilt.

| Parameter | Werte | Bedeutung |
|---|---|---|
| `wcs` | `"g54"`, `"g55"`, `"g56"`, `"g57"`, `"g58"`, `"g59"`, `"g59.1"`, `"g59.2"`, `"g59.3"` | Koordinatensystem für das Werkstück. |

```json
{"v": 1, "type": "command", "id": "<zufällig>", "action": "wcs.set_active", "params": {"wcs": "g54"}}
```

## `wcs.zero_axis`

Dasselbe mit einer Zeile, die sich nicht bewegt.

Angenommen heißt: Der Nullpunkt gilt.

| Parameter | Werte | Bedeutung |
|---|---|---|
| `axis` | `"x"`, `"y"`, `"z"` | Achse. |

```json
{"v": 1, "type": "command", "id": "<zufällig>", "action": "wcs.zero_axis", "params": {"axis": "x"}}
```

## `mdi.execute`

Eine G-Code-Zeile in der Betriebsart MDI, danach zurück auf Manuell. Zu lange Zeilen, `M99` und Zeilen, die Dateien schreiben oder Befehle des Rechners ausführen, lehnt er mit `invalid_params` ab.

Angenommen heißt: LinuxCNC hat die Zeile angenommen.

| Parameter | Werte | Bedeutung |
|---|---|---|
| `line` | Text bis 254 Zeichen | Eine Zeile G-Code. Sie darf höchstens 254 Byte lang sein, Umlaute zählen doppelt. |

```json
{"v": 1, "type": "command", "id": "<zufällig>", "action": "mdi.execute", "params": {"line": "G0 X10 Y20"}}
```

## `override.set`

| Parameter | Werte | Bedeutung |
|---|---|---|
| `target` | `"feed"`, `"rapid"`, `"spindle"` | feed = Vorschub; rapid = Eilgang; spindle = Spindeldrehzahl. |
| `value` | Zahl von 0 bis 200 | In Prozent. Beim Eilgang höchstens 100. |

```json
{"v": 1, "type": "command", "id": "<zufällig>", "action": "override.set", "params": {"target": "feed", "value": 80}}
```

## `program.load`

Laufkopie anlegen und öffnen, keine Bewegung.

Angenommen heißt: LinuxCNC hat die Laufkopie.

| Parameter | Werte | Bedeutung |
|---|---|---|
| `name` | Text | Sicherer Dateiname eines gespeicherten Programms ohne Pfadbestandteile. |

```json
{"v": 1, "type": "command", "id": "<zufällig>", "action": "program.load", "params": {"name": "nut.ngc"}}
```

## `program.check`

Laufkopie vom jetzigen Stand aus prüfen, keine Bewegung.

Angenommen heißt: Das Ergebnis steht in `data`, auch wenn es den Start sperrt.

```json
{"v": 1, "type": "command", "id": "<zufällig>", "action": "program.check", "params": {}}
```

## `program.start`

Grundzustand herstellen, Nullpunkt und Werkzeuglängen mit der Prüfung vergleichen, dann das Programm von vorn, im Einzelsatz zuerst angehalten.

Angenommen heißt: Es läuft.

Startet nur, was program.check zuletzt geprüft hat (ADR-0026). Laufart und Bestätigungen stehen in jedem Start ausdrücklich, nie still aus einer UI-Voreinstellung.

| Parameter | Werte | Bedeutung |
|---|---|---|
| `check_id` | Text bis 64 Zeichen | Kennung aus program_check. Sie verfällt, sobald sich Lage, Nullpunkt, Werkzeug oder Programm ändern können. |
| `mode` | `"normal"`, `"z_locked"` | z_locked = Probelauf mit festgehaltener Z-Achse, bis LP-12 immer not_available. |
| `confirmed` | Liste | Befunde, die der Bediener bestätigt hat. Fehlt einer, folgt confirmation_required. |

```json
{"v": 1, "type": "command", "id": "<zufällig>", "action": "program.start", "params": {"check_id": "<aus program.check>", "mode": "normal", "confirmed": []}}
```

## `program.pause`

Anhalten und Weiter, im Einzelsatz ein Satz.

Angenommen heißt: LinuxCNC hat das Kommando.

```json
{"v": 1, "type": "command", "id": "<zufällig>", "action": "program.pause", "params": {}}
```

## `program.resume`

Anhalten und Weiter, im Einzelsatz ein Satz.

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

| Parameter | Werte | Bedeutung |
|---|---|---|
| `enabled` | `true`, `false` | true hält nach jedem Satz an. |

```json
{"v": 1, "type": "command", "id": "<zufällig>", "action": "program.set_single_block", "params": {"enabled": true}}
```

## `tool.table.get`

```json
{"v": 1, "type": "command", "id": "<zufällig>", "action": "tool.table.get", "params": {}}
```

## `tool.table.update`

Tabelle speichern und in LinuxCNC laden. Ein Stopp hält das nicht mehr auf, sobald es begonnen hat.

Angenommen heißt: LinuxCNC rechnet mit ihr.

Ersetzt die ganze Tabelle. Was fehlt, ist danach gelöscht.

| Parameter | Werte | Bedeutung |
|---|---|---|
| `tools` | Liste |  |
| `tools[].tool` | ganze Zahl von 1 bis 9999 | Nummer, wie im Programm hinter T. |
| `tools[].pocket` | ganze Zahl von 1 bis 9999 | Platz im Magazin. Jeder darf nur einmal vorkommen. |
| `tools[].type` | `"end_mill"`, `"drill"`, `"face_mill"`, `"other"` | Geschlossener Satz von Werkzeugarten; die UI übersetzt diese Werte gemäß Glossar. |
| `tools[].length_mm` | Zahl von -1000 bis 1000 | Länge in mm. Ihr Bezugspunkt muss für alle Werkzeuge derselbe sein. |
| `tools[].diameter_mm` | Zahl über 0, höchstens 500 | Durchmesser in mm. |
| `tools[].comment` | Text bis 120 Zeichen | Freier Text. |

```json
{"v": 1, "type": "command", "id": "<zufällig>", "action": "tool.table.update", "params": {"tools": [{"tool": 1, "pocket": 1, "type": "end_mill", "length_mm": 45.2, "diameter_mm": 6.0, "comment": "Schaftfräser"}]}}
```

## `tool_change.confirm`

Werkzeugwechsel bestätigen, nur mit der Kennung der offenen Anforderung und der verlangten Nummer (ADR-0027).

Angenommen heißt: LinuxCNC setzt fort.

Das verlangte Werkzeug ist eingesetzt, Spindel und Achsen dürfen wieder anlaufen (ADR-0027).

| Parameter | Werte | Bedeutung |
|---|---|---|
| `event_id` | Text bis 64 Zeichen | Aus dem Eintrag in pending. Eine verspätete Bestätigung gilt nie für den nächsten Wechsel. |
| `tool` | ganze Zahl von 0 bis 9999 | Nummer des eingesetzten Werkzeugs, 0 = die Spindel ist leer. Eine andere als die verlangte wird mit wrong_tool abgelehnt. |

```json
{"v": 1, "type": "command", "id": "<zufällig>", "action": "tool_change.confirm", "params": {"event_id": "<aus pending>", "tool": 1}}
```

## `probe.edge`

**Gesperrt.** Der Service lehnt es immer mit `not_available` ab.

| Parameter | Werte | Bedeutung |
|---|---|---|
| `axis` | `"x"`, `"y"`, `"z"` | Achse. |
| `direction` | `"plus"`, `"minus"` | In diese Richtung sucht der Taster. |
| `wcs` | `"g54"`, `"g55"`, `"g56"`, `"g57"`, `"g58"`, `"g59"`, `"g59.1"`, `"g59.2"`, `"g59.3"` | Koordinatensystem für das Werkstück. |

```json
{"v": 1, "type": "command", "id": "<zufällig>", "action": "probe.edge", "params": {"axis": "x", "direction": "plus", "wcs": "g54"}}
```

## `probe.corner`

**Gesperrt.** Der Service lehnt es immer mit `not_available` ab.

| Parameter | Werte | Bedeutung |
|---|---|---|
| `x_direction` | `"plus"`, `"minus"` |  |
| `y_direction` | `"plus"`, `"minus"` |  |
| `wcs` | `"g54"`, `"g55"`, `"g56"`, `"g57"`, `"g58"`, `"g59"`, `"g59.1"`, `"g59.2"`, `"g59.3"` | Koordinatensystem für das Werkstück. |

```json
{"v": 1, "type": "command", "id": "<zufällig>", "action": "probe.corner", "params": {"x_direction": "plus", "y_direction": "plus", "wcs": "g54"}}
```

## `probe.bore`

**Gesperrt.** Der Service lehnt es immer mit `not_available` ab.

| Parameter | Werte | Bedeutung |
|---|---|---|
| `wcs` | `"g54"`, `"g55"`, `"g56"`, `"g57"`, `"g58"`, `"g59"`, `"g59.1"`, `"g59.2"`, `"g59.3"` | Koordinatensystem für das Werkstück. |

```json
{"v": 1, "type": "command", "id": "<zufällig>", "action": "probe.bore", "params": {"wcs": "g54"}}
```

## `probe.tool_length`

**Gesperrt.** Der Service lehnt es immer mit `not_available` ab.

| Parameter | Werte | Bedeutung |
|---|---|---|
| `tool` | ganze Zahl von 1 bis 9999 |  |

```json
{"v": 1, "type": "command", "id": "<zufällig>", "action": "probe.tool_length", "params": {"tool": 1}}
```

## `probe.apply`

**Gesperrt.** Der Service lehnt es immer mit `not_available` ab.

| Parameter | Werte | Bedeutung |
|---|---|---|
| `result_id` | Text bis 64 Zeichen |  |

```json
{"v": 1, "type": "command", "id": "<zufällig>", "action": "probe.apply", "params": {"result_id": "<aus probe_result>"}}
```

## `probe.abort`

Stopp-Leiter ab Stufe 2. Danach rechnet LinuxCNC wieder mit dem angezeigten Nullpunkt (ADR-0025).

Angenommen heißt: Alle Achsen stehen, nichts steht mehr aus.

```json
{"v": 1, "type": "command", "id": "<zufällig>", "action": "probe.abort", "params": {}}
```
