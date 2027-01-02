# Zustandsmaschine des Machine-Service

Was die Maschine gerade tut und was wann erlaubt ist, entscheidet verbindlich der
Maschinenprozess (ADR-0025). Die Oberfläche zeigt das nur an und graut Knöpfe aus.

Die Regeln stehen in `service/src/core/state_machine.py`, die Tätigkeit berechnet
`service/src/core/machine/activity.py`. Die Tabellen in diesem Dokument sind zugleich
Prüfvorschrift: `service/tests/test_state_machine.py` vergleicht sie Zelle für Zelle mit
dem Code.

## Was tut die Maschine?

Das Statusfeld `activity` hat immer genau einen Wert. Die erste zutreffende Zeile gilt:

| `activity` | Anzeige | Beleg |
|---|---|---|
| `starting` | Steuerung startet | der Maschinenprozess ist noch nicht bereit |
| `failed` | Störung | der Maschinenprozess hat sich beendet oder antwortet nicht |
| `estop` | Not-Aus | LinuxCNC meldet Not-Aus |
| `off` | Maschine aus | LinuxCNC ist nicht eingeschaltet |
| `tool_change` | Werkzeugwechsel | HAL-Pin `iocontrol.0.tool-change` |
| `homing` | Referenzfahrt | ein Gelenk referenziert, oder der Ablauf ist noch offen |
| `probing` | Antasten | ein Antastablauf ist offen (ADR-0031) |
| `jogging` | Joggen | ein gehaltener Jog läuft oder bremst noch. Steht seine Achse, ist er zu Ende |
| `setup` | Einrichtbetrieb | jemand hat ihn eingeschaltet, und er ist noch nicht zu Ende, auch während ein Schritt fährt (ADR-0041) |
| `program_paused` | Pause | LinuxCNC meldet Pause, alle Achsen stehen, keine Bewegung steht aus, der letzte Einzelschritt ist zu Ende, seit drei Takten. Oder der Bediener hat die Fahrt zum Anfang des Programms angehalten, und alles steht |
| `program` | Programm läuft | gestartet, und das Ende ist noch nicht festgestellt |
| `moving` | Vorgang läuft | Interpreter, Ausführung, Warteschlange, Position oder Geschwindigkeit sagen „noch nicht fertig", oder ein Ablauf ist offen |
| `idle` | Bereit | nichts davon, seit drei Takten, Betriebsart Manuell |

Von allein schaltet der Maschinenprozess nach jedem Programm, jeder MDI-Zeile und jeder
Störung auf Manuell zurück, sobald alles steht. Nach einem Programm schaltet er auch
Spindel und Kühlmittel aus, falls es das nicht selbst getan hat.

Hält der Echtzeitteil Z im Probelauf fest (`z_lock` im Status), ist `activity` nie `idle`, auch
wenn sonst nichts mehr läuft. LinuxCNC vermutet die Achse so lange an einer anderen Stelle
(ADR-0032).

## Was wann erlaubt ist

„Immer" heißt: solange die Steuerung bereit ist, auch im Not-Aus. „Eingeschaltet" heißt:
in jeder Tätigkeit außer `starting`, `failed`, `estop` und `off`.

| Aktion | Erlaubt bei | referenziert | Programm geladen |
|---|---|---|---|
| `machine.disable` | immer | nein | nein |
| `program.stop` | immer | nein | nein |
| `jog.stop` | immer | nein | nein |
| `machine.enable` | immer | nein | nein |
| `machine.park_and_disable` | `idle` | ja | nein |
| `axis.home` | `idle`, `setup` | nein | nein |
| `axis.leave_limit` | `off`, `estop` | nein | nein |
| `jog.start` | `idle`, `jogging` | ja | nein |
| `jog.renew` | `jogging` | nein | nein |
| `jog.increment` | `idle` | ja | nein |
| `setup.enter` | `idle` | nein | nein |
| `setup.step` | `setup` | nein | nein |
| `setup.leave` | immer | nein | nein |
| `spindle.try` | `idle` | ja | nein |
| `wcs.set_active` | `idle` | ja | nein |
| `wcs.zero_axis` | `idle` | ja | nein |
| `wcs.take_back` | `idle` | ja | nein |
| `position.measure_from_here` | `idle` | ja | nein |
| `mdi.execute` | `idle` | ja | nein |
| `override.set` | eingeschaltet | nein | nein |
| `program.load` | `idle`, `off`, `estop` | nein | nein |
| `program.set_single_block` | `idle`, `program_paused` | nein | nein |
| `program.check` | `idle` | ja | ja |
| `program.forget_parts` | `idle` | ja | ja |
| `program.start` | `idle` | ja | ja |
| `program.pause` | `program` | nein | nein |
| `program.resume` | `program_paused` | nein | nein |
| `tool_change.confirm` | `tool_change` | nein | nein |
| `tool.table.update` | `idle`, `off`, `estop` | nein | nein |
| `tool.set_in_spindle` | `idle` | ja | nein |
| `tool.length_reference.set` | `idle` | ja | nein |
| `tool.length_from_position` | `idle` | ja | nein |
| `probe.edge` | `idle` | ja | nein |
| `probe.surface` | `idle` | ja | nein |
| `probe.corner_outside` | `idle` | ja | nein |
| `probe.corner_inside` | `idle` | ja | nein |
| `probe.bore` | `idle` | ja | nein |
| `probe.tool_length` | `idle` | ja | nein |
| `probe.calibrate_length` | `idle` | ja | nein |
| `probe.calibrate_tip` | `idle` | ja | nein |
| `probe.calibrate_toolsetter` | `idle` | ja | nein |
| `probe.apply` | `idle` | ja | nein |

`machine.enable` hat bei eingeschalteter Maschine keine Wirkung, die Oberfläche bietet es dann
nicht an. `jog.start` gilt bei `jogging` nur für weitere Achsen derselben Verbindung. Solange ein
Vorgang offen ist, etwa das Einschalten, folgt auf alles andere `busy`, ausgenommen Anhalten,
`override.set`, `jog.renew`, `setup.leave` und `tool_change.confirm`. Neben dem Start eines Programms gehen auch
`program.pause`, `program.resume` und `program.set_single_block`, denn er fährt vielleicht erst
dorthin, wo es beginnt.

Diese Fälle beantwortet der Service allein: `tool.table.get`, `wcs.history.get` und alles unter `commissioning.` immer,
`program.check` nach der Tabelle und `control.restart` nur bei `failed` (sonst `busy` oder `wrong_mode`).

### Was an einer Karte dazukommt

Ohne Nachweise geht an einer Karte weniger (ADR-0042). Der Service lehnt dann mit `not_available` ab und nennt, was fehlt:

| Aktion | verlangt in der Inbetriebnahme |
|---|---|
| `machine.enable`, `axis.leave_limit` | Seite 1 bis 3: Karte, Not-Aus, Schalter. Mit `busy` lehnt er sie ab, solange jemand auf einer Seite prüft, für die er in die Maschine fasst (1 bis 3 und 9) |
| `setup.enter` | Seite 1 bis 4, also auch die Antriebe |
| `axis.home` | Seite 1 bis 4, und von jeder Achse, die dabei ist, auch von Hand: Drehrichtung, Maßstab und jeder ihrer Schalter angefahren |
| `program.start` | nichts, aber die Startprüfung fragt mit `commissioning_open`, solange auf Seite 1 bis 8 etwas fehlt |

Im Simulator gilt davon nichts.

### Ablehnungsgründe

| Tätigkeit | Grund |
|---|---|
| `starting` | `control_starting` |
| `failed` | `control_failed` |
| `estop` | `estop_active` |
| `off` | `not_enabled` |

Bei jeder anderen Tätigkeit ist der Grund `busy`, bei `program.pause`, `program.resume`
und `tool_change.confirm` `wrong_program_state`, bei `jog.renew` `jog_ended` und bei
`axis.leave_limit` und `setup.step` `wrong_mode`.

Die Reihenfolge ist fest: zuerst die Tätigkeit, dann `not_homed`, dann
`program_not_loaded`. Danach prüft der Service Parameter, Profilgrenzen und beim Start die
Startprüfung (`invalid_params`, `limit_violation`, `check_outdated`, `start_blocked`,
`confirmation_required`), beim Bestätigen eines Werkzeugs die Kennung und die Nummer
(`not_found`, `wrong_tool`). Er benutzt dieselben Regeln mit dem letzten Status,
das letzte Wort hat der Maschinenprozess mit dem aktuellen. Führt LinuxCNC ein erlaubtes
Kommando nicht aus, heißt der Grund `not_executed`, und `message` nennt die Ursache.

Vor all dem steht eine Prüfung: War die Anzeige, vor der jemand das Kommando gab, älter als
2 s, führt der Service es nicht aus (`not_executed`, ADR-0034). Ausgenommen ist, was anhält.

## Was die Kommandos bewirken

| Aktion | Wirkung | Angenommen heißt |
|---|---|---|
| `machine.enable` | Not-Aus zurücksetzen, alte Referenz verwerfen, Freigabekette schärfen, einschalten. Meldet ein Antrieb eine Störung oder ist Z noch vom Probelauf gesperrt, lehnt er mit `not_executed` ab. Konnte sich die Freigabekette beim Start der Steuerung noch nicht beweisen, holt er das vorher nach (ADR-0029) | Die Maschine ist ein |
| `machine.disable` | Alles abbrechen, bremsen, ausschalten, auch wenn eine Achse nicht zum Stehen kommt | Die Maschine ist aus |
| `machine.park_and_disable` | Die Spindel ausschalten, Z ganz nach oben fahren, X und Y zur Parkstelle, warten, bis die Spindel sicher steht, Z langsam hinunter und erst dann ausschalten (ADR-0043). Mit `wrong_tool` lehnt er ab, wenn ein Werkzeug steckt, das dort keinen Platz hat oder dessen Länge niemand gemessen hat, oder wenn niemand weiß, was steckt. Mit `not_available`, solange ein Regler auf 0 % steht. Gelingt es nicht ganz, oder kommt ein „Stopp“, bleibt die Maschine an | Sie fährt |
| `program.stop` | Stopp-Leiter ab Stufe 2. Danach rechnet LinuxCNC wieder mit dem angezeigten Nullpunkt (ADR-0025) | Alle Achsen stehen, nichts steht mehr aus. Im Probelauf ist Z dann noch gesperrt, bis LinuxCNC sie wieder oben vermutet |
| `jog.stop` | Stopp-Leiter ab Stufe 1 | Die Achse bremst, das wird überwacht |
| `axis.home` | Referenzfahrt in der Reihenfolge des Profils. `on_switch` muss genau die Achsen nennen, deren Referenzschalter schon ausgelöst ist, sonst `confirmation_required`. Achsen ohne Referenzschalter setzt er dort, wo sie stehen, wenn `at_mark` sie nennt, sonst `confirmation_required`. Ist Taster oder Messtaster ausgelöst, und eine Achse führe zur Seite oder nach unten, bevor Z oben ist, muss `untouched` ihn nennen, sonst `confirmation_required` (ADR-0031). Hat ein anderes Gerät den Einrichtbetrieb eingeschaltet, lehnt er mit `busy` ab (ADR-0041). Klemmt ein Schalter, löst er zu früh aus oder findet die Achse ihn nicht, bricht der Maschinenprozess ab (ADR-0025) | Sie hat begonnen |
| `axis.leave_limit` | Schaltet ein wie `machine.enable`, fährt eine Achse mit 2 mm/s von ihrem ausgelösten Endschalter weg und lässt die Maschine an: 5 mm, oder 1 mm, wenn mehr als ein Endschalter ausgelöst ist, denn sie können an einem Eingang hängen. Auch nur 1 mm, solange niemand nachgewiesen hat, wohin sie fährt und an welchen Enden ihre Schalter sitzen (ADR-0042). Gelingt es nicht ganz, geht sie wieder aus. Braucht das Einschalten länger als 1 s, fährt sie gar nicht: Dann ist der Knopf längst losgelassen. Weiter auf den Schalter zu lehnt er mit `limit_violation` ab, ohne ausgelösten Schalter mit `not_available` (ADR-0029) | Sie fährt |
| `jog.start` | Achse fährt, bis `jog.stop` kommt oder die Frist von 0,5 s abläuft. In die Richtung, in der gerade etwas gegen Taster oder Messtaster drückt, lehnt er mit `not_available` ab, ebenso bei `jog.increment`. Nach oben geht es immer (ADR-0031) | Die Achse fährt |
| `jog.renew` | Frist verlängern, startet nie eine Bewegung | Der Jog läuft noch |
| `jog.increment` | Ein Schritt. Ob er ganz gefahren wurde, wird geprüft | Er hat begonnen |
| `setup.enter` | Einrichtbetrieb einschalten: LinuxCNC führt ab jetzt einzelne Gelenke, auch ohne Referenz (ADR-0041). Mit `busy` lehnt er ab, solange die Spindel eingeschaltet ist. Er endet mit jedem Anhalten, jeder Referenzfahrt, der Verbindung, von der er kam, und nach fünf Minuten ohne Schritt | Er ist eingeschaltet |
| `setup.step` | Genau eine Achse fährt 0,01, 0,1 oder 1 mm, mit höchstens 2 mm/s. Solange ein Schritt fährt, folgt auf den nächsten `busy`, ebenso, wenn ein anderes Gerät den Einrichtbetrieb eingeschaltet hat. In die Richtung, in der gerade etwas gegen den Taster drückt, lehnt er mit `not_available` ab | Die Achse fährt |
| `setup.leave` | Einrichtbetrieb beenden. Ein Schritt, der noch fährt, kommt an sein Ende | Er ist aus |
| `spindle.try` | Die Spindel läuft mit `M3` oder `M4` und der genannten Drehzahl, nach dem Hochlauf noch 5 s, und geht von selbst wieder aus (ADR-0042). Der Service lehnt mit `wrong_tool` ab, solange nicht feststeht, dass kein Werkzeug steckt, und mit `limit_violation`, was sie laut Profil nicht kann: Hängt sie nur an einem Relais, geht nur ihre eine Drehzahl | Sie ist eingeschaltet |
| `mdi.execute` | Eine G-Code-Zeile in der Betriebsart MDI, danach zurück auf Manuell. Zu lange Zeilen, `M99` und Zeilen, die Dateien schreiben oder Befehle des Rechners ausführen, lehnt er mit `invalid_params` ab, was die Spindel laut Profil nicht kann (ADR-0029), mit `not_available`. Ebenso, solange Taster oder Messtaster ausgelöst ist, jede Zeile, die eine Achse zur Seite oder nach unten bewegen kann (ADR-0031) | LinuxCNC hat die Zeile angenommen |
| `wcs.set_active` | Koordinatensystem wählen, keine Bewegung | Es gilt |
| `wcs.zero_axis` | Die Achse bekommt an ihrer jetzigen Lage im genannten Koordinatensystem den genannten Wert, meist 0. Gilt ein anderes, wählt er dieses zuerst. Keine Bewegung. Eine Verschiebung dieser Achse (`G52`, `G92`) nimmt er vorher zurück. Mit `not_executed` lehnt er ab, solange nicht sicher der Versatz des Werkzeugs gilt, das in der Spindel steckt, etwa nach einem abgebrochenen Wechsel | Der Nullpunkt gilt |
| `wcs.take_back` | An einer Stelle gelten wieder die Werte von vor einer Änderung, keine Bewegung. Welche das sind, sagt der Service aus seinem Verlauf (ADR-0030). Er lehnt mit `not_available` ab, sobald dort nicht mehr gilt, was die Änderung gesetzt hat, oder die Achsen im Profil andere sind | Sie gelten |
| `override.set` | Vorschub, Eilgang oder Spindeldrehzahl in Prozent ändern, auch mitten in der Fahrt | LinuxCNC hat den Wert |
| `program.load` | Laufkopie anlegen und öffnen, keine Bewegung | LinuxCNC hat die Laufkopie |
| `program.check` | Laufkopie von dort aus prüfen, wo sie in der genannten Laufart beginnt, keine Bewegung | Das Ergebnis steht in `data`, auch wenn es den Start sperrt |
| `program.forget_parts` | Die genannten Teile aus `other_parts` dieser Prüfung vergessen, keine Bewegung | Der Service kann nicht nachsehen, ob sie wirklich weg sind. Das Teil dieses Programms bleibt (ADR-0030) |
| `program.start` | Grundzustand herstellen, Nullpunkt und Werkzeuglängen mit der Prüfung vergleichen, je nach Laufart zum Anfang fahren, dann das Programm von vorn, im Einzelsatz zuerst angehalten. Solange Taster oder Messtaster ausgelöst ist, lehnt er mit `not_available` ab (ADR-0031) | Es läuft, oder die Fahrt zu seinem Anfang beginnt |
| `program.pause` | Das Programm hält an, die Spindel dreht weiter. Fährt die Maschine erst dorthin, wo es beginnt, hält sie dort an, und es beginnt nicht | LinuxCNC hat das Kommando |
| `program.resume` | Das Programm fährt weiter, im Einzelsatz nur einen Satz. Auf dem Weg zu seinem Anfang geht dieser weiter | LinuxCNC hat das Kommando |
| `program.set_single_block` | Einzelsatz ein- oder ausschalten, keine Bewegung | Er gilt ab dem nächsten Start oder Fortsetzen |
| `tool.table.get` | Werkzeugtabelle lesen | Sie steht in `data` |
| `tool.table.update` | Tabelle speichern und in LinuxCNC laden. Ein Stopp hält das nicht mehr auf, sobald es begonnen hat. Mit `table_outdated` lehnt der Service ab, wenn sie sich geändert hat, seit der Bediener sie vor sich hatte, und mit `confirmation_required`, wenn dabei Maße verschwänden, mit denen nur LinuxCNC rechnet. Hat das Werkzeug in der Spindel danach eine andere Länge, gilt sie sofort, außer sie ist kürzer und die Spitze stünde damit vielleicht tiefer, als Z anzeigt (ADR-0031) | LinuxCNC rechnet mit ihr |
| `tool.set_in_spindle` | LinuxCNC sagen, welches Werkzeug steckt, mit Nummer und Länge. Nichts bewegt sich. Steht die Spindel, und ist es ein anderes als bisher, gilt danach keine Drehzahl mehr. Passt seine Länge nicht zu der, mit der Z genullt ist, sagt es eine Warnung, und im Status steht `position.z_doubt` | Beides gilt |
| `position.measure_from_here` | Die jetzige Stelle merken. Danach nennt `position.measured` den Weg von dort. Ohne Referenz einer Achse ist sie vergessen | Sie ist gemerkt |
| `tool.length_reference.set` | Die jetzige Höhe merken. Dagegen rechnet der Service Werkzeuglängen (ADR-0030). Mit `wrong_tool` lehnt er ab, solange nicht feststeht, was in der Spindel steckt, oder der Bediener etwas anderes nennt | Sie ist gemerkt |
| `tool.length_from_position` | Die Länge des Werkzeugs nennen, das jetzt denselben Punkt berührt. An der Tabelle ändert das nichts. Steckt das Werkzeug, mit dem die Bezugshöhe gemerkt ist, merkt sich der Service, dass auch diese Länge zu ihr passt. Mit `not_available` lehnt er ab, solange es keine Bezugshöhe gibt, die Länge ihres Werkzeugs berichtigt ist oder die Länge keine sein kann | Die Antwort nennt sie |
| `probe.edge` | Eine Kante in der genannten Richtung suchen (ADR-0031), so wie jeder Antastablauf: schnell suchen, abheben, langsam suchen, abheben. Die Regler für Vorschub und Eilgang wirken dabei nicht | Er fährt |
| `probe.surface` | Eine Oberfläche suchen, senkrecht nach unten. Hat der Taster in der Werkzeugtabelle keine Länge, lehnt er mit `not_available` ab | Er fährt |
| `probe.corner_outside` | Zuerst die Kante in X suchen, dann um die Ecke herum und die Kante in Y suchen. Reicht der Platz für den Bogen nicht, lehnt er mit `limit_violation` ab | Er fährt |
| `probe.corner_inside` | Von innen zuerst die Kante in X suchen, dann die in Y | Er fährt |
| `probe.bore` | In einer Bohrung oder Tasche nach rechts, links, hinten und vorn suchen. Danach steht der Taster in ihrer Mitte | Er fährt |
| `probe.tool_length` | Z ganz nach oben, bis kurz vor den Messtaster, im Suchgang darüber, ihn nach unten suchen und wieder ganz nach oben. Gesucht wird nur bis 5 mm über seine Bezugshöhe. Ist er nicht eingerichtet, ist das Werkzeug laut Tabelle zu lang, um darüberzufahren, oder ist es breiter als die Tastfläche und niemand sagt, wo es am tiefsten ist, lehnt er mit `not_available` ab | Er fährt |
| `probe.calibrate_length` | Die Länge des Tasters messen: Er sucht nach unten, über der Fläche, an der die Bezugshöhe gemerkt ist. Gibt es keine, lehnt er mit `not_available` ab | Er fährt |
| `probe.calibrate_tip` | In einem Ring von bekanntem Durchmesser messen, wie groß die Kugel wirkt | Er fährt |
| `probe.calibrate_toolsetter` | Wie `probe.tool_length`, mit einem Werkzeug von bekannter Länge. Heraus kommt die Bezugshöhe des Messtasters, und sie gilt sofort | Er fährt |
| `probe.apply` | Aus dem Ergebnis einen Nullpunkt machen, keine Bewegung. Mit `not_found` lehnt er ab, wenn es nicht mehr gilt, und mit `not_available`, wenn das Nullpunktsystem gedreht ist | Der Nullpunkt gilt |
| `tool_change.confirm` | Werkzeugwechsel bestätigen, nur mit der Kennung der offenen Anforderung und der verlangten Nummer (ADR-0027) | LinuxCNC setzt fort |
| `control.restart` | Steuerung mit demselben Profil neu starten. Gab es noch keines oder steht nicht fest, welches gilt, sieht der Service auch in der Datei aus `--profile` neu nach | Sie startet. Danach gilt Not-Aus, nichts ist referenziert, kein Programm geladen |

Alle Antastabläufe lehnt er ab

- mit `wrong_tool`, solange nicht sicher das richtige Werkzeug steckt: am Teil der Taster, am Messtaster jedes andere;
- mit `busy`, solange die Spindel eingeschaltet ist oder noch ausläuft. Misst niemand ihre Drehzahl, zählt dafür nach dem Ausschalten
  die Zeit `spindle.spinup_s` aus dem Profil;
- mit `not_available`, solange der Taster ausgelöst ist, sein Signal sich seit dem Einschalten noch nicht gezeigt hat
  oder er nicht im Profil steht.

Was ein Ablauf gemessen hat, steht danach im Status unter `probing.result`, auch wenn er vorzeitig endete.

## Anhalten geht immer

`machine.disable`, `program.stop` und `jog.stop` fragen keinen Zustand ab.
Sie wirken auch, wenn er sich nicht lesen lässt, und ersetzen sofort, was gerade läuft.
Nur ohne bereite Steuerung lehnt der Service auch sie ab: Sie hätten keine Wirkung, und
der Bediener muss das erfahren. Angehalten hat dann schon die Freigabekette (ADR-0024).

Wirkt eine Stufe der Stopp-Leiter nicht, folgt von allein die nächste, und eine Meldung
sagt es. Stufen und Zeiten nennt
[ADR-0025](../adr/ADR-0025-zustandsmodell-und-kommandos-im-maschinenprozess.md).

## Startprüfung

`program.start` gilt nur mit der Kennung einer Startprüfung (ADR-0026). Sie verfällt mit
jedem Kommando, das Lage, Nullpunkt, Werkzeug oder Programm ändern kann:

| Verfällt mit | Verfällt nicht mit |
|---|---|
| `machine.enable`, `machine.disable`, `machine.park_and_disable`, `axis.home`, `axis.leave_limit`, `jog.start`, `jog.increment`, `setup.enter`, `setup.step`, `setup.leave`, `spindle.try`, `wcs.set_active`, `wcs.zero_axis`, `wcs.take_back`, `mdi.execute`, `program.load`, `program.start`, `program.stop`, `tool.table.update`, `tool.set_in_spindle`, `probe.edge`, `probe.surface`, `probe.corner_outside`, `probe.corner_inside`, `probe.bore`, `probe.tool_length`, `probe.calibrate_length`, `probe.calibrate_tip`, `probe.calibrate_toolsetter`, `probe.apply` | `jog.stop`, `jog.renew`, `override.set`, `program.set_single_block`, `program.pause`, `program.resume`, `tool_change.confirm` |

Gezählt wird im Maschinenprozess, dem einzigen, durch den jedes Kommando geht. Er
vergleicht den Zähler im selben Takt, in dem das Programm startet. Hat ein Programm mit
`G10 L1` Werkzeuglängen geändert, zählt auch das.

Eine Prüfung gilt nur für die Laufart, für die jemand sie verlangt hat. Mit einer anderen folgt
`check_outdated`.

## Laufart

`program.check` und `program.start` nennen sie in `mode` (ADR-0032):

| `mode` | Was der Maschinenprozess davor tut | Und danach |
|---|---|---|
| `normal` | nichts | nichts |
| `z_locked` (Probelauf) | fährt Z ganz nach oben, sieht nach, ob es dort steht, verlangt die Z-Sperre und wartet, bis sie hält | nennt LinuxCNC das Werkzeug, das wirklich steckt, beendet den Lauf, holt die gedachte Achse nach oben, gibt Z frei und wartet, bis es frei ist |
| `safe_approach` („Sicher anfahren“) | fährt Z ganz nach oben, dann X und Y über den ersten Schnitt, und sieht beide Male nach | nichts |

Im Probelauf bestätigt er jeden Werkzeugwechsel selbst und sagt es mit dem Ereignis `tool_change_passed`. Der Status
nennt weiter das Werkzeug, das steckt.

| Es geschieht | Dann |
|---|---|
| Z kommt nicht oben an, oder X und Y nicht über dem ersten Schnitt | Das Programm beginnt nicht, Ergebnis `failed` |
| Die Sperre hält nicht innerhalb von 0,5 s | ebenso |
| Die Sperre fällt weg, oder Z bewegt sich um mehr als 0,05 mm | Die Maschine geht aus |
| Die Sperre löst sich danach nicht innerhalb von 0,5 s | Die Maschine geht aus. `machine.enable` lehnt ab, solange sie noch hält |
| „Stopp“, auch auf dem Weg nach oben | Alles hält an, Ergebnis `aborted`. Danach wird Z frei |
| „Pause“ auf dem Weg zum Programm | Die Achsen halten an, und `activity` ist `program_paused`. Das Programm beginnt erst nach `program.resume` |
| Not-Aus oder Ausschalten | LinuxCNC übernimmt die wirkliche Lage von Z, und die Sperre löst sich von selbst |

## Referenz

Ausgeschaltet ist keine Achse referenziert. Nach jedem Einschalten ist deshalb zuerst
eine Referenzfahrt nötig, auch nach Not-Aus und nachdem die Freigabekette abgeschaltet
hat. Das hat der Betreiber so entschieden (E8 im Lösungskonzept).

## Programmende

| Ergebnis | Wann |
|---|---|
| `finished` | LinuxCNC hat das Programm bis zum Ende ausgeführt |
| `aborted` | Der Bediener hat gestoppt oder ausgeschaltet |
| `failed` | LinuxCNC meldete einen Fehler, oder die Maschine ging ungewollt aus: Not-Aus, Freigabekette, Schleppfehler, Endschalter |

Das Ereignis `program_ended` nennt Ergebnis und letzte Zeile. Fällt die ganze Steuerung
aus, kommt dazu `control_failed`. Nach einem Probelauf (`program.mode` ist `z_locked`) heißt
`finished` nicht, dass das Teil fertig ist.

## Profilgrenzen

Vor jedem Jog prüft der Service Geschwindigkeit und Verfahrweg des Profils, beim Schritt
auch das Ziel.

## Profilaktivierung

Die Aktivierung eines Profils ist kein WebSocket-Kommando, sondern startet die Steuerung
neu. Der Service prüft vor dem ersten Schritt:

| Bedingung | Ergebnis |
|---|---|
| `activity` ist nicht `estop`, `off` oder `failed` | `wrong_mode` |
| Die Steuerung startet oder wechselt gerade | `busy` |
| Das neue Profil ist ungültig | `profile_invalid` mit Pfad, erwartetem und gefundenem Wert |
| sonst | kontrollierter Neustart |

Er antwortet sofort, der Wechsel läuft im Hintergrund. Die neue Konfiguration erzeugt er,
bevor er die laufende Steuerung beendet. Scheitert der Start danach, startet er das vorher
aktive Profil erneut. Verlauf und Ergebnis stehen im Statusfeld `profile_activation`.
