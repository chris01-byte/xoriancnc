# Tasten

| Taste | Wirkung |
|---|---|
| Esc | **Stopp.** Immer, auch in einem Textfeld. Schließt zugleich eine offene Rückfrage, außer den Werkzeugwechsel |
| F1 bis F6 | Einrichten, Ausführen, Werkzeuge, Programm, Diagnose, Konfiguration. Hinter einem Dialog wirken sie nicht |

Bestätigen, Starten und Fortsetzen gehen bewusst nicht mit einer Taste (ADR-0035). Fahren geht nur, wenn man es
[einschaltet](#fahren-mit-tasten).

Von den Kürzeln des Browsers gehen nur die zum Schreiben, zum Vergrößern und zum Neuladen, dazu F11 für den ganzen
Bildschirm. SAFETY: Alle anderen sind abgeschaltet, etwa F7, Strg+F und Strg+P. Was der Browser damit über die
Seite legt, schluckt die nächsten Drücke auf „Stopp". Nur Strg+T, Strg+N und Strg+W kann ihm in einem
gewöhnlichen Fenster keine Seite nehmen, im Vollbild schon.

SAFETY: Kurz nach „Stopp" und nachdem ein Dialog verschwunden ist, bewirken Eingabe-, Leer-, Pfeil- und
Bildtasten nichts, außer beim Schreiben, und auch das Loslassen der Leertaste löst nichts aus. Eine gehaltene
Eingabetaste wirkt nur einmal.

In einem langen Dialog rollen Pfeil- und Bildtasten den Text. Auf einem Regler, den jemand mit der
Tabulatortaste erreicht hat, ändern die Pfeiltasten den Wert um 1 %. Pos1, Ende und die Bildtasten tun dort
nichts.

## Fahren mit Tasten

SAFETY: Das ist zuerst ausgeschaltet. **„Mit Tasten fahren"** in der Ansicht „Einrichten" schaltet es ein.

| Taste | Bewegung |
|---|---|
| Pfeil links, Pfeil rechts | X minus, X plus |
| Pfeil runter, Pfeil hoch | Y minus, Y plus |
| Bild ab, Bild auf | Z minus, Z plus |

Eine Taste tut dasselbe wie die Taste des Kreuzes auf dem Bildschirm: Ist eine Schrittweite gewählt, fährt jeder
Druck einen Schritt. Bei „Dauernd" fährt die Achse, bis jemand loslässt. Eine gehaltene Taste wiederholt keinen
Schritt.

Die Tasten gelten nur, solange „Mit Tasten fahren" den Fokus hat und zu sehen ist. Sobald jemand etwas anderes
berührt oder rollt, ein Dialog erscheint, das Fenster wechselt oder eine Minute lang keine Taste kommt, sind sie
wieder aus. Sonst führe eine Achse, während man mit denselben Tasten eine Liste oder einen Regler bedient. Wer dabei
noch eine Taste hält, hält die Achse durch Loslassen an.

Hat der Totmann die Achse angehalten, fährt sie erst nach einem neuen Druck.

Im Einrichtbetrieb bewirken sie nichts. Dort fährt nur, wer auf die Taste am Bildschirm drückt.

## Werkzeugwechsel und Fortsetzen

„T… ist eingesetzt" und „Fortsetzen" gelten erst, wenn Finger oder Maus sie eine Sekunde halten. Danach laufen
Spindel und Achsen an, das darf keine Taste auslösen. Eingabe- und Leertaste bewirken darauf nichts, auch
gehalten nicht (ADR-0027, ADR-0035). Esc beendet das Halten.
