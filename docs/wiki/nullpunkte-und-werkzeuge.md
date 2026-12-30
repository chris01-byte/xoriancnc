# Nullpunkte und Werkzeuge

*[Zur Startseite des Wikis](README.md)*

Die meisten Fehler beim Fräsen sind falsche Nullpunkte oder falsche Werkzeuglängen. Diese Seite erklärt beides
von vorn.

- [Zwei Arten von Koordinaten](#zwei-arten-von-koordinaten)
- [Nullpunkt setzen](#nullpunkt-setzen)
- [Mehrere Teile und Messen](#mehrere-teile-und-messen)
- [Programme starten nur ohne Verschiebung](#programme-starten-nur-ohne-verschiebung)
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
einrechnen: Berührt ein 6-mm-Fräser die linke Kante von links, steht die Spindel bei X −3. Z nach oben fahren, mit
der Schrittweite 1 mm dreimal nach rechts und erst dort **„X auf 0 setzen“**.

Ohne Fahren geht es in MDI mit `G10 L20 P0 X-3`. P0 ist das Koordinatensystem, das gerade gewählt ist, P1 dagegen immer
G54. MDI ist das Feld **„MDI-Zeile“** in der Ansicht **„Programm“**. Was man dort eingibt, kostet vor dem nächsten Start
[einmal eine Frage](#was-ein-programm-verstellen-kann), die Knöpfe nicht.

Antasten mit einem Messtaster ist zurzeit gesperrt und kommt mit Paket LP-11.

Nullpunkte überstehen Ausschalten und Neustart. Fällt dem Rechner in dem Augenblick der Strom aus, in dem man
sie setzt, kann die letzte Änderung fehlen. Nach einem Stromausfall deshalb nachmessen.

## Mehrere Teile und Messen

**Ein zweites Teil auf dem Tisch** bekommt ein eigenes Koordinatensystem: G55 wählen und dort mit den Knöpfen nullen.
Das Programm dafür nennt `G55` statt `G54`. So bleibt jedes Teil, wo es ist, und niemand fragt nach.

**Zum Messen** ein Koordinatensystem wählen, das sonst niemand benutzt, etwa G59: dort **„X auf 0 setzen“**, wegfahren,
ablesen. Danach wieder das eigene wählen.

**Nach jedem Programm gilt wieder G54.** Wer in G55 weiterarbeitet, wählt es neu, bevor er etwas auf 0 setzt. Sonst
verstellt er den Nullpunkt des ersten Teils.

## Programme starten nur ohne Verschiebung

Mit `G52` und `G92` lässt sich alles verschieben, was die Steuerung an Koordinaten kennt. In LinuxCNC ist das heikel:

- Es wirkt in **jedem** Koordinatensystem zugleich.
- Es gibt nur **eine** Verschiebung. Das letzte `G52` oder `G92` ersetzt in seinen Achsen das davor, und `G92.1` nimmt
  beides ganz zurück.
- Sie **bleibt** nach `M30` und sogar nach dem Ausschalten. An mancher anderen Steuerung endet sie mit dem Programm.

Deshalb gilt hier: **Kein Programm startet mit einer Verschiebung von vorher.** Es fährt immer von dem Nullpunkt aus,
der im Startdialog steht. Gilt noch eine, steht über den Istwerten **„verschoben (G52, G92)“**, und der Start ist
gesperrt. Dann in MDI `G92.1` eingeben und neu prüfen.

![Der Startdialog sperrt, weil noch eine Verschiebung gilt](bilder/startdialog-gesperrt.png)

| Dafür nimmt mancher `G52` oder `G92` | So geht es hier |
|---|---|
| Nullen am Teil, `G92 X0 Y0 Z0` | die Knöpfe **„X auf 0 setzen“**, **„Y auf 0 setzen“** und **„Z auf 0 setzen“** |
| ein zweites Teil, `G52 X60` | [ein eigenes Koordinatensystem](#mehrere-teile-und-messen) |
| Messen, `G92 X0` | [ein Koordinatensystem, das sonst niemand benutzt](#mehrere-teile-und-messen) |

Im Programm ist beides erlaubt. Setzt es selbst eine Verschiebung, fährt es mit ihr. Nimmt es die von vorher selbst
zurück, bevor es fährt, startet es auch. Lässt es am Ende eine stehen, startet das nächste nicht.

> [!IMPORTANT]
> Beginnt ein Programm mit `G92 X0 Y0 Z0`, nimmt es als Nullpunkt, wo das Werkzeug gerade steht, aber **nur für sich
> selbst**. Das nächste für dasselbe Teil fährt wieder von G54 aus. Wer erst schruppt und dann schlichtet, nullt deshalb
> besser mit den Knöpfen. Dasselbe gilt, wenn ein Programm antastet und dann mit `G92` nullt.

## Was ein Programm verstellen kann

Manche Programme ändern Nullpunkte selbst, etwa um dasselbe Teil mehrmals nebeneinander oder in Lagen zu
fräsen, oder sie tragen eine neue Werkzeuglänge ein. **LinuxCNC nimmt das nicht von selbst zurück,** weder nach einem
„Stopp“ noch am Ende des Programms. Hält man so ein Programm in der dritten Lage an, liegt danach alles um zwei Lagen
zu tief.

XorianCNC merkt sich, wo man jeden Nullpunkt zuletzt **gesehen** hat: Man hat ihn mit dem Knopf gesetzt, oder ein
bestätigtes Programm hat dort **gefräst** und ist **bis zu seinem Ende** gelaufen. Führe das nächste an eine andere
Stelle, fragt der Startdialog. Er nennt auch die Zeile, ab der es woandershin ginge. Bestätigen gilt nur für das,
was er genannt hat.

- Nach einem „Stopp“ stellt er dieselbe Frage noch einmal.
- Fährt ein Programm in einem Koordinatensystem nur hoch oder parkt dort, zählt das nicht, und die Frage kommt beim
  nächsten Mal wieder. Bohrt es nur in Z, fragt er nach X und Y beim nächsten, das dort fährt.
- **Was man in MDI an Nullpunkten eingibt, kostet einmal eine Frage:** jede Zeile mit `G10`, `G52` oder `G92` und jedes
  Unterprogramm mit `M98`, auch wenn sich dadurch nichts ändert. Dieselbe Zeile bedeutet an anderen Steuerungen oft
  etwas anderes. Nach `G52`, `G92` und `M98` fragt er in jedem Koordinatensystem einmal, denn sie wirken in allen.
- Dasselbe gilt nach jedem Programm, das mit `G92` selbst nullt, auch wenn es am Ende aufräumt. Wiederholt man es,
  fragt niemand, außer es fährt davor schon in derselben Achse, etwa beim Antasten. Für mehrere gleiche Teile in einem
  Programm ist `G52` deshalb besser.
- Nach manchem Update beginnt die Steuerung von vorn und fragt in jedem Koordinatensystem einmal, ob der Nullpunkt
  stimmt.

| Verstellt mit | So kommt man zurück |
|---|---|
| `G52`, `G92` (Verschiebung) | in MDI `G92.1`. **„X auf 0 setzen“** nimmt sie für diese Achse von selbst zurück |
| `G10 L2`, `G10 L20` (Nullpunkt) | den Nullpunkt neu setzen |
| `G10 L2 … R…` (Drehung) | in MDI `G10 L2 P1 R0` (P1 steht für G54, P2 für G55 und so weiter), **danach** X und Y neu setzen |
| `G28.1`, `G30.1` (feste Stelle) | an die richtige Stelle fahren und denselben Befehl in MDI eingeben |
| `G43.1`, `G43.2` (Längenkorrektur mit Versatz zur Seite) | in MDI `G43` mit dem richtigen `H` oder `G49` |
| `G10 L1`, `G10 L10`, `G10 L11` (Maße eines Werkzeugs) | unter **„Werkzeuge“** die richtigen Werte speichern. Die Ansicht zeigt weiter die alten, auch wenn LinuxCNC schon mit anderen rechnet |

> [!CAUTION]
> Wer in MDI mit `G10 L20` nullt, solange noch eine Verschiebung oder Drehung gilt, liegt daneben, sobald sie weg
> ist. Zuerst zurücknehmen, dann nullen. Die Knöpfe nehmen die Verschiebung von selbst zurück, die Drehung nicht.
>
> Zwei Zeilen bedeuten hier etwas anderes als an mancher anderen Steuerung: `G10 L2 P1 Y-0.2` setzt den Nullpunkt
> **auf** −0,2, auch nach `G91`, statt ihn um 0,2 mm zu verschieben. Und `P0` meint das Koordinatensystem, das gerade
> gilt, nicht alle.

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

Steht die Spindel dabei, gilt danach auch keine Drehzahl mehr: Zum nächsten `M3` gehört ein `S`, denn die vorige war
für ein anderes Werkzeug.
