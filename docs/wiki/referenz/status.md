# Statusfelder

<!-- Erzeugt von tools/build_wiki.py aus docs/api/status.schema.json. Nicht von Hand ändern. -->

*Erzeugt aus `docs/api/status.schema.json`. [Zur Startseite des Wikis](../README.md)*

Der Service schickt nach der Anmeldung zuerst alle Felder (`full: true`), danach nur
noch, was sich geändert hat. Felder, die gerade nicht lesbar sind, fehlen und stehen in
`invalid`. Die Regeln dazu stehen unter
[Schnittstelle](../schnittstelle.md#den-status-lesen).

## `invalid`

Namen der Felder, die sich gerade nicht lesen lassen. Sie fehlen in data, und ihr früherer Wert gilt nicht mehr. Alle anderen Felder stimmen.

Werte: Liste aus: Text

## `activity`

Was die Maschine gerade tut (ADR-0025), genau ein belegter Wert. starting = die Steuerung startet; failed = sie ist ausgefallen; estop = Not-Aus; off = ausgeschaltet; tool_change = LinuxCNC wartet auf ein Werkzeug; homing = Referenzfahrt; probing = ein Antastablauf läuft (ADR-0031); jogging = gehaltener Jog, bis die Achse steht; setup = Einrichtbetrieb: einzelne Schritte auch ohne Referenz, sonst nichts (ADR-0041); program_paused = Programm angehalten, alle Achsen stehen, nichts bewegt sich von selbst; program = Programm läuft; moving = eine andere Bewegung oder ein Ablauf ist noch nicht fertig; idle = bereit für die nächste Aufgabe.

Werte: `"starting"`, `"failed"`, `"estop"`, `"off"`, `"tool_change"`, `"homing"`, `"probing"`, `"jogging"`, `"setup"`, `"program_paused"`, `"program"`, `"moving"`, `"idle"`

## `machine_state`

estop = Not-Aus aktiv (nur gespiegelt); off = Antriebe aus; on = betriebsbereit.

Werte: `"estop"`, `"off"`, `"on"`

## `mode`

Betriebsart von LinuxCNC. manual = Hand; auto = Programm; mdi = einzelne Zeile. Was die Maschine tut, sagt activity.

Werte: `"manual"`, `"auto"`, `"mdi"`

## `homed`

Gilt nur, solange die Maschine eingeschaltet ist. Ausgeschaltet ist keine Achse referenziert (ADR-0025).

| Feld | Werte | Bedeutung |
|---|---|---|
| `homed.x, y, z` | `true`, `false` | true, sobald die Achse referenziert ist. |

## `position`

Istwerte der Achsen in mm.

| Feld | Werte | Bedeutung |
|---|---|---|
| `position.machine` | Abschnitt | In Maschinenkoordinaten. |
| `position.machine.x, y, z` | Zahl | Wert der Achse in mm. |
| `position.work` | Abschnitt | Im geltenden Koordinatensystem, mit Längenkorrektur. |
| `position.work.x, y, z` | Zahl | Wert der Achse in mm. |
| `position.dtg` | Abschnitt | Restweg des laufenden Satzes. |
| `position.dtg.x, y, z` | Zahl | Wert der Achse in mm. |
| `position.shifted` | `true`, `false` | true, wenn eine Verschiebung gilt (G52 oder G92). Sie ist in work eingerechnet und wirkt in allen Koordinatensystemen. |
| `position.z_doubt` | Abschnitt oder `null` | Warum work.z vielleicht nicht stimmt: Z ist im geltenden Koordinatensystem mit einem Werkzeug genullt, mit dessen Länge LinuxCNC seither um mehr als 0,5 mm anders rechnet. Länge und Nullpunkt gehören zusammen. Steckt unter dieser Nummer inzwischen ein anderes Werkzeug, stimmt work.z trotzdem. null: Es passt zusammen, niemand weiß, womit genullt ist, oder ein Programm läuft. |
| `position.z_doubt.tool` | ganze Zahl ab 1 | Mit diesem Werkzeug ist Z genullt. |
| `position.z_doubt.zeroed_length_mm` | Zahl | So lang war es dabei für LinuxCNC, 0 ohne Längenkorrektur. |
| `position.z_doubt.length_mm` | Zahl | Mit dieser Länge rechnet LinuxCNC jetzt. Ist es noch dasselbe Werkzeug, steht die Spitze um den Unterschied tiefer, als work.z sagt, wenn sie kleiner ist als zeroed_length_mm, sonst höher. |
| `position.measured` | Abschnitt oder `null` | Weg je Achse seit position.measure_from_here, entlang der Achsen der Maschine und ohne Werkzeuglänge. null, solange niemand misst, und sobald eine Achse ihre Referenz verliert. |
| `position.measured.x, y, z` | Zahl | Wert der Achse in mm. |
| `position.measured_from` | Abschnitt oder `null` | Die Stelle, ab der measured zählt, in Maschinenkoordinaten. Es gibt nur eine: Misst ein anderes Gerät neu, gilt seine. null genau dann, wenn measured null ist. |
| `position.measured_from.x, y, z` | Zahl | Wert der Achse in mm. |

## `z_lock`

Probelauf: Der Echtzeitteil hält Z gerade fest, und nichts im Programm bewegt es (ADR-0032). Kommt direkt vom Signal dieser Sperre. position und dtg nennen in Z dann, was das Programm verlangt, nicht, wo die Achse steht. Spindel und Kühlmittel sind so lange gesperrt. null: Z fährt wirklich.

| Feld | Werte | Bedeutung |
|---|---|---|
| `z_lock.machine_mm` | Zahl | Dort steht Z wirklich, in Maschinenkoordinaten. |
| `z_lock.program_tool` | ganze Zahl ab 0 | Mit diesem Werkzeug rechnet das Programm gerade, 0 = keines. Gewechselt wird im Probelauf nicht, in der Spindel bleibt tool.number. |

## `origins`

Benutzte Nullpunktsysteme mit ihrer Null, und eine Prüfsumme des Verlaufs.

| Feld | Werte | Bedeutung |
|---|---|---|
| `origins.history_checksum` | Text oder `null` | SHA-256 des Verlaufs. Ändert sie sich, ist er neu zu holen (wcs.history.get), auch nach einem Profilwechsel; null, solange es keinen gibt. |
| `origins.systems` | Liste | Das geltende und jedes, in dem etwas anderes als 0 steht, in ihrer Reihenfolge. Sind es mehrere, muss vor dem Nullen jemand sagen, welches er meint. |
| `origins.systems[].wcs` | `"g54"`, `"g55"`, `"g56"`, `"g57"`, `"g58"`, `"g59"`, `"g59.1"`, `"g59.2"`, `"g59.3"` | Koordinatensystem für das Werkstück. |
| `origins.systems[].zero` | Abschnitt | Lage einer Stelle. Eine feste Stelle (G28, G30) hat keine Drehung. |
| `origins.systems[].zero.x, y, z` | Zahl |  |
| `origins.systems[].zero.rotation_deg` | Zahl | Drehung des Nullpunktsystems um Z. |
| `origins.systems[].program` | Text oder `null` | Dieses Programm hat hier zuletzt gefräst, soweit bekannt. |

## `active_wcs`

Koordinatensystem, das gerade gilt.

Werte: `"g54"`, `"g55"`, `"g56"`, `"g57"`, `"g58"`, `"g59"`, `"g59.1"`, `"g59.2"`, `"g59.3"`

## `tool`

Was LinuxCNC über das Werkzeug in der Spindel weiß.

| Feld | Werte | Bedeutung |
|---|---|---|
| `tool.number` | ganze Zahl ab 0 | Nummer des Werkzeugs, 0 = keines. Im Probelauf bleibt es das von vorher, siehe z_lock.program_tool. |
| `tool.length_offset_active` | `true`, `false` | true, wenn eine Längenkorrektur gilt (G43). |
| `tool.length_offset_mm` | Zahl | Wirksame Werkzeuglängenkorrektur aus LinuxCNC in mm; 0 ohne aktive Korrektur. |
| `tool.doubtful_numbers` | Liste aus: ganze Zahl ab 0 | Nach abgebrochenen Werkzeugwechseln steckt vielleicht schon eines dieser Werkzeuge statt number, 0 für keines. Endete die Steuerung, bevor jemand einen Wechsel bestätigt hat, stehen hier danach das neue und das vorige. Leer, wenn nichts dagegen spricht, dass number stimmt. |
| `tool.confirmed` | `true`, `false` | false, solange seit dem Start der Steuerung niemand gesagt hat, was steckt. LinuxCNC beginnt immer mit einer leeren Spindel. true nach einem Werkzeugwechsel, tool.set_in_spindle oder M61. |
| `tool.last_number` | ganze Zahl ab 0 oder `null` | Solange confirmed false ist: Dieses Werkzeug steckte zuletzt, 0 = keines. null, wenn es niemand weiß oder jemand es schon bestätigt hat. |

## `overrides`

Prozentwerte, 100 = programmierter Wert.

| Feld | Werte | Bedeutung |
|---|---|---|
| `overrides.feed` | Zahl von 0 bis 200 | Vorschub in Prozent. |
| `overrides.rapid` | Zahl von 0 bis 100 | Eilgang in Prozent. |
| `overrides.spindle` | Zahl von 0 bis 200 | Spindeldrehzahl in Prozent. |

## `spindle`

Spindel: was LinuxCNC verlangt und was der Umrichter misst.

| Feld | Werte | Bedeutung |
|---|---|---|
| `spindle.direction` | `"stopped"`, `"cw"`, `"ccw"` | Was LinuxCNC verlangt. stopped heißt ausgeschaltet, die Spindel kann noch auslaufen, siehe at_rest. Im Probelauf immer stopped: Der Echtzeitteil hält sie zurück, auch wenn das Programm sie einschaltet. |
| `spindle.at_rest` | `true`, `false` oder `null` | Ob die Spindel steht: true unter 5 U/min gemessener Drehzahl, null ohne aktuellen Messwert. Eine Messung von vor dem letzten Ein- oder Ausschalten zählt nicht. Ist die Spindel eingeschaltet, zählt sie nur, solange der Umrichter antwortet. Nur Anzeige, kein Sicherheitskanal. |
| `spindle.rpm_set` | Zahl ab 0 | Verlangte Drehzahl in U/min. |
| `spindle.rpm_actual` | Zahl oder `null` | Gemessene Ist-Drehzahl der Spindel in U/min; null ohne bisherige Telemetrie. |
| `spindle.current_a` | Zahl oder `null` | Gemessener Motorstrom in A; null ohne bisherige Telemetrie. |
| `spindle.temp_c` | Zahl oder `null` | Gemessene Umrichtertemperatur in °C; null ohne bisherige Telemetrie. |
| `spindle.drive_fault` | Abschnitt | Umrichterfehler aus der profildefinierten Registerkarte. Kein Sicherheitskanal. |
| `spindle.drive_fault.code` | ganze Zahl ab 0 oder `null` | Fehlernummer aus dem Umrichter, 0 ohne Störung; null, solange keine gelesen ist. |
| `spindle.drive_fault.text` | Text oder `null` | Text aus dem Profil zu dieser Nummer, auch zu 0; null, solange keine gelesen ist. |
| `spindle.stale` | `true`, `false` | true nach der profildefinierten Zahl aufeinanderfolgender fehlgeschlagener Modbus-Abfragen; Werte sind dann nur der letzte bekannte Stand. |

## `program`

Das geladene Programm.

| Feld | Werte | Bedeutung |
|---|---|---|
| `program.state` | `"none"`, `"loaded"`, `"active"`, `"finished"`, `"aborted"`, `"failed"` | Was aus dem geladenen Programm geworden ist. active = gestartet, auch in einer Pause; finished = regulär zu Ende; aborted = vom Bediener abgebrochen; failed = durch eine Störung beendet. Ob es gerade fährt oder steht, sagt activity. |
| `program.mode` | `"normal"`, `"z_locked"`, `"safe_approach"` oder `null` | Laufart des jetzigen oder letzten Laufs. Mit z_locked war es ein Probelauf, und finished heißt dann nicht, dass das Teil fertig ist. null, solange das geladene Programm noch nicht gelaufen ist. |
| `program.name` | Text oder `null` | Dateiname, null ohne Programm. |
| `program.line` | ganze Zahl ab 1 oder `null` | Zeile, die gerade ausgeführt wird, nach dem Ende die letzte. |
| `program.total_lines` | ganze Zahl ab 1 oder `null` | Zahl der Zeilen. |
| `program.progress` | Zahl von 0 bis 1 oder `null` | Anteil der geschätzten Laufzeit, der schon gefahren ist. Geht im Lauf nie zurück; null ohne Lauf, ohne Vorschau und wenn die Maschine die Bahn der Vorschau verlassen hat. |
| `program.path_index` | ganze Zahl ab 0 oder `null` | Pfad der Vorschau, den die Maschine gerade fährt, gezählt ab 0 in paths, nach einem vollständigen Lauf die Zahl aller Pfade; null, wenn unbekannt. Gilt für die Vorschau mit der Nummer preview_revision. |
| `program.single_block` | `true`, `false` | true, wenn nach jedem Satz angehalten wird. |
| `program.remaining_seconds` | Zahl ab 0 oder `null` | Service-seitige, gerundete Restzeitschätzung in Sekunden; null ohne belastbare Schätzung. |
| `program.remaining_paused` | `true`, `false` | Kennzeichnet eine wegen Pause oder Einzelsatz angehaltene Restzeitschätzung. |
| `program.checksum` | Text oder `null` | SHA-256 der Laufkopie, also der Fassung, die LinuxCNC geöffnet hat; null ohne Programm. |
| `program.loaded_at` | Text oder `null` | Zeitpunkt, zu dem die Laufkopie entstand; null ohne Programm. |
| `program.source` | `"unchanged"`, `"changed"`, `"deleted"`, `null` | Was seitdem aus der gespeicherten Datei geworden ist. changed und deleted betreffen das geladene Programm nicht; null ohne Programm. |

## `preview_revision`

Nummer der Vorschau, die zum geladenen Programm gehört. Ändert sie sich, lädt die UI /loaded-program/preview neu.

Werte: ganze Zahl ab 0

## `active_gcodes`

G-Codes, die gerade gelten.

Werte: Liste aus: Text

## `active_mcodes`

M-Codes, die gerade gelten.

Werte: Liste aus: Text

## `feed_rate_set`

Vorschub, mit dem LinuxCNC gerade rechnet, in mm/min, auch unter G20. Unter G93 ist es der, der sich aus Weg und Zeit ergibt, unter G95 sind es mm je Umdrehung. Steht F im selben Satz wie G20 oder G21, liest LinuxCNC die Zahl noch in der alten Einheit. Bei G20 steht hier dann 25,4-mal mehr, als es fährt.

Werte: Zahl ab 0

## `io`

Was an den Ein- und Ausgängen anliegt, nur zum Ansehen. false bedeutet nicht aktiv; fehlende physische Eingänge werden über warnings kenntlich gemacht. Nur eine Referenzfahrt richtet sich danach, und zwar nach limits.*.home.

| Feld | Werte | Bedeutung |
|---|---|---|
| `io.limits` | Abschnitt | End- und Referenzschalter je Achse. true = ausgelöst, null = laut Profil nicht angeschlossen. |
| `io.limits.x, y, z` | Abschnitt |  |
| `io.limits.x, y, z.min` | `true`, `false` oder `null` | Endschalter am unteren Ende. |
| `io.limits.x, y, z.max` | `true`, `false` oder `null` | Endschalter am oberen Ende. |
| `io.limits.x, y, z.home` | `true`, `false` oder `null` | Referenzschalter. |
| `io.drive_faults` | Abschnitt | Störungsmeldung des Antriebs je Achse. null = laut Profil nicht angeschlossen, im Simulator immer. |
| `io.drive_faults.x, y, z` | `true`, `false` oder `null` |  |
| `io.spindle_fault` | `true`, `false` oder `null` | Störungsmeldung der Spindel, null wie bei drive_faults. |
| `io.spindle_at_speed` | `true`, `false` oder `null` | Der Antrieb der Spindel meldet, dass sie ihre Drehzahl erreicht hat. null, wenn laut Profil nichts das meldet: Dann wartet der Vorschub die Hochlaufzeit ab. |
| `io.estop_feedback` | `true`, `false` | Die Rückmeldung der Not-Aus-Kette kommt an, Not-Aus ist also nicht gedrückt. |
| `io.spindle_enable` | `true`, `false` | true, solange die Spindel freigegeben ist. |
| `io.warnings` | Liste aus: Text | Die Warnungen zum aktiven Profil, auf Deutsch. Der Bediener hat sie beim Aktivieren bestätigt. |
| `io.terminals` | Liste oder `null` | Alle Eingangsklemmen der Karte, auch die unbenutzten, gezählt ab 0 wie in ihrem Handbuch. null im Simulator. |

## `probing`

Taster, Messtaster, laufender Ablauf und letztes Ergebnis (ADR-0031).

| Feld | Werte | Bedeutung |
|---|---|---|
| `probing.running` | `"edge"`, `"surface"`, `"corner_outside"`, `"corner_inside"`, `"bore"`, `"tool_length"`, `"calibrate_length"`, `"calibrate_tip"`, `"calibrate_toolsetter"` oder `null` | Dieser Ablauf läuft gerade. null, wenn keiner läuft. |
| `probing.directions` | Abschnitt | Dorthin sucht der laufende Ablauf, bei einer Ecke in beiden Achsen. Misst er ein breites Werkzeug an einer Schneide, zeigt sie dorthin. Leer, wenn keiner läuft oder er in alle Richtungen oder nach unten sucht. |
| `probing.directions.x` | `"plus"`, `"minus"` | In diese Richtung sucht der Taster, also zum Teil hin. |
| `probing.directions.y` | `"plus"`, `"minus"` | In diese Richtung sucht der Taster, also zum Teil hin. |
| `probing.jog_limit_mm_min` | Zahl über 0 oder `null` | Schneller joggt gerade keine Achse, was auch immer verlangt ist: Der Taster steckt oder kann stecken, oder etwas drückt auf den Messtaster. Solange einer ausgelöst ist und bis sich das Signal des Tasters gezeigt hat, sind es 120 mm/min. null: Es gibt keine eigene Grenze. |
| `probing.touching` | `"probe"`, `"toolsetter"` oder `null` | Dieser berührt etwas, und jemand muss zuerst wegfahren. Der Taster zählt, solange er ausgelöst ist und in der Spindel steckt oder stecken kann, der Messtaster, seit eine Achse gegen ihn gefahren ist, und mit dem Taster in der Spindel immer, wenn er ausgelöst ist. Ein Öffner, der ausgesteckt im Schrank liegt, zählt nicht. null: Nichts davon. |
| `probing.result` | Abschnitt oder `null` | Das letzte Ergebnis, solange es gilt. Es gibt immer nur eines. |
| `probing.result.result_id` | Text bis 64 Zeichen |  |
| `probing.result.kind` | `"edge"`, `"surface"`, `"corner_outside"`, `"corner_inside"`, `"bore"`, `"tool_length"`, `"calibrate_length"`, `"calibrate_tip"`, `"calibrate_toolsetter"` | edge: Kante in X oder Y. surface: Oberfläche in Z. corner_outside, corner_inside: Außen- und Innenecke. bore: Mitte einer Bohrung. tool_length: Werkzeuglänge am Messtaster. calibrate_length: Länge des Tasters an der Fläche, an der die Bezugshöhe gemerkt ist. calibrate_tip: wirksamer Durchmesser der Tastkugel in einem Ring. calibrate_toolsetter: Bezugshöhe des Messtasters. |
| `probing.result.measured_at` | Text |  |
| `probing.result.expires_at` | Text |  |
| `probing.result.failure` | Text oder `null` | Warum es kein Ergebnis gibt, in einem Satz für den Bediener. Dann sind alle Werte null. Die Achsen stehen noch da, wo der Ablauf endete. |
| `probing.result.spot` | Abschnitt oder `null` | Die gemessene Stelle: Dorthin käme der Nullpunkt, wenn hier 0 sein soll. Radius der Kugel und Länge des Tasters sind eingerechnet. null ohne eine Stelle am Teil. |
| `probing.result.spot.x, y, z` | Zahl |  |
| `probing.result.diameter_mm` | Zahl über 0 oder `null` | Durchmesser der Bohrung. Bei calibrate_tip der wirksame Durchmesser der Kugel. |
| `probing.result.tool` | ganze Zahl ab 1 oder `null` | Mit diesem Werkzeug ist gemessen. |
| `probing.result.length_mm` | Zahl über 0 oder `null` | Gemessene Länge dieses Werkzeugs. |
| `probing.result.shift_mm` | Zahl oder `null` | Bei calibrate_toolsetter: So viel höher liegt die neue Bezugshöhe als die bisherige. null, wenn es keine gab. |
| `probing.probe` | Abschnitt oder `null` | Der Taster. null, wenn im Profil keiner steht. |
| `probing.probe.tool` | ganze Zahl von 1 bis 9999 | Unter dieser Nummer steht er in der Werkzeugtabelle. |
| `probing.probe.tripped` | `true`, `false` oder `null` | Er ist gerade ausgelöst. null, solange es niemand weiß. |
| `probing.probe.proven` | `true`, `false` | Sein Signal ist seit dem Einschalten einmal gekommen und wieder gegangen, beim Taster auch seit dem Einsetzen. Vorher startet keine Suche: Ein nicht gestecktes Kabel sieht sonst aus wie ein freier Taster. Im Simulator immer true. |
| `probing.probe.max_search_distance_mm` | Zahl über 0 | Weiter sucht er nicht. |
| `probing.toolsetter` | Abschnitt oder `null` | Der Messtaster. null, wenn im Profil keiner steht. |
| `probing.toolsetter.tripped` | `true`, `false` oder `null` | Er ist gerade ausgelöst. null, solange es niemand weiß. |
| `probing.toolsetter.proven` | `true`, `false` | Sein Signal ist seit dem Einschalten einmal gekommen und wieder gegangen, beim Taster auch seit dem Einsetzen. Vorher startet keine Suche: Ein nicht gestecktes Kabel sieht sonst aus wie ein freier Taster. Im Simulator immer true. |
| `probing.toolsetter.plate_diameter_mm` | Zahl über 0 | So breit ist seine Tastfläche. Bei einem breiteren Werkzeug kommt es darauf an, wo seine tiefste Stelle liegt (lowest_point). |
| `probing.toolsetter.tooth_direction` | `"plus"`, `"minus"` | Wird ein breiteres Werkzeug an einer Schneide gemessen (edge), muss sie vorher in diese Richtung in X zeigen. Dann steht sie über seiner Mitte. |
| `probing.toolsetter.reference` | Abschnitt oder `null` | Womit seine Bezugshöhe gemerkt ist. null, solange er nicht eingerichtet ist. |
| `probing.toolsetter.reference.tool` | ganze Zahl ab 0 | Damit ist sie gesetzt, 0 = mit der leeren Spindel. |
| `probing.toolsetter.reference.set_at` | Text |  |

## `link`

Verbindungszustand für Diagnosezwecke, niemals eine Freigabe für Bewegung. Solange linuxcnc nicht connected ist, sind alle Maschinenwerte dieses Status Platzhalter: Die UI zeigt sie nicht an. Was der Umrichter misst, liest der Service selbst, also auch dann: spindle.at_rest, rpm_actual, current_a, temp_c, drive_fault und stale.

| Feld | Werte | Bedeutung |
|---|---|---|
| `link.service` | `"connected"`, `"disconnected"` | connected, solange der Service läuft. |
| `link.linuxcnc` | `"starting"`, `"connected"`, `"failed"` | Zustand der Steuerung (LinuxCNC samt Maschinenprozess): starting = wird gestartet; connected = Maschinenprozess meldet sich laufend; failed = beendet, nicht gestartet oder ohne Antwort. |
| `link.linuxcnc_failure` | Abschnitt oder `null` | Ursache, wenn linuxcnc failed ist, sonst null. |
| `link.linuxcnc_failure.cause` | Text | Ein deutscher Satz für den Bediener, etwa „milltask hat sich beendet.“ Steht nicht fest, welches Profil gilt, etwa weil die Datei aus --profile geändert ist, sagt er das und was zu tun ist. |
| `link.linuxcnc_failure.during` | `"start"`, `"operation"` | start = die Steuerung war noch nie bereit, über die Maschine sagt der Ausfall nichts; operation = sie lief, die Freigabekette schaltet Achsen und Spindel ab. |
| `link.linuxcnc_failure.output` | Liste aus: Text | Die letzten Zeilen, die LinuxCNC ausgegeben hat, älteste zuerst, ohne die Aufzählung aller Pins der Karte. Liegt die Zeile, an der die Konfiguration scheiterte, weiter zurück, steht sie davor. |
| `link.hostmot2` | `"sim"`, `"connected"`, `"disconnected"`, `"error"`, `"not_configured"` | Mesa-Karte, sim im Simulator. |
| `link.modbus` | `"sim"`, `"connected"`, `"disconnected"`, `"error"`, `"not_configured"` | Verbindung zum Umrichter, sim im Simulator. |

## `release`

Freigabekette im Echtzeitteil (ADR-0024). Reine Anzeige, niemals eine Freigabe für Bewegung. null bedeutet: wird nicht überwacht.

| Feld | Werte | Bedeutung |
|---|---|---|
| `release.granted` | `true`, `false` | true, solange die Kette Achsen und Spindel freigibt. Nach dem Auslösen false, bis jemand die Maschine neu einschaltet. |
| `release.heartbeat` | `true`, `false` | true, solange das Lebenszeichen des Maschinenprozesses im Echtzeitteil ankommt. |
| `release.card` | `true`, `false` oder `null` | true, solange die Mesa-Karte weder ihren Watchdog noch Paketverluste meldet. Im Simulator null. |
| `release.drives` | `true`, `false` oder `null` | true, solange weder ein Antrieb noch die Spindel eine Störung meldet. null, wenn das Profil keine Störungsmeldung nennt. |
| `release.estop_chain` | `true`, `false` | true, wenn die Not-Aus-Kette geschlossen ist, so wie LinuxCNC sie sieht. |

## `profile_activation`

Letzte Profilaktivierung seit dem Dienststart, auch wenn control.restart das erste Profil aus der berichtigten Datei genommen hat; null ohne Aktivierung.

| Feld | Werte | Bedeutung |
|---|---|---|
| `profile_activation.name` | Text | Sicherer, dateisystemunabhängiger Profilname ohne Erweiterung und Pfadbestandteile. |
| `profile_activation.state` | `"starting"`, `"ready"`, `"rolled_back"`, `"failed"` | starting = wird gestartet; ready = Profil ist aktiv; rolled_back = gescheitert, das vorherige Profil läuft wieder; failed = gescheitert, keine Steuerung aktiv. |
| `profile_activation.message` | Text oder `null` | Ursache auf Deutsch, wenn die Aktivierung nicht wie gewünscht endete, sonst null. |

## `pending`

Worauf die Maschine wartet, bis jemand bestätigt. Leer, wenn nichts offen ist.

| Feld | Werte | Bedeutung |
|---|---|---|
| `pending[].event_id` | Text bis 64 Zeichen | Kennung für tool_change.confirm. Jede Anforderung hat ihre eigene, auch beim selben Werkzeug. |
| `pending[].kind` | `"tool_change"` | Worauf gewartet wird. Bisher gibt es nur den Werkzeugwechsel. |
| `pending[].tool` | Abschnitt | Das verlangte Werkzeug mit seinen Werten aus der Tabelle. tool 0 allein heißt: Spindel leeren. |
| `pending[].tool.tool` | ganze Zahl von 1 bis 9999 oder `0` | Nummer, wie im Programm hinter T. |
| `pending[].tool.pocket` | ganze Zahl von 1 bis 9999 | Platz im Magazin. Jeder darf nur einmal vorkommen. |
| `pending[].tool.type` | `"end_mill"`, `"drill"`, `"face_mill"`, `"probe"`, `"other"` | Geschlossener Satz von Werkzeugarten; die UI übersetzt diese Werte gemäß Glossar. probe ist der Taster (ADR-0031): Sein Durchmesser ist der seiner Kugel. |
| `pending[].tool.length_mm` | Zahl von -1000 bis 1000 | Länge in mm. Ihr Bezugspunkt muss für alle Werkzeuge derselbe sein. |
| `pending[].tool.diameter_mm` | Zahl über 0, höchstens 500 | Durchmesser in mm. |
| `pending[].tool.comment` | Text bis 120 Zeichen | Freier Text. |
| `pending[].since` | Text | ISO 8601, UTC. |
| `pending[].spindle_at_rest` | `true`, `false` oder `null` | Ob die Spindel steht: true unter 5 U/min gemessener Drehzahl, null ohne aktuellen Messwert. Nur Anzeige, kein Sicherheitskanal. LinuxCNC schaltet sie aus und wartet nicht auf ihren Stillstand. |

## `length_reference`

Gemerkte Höhe, gegen die tool.length_from_position rechnet; null, solange es keine gibt.

| Feld | Werte | Bedeutung |
|---|---|---|
| `length_reference.tool` | ganze Zahl ab 0 | Damit ist sie gesetzt, 0 = mit der leeren Spindel. |
| `length_reference.set_at` | Text |  |

## `tool_table_checksum`

SHA-256 der geltenden Werkzeugtabelle. Ändert sie sich, lädt die UI die Tabelle neu, auch nach einem Profilwechsel; null ohne Tabelle.

Werte: Text oder `null`

## `axes`

Was das aktive Profil über jede Achse festlegt. Es ändert sich nur mit dem Profil. Die UI rechnet damit Geschwindigkeiten aus und sagt vor einer Referenzfahrt, was wohin fährt; ob ein Weg oder eine Geschwindigkeit erlaubt ist, prüft der Service.

| Feld | Werte | Bedeutung |
|---|---|---|
| `axes.x, y, z` | Abschnitt |  |
| `axes.x, y, z.travel_min_mm` | Zahl | In Maschinenkoordinaten. |
| `axes.x, y, z.travel_max_mm` | Zahl | In Maschinenkoordinaten. |
| `axes.x, y, z.max_velocity_mm_min` | Zahl über 0 | Höchste Geschwindigkeit der Achse in mm/min. |
| `axes.x, y, z.homing` | Abschnitt | Wie diese Achse ihre Referenz sucht. |
| `axes.x, y, z.homing.method` | `"switch"`, `"manual"` | switch = sie sucht ihren Referenzschalter. manual = der Bediener stellt sie an ihre Marke, sie bewegt sich nicht. |
| `axes.x, y, z.homing.sequence` | ganze Zahl ab 0 | Die kleinste Nummer fährt zuerst, gleiche Nummern fahren zusammen. Lücken gibt es nicht. Achsen von Hand kommen zuletzt. |
| `axes.x, y, z.homing.direction` | `"plus"`, `"minus"`, `null` | In diese Richtung sucht die Achse ihren Schalter. Ist er schon ausgelöst (io.limits.*.home), fährt sie zuerst in die andere, bis er frei wird. null bei manual. |
| `axes.x, y, z.holds_without_power` | `true`, `false` oder `null` | Nur bei Z: false = sie sinkt ohne Strom ab; true = sie bleibt stehen. null, wenn es im Profil nicht steht, und bei X und Y. |

## `setup`

Einrichtbetrieb (ADR-0041). null, wenn er aus ist.

| Feld | Werte | Bedeutung |
|---|---|---|
| `setup.moving` | `"x"`, `"y"`, `"z"` oder `null` | Diese Achse fährt gerade einen Schritt. |
| `setup.moved_mm` | Abschnitt | So weit ist jede Achse gefahren, seit er eingeschaltet ist. |
| `setup.moved_mm.x, y, z` | Zahl | Wert der Achse in mm. |

## `parking`

Wohin machine.park_and_disable fährt (ADR-0043). null, wenn im Profil keine Parkstelle steht: Dann gibt es das Kommando nicht.

| Feld | Werte | Bedeutung |
|---|---|---|
| `parking.x_mm` | Zahl oder `null` | In Maschinenkoordinaten. null: X bleibt, wo es ist. |
| `parking.y_mm` | Zahl oder `null` | Ebenso für Y. |
| `parking.z_mm` | Zahl | Höhe der leeren Spindel. |
| `parking.max_tool_mm` | Zahl ab 0 | So lang darf ein Werkzeug dabei höchstens sein. |

## `commissioning`

Statusfeld commissioning. Die Punkte selbst liefert commissioning.get.

| Feld | Werte | Bedeutung |
|---|---|---|
| `commissioning.revision` | ganze Zahl ab 0 | Steigt mit jeder Änderung an Nachweisen oder Berichtigungen. Dann lädt die UI commissioning.get neu. |
| `commissioning.pages` | Abschnitt | Stand jeder Seite. done = alles nachgewiesen oder übergangen; open = es fehlt noch etwas; absent = an dieser Maschine gibt es dazu nichts zu prüfen, im Simulator die ersten vier. |
| `commissioning.pages.card` | `"done"`, `"open"`, `"absent"` |  |
| `commissioning.pages.estop` | `"done"`, `"open"`, `"absent"` |  |
| `commissioning.pages.switches` | `"done"`, `"open"`, `"absent"` |  |
| `commissioning.pages.drives` | `"done"`, `"open"`, `"absent"` |  |
| `commissioning.pages.direction` | `"done"`, `"open"`, `"absent"` |  |
| `commissioning.pages.scale` | `"done"`, `"open"`, `"absent"` |  |
| `commissioning.pages.homing` | `"done"`, `"open"`, `"absent"` |  |
| `commissioning.pages.spindle` | `"done"`, `"open"`, `"absent"` |  |
| `commissioning.pages.probes` | `"done"`, `"open"`, `"absent"` |  |
| `commissioning.next` | `"card"`, `"estop"`, `"switches"`, `"drives"`, `"direction"`, `"scale"`, `"homing"`, `"spindle"`, `"probes"` oder `null` | Diese Seite ist dran. null, wenn alle fertig sind. |
| `commissioning.running` | Abschnitt oder `null` | null, wenn gerade niemand etwas prüft. |
| `commissioning.running.page` | `"card"`, `"estop"`, `"switches"`, `"drives"`, `"direction"`, `"scale"`, `"homing"`, `"spindle"`, `"probes"` | Seite der Inbetriebnahme, in dieser Reihenfolge. card = Karte; estop = Not-Aus; switches = Schalter und Störungsmeldungen; drives = Antriebe; direction = Drehrichtung; scale = Maßstab; homing = Referenzfahrt; spindle = Spindel; probes = Taster und Messtaster. Eine Seite geht erst auf, wenn alle davor fertig sind. |
| `commissioning.running.proof` | Text oder `null` | Der Punkt, der an der Reihe ist. null bei pull_wires, denn dann zählt jeder Draht, der noch offen ist, und bei done. |
| `commissioning.running.by` | Text bis 40 Zeichen | Wer das prüft, Name oder Kürzel. Steht danach im Protokoll. |
| `commissioning.running.step` | `"unplug"`, `"release_estop"`, `"wait"`, `"trip"`, `"already"`, `"clear"`, `"pull_wire"`, `"reconnect"`, `"pull_wires"`, `"compare"`, `"switch_on"`, `"drive"`, `"home"`, `"run"`, `"answer"`, `"measure"`, `"done"`, `"abandoned"` | Was jetzt zu tun ist. unplug = Netzwerkkabel der Karte abziehen; release_estop = den Not-Aus entriegeln, denn solange er gedrückt ist, fehlt auch den Antrieben der Strom, und auf den Seiten switches und probes zählt nichts; wait = kurz warten, bis die Antriebe danach wieder laufen; trip = auslösen, beim Not-Aus und bei Z ohne Strom den Not-Aus drücken; already = er meldet sich schon, obwohl noch niemand etwas auslösen sollte, und hint nennt mögliche Gründe; clear = loslassen, beim Not-Aus entriegeln; pull_wire = den Draht abziehen, beim Not-Aus an dessen Hilfskontakt und nicht an der Karte; reconnect = ihn wieder anklemmen; pull_wires = jeden Draht, der noch offen ist, einmal abziehen, in beliebiger Reihenfolge; compare = mit dem Datenblatt vergleichen; switch_on = Maschine einschalten; drive = Schritte im Einrichtbetrieb fahren, bei stop.* so lange, bis sich der Schalter meldet; home = Referenzfahrt dieser Achse beginnen; run = die Spindel laufen lassen; answer = sagen, was zu sehen war; measure = den Messwert eingeben; done = hier geht gerade nichts mehr, also alle Hände aus der Maschine nehmen und commissioning.end schicken; abandoned = das Gerät, das begonnen hat, ist nicht mehr verbunden, also nachsehen, ob noch jemand in die Maschine fasst, und dann von irgendeinem Gerät commissioning.end schicken. done und abandoned gibt es nur auf den Seiten card, estop, switches und probes, denn dort bleibt die Maschine bis commissioning.end gesperrt. |
| `commissioning.running.tripped` | `true`, `false` oder `null` | Meldet sich der verlangte Eingang gerade? null, wenn es hier um keinen geht. |
| `commissioning.running.other_terminal` | ganze Zahl von 0 bis 31 oder `null` | Stattdessen hat sich dieser Eingang gemeldet, und nur er. Mit commissioning.answer sagt der Bediener, ob es trotzdem der verlangte Schalter war. Melden sich mehrere, steht hier null und im Hinweis, welche. |
| `commissioning.running.moved_mm` | Zahl oder `null` | So weit ist die Achse gefahren, mit Vorzeichen: bei direction.* und stop.* nur im letzten Schritt, denn nur den hat gerade jemand gesehen; bei scale.* seit dem Beginn. null, wenn es hier um keine Fahrt geht. |
| `commissioning.running.hint` | Text oder `null` | Was dabei aufgefallen ist, auf Deutsch. Bei done: welcher Schalter sich meldet, obwohl ihn niemand mehr betätigen sollte. Mit commissioning.end wäre er danach neu zu prüfen. |
| `commissioning.required` | `true`, `false` | true an einer Karte: Ohne die Nachweise lässt sich die Maschine nicht einschalten. Im Simulator false. |
| `commissioning.unproven_axes` | Liste aus: `"x"`, `"y"`, `"z"` | Bei diesen Achsen ist noch nicht nachgewiesen, wohin sie fahren und an welchem Ende jeder ihrer Endschalter sitzt. axis.leave_limit fährt sie nur 1 mm. Im Simulator leer. |

## `access`

Rolle dieser Verbindung und der Zugang aus dem Netz (ADR-0028). Beides bestimmt der Service.

| Feld | Werte | Bedeutung |
|---|---|---|
| `access.role` | `"observer"`, `"operator"` | observer sieht Status, Meldungen und das geladene Programm; operator darf bedienen. Was davon gerade erlaubt ist, prüft weiter der Service. |
| `access.network` | Abschnitt | Der Zugang für andere Geräte im Netz. |
| `access.network.state` | `"closed"`, `"open"`, `"failed"` | closed = keine Freigabe eingerichtet; open = andere Geräte können zusehen; failed = es gibt eine Freigabe, aber sie ließ sich nicht öffnen. |
| `access.network.address` | Text oder `null` | Darunter erreichen andere Geräte die Oberfläche, wenn state open ist. |
| `access.network.cause` | Text oder `null` | Ursache auf Deutsch, wenn state failed ist. |
