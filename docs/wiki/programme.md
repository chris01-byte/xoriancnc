# Programme

*[Zur Startseite des Wikis](README.md)*

Ein Programm ist eine Textdatei mit G-Code. Jede Zeile sagt der Maschine, was sie als Nächstes tut. Diese
Seite nennt, was XorianCNC davon annimmt, was es ablehnt und warum.

- [Regeln für die Datei](#regeln-für-die-datei)
- [Hochladen und bearbeiten](#hochladen-und-bearbeiten)
- [Programme aus CAM](#programme-aus-cam)
- [Was am Anfang jedes Programms gilt](#was-am-anfang-jedes-programms-gilt)
- [Befehle](#befehle)
- [Was gesperrt ist](#was-gesperrt-ist)
- [Der Startdialog](#der-startdialog)
- [Sicher anfahren](#sicher-anfahren)
- [Probelauf](#probelauf)
- [Im Lauf](#im-lauf)
- [Nach dem Ende](#nach-dem-ende)

## Regeln für die Datei

| Regel | Grund |
|---|---|
| höchstens 1 MiB | Mehr nimmt der Service zurzeit nicht an |
| Name aus Buchstaben, Ziffern, Punkt, Strich und Unterstrich, ohne Leerzeichen und Umlaute, höchstens 128 Zeichen, vorn ein Buchstabe oder eine Ziffer | Andere nimmt der Service nicht. Der Bildschirm schlägt dann einen passenden vor: Aus „Halter für Ö-Ring.nc“ wird `Halter-fuer-Oe-Ring.nc` |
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
> Es hebt die Längenkorrektur auf und fährt im Eilgang unter die Null.

## Hochladen und bearbeiten

**„Programm hochladen“** legt eine Datei vom Rechner an der Maschine ab. Gibt es dort schon ein Programm mit diesem
Namen, fragt der Bildschirm, bevor er es ersetzt. Im CAM heißt leicht jedes Teil `1001.nc`: Dann lieber **„Abbrechen“**
und die Datei vorher umbenennen. Umlaute und Leerzeichen im Namen nimmt der Service nicht. Der Bildschirm schlägt dann einen
Namen ohne sie vor.

**„Bearbeiten“** öffnet das gewählte Programm in einem Editor mit Zeilennummern. Gespeichert ist darin nichts, bevor
jemand **„Speichern“** drückt:

![Nach „Prüfen“ zeigt der Editor, wo das Programm zum ersten Mal schneidet](bilder/editor.png)

| Taste | Wirkung |
|---|---|
| **„Prüfen“** | liest den Text, ohne ihn zu speichern. Ein Fehler steht mit Zeile da. Ohne Fehler steht da, **wo es zum ersten Mal schneidet**, mit Zeile, X, Y und Nullpunkt. Daneben liegt eine Taste, die dorthin springt. Heißt es, es schneide nirgends, ist Z meist noch nicht genullt: Die Null liegt dann ganz oben, und dort fährt das Programm nur durch die Luft |
| **„Suchen und ersetzen“** | öffnet über dem Text zwei Felder |
| **„Speichern“** | ersetzt das Programm, das man geöffnet hat |
| **„Speichern unter“** | legt es unter einem anderen Namen ab. Gibt es ihn schon, kommt eine Rückfrage |
| **„Verwerfen“** | schließt den Editor. Ist etwas geändert, erst nach einer Rückfrage |

> [!TIP]
> Die Stelle des ersten Schnitts zeigt schnell, ob das Programm zum Teil passt. Liegt sie 300 mm daneben, stimmt im CAM
> der Nullpunkt nicht.

**Was noch nicht gespeichert ist, bleibt stehen,** auch wenn man die Ansicht wechselt oder die Seite neu lädt. Erst mit
dem Fenster ist es weg, oder wenn der Strom ausfällt.

**Hat inzwischen jemand anderes dasselbe Programm geändert,** in einem zweiten Fenster oder mit einem eigenen Programm,
ersetzt es niemand aus Versehen. Beim Speichern und beim Löschen steht dann da, dass dort etwas anderes steht. Wer
nachsehen will, was, nimmt **„Abbrechen“** und **„Speichern unter“** mit einem neuen Namen. Dann lassen sich beide in Ruhe
vergleichen.

**Das geladene Programm** darf man auch ändern. Gefahren wird weiter die Kopie vom Laden. Die Änderung gilt erst, wenn es
neu geladen ist.

Ein Programm mit mehr als 20 000 Zeilen lässt sich hier nur ansehen und laden. Jeder Anschlag hielte sonst den Bildschirm
auf, und mit ihm „Stopp“.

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

**Eine Drehzahl gilt danach keine mehr,** auch nicht nach „Stopp“, Not-Aus oder einem Tippfehler in MDI: Lehnt LinuxCNC
eine Zeile ab, hält es alles an, auch die Spindel. Nach einem Werkzeugwechsel in MDI gilt nur eine, die in derselben Zeile
steht, auch wenn man das Werkzeug von Hand einsetzt und mit `M61` nennt. Zu jedem `M3` gehört ein `S`, im Programm wie in MDI, und zu jedem neuen Werkzeug
ein neues, etwa `T2 M6` und dann `M3 S12000`. Eine Spindel, die sich nur ein- und ausschalten lässt, braucht keines,
solange niemand `S0` eingibt.

> [!WARNING]
> **Kein Punkt zwischen die Tausender:** `S12.000` sind für LinuxCNC zwölf Umdrehungen in der Minute, und der Fräser
> bricht beim ersten Vorschub ab. MDI nimmt so eine Zahl nicht an, bei einem Programm fragt der Startdialog.

**Drei Dinge gibt es nur in Programmen,** denn dort fragt vorher der Startdialog:

- `M70`, `M72` und `M73`, die eine gemerkte Spindel sofort wieder einschalten.
- Drehzahlen, die das Profil nicht hat oder die erst LinuxCNC ausrechnet, etwa `S[6000*2]`. Es nimmt still die nächste,
  die es an dieser Spindel gibt: Ein großer Fräser liefe mit 6000 statt mit 500.
- Unterprogramme aus einer Datei, in der irgendwo ein Werkzeugwechsel (`M6` oder `M61`) oder so eine Drehzahl steht, etwa
  `o<wechsel> call [2] [6000]`. Zwei Wege führen daran vorbei. Entweder Wechsel, `G43` und `M3 S6000` einzeln eingeben.
  Oder eine eigene Datei anlegen und starten: das Unterprogramm, darunter den Aufruf, darunter `M2`. **Nie den Aufruf an ein
  fertiges Programm hängen:** Dann fräst zuerst dieses los, und hinter seinem `M30` kommt der Aufruf gar nicht mehr
  dran. Danach ist die Spindel aus, wie nach jedem Programm, also `M3 S6000` eingeben. Andere Unterprogramme, etwa zum
  Antasten, am besten in eine eigene Datei ohne `M6` und ohne `S` legen: Von dort gehen sie auch in MDI. Bei einem
  Relais ohne Drehrichtung gibt es diese Grenze nicht.

**Nicht zurückgesetzt** werden das gewählte Koordinatensystem, die Längenkorrektur und alles, was ein Programm an
[Nullpunkten und Werkzeugen verstellt](nullpunkte-und-werkzeuge.md#was-ein-programm-verstellen-kann) hat. Rechnet das
nächste Programm damit, fragt der Startdialog.

**Auch nicht zurückgesetzt** wird, wo die Achsen stehen. Am besten beginnt jedes Programm so: erst ganz nach oben,
dann über das Teil, dann hinab.

```gcode
G53 G0 Z0      (Z ganz nach oben)
G0 X0 Y0       (über das eigene Teil)
G0 Z5          (erst jetzt hinab)
```

Beginnt es stattdessen mit `G0 Z5`, kommt es dort herunter, wo das Werkzeug gerade steht. Sind zwei verschieden hohe
Teile aufgespannt, ist das vielleicht mitten im hohen. Der Startdialog fragt dann, soweit er weiß,
[was auf dem Tisch steht](nullpunkte-und-werkzeuge.md#mehrere-teile). Mit [„Sicher anfahren“](#sicher-anfahren) fährt
die Maschine vorher selbst ganz nach oben und über das Teil.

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
aus. Der Bildschirm nennt die Zeile, und im Editor ist sie markiert.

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
| ein Vorschub mit `S0`, oder ohne `S`, wenn zurzeit keines gilt | eine Drehzahl nennen. Die Spindel bliebe sonst stehen. Nur eine, die sich bloß ein- und ausschalten lässt, kommt ohne `S` aus |
| `G96` | `G97` und `S` in U/min. `G96` rechnet die Drehzahl aus dem Abstand zu X0, das ist für Drehmaschinen |
| `M53 P0` | weglassen. Es nähme den Achsen die geregelte Bremse, falls die Steuerung ausfällt |
| kein `M2` oder `M30` am Ende | anhängen |

Der Dialog nennt Zeile und Grund. Die ganze Liste steht unter
[Programm laden, prüfen, starten](../service/steuerung.md#programm-laden-prüfen-starten).

> [!NOTE]
> Steht in einem Kommentar das Zeichen `<`, etwa `(Vorschub so < 500)`, hält der Service die Zeile manchmal für einen
> gesperrten Befehl und lehnt das Programm ab. Dann das Zeichen durch ein Wort ersetzen: „(Vorschub unter 500)“. Der
> Grund steht dabei, und zu suchen braucht man die Zeile nicht.

![Eine gesperrte Zeile ist im Editor markiert, und darüber steht, was hilft](bilder/editor-gesperrt.png)

## Der Startdialog

![Der Startdialog](bilder/startdialog.png)

**„Start“** fährt nicht los, sondern prüft zuerst. Drei Arten von Ergebnissen gibt es:

| Anzeige | Bedeutung |
|---|---|
| **„Start gesperrt“** | So darf es nicht laufen. **„Abbrechen“**, Programm, Nullpunkt oder Werkzeugtabelle ändern, dann wieder **„Start“**. Ein geändertes Programm vorher neu laden |
| **„Vor dem Start bestätigen“** | Es kann richtig sein, aber das weiß nur ein Mensch. Jeden Punkt lesen und erst abhaken, wenn er stimmt |
| **„Hinweise“** | Gut zu wissen, hält nicht auf |

So sieht es aus, wenn etwas zu bestätigen ist. **„Programm starten“** geht erst, wenn jedes Häkchen gesetzt ist:

![Der Startdialog mit mehreren Fragen](bilder/startdialog-fragen.png)

Am häufigsten kommen diese:

| Der Dialog sagt | Woran es meist liegt |
|---|---|
| Eine Achse fährt weiter als erlaubt | Der Nullpunkt liegt zu nah am Rand, oder die Werkzeuglänge stimmt nicht |
| Ein Werkzeug steht nicht in der Tabelle | In der Ansicht **„Werkzeuge“** anlegen |
| Ein Werkzeug hat die Länge 0 | Länge messen und eintragen. Wer damit Z gesetzt hat, setzt Z danach neu. Mit einem einzigen Werkzeug ohne `G43` fragt der Dialog nur einmal nach jedem Neustart |
| Das Programm rechnet ohne die Länge des Werkzeugs | Es fehlt ein `G43`, oder es kommt erst nach der ersten Fahrt hinab. Bestätigen nur, wenn Z ohne Längenkorrektur mit genau diesem Werkzeug auf 0 gesetzt ist. Wer wie hier [Z einrichtet](nullpunkte-und-werkzeuge.md#z-einrichten-schritt-für-schritt), bricht ab und ergänzt `G43` |
| Das Programm fährt zuerst zur Seite, in der Höhe, in der das Werkzeug jetzt steht | Das Werkzeug steht tief, vielleicht noch im Werkstück. [„Sicher anfahren“](#sicher-anfahren) wählen, oder abbrechen, Z nach oben fahren, neu prüfen |
| Z in G54 ist mit T… genullt. Da war es … mm lang, jetzt sind es … mm | Jemand hat die Länge seither um mehr als 0,5 mm kürzer eingetragen oder unter „Vergleichen“ die Maße der Tabelle genommen. Ist es noch derselbe Fräser, stimmt entweder die Länge nicht oder der Nullpunkt, und er kommt zu tief. Abbrechen, Z mit diesem Werkzeug neu setzen, neu prüfen. Steckt unter der Nummer ein anderer, kürzerer Fräser, bestätigen |
| Hier hat zuletzt „…“ gefräst, oder jemand hat genullt, und dieses Programm fährt daran vorbei | Es kommt dort tiefer, als bisher Luft war. [Steht das Teil noch da](nullpunkte-und-werkzeuge.md#mehrere-teile), [„Sicher anfahren“](#sicher-anfahren) wählen. Ist es weg, darunter [ankreuzen, was noch dasteht, und halten](nullpunkte-und-werkzeuge.md#mehrere-teile). Selten fragt der Dialog danach, wenn jedes Teil in X, Y und Z neu genullt wird und jedes Programm mit `G53 G0 Z0`, dann `G0 X… Y…` beginnt |
| An einer Kante dieses Teils stand die Spitze beim Nullen höher, als dieses Programm darüber fährt | Meist ist das neue Teil höher als das vorige, und Z ist noch nicht neu genullt. Abbrechen, Z an diesem Teil nullen, neu prüfen |
| Hier fährt es über sein eigenes Teil, bevor es daran fräst | Später fährt es dort höher. Vielleicht hat das Programm zwei verschieden hohe Teile, und das Werkzeug steht vom letzten Mal über dem hohen. [„Sicher anfahren“](#sicher-anfahren) wählen |
| Hier fährt es über ein Teil, an dem es davor selbst gefräst hat | Das Programm hat zwei verschieden hohe Teile, und nach dem ersten fährt es gleich auf die Höhe des zweiten. So passiert es leicht, wenn man zwei Programme hintereinander kopiert. Im Programm vor `G55` ein `G53 G0 Z0` einfügen und neu laden |
| Der Service weiß nicht, was auf dem Tisch steht | So ist es beim allerersten Programm, nach einem Update, einem Stromausfall oder wenn mehr als 60 Teile dazugekommen sind. Nachsehen, ob auf dem Weg etwas Höheres steht, und bestätigen. Er fragt das nur einmal |
| Der letzte Lauf ist abgebrochen, und Z war seither nicht ganz oben | Der Fräser steckt vielleicht noch im Werkstück. [„Sicher anfahren“](#sicher-anfahren) wählen, oder abbrechen, Z **ganz** nach oben fahren, neu prüfen. Danach fragt der Dialog nicht mehr |
| „Sicher anfahren“ oder ein Probelauf geht hier nicht | Das Programm zählt von dort aus, wo das Werkzeug beim Start steht, es tastet an, oder es schneidet nirgends. [Warum das nicht geht](#sicher-anfahren) |
| Hier fährt das Werkzeug ganz oben über eine Stelle, an der zuletzt „…“ gefräst hat | Höher geht es nicht, und trotzdem reicht das Werkzeug dort in das Teil. Das Teil wegnehmen, ein kürzeres Werkzeug einsetzen oder von Hand außen herumfahren. Ist es schon weg, darunter [ankreuzen, was noch dasteht, und halten](nullpunkte-und-werkzeuge.md#mehrere-teile) |
| Hier fährt das Werkzeug ganz oben über das Teil, an dem dieses Programm fräst | Dasselbe mit dem eigenen Teil: Dieses Werkzeug ist zu lang dafür. Ein kürzeres einsetzen oder das Teil tiefer spannen. Im Probelauf geht es um das Werkzeug, das jetzt steckt |
| Das Programm legt seinen Nullpunkt dorthin, wo die Maschine beim Start steht | Es beginnt mit `G92` oder `G10 L20`. Bestätigen nur, wenn die Spitze jetzt genau an dieser Stelle steht |
| Zuletzt galt ein anderes Koordinatensystem | Jedes Ende mit `M2` oder `M30` stellt auf `G54` zurück, ein „Stopp“ nicht. Das richtige wählen und neu prüfen |
| Das Programm arbeitet in G54, von Hand gewählt oder gesetzt ist zuletzt G55 | Das Programm wählt sein Koordinatensystem selbst, und der Nullpunkt ist vielleicht im falschen gesetzt. Ist er aus Versehen in G55 gelandet, stimmt auch G55 nicht mehr. Dann beide neu setzen |
| Jetzt gilt G55, nicht G54. Beim Wechseln gab es eine Fehlermeldung | Eine Zeile wie `G55 G0 X500` ist gescheitert oder gestoppt worden, und das neue Koordinatensystem gilt vielleicht trotzdem. Das richtige wählen und neu prüfen |
| Es gilt eine Verschiebung (G52 oder G92) | Der Start ist gesperrt. In MDI `G92.1` eingeben und neu prüfen. [Warum, und wie es ohne geht](nullpunkte-und-werkzeuge.md#programme-starten-nur-ohne-verschiebung) |
| Es gilt eine Verschiebung. Dieses Programm fährt ohne sie | Nur ein Hinweis, der Start ist frei. Es nimmt sie selbst zurück, etwa mit `G92.1` am Anfang, oder setzt eine eigene. Andere Programme starten erst wieder, wenn sie weg ist |
| In MDI oder von einem Programm ist eine Verschiebung gesetzt oder zurückgenommen worden | Dieses Programm fährt ohne sie, wie jedes. Liegt das Teil dort, wo der Nullpunkt gesetzt ist, bestätigen. Sonst neu setzen und neu prüfen. Die Frage kommt in jedem Koordinatensystem einmal |
| Ein Nullpunkt ist verstellt | Der Dialog nennt, wodurch: ein Programm, eine Zeile in MDI oder „Zurücknehmen“. Stimmt er so, bestätigen. Sonst die Änderung unter **„Einrichten“**, **„Nullpunkte“** [zurücknehmen](nullpunkte-und-werkzeuge.md#verlauf-ansehen-und-zurücknehmen) oder den Nullpunkt neu setzen, dann neu prüfen |
| Ein Nullpunkt liegt, wo er zuletzt genullt oder gefräst wurde | Dazwischen stand in einem Startdialog etwas anderes, oder jemand hat in MDI eine Zeile mit `G10` eingegeben. Wer mit etwas anderem rechnet, setzt ihn neu. Wer das alte Teil noch einmal fräst, bestätigt |
| Ob ein Nullpunkt stimmt, ist unklar | Beim Nullen galt eine Verschiebung, eine Drehung aus einem Programm oder die Länge eines anderen Werkzeugs, oder es kam nicht bis zum Ende. Nach manchem Update fragt der Dialog das in jedem Koordinatensystem einmal. Den Nullpunkt mit den Knöpfen neu setzen und neu prüfen. Wer sicher ist, dass er stimmt, bestätigt |
| Der Rechner ist ausgegangen, ohne dass die Steuerung beendet war | Vielleicht fehlt der Nullpunkt, der zuletzt gesetzt wurde. Mit dem Werkzeug an eine bekannte Stelle fahren und nachsehen. Stimmt er, bestätigen. Die Frage kommt in jedem Koordinatensystem einmal |
| Im Profil ist an einer Achse geändert, wovon Maschinenkoordinaten abhängen | Dieselbe Stelle liegt danach vielleicht woanders. Genauso nachsehen und bestätigen oder neu setzen |
| In G54 fährt dieses Programm vielleicht nur, ohne zu fräsen | Es fährt dort hoch, an oder zur Seite. Vom Teil sieht man dabei nichts. Deshalb kommt die Frage wieder, bis in G54 jemand nullt oder ein Programm fräst |
| LinuxCNC rechnet bei einem Werkzeug anders als die Werkzeugtabelle | Eine Zeile mit `G10 L1` hat Länge oder Durchmesser geändert, in einem Programm oder in MDI. Unter **„Werkzeuge“** auf **„Vergleichen“** drücken und wählen, welche Maße gelten. Ist Z seither mit diesem Werkzeug gesetzt, auch Z neu setzen. Dann neu prüfen |
| Ab hier fährt das Programm im Vorschub, und die Spindel steht | Es fehlt ein `M3`. Am häufigsten nach einem Werkzeugwechsel, denn `M6` schaltet die Spindel aus. Der Dialog nennt, wo sie zuletzt ausging. In einer Schleife steht diese Zeile oft weiter unten, und beim zweiten Durchgang fehlt das `M3`. Im Programm ergänzen und neu laden. Bestätigen nur, wenn das Werkzeug keine Spindel braucht, etwa ein Schleppmesser oder ein Taster, oder wenn es von dort bis zum nächsten `M3` nur durch die Luft geht, nicht nur in der genannten Zeile. Wie hoch das Teil ist, weiß der Dialog nicht. **Nennt er weitere Zeilen, jede ansehen:** An der nächsten steht der Fräser vielleicht im Teil. Wer mit `G0` parkt statt mit `G1`, wird nicht gefragt |
| Ab hier fährt das Programm im Vorschub, bevor es die Spindel einschaltet | Dasselbe am Anfang. Hat die Spindel nur ihren eigenen Schalter, erst einschalten, dann bestätigen. Besser ist [ein Relais](maschinenprofil.md#die-spindel): Sonst schaltet „Stopp“ sie nicht aus |
| Hier dreht sich die Spindel mit T99, dem Taster | Der Start ist gesperrt, denn sie risse ihn ab. Nach dem [Antasten](antasten.md) steckt er noch. Den Fräser einsetzen, unter **„Werkzeuge“** mit **„Was steckt?“** nennen und neu prüfen |
| Hier fährt das Programm im Vorschub, mit T99, dem Taster | Auch das ist gesperrt. Das Programm drückte ihn wie einen Fräser in das Teil, etwa an einer Spindel mit eigenem Schalter, zu der kein `M3` gehört. Den Fräser einsetzen und nennen. Ein Programm, das mit ihm antastet, ist nicht betroffen |
| Das Programm schaltet die Spindel ein, ohne eine Drehzahl zu nennen | Zu `M3` oder `M4` fehlt das `S`. Es gälte die letzte, die jemand in MDI eingegeben hat, vielleicht für einen viel kleineren Fräser. Gilt keine, ist der Start gesperrt. Im Programm ergänzen und neu laden |
| Ab hier dreht die Spindel mit einer Drehzahl, die vor dem letzten Werkzeugwechsel genannt ist | Für einen großen Fräser ist sie vielleicht viel zu hoch. Meist nennt das Programm nach dem Wechsel kein neues `S`: Zu jedem `M3` eines dazuschreiben, auch wenn es gleich bleibt. Oder in einem Unterprogramm steht `M73`: Dann gilt nach dem Aufruf wieder das alte, auch wenn darin das richtige steht. `M3 S…` gehört dann hinter den Aufruf, ebenso hinter ein `M72`. Danach neu laden |
| Ab hier dreht die Spindel in der Richtung, die vor dem letzten Werkzeugwechsel galt | `M72` oder `M73` holt auch `M3` oder `M4` zurück. Das richtige mit seinem `S` hinter das `M72` oder hinter den Aufruf schreiben und neu laden |
| Schneller oder langsamer läuft diese Spindel laut Profil nicht | LinuxCNC nimmt die nächste erlaubte Drehzahl. Ein kleiner Fräser dreht dann vielleicht zu langsam und bricht, ein Gewindebohrer viel zu schnell. Passt sie, bestätigen |
| `S…` sind für LinuxCNC … U/min, nicht … | Im Programm steht wohl `S12.000` statt `S12000`. Die Zahl ohne Punkt schreiben und neu laden. Kommt sie aus dem CAM-Programm, dort im Postprozessor die Tausendertrennung abschalten |
| Welche Drehzahl hier gilt, rechnet erst LinuxCNC aus | Gleich danach war sie nicht mehr zu erkennen, meist weil `M72` oder `M73` die alte zurückholt. Das `S` in eine eigene Zeile davor schreiben und neu laden |
| Diese Spindel lässt sich nur ein- und ausschalten | Am Drehknopf der Spindel die Drehzahl einstellen, die das Programm verlangt, dann bestätigen |
| Verfahrweg, Werkzeuge und Spindel sind nicht geprüft | Das Programm ist fehlerhaft, endlos oder zu groß. Wer das bestätigt, startet **ohne jede Prüfung**. Nach verstellten Nullpunkten fragt der Dialog dann bei jedem Start, und mit einer Verschiebung startet es gar nicht |
| Laut Steuerung ist kein Werkzeug in der Spindel, oder: Nach einem Neustart hält die Steuerung die Spindel für leer | Steckt eines, es unter **„Werkzeuge“** mit **„Was steckt?“** [nennen](nullpunkte-und-werkzeuge.md#welches-werkzeug-steckt) und neu prüfen. Gefragt wird nur, wenn das Programm mit `G43` arbeitet oder in der Tabelle eine Länge steht |

Rät der Dialog, einen Nullpunkt neu zu setzen, nennt er auch das Koordinatensystem dazu. Nach jedem Programm gilt
`G54`. Benutzt man mehrere, fragt das Fenster beim Nullen deshalb, welches gemeint ist.

Nach der Prüfung darf sich nichts ändern. Bewegt jemand eine Achse oder setzt einen Nullpunkt, ist sie
ungültig, und der Dialog verlangt eine neue.

**Was die Prüfung nicht weiß:** wo Spannmittel und Rohteil sind, ob das richtige Werkzeug steckt, ob die
Längen in der Tabelle stimmen und ob Vorschub und Drehzahl zum Werkstoff passen. Ob der Fräser frei steht,
schließt sie nur aus dem Programm. **Vor jedem Start selbst hinsehen.**

## Sicher anfahren

![Der Startdialog mit der Wahl „Sicher anfahren“](bilder/sicher-anfahren.png)

Die meisten Programme beginnen mit `G0 Z5`. Der Fräser kommt dann dort herunter, wo er gerade steht, und fährt erst
danach zu seinem Teil. Steht er noch über einem höheren Teil, fährt er hinein.

Im Startdialog lässt sich deshalb wählen, wie die Maschine zum Programm kommt:

| Wahl | Was geschieht |
|---|---|
| **„Von hier aus“** | Das Programm beginnt sofort, dort, wo das Werkzeug steht |
| **„Sicher anfahren“** | Zuerst fährt Z ganz nach oben. Dann fahren X und Y über die Stelle, an der das Programm zum ersten Mal schneidet. Erst dort beginnt es |

Der Dialog nennt die Stelle und prüft noch einmal, jetzt von dort aus. Gut die Hälfte der Fragen nach anderen Teilen
fällt damit weg. Was er dann noch fragt, liegt meist mitten im Programm. **„Anfahren und starten“** fährt los.
**„Pause“** hält auch diesen Weg an, und **„Fortsetzen“** führt ihn weiter.

> [!CAUTION]
> **Nach oben muss das Werkzeug frei sein.** Z fährt gerade hinauf, gleich was über dem Fräser ist. Steckt etwa ein
> T-Nutenfräser in seiner Nut, zuerst von Hand herausfahren.

**Ganz oben ist nicht immer hoch genug.** Ein langes Werkzeug reicht vielleicht selbst dort noch in ein hohes Teil,
vielleicht sogar in das eigene. Kennt der Service das Teil, fragt der Dialog danach. Spannmittel kennt er nicht: Da
hilft nur hinsehen.

**Nicht immer geht es:**

- Zählt das Programm von dort aus, wo das Werkzeug beim Start steht, fräste es von woanders an einer anderen Stelle.
  Meist sind das Programme mit `G91`, `G92` oder `G10 L20` am Anfang. Tastet es zuerst genau dort an, etwa auf einer
  Antastplatte, träfe es sie nicht. Der Dialog sagt es, und man fährt von Hand dorthin.
- Steckt der Taster in der Spindel, führe er im Eilgang über den Tisch. Erst einen Fräser einsetzen.
- Schneidet es nirgends oder lässt es sich nicht vorausberechnen, gibt es die Wahl gar nicht.

## Probelauf

![Ein Probelauf: Z ist gesperrt, X und Y fahren](bilder/probelauf.png)

Ein Probelauf fährt ein Programm ab, ohne zu fräsen. Z fährt ganz nach oben und bleibt dort gesperrt. X und Y fahren wie
im echten Lauf. Spindel und Kühlung bleiben aus. So sieht man vor dem ersten Span, ob das Programm an der richtigen
Stelle arbeitet.

1. Nullpunkt setzen und das Programm laden, so wie sonst auch.
2. In der Ansicht **„Ausführen“** die Taste **„Probelauf“** drücken. Der Dialog prüft das Programm.
3. **„Probelauf starten“** drücken. Zuerst fährt nur Z, ganz nach oben. Dann ist es gesperrt, oben links steht
   **„Probelauf“**, und X und Y fahren los.
4. Am Ende steht kurz „Z wird entsperrt“ da. Es fährt nichts mehr, LinuxCNC rechnet sich nur wieder nach oben. Dann
   heißt das Programm **„Nur geprobt“**: Gefräst ist nichts. Der echte Lauf beginnt wie immer mit **„Start“**.

![Der Dialog vor einem Probelauf](bilder/probelauf-dialog.png)

| Ein Probelauf zeigt | Er zeigt nicht |
|---|---|
| wo das Programm in X und Y arbeitet und in welcher Reihenfolge | wie tief es geht. Das zeigt nur die Bahnvorschau |
| ob das Werkzeug, das steckt, ganz oben über alle Spannmittel hinwegkommt | ob ein längeres das auch täte, und ob der Fräser unten frei ist |
| dass LinuxCNC das Programm bis zum Ende ausführt | ob Werkzeuglänge, Drehzahl und Vorschub stimmen |

> [!CAUTION]
> **X und Y fahren wirklich, auch im Eilgang.** Was bis zum Werkzeug hinaufreicht, wird getroffen. Hände weg von der
> Maschine.

Was dabei anders ist als im echten Lauf:

- **Die Istwerte:** In Z steht groß, was das Programm verlangt. Darunter steht gelb, wo die Achse wirklich ist, und oben
  **„Z nur gerechnet“**.
- **Werkzeuge wechselt niemand.** Das Programm läuft weiter, und eine Meldung sagt, welches jetzt dran wäre. Am
  Bildschirm bleibt stehen, was wirklich steckt.
- **Pause, Einzelsatz, Regler und „Stopp“** wirken wie immer, die Pause auch schon auf dem Weg nach oben. Dann steht oben
  links **„Pause“** und darunter „Z gesperrt“, sobald es gesperrt ist. Auch nach einem Not-Aus mitten im Probelauf
  bleibt Z, wo es ist.

Was er nicht beantwortet: Nach Längen, Drehzahlen und Nachbarteilen fragt der echte Start danach genauso wie sonst.
Und setzt ein Programm selbst einen Nullpunkt, gilt er auch nach einem Probelauf.

**Kein Probelauf geht,**

- solange der Taster in der Spindel steckt oder stecken kann. Er führe sonst mit vollem Tempo an allem vorbei;
- wenn das Programm antastet (`G38.2` bis `G38.5`). Ganz oben berührt der Taster nichts, und was das Programm daraus
  rechnet, wäre falsch;
- wenn das Werkzeug in der Spindel nicht in der Werkzeugtabelle steht. Danach wüsste die Steuerung nicht mehr, was steckt;
- wenn das Programm seine Höhe von dort aus zählt, wo das Werkzeug beim Start steht (`G91`, `G92 Z…`, `G10 L20 Z…`);
- mit Gewinden im Takt der Spindel (`G33`, `G33.1`, `G76`, `G95`), denn sie steht.

## Im Lauf

- **Gefahren wird die Kopie vom Laden.** Wer das Original ändert, muss neu laden.
- **Die Restzeit** ist geschätzt. Im Simulator war sie meist 5 bis 20 % zu kurz, bei Gewinden mit `G33` viel
  zu lang. Werkzeugwechsel zählen nicht mit, und der Weg zum Anfang bei **„Sicher anfahren“** und **„Probelauf“** auch
  nicht.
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
> lange danach, bis Z einmal ganz oben war. Wo das Werkstück ist, weiß er nicht. Am einfachsten geht es mit
> [„Sicher anfahren“](#sicher-anfahren).

Mitten im Programm einsteigen geht nicht.
