# Ablehnungen, Befunde und Ereignisse

<!-- Erzeugt von tools/build_wiki.py aus docs/api/{common,program,event}.schema.json, ui/src/i18n/de.ts. Nicht von Hand ändern. -->

*Erzeugt aus `docs/api/{common,program,event}.schema.json, ui/src/i18n/de.ts`. [Zur Startseite des Wikis](../README.md)*

## Gründe einer Ablehnung

Lehnt der Service ein Kommando ab, nennt er in `reason` einen dieser Gründe. `message`
sagt es genauer, oft mit der Meldung von LinuxCNC.

| `reason` | Was die Oberfläche zeigt | Genauer |
|---|---|---|
| `estop_active` | Not-Aus ist aktiv. | erst den Not-Aus entriegeln, dann einschalten |
| `not_enabled` | Die Maschine ist nicht eingeschaltet. | erst einschalten |
| `not_homed` | Nicht alle Achsen sind referenziert. | nach jedem Einschalten ist zuerst eine Referenzfahrt nötig |
| `wrong_mode` | Das Kommando ist im aktuellen Modus nicht zulässig. | control.restart geht nur nach einem Ausfall, eine Profilaktivierung und axis.leave_limit nur bei ausgeschalteter Maschine |
| `busy` | Die Maschine ist beschäftigt. | die Maschine tut gerade etwas anderes, im Einrichtbetrieb fährt schon ein anderes Gerät, oder auf dieser Verbindung sind zu viele Kommandos offen |
| `limit_violation` | Die angeforderte Bewegung überschreitet eine Maschinenbegrenzung. | Geschwindigkeit oder Ziel liegen außerhalb der Grenzen aus dem Profil, oder die Achse führe weiter auf ihren Endschalter |
| `program_not_loaded` | Es ist kein Programm geladen. | erst ein Programm laden |
| `wrong_program_state` | Das Programm ist nicht im erforderlichen Zustand. | es läuft, pausiert oder wartet gerade nichts, wozu das Kommando passt |
| `jog_ended` | Der Jog ist schon beendet. Zum Weiterfahren neu drücken. | der Jog ist schon beendet, zum Weiterfahren neu drücken |
| `not_executed` | LinuxCNC hat das Kommando nicht ausgeführt. | LinuxCNC hat das Kommando nicht ausgeführt, Stopp hat es beendet, oder die Anzeige davor war zu alt, message nennt den Grund |
| `check_outdated` | Seit der Startprüfung hat sich etwas geändert. Bitte neu prüfen. | seit der Startprüfung hat sich etwas geändert, neu prüfen |
| `start_blocked` | Die Startprüfung hat den Start gesperrt. | ein Befund der Startprüfung sperrt den Start |
| `confirmation_required` | Ein Befund der Startprüfung ist noch nicht bestätigt. | ein Befund der Startprüfung ist nicht bestätigt, oder vor einer Referenzfahrt passt on_switch nicht zu den ausgelösten Referenzschaltern, at_mark nennt eine Achse ohne Referenzschalter nicht, untouched einen ausgelösten Taster nicht, oder eine Warnung zum Profil ist nicht bestätigt, message nennt es |
| `forbidden` | Diese Verbindung darf nicht bedienen. | diese Verbindung darf nur zusehen, ist nicht angemeldet, oder die Anfrage kommt von einer fremden Seite |
| `invalid_params` | Die Kommando-Parameter sind ungültig. | ein Parameter fehlt oder hat einen unzulässigen Wert |
| `not_found` | Das Kommando ist nicht verfügbar. | das Kommando, das Programm, das Profil oder diese Anforderung gibt es nicht |
| `wrong_tool` | LinuxCNC wartet auf ein anderes Werkzeug. | LinuxCNC wartet auf ein anderes Werkzeug, für die Bezugshöhe steckt ein anderes als genannt, oder mit dem in der Spindel geht es nicht, message nennt es |
| `table_outdated` | Die Werkzeugtabelle hat sich inzwischen geändert. Bitte noch einmal ansehen und dann ändern. | die Werkzeugtabelle hat sich geändert, seit der Bediener sie vor sich hatte, neu laden und noch einmal ändern |
| `text_outdated` | Dort steht inzwischen ein anderer Text. Bitte ansehen und dann entscheiden. | unter diesem Namen steht ein anderer Text als der, den die Anfrage ersetzen oder löschen will (ADR-0044), ansehen und dann entscheiden |
| `not_available` | Diese Funktion ist in dieser Version gesperrt. | die Funktion ist gesperrt, das Profil sieht sie nicht vor, in der Inbetriebnahme fehlt davor noch ein Nachweis, der Taster berührt gerade etwas, oder in MDI könnte sie niemand vorher prüfen, message nennt den Grund |
| `control_starting` | Die Steuerung startet noch. | die Steuerung startet noch |
| `control_failed` | Die Steuerung ist ausgefallen, das Kommando hat die Maschine nicht erreicht. Bewegt sich noch etwas, Not-Aus drücken. | die Steuerung ist ausgefallen, link.linuxcnc_failure nennt die Ursache |
| `profile_invalid` | Das Profil ist nicht gültig. | das Profil ist nicht vollständig und gültig |
| `internal_error` | Das Kommando konnte nicht ausgeführt werden. | unerwarteter Fehler im Service, Einzelheiten stehen im Protokoll |

## Befunde der Startprüfung

Was zu tun ist, steht in [Programme](../programme.md#der-startdialog).

| `code` | Bedeutung |
|---|---|
| `travel_exceeded` | die Bahn verlässt den Verfahrweg |
| `tool_missing` | ein Werkzeug steht nicht in der Tabelle, im Probelauf auch das in der Spindel |
| `unsafe_code` | das Programm schreibt Dateien oder führt Befehle des Rechners aus |
| `unsupported_code` | ein Befehl, den es hier nicht gibt oder mit dem die Maschine anders fährt als die Vorschau |
| `spindle_unable` | so läuft die Spindel nicht: Laut Profil kann sie nicht links herum laufen oder keine Achse in ihrem Takt führen, das Programm schneidet mit S0, oder es rechnet die Drehzahl mit G96 aus dem Abstand zu X0 |
| `probe_in_spindle` | die Spindel dreht sich, während der Taster darin steckt oder noch stecken kann, oder das Programm fährt mit ihm im Vorschub und tastet nirgends mit ihm an, oder ein Probelauf oder „Sicher anfahren“ führe mit ihm zur Seite |
| `tool_length_zero` | LinuxCNC rechnet mit der Werkzeuglänge 0, und es kommt auf sie an |
| `tool_length_mismatch` | ein Werkzeug arbeitet mit einer Länge, die nicht seine ist oder nicht die, mit der das Programm seinen Nullpunkt gesetzt hat, oder die Längenkorrektur verschiebt es zur Seite |
| `tool_length_unused` | das Programm rechnet ohne Werkzeuglänge, obwohl das Werkzeug laut Tabelle eine hat oder laut Steuerung gar keines in der Spindel steckt |
| `tool_data_differs` | LinuxCNC rechnet bei einem benutzten Werkzeug mit anderen Maßen, als in der Werkzeugtabelle stehen |
| `tool_length_changed` | Z ist in einem Nullpunktsystem, das das Programm benutzt, mit einem Werkzeug genullt, mit dem LinuxCNC jetzt um mehr als 0,5 mm kürzer rechnet |
| `tool_table_changed` | das Programm ändert Werkzeuglängen |
| `tool_change_aborted` | der letzte Werkzeugwechsel wurde abgebrochen, und das Programm fährt mit dem Werkzeug los, das LinuxCNC noch in der Spindel vermutet, oder mit einer leeren |
| `low_start` | das Programm fährt zuerst zur Seite, in der Höhe, in der das Werkzeug gerade steht, und will danach selbst höher sein. Ist der letzte Lauf abgebrochen und war Z seither nicht ganz oben, genügt es, dass es Z nicht zuerst dorthin fährt. Ebenso, wenn es irgendwo tiefer an einer Stelle vorbeifährt, an der ein anderes Programm gefräst oder jemand genullt hat, als dort Luft war, oder am Anfang tiefer über sein eigenes Teil als später zwischen den Schnitten. Weiß der Service nicht, was auf dem Tisch steht, genügt es, dass es nicht zuerst ganz oben über sein eigenes Teil fährt. In jeder Laufart auch, wenn ein Werkzeug selbst ganz oben noch in ein bekanntes oder das eigene Teil hineinreicht und darüber fährt |
| `zero_from_position` | das Programm legt seinen Nullpunkt dorthin, wo das Werkzeug beim Start steht |
| `slanting_move` | X und Y fahren mit, obwohl der Satz keine von beiden nennt, während der Fräser noch am Teil stehen kann |
| `slanting_move_in_air` | dasselbe, aber nach den Schnitten davor über dem Werkstück |
| `wcs_changed` | das Programm arbeitet in einem anderen Nullpunktsystem, als der Bediener erwartet |
| `shift_active` | es gilt eine Verschiebung durch G52 oder G92, oder das Programm holt eine ausgesetzte zurück, und es führe damit woandershin als ohne sie |
| `shift_ignored` | es gilt eine, und das Programm fährt trotzdem ohne sie |
| `shift_changed` | seit der Bediener den Nullpunkt zuletzt gesehen hat, hat jemand in MDI eine Verschiebung eingegeben oder zurückgenommen, oder ein Programm hat selbst genullt oder am Ende eine stehen lassen |
| `origin_changed` | ein Nullpunkt, eine Drehung oder eine Stelle für G28 oder G30 liegt anders, als der Bediener sie zuletzt gesehen hat, oder das ist unklar |
| `commissioning_open` | an dieser Maschine ist noch nicht alles nachgewiesen, was ein Programm voraussetzt (ADR-0042) |
| `probing` | das Programm tastet an, die Bahn danach ist unbekannt |
| `tapping` | Gewindebohren mit G33.1, bei dem die Achse tiefer fährt als programmiert |
| `tapping_cycle` | Gewindebohren mit G74 oder G84, bei dem Spindel und Achse nichts voneinander wissen |
| `spindle_off` | das Programm fährt im Vorschub zur Seite oder nach unten, während die Spindel steht: vor dem ersten M3 oder M4, nach M5, nach einem Werkzeugwechsel oder weil M72 oder M73 sie ausgeschaltet hat |
| `spindle_speed_unset` | die Spindel läuft, ohne dass das Programm eine Drehzahl genannt hat, oder nach einem Werkzeugwechsel mit der Drehzahl oder in der Richtung des Werkzeugs davor |
| `spindle_speed_limited` | das Programm verlangt eine Drehzahl, die es laut Profil an dieser Spindel nicht gibt oder in der wohl ein Punkt die Tausender trennen sollte (S12.000 sind 12 U/min), oder es rechnet eine erst aus, und niemand erfährt, welche |
| `unset_parameter` | das Programm liest einen Wert, den es nicht selbst gesetzt hat |
| `preview_failed` | ohne Vorschau ist nichts davon geprüft |
| `corners_rounded` | das Programm schaltet die Bahntoleranz ab, LinuxCNC rundet Ecken dann beliebig weit, und die Vorschau zeigt das nicht |
| `depends_on_start` | in dieser Laufart geht es nicht: Das Programm zählt oder tastet von dort aus, wo das Werkzeug beim Start steht, und sei es erst bei einem späteren Schnitt, es steht nicht fest, wo es zum ersten Mal schneidet, oder es tastet an, und im Probelauf berührt der Taster nichts. Im Probelauf fehlt alles, was nur die Werkzeuglänge, die Höhe oder die Spindel betrifft. Danach fragt erst der echte Start |

## Ereignisse

Ein Ereignis sagt, was geschehen ist. Was gerade gilt, steht im [Status](status.md).

| `name` | Bedeutung |
|---|---|
| `message` | Meldung ohne eigene Daten |
| `program_ended` | ein Programmlauf ist zu Ende |
| `deadman_stop` | ein Jog wurde nicht erneuert und angehalten |
| `spindle_drive_fault` | der Umrichter meldet einen Fehler |
| `control_failed` | die Steuerung ist ausgefallen |
