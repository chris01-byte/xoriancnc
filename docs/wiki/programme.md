# Programme

*[Zur Startseite des Wikis](README.md)*

Ein Programm ist eine Textdatei mit G-Code. Jede Zeile sagt der Maschine, was sie als Nächstes tut. Diese
Seite nennt, was XorianCNC davon annimmt, was es ablehnt und warum.

- [Regeln für die Datei](#regeln-für-die-datei)
- [Programme aus CAM](#programme-aus-cam)
- [Was am Anfang jedes Programms gilt](#was-am-anfang-jedes-programms-gilt)
- [Befehle](#befehle)
- [Was gesperrt ist](#was-gesperrt-ist)
- [Der Startdialog](#der-startdialog)
- [Im Lauf](#im-lauf)
- [Nach dem Ende](#nach-dem-ende)

## Regeln für die Datei

| Regel | Grund |
|---|---|
| höchstens 1 MiB | Mehr nimmt der Service zurzeit nicht an |
| Name aus Buchstaben, Ziffern, Punkt, Strich und Unterstrich, ohne Leerzeichen und Umlaute, höchstens 128 Zeichen | sonst lehnt der Service ihn ab |
| Ende mit `M2` oder `M30` | sonst ist der Start gesperrt |
| Text in UTF-8 | andere Kodierungen lehnt der Service ab |

Ein kleines Beispiel, das im Simulator läuft, liegt unter
[`profiles/beispiele/nut.ngc`](../../profiles/beispiele/nut.ngc).

## Programme aus CAM

Programme wie Fusion oder FreeCAD schreiben G-Code mit einem Postprozessor. Diese Einstellungen passen zu
XorianCNC:

- Postprozessor für **LinuxCNC**, Einheit Millimeter
- Bögen bis höchstens 180° oder nur Geraden, **keine Splines**
- **nach jedem Werkzeugwechsel ein `G43`** mit der Nummer des Werkzeugs
- `M6` in einer eigenen Zeile, die Bewegung danach in der nächsten
- dieselben Werkzeugnummern wie in der Werkzeugtabelle der Maschine
- Radiuskorrektur vom CAM rechnen lassen, nicht mit `G41` und `G42`

Ausprobiert ist das bisher mit selbst geschriebenen Programmen, noch nicht mit der Ausgabe eines bestimmten
CAM.

## Was am Anfang jedes Programms gilt

XorianCNC stellt vor jedem Start denselben Grundzustand her. Was der Vorgänger eingestellt hat, wirkt nicht
nach:

| Es gilt | G-Code |
|---|---|
| Maße in Millimetern, absolut | `G21 G90` |
| Ebene XY, keine Radiuskorrektur, kein Bohrzyklus | `G17 G40 G80` |
| Vorschub in mm/min, Drehzahl fest | `G94 G97` |
| Ecken auf 0,05 mm genau | `G64 P0.05` |

**Nicht zurückgesetzt** werden das gewählte Koordinatensystem und die Längenkorrektur. Den Nullpunkt nennt der
Startdialog.

## Befehle

Die Befehle führt LinuxCNC aus. Die häufigsten:

| Befehl | Bedeutung |
|---|---|
| `G0`, `G1` | Eilgang, Gerade mit Vorschub |
| `G2`, `G3` | Bogen im und gegen den Uhrzeigersinn |
| `G4 P…` | warten, in Sekunden |
| `G53` | diese Zeile in Maschinenkoordinaten |
| `G54` bis `G59.3` | Koordinatensystem wählen |
| `G43 H…`, `G49` | Längenkorrektur ein und aus |
| `G73`, `G81` bis `G89` | Bohrzyklen |
| `G64 P…` | erlaubte Abweichung an Ecken |
| `T… M6` | Werkzeug wechseln |
| `M3 S…`, `M4 S…`, `M5` | Spindel ein rechts, ein links, aus |
| `M7`, `M8`, `M9` | Kühlung |
| `M0`, `M1` | anhalten, bis jemand **„Fortsetzen“** hält |
| `M2`, `M30` | Ende |

Jeden Befehl erklärt das [Handbuch von LinuxCNC](https://linuxcnc.org/docs/stable/html/gcode.html).

## Was gesperrt ist

**Schon beim Hochladen** lehnt der Service ab, was mit Fräsen nichts zu tun hat: `LOGOPEN`, `LOGAPPEND` und
`PROBEOPEN` schreiben Dateien, und manche Namen von Unterprogrammen führt LinuxCNC als Befehl des Rechners
aus.

**Beim Start** sperrt die Prüfung alles, womit die Maschine etwas anderes fahren würde, als die Vorschau
zeigt. Zum Beispiel:

| Gesperrt | Stattdessen |
|---|---|
| `M6` ohne `T`, `M61` im Programm | `T… M6` |
| eine Bewegung mit Vorschub in derselben Zeile wie `M6` | zwei Zeilen |
| Splines (`G5` und Verwandte) | Bögen oder kurze Geraden |
| `M98` mit `L` | `o100 repeat [5]` |
| ein voller Kreis nach bestimmten Halbkreisen | zwei Halbkreise |
| `M100` bis `M199` | gibt es hier nicht |
| kein `M2` oder `M30` am Ende | anhängen |

Der Dialog nennt Zeile und Grund. Die ganze Liste steht unter
[Programm laden, prüfen, starten](../service/steuerung.md#programm-laden-prüfen-starten).

## Der Startdialog

![Der Startdialog](bilder/startdialog.png)

**„Start“** fährt nicht los, sondern prüft zuerst. Drei Arten von Ergebnissen gibt es:

| Anzeige | Bedeutung |
|---|---|
| **„Start gesperrt“** | So darf es nicht laufen. Programm, Nullpunkt oder Werkzeugtabelle ändern, dann **„Neu prüfen“** |
| **„Vor dem Start bestätigen“** | Es kann richtig sein, aber das weiß nur ein Mensch. Jeden Punkt lesen und abhaken |
| **„Hinweise“** | Gut zu wissen, hält nicht auf |

Am häufigsten kommen diese:

| Der Dialog sagt | Woran es meist liegt |
|---|---|
| Eine Achse fährt weiter als erlaubt | Der Nullpunkt liegt zu nah am Rand, oder die Werkzeuglänge stimmt nicht |
| Ein Werkzeug steht nicht in der Tabelle | In der Ansicht **„Werkzeuge“** anlegen |
| Ein Werkzeug hat die Länge 0 | Länge messen und eintragen |
| Es gilt ein anderes Koordinatensystem als zuletzt | Jedes Programmende stellt auf `G54` zurück |
| Laut Steuerung ist kein Werkzeug in der Spindel | So ist es nach jedem Neustart. In MDI mit `M61 Q…` nennen |

Nach der Prüfung darf sich nichts ändern. Bewegt jemand eine Achse oder setzt einen Nullpunkt, ist sie
ungültig, und der Dialog verlangt eine neue.

**Was die Prüfung nicht weiß:** wo Spannmittel und Rohteil sind, ob das richtige Werkzeug steckt und ob
Vorschub und Drehzahl zum Werkstoff passen.

## Im Lauf

- **Gefahren wird die Kopie vom Laden.** Wer das Original ändert, muss neu laden.
- **Fortschritt und Restzeit** sind geschätzt. Im Simulator lagen sie meist 5 bis 20 % zu niedrig.
  Werkzeugwechsel zählen nicht mit.
- **Verlässt eine Achse den geprüften Bereich,** hält die Maschine an. Das darf nie vorkommen. Protokoll
  speichern und melden.

## Nach dem Ende

Spindel und Kühlung sind aus, es gelten wieder Millimeter und absolute Maße. Das Koordinatensystem steht auf
`G54`, auch wenn das Programm ein anderes benutzt hat.

Nach einem **„Stopp“** sind Spindel und Kühlung ebenfalls aus. Das Koordinatensystem bleibt aber das, welches
zuletzt galt. Der nächste Start beginnt wieder mit der ersten Zeile. Mitten im Programm einsteigen geht nicht.
