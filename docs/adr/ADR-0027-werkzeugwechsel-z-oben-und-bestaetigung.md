# ADR-0027: Werkzeugwechsel mit Z ganz oben und bestätigter Nummer

- Status: angenommen
- Datum: 2026-12-25
- Beziehungen: ergänzt ADR-0025, ändert ADR-0014 (`event.ack` entfällt). Schließt B-15 und B-16 ab.
  Geändert durch ADR-0035: Der Dialog hat keinen eigenen Knopf zum Abbrechen mehr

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
bewegt. Kühlmittel läuft weiter, bis das Programm es ausschaltet.

SAFETY: LinuxCNC fährt auf null, nicht an die obere Grenze. Reichte Z von 0 bis 120, führe es bei
jedem Wechsel in den Tisch, ebenso bei `G53 G0 Z0`, das fast jedes CAM-Programm enthält. Ein Profil
gilt deshalb nur, wenn die Null der Z-Achse oben liegt (`axes.z.travel_max_mm = 0`).

SAFETY: Nach einem `G40` ohne Weg hält LinuxCNC den Punkt aus dem Programm für die Lage der
Maschine, nicht den um den Fräserradius versetzten. Dorthin fährt es mit dem nächsten Satz, auch
wenn der nur Z nennt, und ebenso auf dem Weg nach oben vor `M6`: im Eilgang schräg in die fertige
Kontur, bei 20 mm Durchmesser um 10 mm (gemessen, B-105). Dasselbe geschieht nach einer neuen
Drehung (`G10 … R`), während `G52` oder `G92` gilt, denn deren Verschiebung dreht LinuxCNC nicht
mit.

Die Startprüfung meldet deshalb jede Bewegung, bei der X und Y mitfahren, ohne dass der Satz eine
von beiden nennt. Sie sperrt nicht, sie verlangt eine Bestätigung (`slanting_move`): Ob dort noch
das Teil steht, weiß nur der Bediener.

Liegt die ganze Fahrt so hoch, wie das Werkzeug eingetaucht ist, und höher als jeder seitliche
Schnitt, kommt statt der Frage nur ein Hinweis (`slanting_move_in_air`). So geht es dem Beispiel von
LinuxCNC, das erst herausfährt und dann `G40` schreibt. Verglichen wird die wirkliche Spitze: `G49`
und ein anderes `H` ändern nur die Rechnung.

SAFETY: Ganz verschwiegen wird eine solche Fahrt nie. Zweimal hielt die Prüfung bei der Entwicklung
eine gefährliche für harmlos, zuletzt nach `G40 G49` in einem Satz. Unter 323 Programmen, die
LinuxCNC mitbringt, fragt sie bei einem und gibt bei einem einen Hinweis.

Vorschau und Startprüfung lesen dieselbe INI und zeigen diese Fahrt mit. Steckt das verlangte
Werkzeug schon in der Spindel, fährt Z trotzdem hoch, aber niemand muss etwas bestätigen.

LinuxCNC gibt dieser Fahrt keine Zeilennummer. Es liest aber erst weiter, wenn gewechselt ist. Bis
dahin ist die zuletzt gelesene Zeile die richtige, für die Anzeige wie für den Fortschritt. In der
Vorschau gehört die Fahrt zur Zeile des Wechsels. Das Werkzeug, das dabei nur herausgenommen wird,
zählt nicht zu den benutzten. Nach dem Wechsel bleibt dessen Zeile stehen, bis wieder etwas fährt:
LinuxCNC nennt bis dahin noch die Bewegung davor.

### Bestätigt wird die Nummer

`tool_change.confirm` ersetzt `event.ack`. Es nennt die Kennung der Anforderung und das eingesetzte
Werkzeug. Die Kennung schützt vor einer verspäteten Bestätigung, die Nummer vor dem falschen
Werkzeug. Stimmt sie nicht, lautet die Antwort `wrong_tool`. Der Maschinenprozess vergleicht beides
noch einmal mit dem, worauf LinuxCNC in diesem Augenblick wartet.

SAFETY: Eine Bestätigung gilt höchstens 0,7 s nach dem, was der Bediener sah, wie die Erneuerung
eines Jogs (ADR-0034). Wer bestätigt hat und nichts geschehen sieht, greift noch einmal hinein. Dann
darf sie nicht mehr ankommen.

### Der Service sagt, ob die Spindel steht

`pending` nennt es in `spindle_at_rest`: `true` unter 5 U/min gemessener Drehzahl, sonst `false`,
und `null`, wenn der Umrichter nichts Aktuelles meldet. Der Dialog zeigt alle drei Fälle an.

SAFETY: „Steht" gilt nur, wenn es nach dem letzten Ein- oder Ausschalten gemessen ist (`switched_at`). Ein
Umrichter antwortet manchmal gerade beim Anlaufen nicht. Der letzte Messwert war dann „0", noch keine 3 s
alt, und „Spindel steht" stand 2,4 s lang da, bei 13000 U/min.

Eine drehende Spindel sperrt die Bestätigung nicht. Der Umrichter ist kein Sicherheitskanal
(ADR-0016): Ein falscher Messwert hielte sonst jedes Programm beim nächsten Wechsel fest.

Der simulierte Umrichter meldete immer 12 000 U/min. Jetzt folgt er der Spindel und läuft in 4 s
hoch und aus.

### Bestätigen heißt: eine Sekunde halten

SAFETY: Nach dem Bestätigen laufen Spindel und Achsen sofort an. Ein Antippen, ein Doppelklick oder
eine Taste lösen es nicht aus. Rutscht der Finger vom Knopf, beginnt es von vorn. Berührt noch etwas
anderes den Bildschirm, davor oder währenddessen, zählt es nicht: Ein Unterarm hielt den Knopf im
Versuch länger als 1 s. Hängt die Seite, zählt diese Zeit nicht mit. Der Knopf sagt jedes Mal, woran
es lag.

Danach steht statt des Knopfes „Bestätigt. Hände weg!", bis die Maschine weiterfährt. Lehnt der
Service ab, steht der Grund bei den Knöpfen, die immer zu sehen sind, und nicht in der Liste
dahinter.

SAFETY: Halten lässt sich der Knopf erst, wenn der Dialog 2 s zu sehen war und seit 1 s niemand mehr
drückt. Verlangt das Programm gleich das nächste Werkzeug, steht „Bestätigt" nur 0,2 s da, und der
nächste Dialog sieht fast gleich aus. Wer einfach weiter hielt, bestätigte im Versuch auch ihn,
ungelesen, und die Spindel lief an. Er sagt deshalb außerdem, dass der vorige Wechsel bestätigt ist,
und sein Knopf liegt immer an derselben Stelle. Am Telefon lag sonst etwas anderes dort, wo eben noch
der Knopf zum Bestätigen war.

Vorgewählt ist kein Knopf. Abgebrochen wird mit dem „Stopp" in der Kopfzeile, das neben dem Dialog zu
sehen bleibt, oder mit Esc. Der Dialog sagt das. Bis LP-6 hatte er dafür einen eigenen Knopf, der mit
ihm verschwand (B-106).

### Nach einem Abbruch fragt die Startprüfung nach dem Werkzeug

SAFETY: Endet ein Wechsel mit Stopp, Not-Aus oder Ausschalten, rechnet LinuxCNC mit dem vorigen
Werkzeug weiter. Der Bediener hatte vielleicht schon das neue eingesetzt. Verlangt das nächste
Programm zuerst das vorige, fragt LinuxCNC nicht danach, denn es glaubt, es stecke schon. Hielt es
die Spindel für leer, wie nach jedem Start der Steuerung, fährt ein Programm ohne `M6` einfach los.

Der Maschinenprozess hält deshalb fest, dass das Werkzeug zweifelhaft ist (`aborted_change`). Das
steht vom ersten Takt an im Status, zusammen mit dem Ende der Anforderung. Als eigene Meldung kam es
0,3 s später, und ein schnelles Gerät hatte bis dahin schon geprüft und gestartet. Der Bediener
sieht außerdem eine Warnung.

Fährt das nächste Programm mit dem zweifelhaften Werkzeug los, muss er in der Startprüfung
bestätigen, was steckt. Die Frage bleibt, bis er das getan hat, LinuxCNC mit einem anderen rechnet
oder er es in MDI mit `M61` nennt, auch wenn es dasselbe ist wie vorher.

SAFETY: Endet noch ein Wechsel ohne Bestätigung, kommen beide infrage. Der zweite Abbruch überschrieb
sonst den ersten, und genannt war das falsche Werkzeug. `doubtful_numbers` und die Startprüfung nennen
deshalb jedes, das LinuxCNC seitdem verlangt hat.

## Konsequenzen

- Ein Profil, bei dem Z nach oben positiv zählt und unten bei 0 beginnt, wird abgelehnt. Es genügt,
  beide Grenzen zu verschieben, etwa von 0…120 auf −120…0.
- Ein Programm, das nach `M6` ohne neue Z-Angabe weiterfährt, fährt oben. Die Vorschau zeigt das.
- Steht ein T-Nutenfräser beim Wechsel noch im Hinterschnitt, reißt ihn die Fahrt nach oben hinein.
  Bisher blieb er stehen. Jedes übliche CAM fährt vor `M6` heraus.
- Wer nur Tastatur und keine Maus hat, kann einen Wechsel nicht bestätigen, nur stoppen. Dasselbe
  gilt hinter einer Leitung mit mehr als etwa 0,2 s Verzögerung je Richtung.
- Fährt ein Programm im Eilgang neben das Teil oder in eine Tasche, die ein anderes gefräst hat, und
  nur bis dorthin wieder hoch, hält die Startprüfung das für herausgefahren. Bei einer schrägen Fahrt
  von dort aus kommt dann nur der Hinweis. Er sagt deshalb dazu, worauf er sich stützt. Dasselbe gilt,
  wenn das Programm erst später weiter oben schneidet, das Werkzeug beim Start schon auf Tiefe steht
  oder ein voller Kreis in `G18` oder `G19` zwischen Anfang und Ende eintaucht. Gemessen an 1622
  ausgewürfelten Programmen mit 1947 schrägen Fahrten im Material, deren Satz weder X noch Y nennt:
  1912 Fragen, 35 Hinweise, keine blieb ungenannt.
- Nennt der Satz nur X oder nur Y, fährt die andere Achse genauso mit. Das meldet die Startprüfung
  nicht, denn so sieht auch jede richtige Ausfahrt aus (`G40 G1 X…`). Dasselbe gilt für Z nach einer
  Radiuskorrektur in `G18`. Beides zeigt nur die Vorschau.
- Werkzeugwechsel zählen weiter nicht zur Restzeit. Der Startdialog nennt ihre Zahl.
- Der pneumatische Wechsler (später) benutzt dieselben Pins. Dann bestätigt ein Ablauf im
  Maschinenprozess statt des Bedieners.

## Verworfen

- **Programme sperren, bei denen Z vor `M6` schräg führe:** So war es zuerst. Es traf auch das
  Beispiel von LinuxCNC, in dem der Fräser längst in der Luft steht. Wer dagegen `G40` und die Fahrt
  nach oben vertauschte, um die Sperre loszuwerden, fuhr ohne jede Meldung in die Kontur.
- **`TOOL_CHANGE_POSITION`:** Damit führen auch X und Y weg, und der Interpreter weiß davon nichts.
  Die Vorschau zeigte eine andere Bahn, als die Maschine fährt.
- **Eigenes Unterprogramm für `M6` (Remap):** Es müsste in Vorschau und Maschine gleich sein und
  jeden Abbruch überstehen. Für eine einzige Fahrt nach oben lohnt sich das nicht.
- **Z bis an die obere Grenze des Profils fahren, wo sie auch liegt:** LinuxCNC bietet das nicht an,
  und `G53 G0 Z0` in fremden Programmen bliebe gefährlich.
- **Warten, bis die Spindel steht:** Ohne Messwert ginge es nie weiter, mit einem falschen auch
  nicht.
