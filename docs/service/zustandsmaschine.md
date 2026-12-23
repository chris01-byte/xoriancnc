# Zustandsmaschine des Machine-Service

Der Machine-Service entscheidet verbindlich, ob ein Kommando zulässig ist.
Ein Client oder eine spätere UI darf diese Entscheidung nur anzeigen, nie
ersetzen. Die Implementierung liegt in `service/src/core/state_machine.py`.

## Zustandsübergänge

| Ausgangszustand | Aktion | Folgezustand / Wirkung |
|---|---|---|
| `estop` | `machine.enable` | Fordert beim Simulator Software-Not-Aus-Reset und Einschalten an. Ein aktiver Hardware-Not-Aus bleibt maßgeblich. |
| `off` | `machine.enable` | Antriebe werden eingeschaltet. |
| beliebig | `machine.disable` | Alle Bewegungen werden abgebrochen, nach dem Bremsen, spätestens nach 0,5 s, wird ausgeschaltet. Angenommen heißt: Die Maschine ist aus. |
| `on`, `manual` oder `mdi` | `axis.home` | Service wechselt bei Leerlauf nach `manual`; anschließend Referenzfahrt gemäß Profilreihenfolge. |
| `on`, alle referenziert, `manual` oder `mdi` | `jog.start` / `jog.increment` | Service wechselt bei Leerlauf nach `manual`; anschließend kontinuierliches beziehungsweise inkrementelles Joggen. |
| beliebig | `jog.stop` | Jog der angeforderten Achse wird sicher gestoppt. |
| `on`, alle referenziert, `manual` oder `mdi` | WCS- oder MDI-Kommando | Der Service wechselt für die einzelne MDI-Zeile bei Leerlauf nach `mdi`. |
| `on`, alle referenziert, `manual` oder `mdi`, Leerlauf | `probe.edge`, `probe.corner`, `probe.bore`, `probe.tool_length` | Service führt den profilierten G38-Suchzyklus aus und bleibt bis zum Ergebnis beschäftigt. |
| beliebig | `probe.abort` | Bricht einen laufenden G38-Schritt sofort ab und hebt auf dem zuletzt verwendeten Suchvektor ab. |
| `on`, alle referenziert, `manual` oder `mdi`, Leerlauf | `probe.apply` | Übernimmt ausschließlich ein zuvor gemessenes Antastergebnis in WCS oder Werkzeugtabelle. |
| beliebig, Leerlauf | `program.load` | Öffnet ein bereits gespeichertes Programm; keine Maschinenbewegung. |
| `on`, alle referenziert, `manual` oder `mdi`, geladen | `program.start` | Service wechselt nach `auto` und startet den Programmlauf. Jeder Start enthält explizit `dry_run`; bei `true` gilt der profilierte Probelaufpfad. |
| `on`, alle referenziert, `auto`, laufend | `program.pause` | Programmlauf wird angehalten. |
| `on`, alle referenziert, `auto`, angehalten | `program.resume` | Programmlauf wird fortgesetzt. |
| `on`, alle referenziert, `auto` oder `mdi`, Werkzeugwechsel | `event.ack` | Quittiert ausschließlich die offene `tool_change_request` und setzt den M6-Ablauf fort. |
| beliebig | `program.stop` | Programmlauf wird sofort abgebrochen. |
| `on`, alle referenziert, geladen, Leerlauf | `program.set_single_block` | Einzelsatz wird für den nächsten Lauf gesetzt. |
| beliebig | `tool.table.get` | Liefert den revisionsnummerierten Werkzeugtabellen-Schnappschuss. |
| beliebig, Leerlauf | `tool.table.update` | Ersetzt die Werkzeugtabelle atomar, lädt LinuxCNC neu und macht die Vorschau frisch. |
| Steuerung ausgefallen | `control.restart` | Startet die Steuerung mit demselben Profil neu. Danach gilt `estop`, keine Achse ist referenziert und kein Programm geladen. |

Die Ablehnungsreihenfolge bei mehreren gleichzeitig verletzten Voraussetzungen
ist fest: `not_available` → `control_starting` oder `control_failed` →
`estop_active` → `not_enabled` → `busy` →
`not_homed` → `wrong_mode` → `program_not_loaded` → `wrong_program_state`.
Parameter- und Profilgrenzen werden danach geprüft und liefern `invalid_params`
beziehungsweise `limit_violation`.

## Gesperrte Funktionen

Bevor der Service den Maschinenzustand liest, lehnt er gesperrte Funktionen mit
`not_available` ab. Die Sperre hängt nie vom Zustand ab. Für diese Kommandos
gilt die Zulässigkeitsmatrix erst wieder, wenn ihre Sperre aufgehoben ist:

| Funktion | Kommandos |
|---|---|
| `dry_run` | `program.start` mit `dry_run: true` |
| `probe` | `probe.edge`, `probe.corner`, `probe.bore`, `probe.tool_length`, `probe.apply` |

`probe.abort` ist nie gesperrt. Gründe und Zeitpunkt der Aufhebung nennt
[`docs/api/README.md`](../api/README.md), Abschnitt „Gesperrte Funktionen".

## Anhalten geht immer

`machine.disable`, `program.stop`, `jog.stop` und `probe.abort` fragen den
Maschinenzustand gar nicht erst ab. Sie sind in jedem Zustand erlaubt und wirken
deshalb auch, wenn er sich nicht lesen lässt.

## Zustand der Steuerung

Vor dem Maschinenzustand prüft der Service, ob die Steuerung überhaupt bereit ist
(siehe [`steuerung.md`](steuerung.md)). Stopp und Ausschalten machen keine
Ausnahme: Sie hätten keine Wirkung, und der Bediener muss das erfahren. Auch diese
Tabelle prüft `service/tests/test_state_machine.py` Zeile für Zeile.

| Steuerung | `control.restart` | `tool.table.get` | `program.stop` | `machine.enable` |
|---|---|---|---|---|
| `starting` | `busy` | erlaubt | `control_starting` | `control_starting` |
| `connected` | `wrong_mode` | erlaubt | erlaubt | erlaubt |
| `failed` | erlaubt | erlaubt | `control_failed` | `control_failed` |

„Erlaubt" heißt hier: Danach gilt die Zulässigkeitsmatrix. Alle übrigen Kommandos
verhalten sich wie `machine.enable`.

## Zulässigkeitsmatrix

| Aktion | Not-Aus | eingeschaltet | alle referenziert | erlaubter Modus | Programmzustand | Leerlauf |
|---|---:|---:|---:|---|---|---:|
| `machine.enable` | erlaubt | nicht erforderlich | nicht erforderlich | beliebig | beliebig | nicht erforderlich |
| `machine.disable` | erlaubt | nicht erforderlich | nicht erforderlich | beliebig | beliebig | nicht erforderlich |
| `axis.home` | nein | ja | nicht erforderlich | `manual`, `mdi` | beliebig | ja |
| `jog.start` | nein | ja | ja | `manual`, `mdi` | beliebig | ja |
| `jog.stop` | erlaubt | nicht erforderlich | nicht erforderlich | beliebig | beliebig | nicht erforderlich |
| `jog.increment` | nein | ja | ja | `manual`, `mdi` | beliebig | ja |
| `wcs.set_active` | nein | ja | ja | `manual`, `mdi` | beliebig | ja |
| `wcs.zero_axis` | nein | ja | ja | `manual`, `mdi` | beliebig | ja |
| `mdi.execute` | nein | ja | ja | `manual`, `mdi` | beliebig | ja |
| `override.set` | nein | ja | nicht erforderlich | beliebig | beliebig | nicht erforderlich |
| `program.load` | erlaubt | nicht erforderlich | nicht erforderlich | beliebig | beliebig | ja |
| `program.start` | nein | ja | ja | `manual`, `mdi` | `loaded` | ja |
| `program.pause` | nein | ja | ja | `auto` | `running` | nein |
| `program.resume` | nein | ja | ja | `auto` | `paused` | nein |
| `program.stop` | erlaubt | nicht erforderlich | nicht erforderlich | beliebig | beliebig | nicht erforderlich |
| `program.set_single_block` | nein | ja | ja | `manual`, `mdi` | `loaded` | ja |
| `tool.table.get` | erlaubt | nicht erforderlich | nicht erforderlich | beliebig | beliebig | nicht erforderlich |
| `tool.table.update` | erlaubt | nicht erforderlich | nicht erforderlich | beliebig | beliebig | ja |
| `event.ack` | nein | ja | ja | `auto`, `mdi` | `tool_change` | nein |
| `probe.edge` | nein | ja | ja | `manual`, `mdi` | beliebig | ja |
| `probe.corner` | nein | ja | ja | `manual`, `mdi` | beliebig | ja |
| `probe.bore` | nein | ja | ja | `manual`, `mdi` | beliebig | ja |
| `probe.tool_length` | nein | ja | ja | `manual`, `mdi` | beliebig | ja |
| `probe.apply` | nein | ja | ja | `manual`, `mdi` | beliebig | ja |
| `probe.abort` | erlaubt | nicht erforderlich | nicht erforderlich | beliebig | beliebig | nicht erforderlich |

`override.set` ist absichtlich während eines Programmlaufs erlaubt, weil es
keine Achse direkt bewegt. `machine.disable`, `jog.stop` und `program.stop`
bleiben in jedem Zustand erlaubt, damit sie eine laufende Bewegung zuverlässig
beenden können.

Während eines `tool_change` sind die Bewegungen durch LinuxCNC angehalten.
`event.ack` ist trotzdem nur für die genau offene Ereignis-ID zulässig. Ein
`program.stop` während dieses Wartens bricht den Lauf einschließlich der
ausstehenden Wechselquittierung ab.

Für Jog gelten zusätzlich die Verfahrweg- und Geschwindigkeitsgrenzen des
geladenen Profils. `jog.increment` prüft den Zielpunkt vor dem Senden an
LinuxCNC. Kontinuierliches Joggen wird beim Verbindungsabbruch seines Owners
und nach dem konfigurierten Totmann-Timeout gestoppt.

## Profilaktivierung

Die Profilaktivierung ist bewusst **kein** WebSocket-Kommando, sondern ein
kontrollierter Lebenszyklusvorgang des Machine-Service. Das Kandidatenprofil
wird vollständig geprüft und die LinuxCNC-Laufzeit erst dann neu gestartet.
Die Prüfung passiert vor jedem Stoppen der bisherigen Laufzeit:

| Bedingung | Ergebnis |
|---|---|
| Maschine ist eingeschaltet (`machine_state: on`) | `wrong_mode` |
| Laufende oder angehaltene Bearbeitung, Werkzeugwechsel oder anderweitig beschäftigt | `busy` |
| Kandidatenprofil ist ungültig | `profile_invalid` mit Pfad, erwartetem und gefundenem Wert |
| Maschine aus und Leerlauf | kontrollierter Neustart |

Startet oder wechselt die Steuerung gerade, lehnt der Service ebenfalls mit `busy`
ab. Sonst antwortet er sofort, und der Wechsel läuft im Hintergrund. Die
Kandidatenkonfiguration erzeugt er vor dem Herunterfahren der aktiven Steuerung.
Scheitert der Start danach, startet er das zuvor aktive Profil erneut. Verlauf und
Ergebnis stehen im Statusfeld `profile_activation`. Dies ist keine Bedienfreigabe
und ersetzt weder Hardware-Not-Aus noch die Inbetriebnahmeprüfung.

Während ein kontinuierlicher Jog aktiv ist, liefert der Service für
`axis.home`, `jog.increment`, `wcs.set_active`, `wcs.zero_axis` und
`mdi.execute` zusätzlich `busy`, ebenso für alle `probe.*`-Schritte, sobald sie
nicht mehr gesperrt sind. `jog.stop`,
`machine.disable` und `probe.abort` bleiben ausdrücklich verfügbar.

## Prüffälle

Diese Tabelle ist absichtlich maschinenlesbar. Der Test
`service/tests/test_state_machine.py` prüft jede Zeile direkt gegen die
Implementierung. `estop`, `enabled`, `homed` und `busy` verwenden `yes` oder
`no`; `program` nutzt `none`, `loaded`, `running`, `paused` oder
`tool_change`; `expected`
ist entweder `accepted` oder ein Ablehnungsgrund.

| case | action | estop | enabled | homed | mode | busy | program | expected |
|---|---|---|---|---|---|---|---|---|
| enable_estop | machine.enable | yes | no | no | manual | no | none | accepted |
| enable_off | machine.enable | no | no | no | manual | no | none | accepted |
| enable_busy | machine.enable | no | yes | yes | auto | yes | running | accepted |
| disable_estop | machine.disable | yes | no | no | manual | no | none | accepted |
| disable_busy | machine.disable | no | yes | yes | auto | yes | running | accepted |
| stop_estop | jog.stop | yes | no | no | manual | no | none | accepted |
| stop_busy | jog.stop | no | yes | yes | auto | yes | running | accepted |
| home_accepted | axis.home | no | yes | no | manual | no | none | accepted |
| home_mdi | axis.home | no | yes | no | mdi | no | none | accepted |
| home_estop | axis.home | yes | no | no | manual | no | none | estop_active |
| home_disabled | axis.home | no | no | no | manual | no | none | not_enabled |
| home_busy | axis.home | no | yes | no | manual | yes | running | busy |
| home_wrong_mode | axis.home | no | yes | no | auto | no | none | wrong_mode |
| jog_start_accepted | jog.start | no | yes | yes | manual | no | none | accepted |
| jog_start_mdi | jog.start | no | yes | yes | mdi | no | none | accepted |
| jog_start_estop | jog.start | yes | no | no | manual | no | none | estop_active |
| jog_start_disabled | jog.start | no | no | no | manual | no | none | not_enabled |
| jog_start_busy | jog.start | no | yes | yes | manual | yes | running | busy |
| jog_start_unhomed | jog.start | no | yes | no | manual | no | none | not_homed |
| jog_start_wrong_mode | jog.start | no | yes | yes | auto | no | none | wrong_mode |
| jog_increment_accepted | jog.increment | no | yes | yes | manual | no | none | accepted |
| jog_increment_mdi | jog.increment | no | yes | yes | mdi | no | none | accepted |
| jog_increment_estop | jog.increment | yes | no | no | manual | no | none | estop_active |
| jog_increment_disabled | jog.increment | no | no | no | manual | no | none | not_enabled |
| jog_increment_busy | jog.increment | no | yes | yes | manual | yes | running | busy |
| jog_increment_unhomed | jog.increment | no | yes | no | manual | no | none | not_homed |
| jog_increment_wrong_mode | jog.increment | no | yes | yes | auto | no | none | wrong_mode |
| wcs_set_active_manual | wcs.set_active | no | yes | yes | manual | no | none | accepted |
| wcs_set_active_mdi | wcs.set_active | no | yes | yes | mdi | no | none | accepted |
| wcs_set_active_estop | wcs.set_active | yes | no | no | manual | no | none | estop_active |
| wcs_set_active_disabled | wcs.set_active | no | no | no | manual | no | none | not_enabled |
| wcs_set_active_busy | wcs.set_active | no | yes | yes | manual | yes | running | busy |
| wcs_set_active_unhomed | wcs.set_active | no | yes | no | manual | no | none | not_homed |
| wcs_set_active_wrong_mode | wcs.set_active | no | yes | yes | auto | no | none | wrong_mode |
| wcs_zero_axis_manual | wcs.zero_axis | no | yes | yes | manual | no | none | accepted |
| wcs_zero_axis_mdi | wcs.zero_axis | no | yes | yes | mdi | no | none | accepted |
| wcs_zero_axis_estop | wcs.zero_axis | yes | no | no | manual | no | none | estop_active |
| wcs_zero_axis_disabled | wcs.zero_axis | no | no | no | manual | no | none | not_enabled |
| wcs_zero_axis_busy | wcs.zero_axis | no | yes | yes | manual | yes | running | busy |
| wcs_zero_axis_unhomed | wcs.zero_axis | no | yes | no | manual | no | none | not_homed |
| wcs_zero_axis_wrong_mode | wcs.zero_axis | no | yes | yes | auto | no | none | wrong_mode |
| mdi_manual | mdi.execute | no | yes | yes | manual | no | none | accepted |
| mdi_mdi | mdi.execute | no | yes | yes | mdi | no | none | accepted |
| mdi_estop | mdi.execute | yes | no | no | manual | no | none | estop_active |
| mdi_disabled | mdi.execute | no | no | no | manual | no | none | not_enabled |
| mdi_busy | mdi.execute | no | yes | yes | manual | yes | running | busy |
| mdi_unhomed | mdi.execute | no | yes | no | manual | no | none | not_homed |
| mdi_wrong_mode | mdi.execute | no | yes | yes | auto | no | none | wrong_mode |
| override_manual | override.set | no | yes | no | manual | no | none | accepted |
| override_running | override.set | no | yes | no | auto | yes | running | accepted |
| override_estop | override.set | yes | no | no | manual | no | none | estop_active |
| override_disabled | override.set | no | no | no | manual | no | none | not_enabled |
| program_load_estop | program.load | yes | no | no | manual | no | none | accepted |
| program_load_busy | program.load | no | yes | yes | auto | yes | running | busy |
| program_start_loaded | program.start | no | yes | yes | manual | no | loaded | accepted |
| program_start_mdi | program.start | no | yes | yes | mdi | no | loaded | accepted |
| program_start_estop | program.start | yes | no | no | manual | no | loaded | estop_active |
| program_start_unhomed | program.start | no | yes | no | manual | no | loaded | not_homed |
| program_start_busy | program.start | no | yes | yes | manual | yes | loaded | busy |
| program_start_wrong_mode | program.start | no | yes | yes | auto | no | loaded | wrong_mode |
| program_start_no_program | program.start | no | yes | yes | manual | no | none | program_not_loaded |
| program_pause_running | program.pause | no | yes | yes | auto | yes | running | accepted |
| program_pause_loaded | program.pause | no | yes | yes | auto | no | loaded | wrong_program_state |
| program_pause_estop | program.pause | yes | no | no | auto | no | loaded | estop_active |
| program_resume_paused | program.resume | no | yes | yes | auto | yes | paused | accepted |
| program_resume_running | program.resume | no | yes | yes | auto | yes | running | wrong_program_state |
| program_resume_wrong_mode | program.resume | no | yes | yes | manual | yes | paused | wrong_mode |
| program_stop_estop | program.stop | yes | no | no | manual | no | none | accepted |
| program_stop_running | program.stop | no | yes | yes | auto | yes | running | accepted |
| program_single_block_loaded | program.set_single_block | no | yes | yes | manual | no | loaded | accepted |
| program_single_block_no_program | program.set_single_block | no | yes | yes | manual | no | none | program_not_loaded |
| program_single_block_running | program.set_single_block | no | yes | yes | auto | yes | running | busy |
| tool_table_get_estop | tool.table.get | yes | no | no | manual | no | none | accepted |
| tool_table_update_idle | tool.table.update | no | no | no | manual | no | none | accepted |
| tool_table_update_busy | tool.table.update | no | yes | yes | auto | yes | running | busy |
| tool_ack_waiting | event.ack | no | yes | yes | auto | yes | tool_change | accepted |
| tool_ack_waiting_mdi | event.ack | no | yes | yes | mdi | yes | tool_change | accepted |
| tool_ack_wrong_state | event.ack | no | yes | yes | auto | yes | running | wrong_program_state |
| program_stop_tool_change | program.stop | no | yes | yes | auto | yes | tool_change | accepted |
| probe_edge_accepted | probe.edge | no | yes | yes | manual | no | none | accepted |
| probe_edge_estop | probe.edge | yes | no | no | manual | no | none | estop_active |
| probe_corner_accepted | probe.corner | no | yes | yes | mdi | no | none | accepted |
| probe_corner_busy | probe.corner | no | yes | yes | manual | yes | none | busy |
| probe_bore_accepted | probe.bore | no | yes | yes | manual | no | none | accepted |
| probe_bore_unhomed | probe.bore | no | yes | no | manual | no | none | not_homed |
| probe_tool_length_accepted | probe.tool_length | no | yes | yes | manual | no | none | accepted |
| probe_tool_length_wrong_mode | probe.tool_length | no | yes | yes | auto | no | none | wrong_mode |
| probe_apply_accepted | probe.apply | no | yes | yes | mdi | no | none | accepted |
| probe_apply_disabled | probe.apply | no | no | no | manual | no | none | not_enabled |
| probe_abort_estop | probe.abort | yes | no | no | manual | no | none | accepted |
