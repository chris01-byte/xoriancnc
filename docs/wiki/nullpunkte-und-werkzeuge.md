# Nullpunkte und Werkzeuge

*[Zur Startseite des Wikis](README.md)*

Die meisten Fehler beim Fräsen sind falsche Nullpunkte oder falsche Werkzeuglängen. Diese Seite erklärt beides
von vorn.

- [Zwei Arten von Koordinaten](#zwei-arten-von-koordinaten)
- [Nullpunkt setzen](#nullpunkt-setzen)
- [Was ein Programm verstellen kann](#was-ein-programm-verstellen-kann)
- [Warum die Werkzeuglänge zählt](#warum-die-werkzeuglänge-zählt)
- [Werkzeuge anlegen](#werkzeuge-anlegen)
- [Z einrichten, Schritt für Schritt](#z-einrichten-schritt-für-schritt)
- [Welches Werkzeug steckt?](#welches-werkzeug-steckt)

## Zwei Arten von Koordinaten

**Maschinenkoordinaten** zählen von einem festen Punkt der Maschine aus. Die Referenzfahrt findet ihn. Bei Z
liegt die Null ganz oben, alle Höhen darunter sind also negativ.

**Werkstückkoordinaten** zählen von dem Punkt aus, den man selbst wählt, meist einer Ecke oder der Mitte des
Werkstücks. Auf ihn beziehen sich die Zahlen im Programm.

Über den Istwerten schaltet man zwischen **„Werkstück G54“** und **„Maschine“** um. Es ändert nur die Anzeige.

Es gibt neun Speicher für Nullpunkte: `G54` bis `G59`, `G59.1`, `G59.2` und `G59.3`. Ein Speicher genügt fast
immer. Mehrere helfen, wenn mehrere Werkstücke gleichzeitig aufgespannt sind.

## Nullpunkt setzen

1. Ansicht **„Einrichten“**, das Koordinatensystem wählen, meist G54.
2. Die Achse genau an die gewünschte Stelle fahren.
3. **„X auf 0 setzen“** drücken und bestätigen. Genauso für Y. Für Z zuerst
   [Z einrichten](#z-einrichten-schritt-für-schritt) lesen, dort zählt auch die Werkzeuglänge.

An einer Kante steht die Mitte der Spindel um den halben Durchmesser des Fräsers daneben. Das muss man
einrechnen: Berührt ein 6-mm-Fräser die linke Kante von links, steht die Spindel bei X −3. Dann nicht auf 0
setzen, sondern in MDI `G10 L20 P1 X-3` eingeben (P1 steht für G54). MDI ist das Feld **„MDI-Zeile“** in der
Ansicht **„Programm“**.

Antasten mit einem Messtaster ist zurzeit gesperrt und kommt mit Paket LP-11.

Nullpunkte überstehen Ausschalten und Neustart. Fällt dem Rechner in dem Augenblick der Strom aus, in dem man
sie setzt, kann die letzte Änderung fehlen. Nach einem Stromausfall deshalb nachmessen.

## Was ein Programm verstellen kann

Manche Programme ändern Nullpunkte selbst, etwa um dasselbe Teil mehrmals nebeneinander oder in Lagen zu
fräsen, oder sie tragen eine neue Werkzeuglänge ein. **LinuxCNC nimmt das nicht von selbst zurück,** weder nach einem „Stopp“ noch am Ende des Programms.
Hält man so ein Programm in der dritten Lage an, liegt danach alles um zwei Lagen zu tief.

XorianCNC merkt sich, was man selbst mit einem Knopf oder einer MDI-Zeile an Nullpunkten setzt und welches
Koordinatensystem man wählt. Hat ein Programm daran etwas geändert und führe das nächste dadurch an eine andere
Stelle, fragt der Startdialog. Er nennt auch die Zeile, ab der es woandershin ginge. Bestätigen gilt nur für das,
was er genannt hat. Danach ist es bekannt.

Es zählt nur, was LinuxCNC ganz ausgeführt hat. Wer eine MDI-Zeile mit „Stopp“ abbricht, wird vor dem nächsten
Programm gefragt, ob gilt, was gelten soll. Am besten gibt er dieselbe Zeile noch einmal ein und lässt sie bis zum
Ende laufen.

Bekannt ist ein Nullpunkt, wenn man ihn gesehen hat: Man hat ihn selbst mit dem Werkzeug gesetzt, oder ein
bestätigtes Programm hat dort **gefräst** und ist **bis zu seinem Ende** gelaufen. Nach einem „Stopp“ stellt der
Dialog dieselbe Frage noch einmal. Fährt ein Programm in einem Koordinatensystem nur hoch oder parkt dort, zählt das
nicht, und die Frage kommt beim nächsten Mal wieder. Bohrt es nur in Z, fragt der Dialog nach X und Y beim nächsten,
das dort fährt. Und nach manchem Update beginnt die Steuerung von vorn und fragt in jedem Koordinatensystem einmal,
ob der Nullpunkt stimmt.

Gilt gerade eine Verschiebung, steht über den Istwerten **„verschoben (G52, G92)“**.

| Verstellt mit | So kommt man zurück |
|---|---|
| `G52`, `G92` (Verschiebung) | in MDI `G92.1`. **„X auf 0 setzen“** nimmt sie für diese Achse von selbst zurück, wenn ein Programm sie stehen ließ |
| `G10 L2`, `G10 L20` (Nullpunkt) | den Nullpunkt neu setzen |
| `G10 L2 … R…` (Drehung) | in MDI `G10 L2 P1 R0` (P1 steht für G54, P2 für G55 und so weiter), **danach** X und Y neu setzen |
| `G28.1`, `G30.1` (feste Stelle) | an die richtige Stelle fahren und denselben Befehl in MDI eingeben |
| `G43.1`, `G43.2` (Längenkorrektur mit Versatz zur Seite) | in MDI `G43` mit dem richtigen `H` oder `G49` |
| `G10 L1`, `G10 L10`, `G10 L11` (Maße eines Werkzeugs) | unter **„Werkzeuge“** die richtigen Werte speichern. Die Ansicht zeigt weiter die alten, auch wenn LinuxCNC schon mit anderen rechnet |

> [!CAUTION]
> Wer in MDI mit `G10 L20` nullt, solange noch so eine Verschiebung oder Drehung gilt, liegt daneben, sobald sie
> weg ist. Zuerst zurücknehmen, dann nullen. Fehlt sie später, fragt der Startdialog.
>
> **Nach jedem `G52` und `G92` in MDI fragt der Startdialog einmal**, in jedem Koordinatensystem, in dem danach ein
> Programm fräst. Das gilt ohne Ausnahme, auch wenn man es gleich wieder zurücknimmt oder die Zeile gar nichts
> ändert. Denn die Steuerung kennt nur eine einzige Verschiebung, und sie wirkt **überall**. Für welches Teil sie
> gedacht war, kann sie nicht wissen. Ein Unterprogramm, in MDI mit `M98` aufgerufen, zählt ebenso: Was darin steht,
> sieht die Steuerung der Zeile nicht an.
>
> Zweierlei ist hier anders als an mancher anderen Steuerung:
>
> - **`G52` und `G92` sind dieselbe Verschiebung.** Das letzte ersetzt das davor, sie zählen nicht zusammen, und
>   `G92.1` nimmt beides zurück.
> - **Sie bleibt nach `M30`** und sogar nach dem Ausschalten. Gilt nach einem Neustart noch eine, fragt der Dialog
>   deshalb noch einmal.
>
> Viele Programme nehmen sie selbst mit `G92.1` oder `G52 X0 Y0 Z0` zurück. Dann sagt der Dialog das, und beim
> nächsten Start noch einmal, dass jetzt keine mehr gilt. Geschieht es erst mitten im Programm, liegt der Teil danach
> woanders. Auch das sagt er.
>
> Besser sind die Knöpfe oder `G10 L20 P1 X0` (P1 steht für G54): Das bleibt stehen, gilt nur dort und braucht
> keine Frage.
>
> Zum **Messen** geht es auch ohne `G92`: ein Koordinatensystem wählen, das sonst niemand benutzt, etwa G59.3, dort
> **„X auf 0 setzen“**, wegfahren, ablesen und danach wieder das eigene wählen. Dann fragt der Dialog nicht.

## Warum die Werkzeuglänge zählt

Die Steuerung kennt die Höhe der Spindelnase, nicht die der Werkzeugspitze. Ein Fräser, der 20 mm länger ist,
kommt 20 mm tiefer. Damit ein Programm mit mehreren Werkzeugen stimmt, braucht jedes seine Länge in der
Tabelle. Mit `G43 H…` rechnet die Steuerung sie ein.

> [!CAUTION]
> Fehlt nach einem Wechsel das `G43`, gilt die Länge des vorigen Werkzeugs weiter. Ist das neue länger, fährt es zu tief. Der Startdialog
> warnt davor, auch wenn es zuerst im Eilgang hinabgeht. In MDI warnt niemand.

Alle Längen müssen vom selben Punkt aus gemessen sein, zum Beispiel ab der Spindelnase. Welcher es ist, ist
egal, solange es für alle Werkzeuge und den Nullpunkt derselbe ist. Nur 0 ist keine gute Länge: Die Steuerung
hält sie für „nicht gemessen“ und fragt vor jedem Start danach. Wer mit einem Bezugswerkzeug arbeitet, gibt ihm
zum Beispiel 100 mm. Ist T2 dann 30 mm länger als dieses, bekommt es 130 mm, ist es 20 mm kürzer, 80 mm.

## Werkzeuge anlegen

Ansicht **„Werkzeuge“**, dann **„Werkzeug anlegen“**, die Felder ausfüllen und **„Werkzeug speichern“**
drücken:

| Feld | Bedeutung |
|---|---|
| **„Nummer“** | wie im Programm hinter `T` |
| **„Tasche“** | Platz im Magazin. Ohne Magazin einfach dieselbe Zahl wie die Nummer. Jede nur einmal |
| **„Art“** | Schaftfräser, Bohrer, Planfräser oder sonstige. Nur zur Anzeige |
| **„Länge (mm)“** | siehe oben |
| **„Durchmesser (mm)“** | gebraucht für `G41` und `G42`, sonst zum Vergleichen beim Wechsel |

**„Länge messen“** mit einem Messtaster ist zurzeit gesperrt. Längen trägt man von Hand ein oder übernimmt
sie, wie der nächste Abschnitt es zeigt.

## Z einrichten, Schritt für Schritt

So stimmen alle Werkzeuge zueinander, ohne Messtaster. Gebraucht wird ein fester Punkt, der immer an derselben
Stelle bleibt, etwa ein Endmaß auf dem Tisch. Auch die leere Spindelnase muss ihn erreichen. Reicht Z nicht so
weit herunter, einen höheren Klotz nehmen.

**Einmal: den festen Punkt merken.** Dafür dient das Koordinatensystem G59.3. Danach für nichts anderes mehr
benutzen.

1. Werkzeug herausnehmen. In MDI `M61 Q0` und danach `G49` eingeben.
2. Ansicht **„Einrichten“**, das Koordinatensystem G59.3 wählen.
3. Mit der leeren Spindelnase vorsichtig bis zum festen Punkt fahren, am Ende mit 0,01 mm Schrittweite.
4. **„Z auf 0 setzen“** drücken und bestätigen.

**Für jedes Werkzeug: die Länge übernehmen.** Das geht auch Monate später noch, für ein einzelnes neues
Werkzeug. Ein neues Werkzeug vorher [anlegen](#werkzeuge-anlegen) und als Länge erst einmal 0 eintragen.

1. In MDI `G49` eingeben und das Koordinatensystem G59.3 wählen. Steht über den Istwerten „verschoben“, dazu
   `G92.1` eingeben. Vorher übernimmt die Oberfläche keine Länge.
2. Das Werkzeug einsetzen und bis zu **demselben** Punkt fahren.
3. Ansicht **„Werkzeuge“**, das Werkzeug wählen, **„Bearbeiten“**, dann **„Aktuelle Z-Position als Länge
   übernehmen“**. Eine Rückfrage nennt die Zahl. Sie ist die Länge ab der Spindelnase und muss zum Augenschein
   passen.
4. **„Länge übernehmen“** drücken, danach **„Werkzeug speichern“**. Erst dann gilt sie.
5. **Zum Schluss wieder G54 wählen.** Bleibt G59.3 gewählt, läuft das nächste Programm am falschen Ort, und
   niemand fragt nach.

**Für jedes Werkstück: die Höhe setzen.**

1. Das Koordinatensystem G54 wählen.
2. Ein Werkzeug einsetzen und nennen: in MDI `M61 Q1`, dann `G43 H1` (hier für T1).
3. Damit die Oberseite des Werkstücks berühren und **„Z auf 0 setzen“** drücken. Gilt noch die Länge eines
   anderen Werkzeugs, lehnt die Steuerung ab und nennt die Zeile, die in MDI fehlt. Das geschieht auch, wenn man
   das Werkzeug erst beim Wechsel im Programm eingesetzt und dann „Stopp“ gedrückt hat.

**Danach mit einem zweiten Werkzeug prüfen.** Mit dem ersten stimmt es immer, auch wenn eine Länge falsch ist.

1. Z nach oben fahren, T2 einsetzen, in MDI `M61 Q2`, dann `G43 H2`.
2. Den Regler für den Eilgang auf 10 % stellen und eine Hand an den Not-Aus legen.
3. In MDI `G0 Z50` eingeben. Die Spitze muss 50 mm über dem Werkstück stehen. Tut sie es nicht, ist eine der
   beiden Längen falsch.

**Wer später die Länge des Werkzeugs ändert, mit dem Z gesetzt wurde, setzt Z danach neu auf 0.** Sonst fährt
es um den Unterschied zu tief oder zu hoch.

> [!CAUTION]
> Die Oberfläche übernimmt die Höhe im gerade gewählten Koordinatensystem. Ist beim Übernehmen ein anderes gewählt als G59.3, stimmt die
> Länge nicht zu den übrigen, und das Werkzeug fährt zu tief oder zu hoch.

## Welches Werkzeug steckt?

LinuxCNC sieht das Werkzeug nicht. Es merkt sich nur, was man ihm gesagt hat. Das kann falsch sein:

- **nach jedem Neustart:** Dann glaubt es, die Spindel sei leer.
- **nach einem abgebrochenen Wechsel:** Dann glaubt es, das vorige stecke noch. Links steht dann **„vielleicht
  T…“**.

In beiden Fällen **Nummer und Länge** nennen, zwei Zeilen in MDI:

| In der Spindel steckt | Eingeben |
|---|---|
| zum Beispiel T3 | `M61 Q3`, danach `G43 H3` |
| nichts | `M61 Q0`, danach `G49` |

> [!CAUTION]
> **`M61` allein ändert nur die Nummer, nicht die Länge.** Der Fräser fährt dann um seine Länge zu tief ins
> Werkstück. Neben dem T muss danach **„Länge …“** mit dem Wert aus der Tabelle stehen und nicht
> „ohne Längenkorrektur“.
