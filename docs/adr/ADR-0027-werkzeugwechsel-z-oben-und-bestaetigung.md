# ADR-0027: Werkzeugwechsel mit Z ganz oben und bestätigter Nummer

- Status: angenommen
- Datum: 2026-12-25
- Beziehungen: ergänzt ADR-0025, ändert ADR-0014 (`event.ack` entfällt). Schließt B-15 und B-16 ab

## Kontext

LinuxCNC hat für den Werkzeugwechsel eigene HAL-Pins, und der Maschinenprozess benutzt sie seit
ADR-0025. Eine Bestätigung gilt dort für genau eine Anforderung. Fünf Lücken blieben, alle am
Simulator nachgemessen:

| Lücke | Folge |
|---|---|
| Z bleibt stehen, wo das Programm gerade war | Der Bediener greift zwischen Werkzeug und Werkstück, und ein längeres Werkzeug passt nicht hinein |
| Die Bestätigung nennt kein Werkzeug | Wer T7 eingesetzt hat, bestätigt trotzdem T2 |
| LinuxCNC schaltet die Spindel aus, wartet aber nicht auf ihren Stillstand | Die Aufforderung erscheint, während sie noch ausläuft |
| Ein Antippen genügt | Ein Ärmel auf dem Bildschirm setzt Spindel und Achsen in Gang |
| Nach einem Abbruch rechnet LinuxCNC mit dem alten Werkzeug weiter und fragt nie danach | Wer schon gewechselt hatte, fährt beim nächsten Start mit der falschen Länge |

## Entscheidung

### Z fährt vor jedem Wechsel ganz nach oben

Beide Generatoren setzen `TOOL_CHANGE_QUILL_UP = 1`. Bei jedem `M6`, im Programm, in einer
MDI-Zeile und bei `T0`, schaltet LinuxCNC die Spindel aus, fährt Z im Eilgang auf Maschinennull und
verlangt erst dann das Werkzeug. X und Y bleiben stehen. Z bleibt danach oben, bis das Programm es
bewegt.

SAFETY: LinuxCNC fährt auf null, nicht an die obere Grenze. Reichte Z von 0 bis 120, führe es bei
jedem Wechsel in den Tisch, ebenso bei `G53 G0 Z0`, das fast jedes CAM-Programm enthält. Ein Profil
gilt deshalb nur, wenn die Null der Z-Achse oben liegt (`axes.z.travel_max_mm = 0`).

Vorschau und Startprüfung lesen dieselbe INI und zeigen diese Fahrt mit. Steckt das verlangte
Werkzeug schon in der Spindel, fährt Z trotzdem hoch, aber niemand muss etwas bestätigen.

LinuxCNC gibt dieser Fahrt keine Zeilennummer. Es liest aber erst weiter, wenn gewechselt ist. Bis
dahin ist die zuletzt gelesene Zeile die richtige, für die Anzeige wie für den Fortschritt. In der
Vorschau gehört die Fahrt zur Zeile des Wechsels. Das Werkzeug, das dabei nur herausgenommen wird,
zählt nicht zu den benutzten.

### Bestätigt wird die Nummer

`tool_change.confirm` ersetzt `event.ack`. Es nennt die Kennung der Anforderung und das eingesetzte
Werkzeug. Die Kennung schützt vor einer verspäteten Bestätigung, die Nummer vor dem falschen
Werkzeug. Stimmt sie nicht, lautet die Antwort `wrong_tool`. Der Maschinenprozess vergleicht beides
noch einmal mit dem, worauf LinuxCNC in diesem Augenblick wartet.

### Der Service sagt, ob die Spindel steht

`pending` nennt es in `spindle_at_rest`: `true` unter 5 U/min gemessener Drehzahl, sonst `false`,
und `null`, wenn der Umrichter nichts Aktuelles meldet. Der Dialog zeigt alle drei Fälle an.

Eine drehende Spindel sperrt die Bestätigung nicht. Der Umrichter ist kein Sicherheitskanal
(ADR-0016): Ein falscher Messwert hielte sonst jedes Programm beim nächsten Wechsel fest.

Der simulierte Umrichter meldete immer 12 000 U/min. Jetzt folgt er der Spindel und läuft in 4 s
hoch und aus.

### Bestätigen heißt: eine Sekunde halten

SAFETY: Nach dem Bestätigen laufen Spindel und Achsen sofort an. Ein Antippen, ein Doppelklick oder
eine Taste lösen es nicht aus. Rutscht der Finger vom Knopf, beginnt es von vorn, und liegt schon
etwas anderes auf dem Bildschirm, beginnt es gar nicht. Hängt die Seite, zählt diese Zeit nicht mit.

Vorgewählt ist kein Knopf. Das Konzept sah „Programm stoppen" vor. Seit ADR-0034 geht der Fokus nur
von „Stopp" zu „Stopp" mit, denn eine Leertaste zum Rollen brach sonst das Programm ab.

### Nach einem Abbruch fragt die Startprüfung nach dem Werkzeug

SAFETY: Endet ein Wechsel mit Stopp, Not-Aus oder Ausschalten, rechnet LinuxCNC mit dem vorigen
Werkzeug weiter. Der Bediener hatte vielleicht schon das neue eingesetzt. Verlangt das nächste
Programm zuerst das vorige, fragt LinuxCNC nicht danach, denn es glaubt, es stecke schon.

Der Maschinenprozess vergleicht deshalb nach jeder Anforderung, ob LinuxCNC das verlangte Werkzeug
hat, und meldet sonst `tool_change_aborted`. Der Bediener sieht eine Warnung. Beginnt das nächste
Programm mit dem vorigen Werkzeug, muss er in der Startprüfung bestätigen, dass es noch steckt. Die
Frage bleibt, bis er das getan hat oder LinuxCNC mit einem anderen rechnet, weil er es mit `M61`
genannt oder gewechselt hat.

## Konsequenzen

- Ein Profil, bei dem Z nach oben positiv zählt und unten bei 0 beginnt, wird abgelehnt. Es genügt,
  beide Grenzen zu verschieben, etwa von 0…120 auf −120…0.
- Ein Programm, das nach `M6` ohne neue Z-Angabe weiterfährt, fährt oben. Die Vorschau zeigt das.
- Steht ein T-Nutenfräser beim Wechsel noch im Hinterschnitt, reißt ihn die Fahrt nach oben hinein.
  Bisher blieb er stehen. Jedes übliche CAM fährt vor `M6` heraus.
- Wer nur Tastatur und keine Maus hat, kann einen Wechsel nicht bestätigen, nur stoppen.
- Werkzeugwechsel zählen weiter nicht zur Restzeit. Der Startdialog nennt ihre Zahl.
- Der pneumatische Wechsler (später) benutzt dieselben Pins. Dann bestätigt ein Ablauf im
  Maschinenprozess statt des Bedieners.

## Verworfen

- **`TOOL_CHANGE_POSITION`:** Damit führen auch X und Y weg, und der Interpreter weiß davon nichts.
  Die Vorschau zeigte eine andere Bahn, als die Maschine fährt.
- **Eigenes Unterprogramm für `M6` (Remap):** Es müsste in Vorschau und Maschine gleich sein und
  jeden Abbruch überstehen. Für eine einzige Fahrt nach oben lohnt sich das nicht.
- **Z bis an die obere Grenze des Profils fahren, wo sie auch liegt:** LinuxCNC bietet das nicht an,
  und `G53 G0 Z0` in fremden Programmen bliebe gefährlich.
- **Warten, bis die Spindel steht:** Ohne Messwert ginge es nie weiter, mit einem falschen auch
  nicht.
