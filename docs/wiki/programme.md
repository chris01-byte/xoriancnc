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
| Name aus Buchstaben, Ziffern, Punkt, Strich und Unterstrich, ohne Leerzeichen und Umlaute, höchstens 128 Zeichen, vorn ein Buchstabe oder eine Ziffer | sonst lehnt der Service ihn ab. Ein Programm mit demselben Namen wird ohne Rückfrage ersetzt |
| Ende mit `M2` oder `M30` | ohne ein Ende ist der Start gesperrt |
| Text in UTF-8 | sonst werden Umlaute in Kommentaren unleserlich |

So kann ein Programm mit einem Werkzeug anfangen und aufhören:

```gcode
(Grundgerüst: Nullpunkt auf der Oberseite des Werkstücks)
G21 G90 G17
T1 M6
G43 H1
M3 S12000
G0 X20 Y20
G0 Z5
G1 Z-1 F200
G1 X80 F600
G0 Z50
M5
M30
```

`G43 H1` schaltet die Länge ein, `G0 Z5` endet 5 mm über dem Werkstück, und erst `G1` geht mit Vorschub
hinein.

> [!NOTE]
> [`profiles/beispiele/nut.ngc`](../../profiles/beispiele/nut.ngc) ist nur zum Ausprobieren im Simulator da und **keine Vorlage**.
> Es schaltet keine Spindel ein, hebt die Längenkorrektur auf und fährt im Eilgang unter die Null.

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

**Nicht zurückgesetzt** werden das gewählte Koordinatensystem, die Längenkorrektur, die letzte Drehzahl (`S`) und
alles, was ein Programm an [Nullpunkten und Werkzeugen
verstellt](nullpunkte-und-werkzeuge.md#was-ein-programm-verstellen-kann) hat. Rechnet das nächste Programm damit, fragt
der Startdialog.

**Auch nicht zurückgesetzt** wird, wo die Achsen stehen. Am besten beginnt und endet jedes Programm mit
`G53 G0 Z0`: Damit fährt Z zuerst ganz nach oben. Sind zwei verschieden hohe Teile aufgespannt, liegen 15 mm über
dem flachen vielleicht mitten im hohen, und das kann der Startdialog nicht wissen.

> [!CAUTION]
> Nach einem Neustart ist die Längenkorrektur aus, und LinuxCNC weiß nicht mehr, welches Werkzeug steckt. Der Nullpunkt
> gilt aber weiter. Ein Programm ohne `G43`, das gestern stimmte, fährt dann um die ganze Werkzeuglänge zu tief. Deshalb
> zuerst das Werkzeug [mit Nummer und Länge nennen](nullpunkte-und-werkzeuge.md#welches-werkzeug-steckt), und am besten
> in jedes Programm `T… M6` und `G43` schreiben.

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
| `G73`, `G81`, `G82`, `G83`, `G85`, `G86`, `G89` | Bohrzyklen |
| `G74`, `G84` | Gewinde bohren, nur mit Ausgleichsfutter: Die Spindel kehrt um, und die Achse weiß nichts davon. Der Regler für den Vorschub wirkt dabei nicht. Der Startdialog fragt danach |
| `G64 P…` | erlaubte Abweichung an Ecken |
| `T… M6` | Werkzeug wechseln |
| `M3 S…`, `M4 S…`, `M5` | Spindel ein rechts, ein links, aus |
| `M7`, `M8`, `M9` | Kühlung |
| `M0`, `M1` | anhalten, bis jemand **„Fortsetzen“** hält. Spindel und Kühlung laufen weiter |
| `M2`, `M30` | Ende |

`G86` schaltet die Spindel unten aus und fährt sofort im Eilgang heraus, während sie noch ausläuft. Oben schaltet
es sie wieder ein. Ob sie bis zur nächsten Bohrung die Drehzahl erreicht, prüft die Steuerung nicht: Wer das
braucht, nimmt `G85`.

Jeden Befehl erklärt das [Handbuch von LinuxCNC](https://linuxcnc.org/docs/stable/html/gcode.html).

## Was gesperrt ist

**Schon beim Hochladen** lehnt der Service ab, was mit Fräsen nichts zu tun hat: `LOGOPEN`, `LOGAPPEND` und
`PROBEOPEN` schreiben Dateien, und manche Namen von Unterprogrammen führt LinuxCNC als Befehl des Rechners
aus.

**Beim Start** sperrt die Prüfung Befehle, mit denen die Maschine etwas anderes fahren würde, als die Vorschau
zeigt. Zum Beispiel:

| Gesperrt | Stattdessen |
|---|---|
| `M6` ohne `T`, `M61` im Programm | `T… M6` |
| eine Bewegung mit Vorschub in derselben Zeile wie `M6` | zwei Zeilen |
| Splines (`G5` und Verwandte) | Bögen oder kurze Geraden |
| `M98` mit `L` | `o100 repeat [5]` |
| ein voller Kreis nach bestimmten Halbkreisen | zwei Halbkreise |
| `G88` | `G85` oder `G89`. In LinuxCNC ist es nicht fertig |
| `G87` (Senken von unten) | einzelne Wege. Auch das ist nicht fertig |
| `M100` bis `M199` | gibt es hier nicht |
| kein `M2` oder `M30` am Ende | anhängen |

Der Dialog nennt Zeile und Grund. Die ganze Liste steht unter
[Programm laden, prüfen, starten](../service/steuerung.md#programm-laden-prüfen-starten).

> [!NOTE]
> Steht in einem Kommentar das Zeichen `<`, etwa `(Vorschub so < 500)`, hält der Service die Zeile manchmal für einen
> gesperrten Befehl und lehnt das Programm ab. Dann das Zeichen durch ein Wort ersetzen.

## Der Startdialog

![Der Startdialog](bilder/startdialog.png)

**„Start“** fährt nicht los, sondern prüft zuerst. Drei Arten von Ergebnissen gibt es:

| Anzeige | Bedeutung |
|---|---|
| **„Start gesperrt“** | So darf es nicht laufen. **„Abbrechen“**, Programm, Nullpunkt oder Werkzeugtabelle ändern, dann wieder **„Start“**. Ein geändertes Programm vorher neu laden |
| **„Vor dem Start bestätigen“** | Es kann richtig sein, aber das weiß nur ein Mensch. Jeden Punkt lesen und erst abhaken, wenn er stimmt |
| **„Hinweise“** | Gut zu wissen, hält nicht auf |

So sieht es aus, wenn etwas zu bestätigen ist. **„Programm starten“** geht erst, wenn jedes Häkchen gesetzt ist:

![Der Startdialog mit drei Fragen](bilder/startdialog-fragen.png)

Am häufigsten kommen diese:

| Der Dialog sagt | Woran es meist liegt |
|---|---|
| Eine Achse fährt weiter als erlaubt | Der Nullpunkt liegt zu nah am Rand, oder die Werkzeuglänge stimmt nicht |
| Ein Werkzeug steht nicht in der Tabelle | In der Ansicht **„Werkzeuge“** anlegen |
| Ein Werkzeug hat die Länge 0 | Länge messen und eintragen. Wer damit Z gesetzt hat, setzt Z danach neu. Mit einem einzigen Werkzeug ohne `G43` fragt der Dialog nur einmal nach jedem Neustart |
| Das Programm rechnet ohne die Länge des Werkzeugs | Es fehlt ein `G43`, oder es kommt erst nach der ersten Fahrt hinab. Bestätigen nur, wenn Z ohne Längenkorrektur mit genau diesem Werkzeug auf 0 gesetzt ist. Wer wie hier [Z einrichtet](nullpunkte-und-werkzeuge.md#z-einrichten-schritt-für-schritt), bricht ab und ergänzt `G43` |
| Das Programm fährt zuerst zur Seite, in der Höhe, in der das Werkzeug jetzt steht | Das Werkzeug steht tief, vielleicht noch im Werkstück. Abbrechen, Z nach oben fahren, neu prüfen |
| Der letzte Lauf ist abgebrochen, und Z war seither nicht ganz oben | Der Fräser steckt vielleicht noch im Werkstück. Abbrechen, Z **ganz** nach oben fahren, neu prüfen. Danach fragt der Dialog nicht mehr |
| Das Programm legt seinen Nullpunkt dorthin, wo die Maschine beim Start steht | Es beginnt mit `G92` oder `G10 L20`. Bestätigen nur, wenn die Spitze jetzt genau an dieser Stelle steht |
| Zuletzt galt ein anderes Koordinatensystem | Jedes Ende mit `M2` oder `M30` stellt auf `G54` zurück, ein „Stopp“ nicht. Das richtige wählen und neu prüfen |
| Das Programm arbeitet in G54, von Hand gewählt oder gesetzt ist zuletzt G55 | Das Programm wählt sein Koordinatensystem selbst, und der Nullpunkt ist vielleicht im falschen gesetzt. Ist er aus Versehen in G55 gelandet, stimmt auch G55 nicht mehr. Dann beide neu setzen |
| Alles ist verschoben (G52 oder G92) | Ein früheres Programm hat das stehen lassen: in MDI `G92.1` eingeben und neu prüfen. Oder jemand hat die Verschiebung in MDI eingegeben. Sie wirkt in jedem Koordinatensystem, deshalb fragt der Dialog in jedem einmal. Stimmt sie für dieses Teil, bestätigen. Der Satz sagt auch, ob dieses Programm sie zurücknimmt. „Am Ende zurück“ heißt: Es fräst mit ihr, und für das nächste Teil gilt sie nicht mehr. „Nicht zurück“ heißt: Sie bleibt, auch nach `M30` |
| Für G54 galt zuletzt eine andere Verschiebung | Mit ihr ist der Nullpunkt gesetzt oder schon einmal gefräst worden. Dieses Programm, ein früheres oder jemand in MDI hat sie zurückgenommen oder geändert. Nennt der Satz eine Zeile mit `G52`, gilt sie damit wieder. Sonst den Nullpunkt mit den Knöpfen neu setzen und neu prüfen |
| Für G54 galt die Verschiebung schon | Jemand hat sie noch einmal eingegeben, oder die Steuerung ist neu gestartet. Der Nullpunkt liegt, wo er zuletzt war. Wer für das nächste Teil noch einmal so viel weiter will, nullt dort neu |
| Mit G92 genullt ist G54, in G55 liegt die Null woanders | Nach jedem Programm gilt `G54`. Wer dann mit `G92` am Teil für G55 nullt, hat G54 genullt. `G92.1` eingeben, G55 wählen und dort mit den Knöpfen nullen |
| In G54 fräst dieses Programm nicht | Es fährt dort nur hoch, an oder zur Seite. Die Frage davor gilt trotzdem, denn das Werkzeug kommt an eine andere Stelle als erwartet. Sie kommt wieder, bis in G54 jemand nullt oder ein Programm fräst |
| Eingegeben oder bestätigt war eine andere Verschiebung | Sie gilt nicht mehr. Ein Programm hat sie zurückgenommen, oft gleich an seinem Anfang, oder jemand in MDI, etwa mit `G92.1` nach dem Messen. `G52` und `G92` ersetzen einander. Soll sie gelten, die genannte Zeile in MDI eingeben und neu prüfen. Nennt der Satz mehrere, die für dieses Teil. Stimmt, was jetzt gilt, bestätigen |
| Ob eine Verschiebung gelten soll, ist unklar | Eine Zeile dazu in MDI lief nicht bis zum Ende, oder es ist der erste Start nach einem Update. Der Satz nennt, was jetzt gilt. Stimmt es, bestätigen. Sonst in MDI `G92.1` oder das richtige `G52` eingeben und neu prüfen |
| Ein Nullpunkt liegt wieder, wo er zuletzt genullt oder gefräst wurde | Im letzten Startdialog lag er noch woanders. Wer damit gerechnet hat, nullt neu. Wer das alte Teil noch einmal fräst, bestätigt |
| Ein Nullpunkt ist verstellt | Ein früheres Programm hat ihn geändert. Neu setzen und neu prüfen. [Mehr dazu](nullpunkte-und-werkzeuge.md#was-ein-programm-verstellen-kann) |
| Ob ein Nullpunkt stimmt, ist unklar | Als er gesetzt wurde, galt noch eine Drehung aus einem Programm oder die Länge eines anderen Werkzeugs. Oder die Zeile in MDI hat mit `#` gerechnet oder lief nicht zu Ende. Nach manchem Update fragt der Dialog das in jedem Koordinatensystem einmal. Den Nullpunkt mit den Knöpfen neu setzen und neu prüfen. Wer sicher ist, dass er stimmt, bestätigt |
| LinuxCNC rechnet bei einem Werkzeug anders als die Werkzeugtabelle | Eine Zeile mit `G10 L1` hat Länge oder Durchmesser geändert, in einem Programm oder in MDI. Nachmessen und unter **„Werkzeuge“** die richtigen Werte speichern. Ist Z seither mit diesem Werkzeug gesetzt, auch Z neu setzen. Dann neu prüfen |
| Das Programm schaltet die Spindel ein, ohne vorher eine Drehzahl zu nennen | Vor `M3` oder `M4` fehlt das `S`. Es gälte die letzte Drehzahl, vielleicht die eines viel kleineren Fräsers. Im Programm ergänzen und neu laden |
| Verfahrweg und Werkzeuge sind nicht geprüft | Das Programm ist fehlerhaft, endlos oder zu groß. Wer das bestätigt, startet **ohne jede Prüfung**. Nach verstellten Nullpunkten und Verschiebungen fragt der Dialog dann bei jedem Start |
| Laut Steuerung ist kein Werkzeug in der Spindel | So ist es nach jedem Neustart. Das Werkzeug [mit Nummer und Länge nennen](nullpunkte-und-werkzeuge.md#welches-werkzeug-steckt). Gefragt wird nur, wenn das Programm mit `G43` arbeitet oder in der Tabelle eine Länge steht |

Rät der Dialog, einen Nullpunkt neu zu setzen, nennt er auch das Koordinatensystem, das man dafür zuerst wählt.
Denn nach jedem Programm gilt `G54`, und die Knöpfe setzen nur den Nullpunkt, der gerade gilt.

Nach der Prüfung darf sich nichts ändern. Bewegt jemand eine Achse oder setzt einen Nullpunkt, ist sie
ungültig, und der Dialog verlangt eine neue.

**Was die Prüfung nicht weiß:** wo Spannmittel und Rohteil sind, ob das richtige Werkzeug steckt, ob die
Längen in der Tabelle stimmen und ob Vorschub und Drehzahl zum Werkstoff passen. Ob der Fräser frei steht,
schließt sie nur aus dem Programm. **Vor jedem Start selbst hinsehen.**

## Im Lauf

- **Gefahren wird die Kopie vom Laden.** Wer das Original ändert, muss neu laden.
- **Die Restzeit** ist geschätzt. Im Simulator war sie meist 5 bis 20 % zu kurz, bei Gewinden mit `G33` viel
  zu lang. Werkzeugwechsel zählen nicht mit.
- **Verlässt eine Achse den geprüften Bereich,** hält die Maschine an. Das darf nie vorkommen. Protokoll
  speichern und melden.

## Nach dem Ende

Spindel und Kühlung sind aus, es gelten wieder Millimeter und absolute Maße. Nach `M2` oder `M30` steht das
Koordinatensystem auf `G54`, auch wenn das Programm ein anderes benutzt hat.

Nach einem **„Stopp“** sind Spindel und Kühlung ebenfalls aus. Das Koordinatensystem bleibt aber das, welches
zuletzt galt.

Alles andere, was das Programm an Nullpunkten geändert hat, bleibt in beiden Fällen stehen. Rechnet das nächste
Programm damit, [fragt der Startdialog](nullpunkte-und-werkzeuge.md#was-ein-programm-verstellen-kann).

> [!CAUTION]
> **Vor einem neuen Start zuerst Z ganz nach oben fahren.** Das Programm beginnt wieder mit der ersten Zeile, und zwar dort, wo
> die Achsen gerade stehen. Steckt der Fräser noch im Material, fährt er quer durch das Werkstück. Der Startdialog fragt so
> lange danach, bis Z einmal ganz oben war. Wo das Werkstück ist, weiß er nicht.

Mitten im Programm einsteigen geht nicht.
