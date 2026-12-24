# Tastenkürzel

Die Kürzel sind nur in der Ansicht **Einrichten** aktiv. Sie verwenden
dieselben Kommando-Pfade wie die sichtbaren Jog-Bedienelemente und sind keine
Alternative zur Service-seitigen Zulässigkeitsprüfung.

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

Kürzel werden in Eingabefeldern, Auswahllisten, Textbereichen und während
eines offenen Bestätigungsdialogs ignoriert. Ein Fensterwechsel oder ein
versteckter Browser-Tab beendet zusätzlich jeden von der UI gehaltenen
kontinuierlichen Jog sofort.

## Werkzeugwechsel

Ist der modale Dialog **Werkzeugwechsel** geöffnet, quittiert die Eingabetaste
**Enter** den sichtbaren Button „Werkzeug eingesetzt — fortsetzen". Das
Kürzel sendet wie der Button `event.ack` für genau die angezeigte Ereignis-ID;
der Service entscheidet weiterhin über die Zulässigkeit. Für
„Programm stoppen" gibt es bewusst kein Tastenkürzel, damit der sichere
Abbruch nicht versehentlich ausgelöst wird.
