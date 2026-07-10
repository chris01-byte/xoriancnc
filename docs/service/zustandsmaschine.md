# Zustandsmaschine des Machine-Service

Der Machine-Service entscheidet verbindlich, ob ein Kommando zulässig ist.
Ein Client oder eine spätere UI darf diese Entscheidung nur anzeigen, nie
ersetzen. Die Implementierung liegt in `service/src/core/state_machine.py`.

## Zustandsübergänge

| Ausgangszustand | Aktion | Folgezustand / Wirkung |
|---|---|---|
| `estop` | `machine.enable` | Fordert beim Simulator Software-Not-Aus-Reset und Einschalten an. Ein aktiver Hardware-Not-Aus bleibt maßgeblich. |
| `off` | `machine.enable` | Antriebe werden eingeschaltet. |
| beliebig | `machine.disable` | Alle Bewegungen werden abgebrochen, anschließend werden die Antriebe ausgeschaltet. |
| `on`, `manual` oder `mdi` | `axis.home` | Service wechselt bei Leerlauf nach `manual`; anschließend Referenzfahrt gemäß Profilreihenfolge. |
| `on`, alle referenziert, `manual` oder `mdi` | `jog.start` / `jog.increment` | Service wechselt bei Leerlauf nach `manual`; anschließend kontinuierliches beziehungsweise inkrementelles Joggen. |
| beliebig | `jog.stop` | Jog der angeforderten Achse wird sicher gestoppt. |
| `on`, alle referenziert, `manual` oder `mdi` | WCS- oder MDI-Kommando | Der Service wechselt für die einzelne MDI-Zeile bei Leerlauf nach `mdi`. |

Die Ablehnungsreihenfolge bei mehreren gleichzeitig verletzten Voraussetzungen
ist fest: `estop_active` → `not_enabled` → `busy` → `not_homed` →
`wrong_mode`. Parameter- und Profilgrenzen werden danach geprüft und liefern
`invalid_params` beziehungsweise `limit_violation`.

## Zulässigkeitsmatrix

| Aktion | Not-Aus | eingeschaltet | alle referenziert | erlaubter Modus | Leerlauf |
|---|---:|---:|---:|---|---:|
| `machine.enable` | erlaubt | nicht erforderlich | nicht erforderlich | beliebig | nicht erforderlich |
| `machine.disable` | erlaubt | nicht erforderlich | nicht erforderlich | beliebig | nicht erforderlich |
| `axis.home` | nein | ja | nicht erforderlich | `manual`, `mdi` | ja |
| `jog.start` | nein | ja | ja | `manual`, `mdi` | ja |
| `jog.stop` | erlaubt | nicht erforderlich | nicht erforderlich | beliebig | nicht erforderlich |
| `jog.increment` | nein | ja | ja | `manual`, `mdi` | ja |
| `wcs.set_active` | nein | ja | ja | `manual`, `mdi` | ja |
| `wcs.zero_axis` | nein | ja | ja | `manual`, `mdi` | ja |
| `mdi.execute` | nein | ja | ja | `manual`, `mdi` | ja |
| `override.set` | nein | ja | nicht erforderlich | beliebig | nicht erforderlich |

`override.set` ist absichtlich während eines Programmlaufs erlaubt, weil es
keine Achse direkt bewegt. `machine.disable` und `jog.stop` bleiben in jedem
Zustand erlaubt, damit sie eine laufende Bewegung zuverlässig beenden können.

Für Jog gelten zusätzlich die Verfahrweg- und Geschwindigkeitsgrenzen des
geladenen Profils. `jog.increment` prüft den Zielpunkt vor dem Senden an
LinuxCNC. Kontinuierliches Joggen wird beim Verbindungsabbruch seines Owners
und nach dem konfigurierten Totmann-Timeout gestoppt.

Während ein kontinuierlicher Jog aktiv ist, liefert der Service für
`axis.home`, `jog.increment`, `wcs.set_active`, `wcs.zero_axis` und
`mdi.execute` zusätzlich `busy`. `jog.stop` und `machine.disable` bleiben
ausdrücklich verfügbar.

## Prüffälle

Diese Tabelle ist absichtlich maschinenlesbar. Der Test
`service/tests/test_state_machine.py` prüft jede Zeile direkt gegen die
Implementierung. `estop`, `enabled`, `homed` und `busy` verwenden `yes` oder
`no`; `expected` ist entweder `accepted` oder ein Ablehnungsgrund.

| case | action | estop | enabled | homed | mode | busy | expected |
|---|---|---|---|---|---|---|---|
| enable_estop | machine.enable | yes | no | no | manual | no | accepted |
| enable_off | machine.enable | no | no | no | manual | no | accepted |
| enable_busy | machine.enable | no | yes | yes | auto | yes | accepted |
| disable_estop | machine.disable | yes | no | no | manual | no | accepted |
| disable_busy | machine.disable | no | yes | yes | auto | yes | accepted |
| stop_estop | jog.stop | yes | no | no | manual | no | accepted |
| stop_busy | jog.stop | no | yes | yes | auto | yes | accepted |
| home_accepted | axis.home | no | yes | no | manual | no | accepted |
| home_mdi | axis.home | no | yes | no | mdi | no | accepted |
| home_estop | axis.home | yes | no | no | manual | no | estop_active |
| home_disabled | axis.home | no | no | no | manual | no | not_enabled |
| home_busy | axis.home | no | yes | no | manual | yes | busy |
| home_wrong_mode | axis.home | no | yes | no | auto | no | wrong_mode |
| jog_start_accepted | jog.start | no | yes | yes | manual | no | accepted |
| jog_start_mdi | jog.start | no | yes | yes | mdi | no | accepted |
| jog_start_estop | jog.start | yes | no | no | manual | no | estop_active |
| jog_start_disabled | jog.start | no | no | no | manual | no | not_enabled |
| jog_start_busy | jog.start | no | yes | yes | manual | yes | busy |
| jog_start_unhomed | jog.start | no | yes | no | manual | no | not_homed |
| jog_start_wrong_mode | jog.start | no | yes | yes | auto | no | wrong_mode |
| jog_increment_accepted | jog.increment | no | yes | yes | manual | no | accepted |
| jog_increment_mdi | jog.increment | no | yes | yes | mdi | no | accepted |
| jog_increment_estop | jog.increment | yes | no | no | manual | no | estop_active |
| jog_increment_disabled | jog.increment | no | no | no | manual | no | not_enabled |
| jog_increment_busy | jog.increment | no | yes | yes | manual | yes | busy |
| jog_increment_unhomed | jog.increment | no | yes | no | manual | no | not_homed |
| jog_increment_wrong_mode | jog.increment | no | yes | yes | auto | no | wrong_mode |
| wcs_set_active_manual | wcs.set_active | no | yes | yes | manual | no | accepted |
| wcs_set_active_mdi | wcs.set_active | no | yes | yes | mdi | no | accepted |
| wcs_set_active_estop | wcs.set_active | yes | no | no | manual | no | estop_active |
| wcs_set_active_disabled | wcs.set_active | no | no | no | manual | no | not_enabled |
| wcs_set_active_busy | wcs.set_active | no | yes | yes | manual | yes | busy |
| wcs_set_active_unhomed | wcs.set_active | no | yes | no | manual | no | not_homed |
| wcs_set_active_wrong_mode | wcs.set_active | no | yes | yes | auto | no | wrong_mode |
| wcs_zero_axis_manual | wcs.zero_axis | no | yes | yes | manual | no | accepted |
| wcs_zero_axis_mdi | wcs.zero_axis | no | yes | yes | mdi | no | accepted |
| wcs_zero_axis_estop | wcs.zero_axis | yes | no | no | manual | no | estop_active |
| wcs_zero_axis_disabled | wcs.zero_axis | no | no | no | manual | no | not_enabled |
| wcs_zero_axis_busy | wcs.zero_axis | no | yes | yes | manual | yes | busy |
| wcs_zero_axis_unhomed | wcs.zero_axis | no | yes | no | manual | no | not_homed |
| wcs_zero_axis_wrong_mode | wcs.zero_axis | no | yes | yes | auto | no | wrong_mode |
| mdi_manual | mdi.execute | no | yes | yes | manual | no | accepted |
| mdi_mdi | mdi.execute | no | yes | yes | mdi | no | accepted |
| mdi_estop | mdi.execute | yes | no | no | manual | no | estop_active |
| mdi_disabled | mdi.execute | no | no | no | manual | no | not_enabled |
| mdi_busy | mdi.execute | no | yes | yes | manual | yes | busy |
| mdi_unhomed | mdi.execute | no | yes | no | manual | no | not_homed |
| mdi_wrong_mode | mdi.execute | no | yes | yes | auto | no | wrong_mode |
| override_manual | override.set | no | yes | no | manual | no | accepted |
| override_running | override.set | no | yes | no | auto | yes | accepted |
| override_estop | override.set | yes | no | no | manual | no | estop_active |
| override_disabled | override.set | no | no | no | manual | no | not_enabled |
