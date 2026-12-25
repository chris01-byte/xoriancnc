# Tastenkürzel

Die Kürzel gibt es nur in der Ansicht **Einrichten**, und sie sind zuerst ausgeschaltet. Sie
verwenden dieselben Kommando-Pfade wie die sichtbaren Jog-Bedienelemente und sind keine
Alternative zur Service-seitigen Zulässigkeitsprüfung.

SAFETY: **„Mit Tasten fahren"** oben in der Ansicht schaltet sie ein. Dort ist beim Fahren auch die
Position im Blick. Sie gelten nur, solange dieser Schalter den Fokus hat und zu sehen ist. Sobald
jemand etwas anderes berührt oder rollt, ein Dialog oder eine Tafel erscheint, das Fenster
wechselt oder eine Minute lang keine Taste kommt, sind sie wieder aus. Sonst führe eine Achse,
während man mit denselben Tasten eine Liste oder einen Regler bedient oder die Seite rollt.

Mit Strg, Alt oder der Befehlstaste gehören die Tasten dem Browser und bewegen nichts.

| Taste | Achse und Richtung ohne Umschalt | Mit Umschalt |
|---|---|---|
| Pfeil links | X minus, halten für kontinuierliches Joggen | ein inkrementeller Schritt X minus |
| Pfeil rechts | X plus, halten für kontinuierliches Joggen | ein inkrementeller Schritt X plus |
| Pfeil hoch | Y plus, halten für kontinuierliches Joggen | ein inkrementeller Schritt Y plus |
| Pfeil runter | Y minus, halten für kontinuierliches Joggen | ein inkrementeller Schritt Y minus |
| Bild auf | Z plus, halten für kontinuierliches Joggen | ein inkrementeller Schritt Z plus |
| Bild ab | Z minus, halten für kontinuierliches Joggen | ein inkrementeller Schritt Z minus |

Die ohne Umschalt gehaltene Taste sendet einmal `jog.start` und danach alle 0,15 s
`jog.renew`; ihr Loslassen sendet sofort `jog.stop`. Hat der Totmann die Achse
angehalten, fährt sie erst nach einem neuen Tastendruck. Mit Umschalt wird genau ein `jog.increment` mit der in der
Ansicht gewählten Schrittweite (0,01 / 0,1 / 1 mm) ausgelöst. Wiederholte
Tastaturereignisse erzeugen keinen weiteren Schritt.

Wer eine Taste noch hält, während sich das Fahren mit Tasten abschaltet, hält die Achse durch
Loslassen an. Ein Fensterwechsel oder ein versteckter Browser-Tab beendet jeden von der UI
gehaltenen kontinuierlichen Jog sofort.

## Stopp

Hat „Stopp", „Maschine ausschalten" oder „Pause" den Fokus, wirken Eingabe- und Leertaste schon
beim Drücken, nicht erst beim Loslassen. Erscheint darüber eine Tafel oder ein Dialog mit „Stopp",
geht der Fokus dorthin mit und danach zurück. Lag er woanders, hält keine Taste etwas an.

## Werkzeugwechsel

Der Dialog **Werkzeugwechsel** hat bewusst kein Tastenkürzel. Nach dem Bestätigen
laufen Spindel und Achsen an, das darf keine versehentlich gedrückte Taste auslösen.
„T… ist eingesetzt" gilt erst, wenn Finger oder Maus den Knopf eine Sekunde halten. Eingabe- und
Leertaste bewirken darauf nichts, auch gehalten nicht (ADR-0027).
Er übernimmt beim Öffnen den Fokus. Vorgewählt ist darin nur „Programm stoppen", und auch das
nur, wenn der Fokus vorher auf „Stopp" lag. Eine gehaltene Eingabetaste löst in keinem Dialog
einen weiteren Knopf aus.
