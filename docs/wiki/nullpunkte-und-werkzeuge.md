# Nullpunkte und Werkzeuge

*[Zur Startseite des Wikis](README.md)*

Die meisten Fehler beim Fräsen sind falsche Nullpunkte oder falsche Werkzeuglängen. Diese Seite erklärt beides
von vorn.

- [Zwei Arten von Koordinaten](#zwei-arten-von-koordinaten)
- [Nullpunkt setzen](#nullpunkt-setzen)
- [Verlauf ansehen und zurücknehmen](#verlauf-ansehen-und-zurücknehmen)
- [Mehrere Teile](#mehrere-teile)
- [Eine Strecke messen](#eine-strecke-messen)
- [Programme starten nur ohne Verschiebung](#programme-starten-nur-ohne-verschiebung)
- [Was ein Programm verstellen kann](#was-ein-programm-verstellen-kann)
- [Warum die Werkzeuglänge zählt](#warum-die-werkzeuglänge-zählt)
- [Werkzeuge anlegen](#werkzeuge-anlegen)
- [Z einrichten, Schritt für Schritt](#z-einrichten-schritt-für-schritt)
- [Welches Werkzeug steckt?](#welches-werkzeug-steckt)
- [Wo das alles gespeichert ist](#wo-das-alles-gespeichert-ist)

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

**An einer Kante** steht die Mitte der Spindel um den halben Durchmesser des Fräsers daneben. Das trägt man in
demselben Fenster ein: Berührt ein 6-mm-Fräser die linke Kante von links, steht die Spindel bei X −3. Also **„X auf 0
setzen“** drücken, bei **„X ist hier (mm)“** statt 0 die Zahl −3 eingeben und bestätigen.

Benutzt man mehrere Koordinatensysteme, fragt das Fenster jedes Mal, welches gemeint ist, und schlägt keines vor. Unter
jedem steht das Programm, das zuletzt darin gefräst hat. Der Grund: Nach jedem Programm gilt wieder G54, und wer in G55
nullen will und das Wählen vergisst, verstellt sonst das erste Teil.

![Beim Nullen ist zu wählen, welches Koordinatensystem gemeint ist](bilder/nullen.png)

**Mit einem Taster** findet die Maschine Kanten, Ecken, Bohrungen und die Oberfläche selbst, und der halbe Durchmesser
ist schon eingerechnet. Wie das geht, steht unter [Antasten](antasten.md).

Nullpunkte überstehen Ausschalten und Neustart. **Fällt der Strom aus,** kann die letzte Änderung fehlen. Danach fragt
der Startdialog deshalb in jedem Koordinatensystem einmal, ob der Nullpunkt stimmt.

## Verlauf ansehen und zurücknehmen

Unter **„Einrichten“** zeigt **„Nullpunkte“** alle benutzten Koordinatensysteme und die letzten 50 Änderungen: wann,
wodurch, vorher und nachher. Dort steht auch, was ein Programm verstellt hat.

**„Zurücknehmen“** holt die Werte von davor zurück, nach einer Rückfrage, die sie nennt. Bewegen tut sich dabei nichts.
Es geht nur, solange noch gilt, was die Änderung gesetzt hat. Liegt darüber schon eine neuere, nimmt man zuerst diese
zurück.

![Nullpunkte und ihre letzten Änderungen](bilder/nullpunkte.png)

## Mehrere Teile

**Ein zweites Teil auf dem Tisch** bekommt ein eigenes Koordinatensystem: G55 wählen und dort mit den Knöpfen nullen.
Das Programm dafür nennt `G55` statt `G54`. So bleibt jedes Teil, wo es ist.

> [!CAUTION]
> **Sind die Teile verschieden hoch,** steht das Werkzeug nach dem einen vielleicht noch über dem hohen. Beginnt das
> nächste Programm mit `G0 Z5`, kommt es genau dort herunter: mitten in das hohe Teil. Dass Z dazwischen ganz oben war,
> hilft nicht. Sicher beginnt ein Programm mit `G53 G0 Z0`, dann `G0 X… Y…`, und erst danach `G0 Z5`. Für jedes andere
> gibt es im Startdialog [„Sicher anfahren“](programme.md#sicher-anfahren).

Die Steuerung merkt sich, wo auf dem Tisch schon ein Programm gefräst oder jemand genullt hat und wie hoch es dort frei
war, auch über das Ausschalten hinaus. Führt der Weg des nächsten Programms tiefer daran vorbei, fragt der Startdialog
und nennt das Programm, das dort war:

![Der Startdialog fragt nach einem höheren Teil](bilder/startdialog-hohes-teil.png)

- **Steht das Teil noch da:** [„Sicher anfahren“](programme.md#sicher-anfahren) wählen. Die Maschine fährt dann zuerst ganz
  nach oben und über das Teil, das jetzt dran ist. Kommt der Weg erst mitten im Programm daran vorbei oder von einem
  festen Platz zum Werkzeugwechsel, hilft das nicht, und es steht dabei. Dann gehört davor ein `G53 G0 Z0` ins Programm
  oder im CAM eine größere Sicherheitshöhe. Das gilt auch für ein Programm mit mehreren Teilen: Vor jedem `G55` erst ganz
  nach oben.
- **Ist es weg:** darunter **„Keines davon ist mehr da“** eine Sekunde halten, so wie gleich beschrieben. Dann ist die Frage
  erledigt.
- **Steht es noch da, und dort ist sicher Platz:** die Frage bestätigen. Auf demselben Weg fragt der Dialog danach nicht
  mehr, bis dort wieder jemand fräst oder nullt.

**„Stehen diese Teile noch auf dem Tisch?“** steht unter so einer Frage. Der Service kann nicht nachsehen, und deshalb
nennt er jedes andere Teil, das er noch dort vermutet: das Programm, das Koordinatensystem und wo auf dem Tisch es steht,
etwa „vorn links“. Die Zahlen dahinter sind seine Mitte in Maschinenkoordinaten. So findet man das richtige auch, wenn
jedes Programm `1001.nc` heißt. Stehen bei einer Zeile zwei Plätze, hat ein Programm von einem Nullpunkt aus an beiden
gefräst: an beiden nachsehen.

1. Ankreuzen, was noch dasteht.
2. Ist eine Zeile schon angekreuzt, fräst dieses Programm genau dort. Steht dort jetzt ein neues Teil, den Haken wegnehmen.
   Ist es noch dasselbe, weil etwa nach der ersten Seite die zweite drankommt, den Haken lassen.
3. **„Keines davon ist mehr da“** eine Sekunde halten, oder **„Die anderen sind weg“**, wenn etwas angekreuzt ist.
4. Der Dialog prüft noch einmal, jetzt ohne diese Teile.

![Das flache Teil ist schon angekreuzt, denn dort fräst auch die zweite Seite](bilder/startdialog-fruehere-teile.png)

> [!CAUTION]
> **Erst hinsehen, dann halten.** Was die Steuerung so vergessen hat, davor warnt sie nicht mehr, bis dort wieder jemand
> fräst oder nullt. In der Liste steht der Name des Programms, das zuletzt dort war, und nicht der des Teils: Ein Teil mit
> zwei Programmen heißt darin wie das erste.

Steht unter der Frage keine Liste, geht es um das Teil dieses Programms selbst, oder der Service weiß nicht, was dasteht.
Dann hilft nur nachsehen, **„Sicher anfahren“** oder bestätigen.

**Jedes neue Teil mit den Knöpfen nullen, in X, Y und Z.** Daran erkennt die Steuerung, dass dort ein anderes steht und
wie hoch es ist. Wer Einzelstücke nacheinander in denselben Schraubstock spannt, wird dann fast nie nach dem vorigen
gefragt. Und wer mit nur einem Koordinatensystem auskommt und das zweite Teil neben das erste spannt, darf auch das: Das
erste bleibt bekannt.

**Auf einem großen Tisch, auf dem jedes Stück woanders liegt,** fragt die Steuerung öfter nach einem Teil, das längst weg
ist. Von selbst vergisst sie es erst, wenn dort wieder jemand arbeitet, sonst mit **„Keines davon ist mehr da“**. Am
seltensten fragt sie bei Programmen, die mit `G53 G0 Z0` beginnen und dann über ihr Teil fahren.

**Die Längen der Fräser eintragen.** Ohne Länge in der Werkzeugtabelle merkt die Steuerung nicht, wenn unter derselben
Nummer ein anderer Fräser steckt. Mit mehreren Teilen auf dem Tisch fragt sie dann nach jedem neuen Nullen in Z, ob auf
dem Weg etwas steht.

Die Frage ist eine Hilfe und kein Schutz. Bleibt sie aus, heißt das nicht, dass der Weg frei ist. Was die Steuerung
nicht sieht:

- was man von Hand oder in MDI fräst, und Spannmittel;
- wo der Rand eines Teils ist, an dem nur gebohrt oder genullt wurde. Neben einem höheren Teil mit einem breiten Fräser
  zu arbeiten, prüft man besser selbst;
- wie hoch ein Teil dort ist, wo es weder berührt noch gefräst wird, etwa eine Nabe neben dem Nullpunkt;
- ob das Teil wirklich getauscht ist. Fräst ein Programm dort, wo zuletzt ein anderes gefräst hat, nimmt sie es an;
- ein höheres Teil im selben Schraubstock, wenn man nicht neu nullt, etwa weil Z immer auf dem Tisch liegt;
- was in der freien Ecke eines L-förmigen oder schräg gespannten Teils steht;
- zwei verschieden hohe Teile in einem Programm, das nur einen einzigen Nullpunkt benutzt.

Wer nach dem Bestätigen ein hohes Teil wieder aufspannt, nullt es am besten gleich, dann kennt sie es.

**Nach jedem Programm gilt wieder G54.** Wer in G55 weiterarbeitet, wählt es neu.

## Eine Strecke messen

**„Strecke messen“** unter „Einrichten“ drücken, wegfahren, ablesen. Über den Istwerten steht dann **„Strecke“**, und die
Zahlen sagen, wie weit jede Achse von dort weg ist. Noch einmal gedrückt, zählt es von der neuen Stelle an. Kein
Nullpunkt ändert sich dabei. Mit **„Werkstück G54“** kommen die gewohnten Istwerte zurück.

## Programme starten nur ohne Verschiebung

Mit `G52` und `G92` lässt sich alles verschieben, was die Steuerung an Koordinaten kennt. In LinuxCNC ist das heikel:

- Es wirkt in **jedem** Koordinatensystem zugleich.
- Es gibt nur **eine** Verschiebung. Das letzte `G52` oder `G92` ersetzt in seinen Achsen das davor, und `G92.1` nimmt
  beides ganz zurück.
- Sie **bleibt** nach `M30` und sogar nach dem Ausschalten. An mancher anderen Steuerung endet sie mit dem Programm.

Deshalb gilt hier: **Kein Programm startet mit einer Verschiebung von vorher.** Es fährt immer von dem Nullpunkt aus,
der im Startdialog steht. Gilt noch eine, steht über den Istwerten **„verschoben (G52, G92)“**, und der Start ist
gesperrt. Dann in MDI `G92.1` eingeben und neu prüfen. MDI ist das Feld **„MDI-Zeile“** in der Ansicht **„Programm“**.

![Der Startdialog sperrt, weil noch eine Verschiebung gilt](bilder/startdialog-gesperrt.png)

| Dafür nimmt mancher `G52` oder `G92` | So geht es hier |
|---|---|
| Nullen am Teil, `G92 X0 Y0 Z0` | die Knöpfe **„X auf 0 setzen“**, **„Y auf 0 setzen“** und **„Z auf 0 setzen“** |
| ein zweites Teil, `G52 X60` | [ein eigenes Koordinatensystem](#mehrere-teile) |
| Messen, `G92 X0` | [„Strecke messen“](#eine-strecke-messen) |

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

**So kommt man zurück:** Unter **„Einrichten“** auf **„Nullpunkte“** drücken und die Änderung
[zurücknehmen](#verlauf-ansehen-und-zurücknehmen). Das gilt für jeden Nullpunkt samt Drehung und für die festen Stellen
von `G28` und `G30`. Was dort nicht steht:

| Verstellt mit | So kommt man zurück |
|---|---|
| `G52`, `G92` (Verschiebung) | in MDI `G92.1`. **„X auf 0 setzen“** nimmt sie für diese Achse von selbst zurück |
| `G43.1`, `G43.2` (Längenkorrektur mit Versatz zur Seite) | unter **„Werkzeuge“** auf **„Was steckt?“** drücken und es noch einmal sagen |
| `G10 L1`, `G10 L10`, `G10 L11` (Maße eines Werkzeugs) | unter **„Werkzeuge“** steht dann eine gelbe Zeile. **„Vergleichen“** zeigt beide Maße, und man wählt, welche gelten |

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

Alle Längen müssen vom selben Punkt aus gemessen sein, am besten ab der Spindelnase. Nur dann geht auch
[**„Parken und ausschalten“**](bedienung.md#parken-und-ausschalten) mit Werkzeug. Welcher es ist, ist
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
| **„Art“** | Schaftfräser, Bohrer, Planfräser, Taster oder sonstige. Bei **„Taster“** zählt sie: Nur mit einem Taster wird [angetastet](antasten.md) |
| **„Länge (mm)“** | siehe oben |
| **„Durchmesser (mm)“** | gebraucht für `G41` und `G42`, sonst zum Vergleichen beim Wechsel |

Die Länge trägt man von Hand ein, lässt sie die Steuerung ausrechnen, wie der nächste Abschnitt es zeigt, oder misst sie
[mit einem Messtaster](antasten.md#werkzeuglängen-messen).

Hat jemand die Tabelle an einem anderen Gerät geändert, während man selbst daran schreibt, lehnt die Steuerung das
Speichern ab. Dann das Fenster schließen, neu öffnen und noch einmal ändern.

Hat ein Programm ein Werkzeug mit `G10 L1` vermessen, steht über der Tabelle, dass LinuxCNC anders rechnet. Dann zuerst
**„Vergleichen“** drücken und wählen, welche Maße gelten. Bis dahin lässt sich nichts anlegen, ändern oder löschen, sonst
ginge die gemessene Länge dabei verloren.

> [!CAUTION]
> **Wird eine Länge kürzer, mit der Z genullt ist, stimmt eines von beiden nicht mehr,** und das nächste Programm fährt um
> den Unterschied zu tief. Das gilt für **„Maße der Tabelle“** nach dem Vermessen genauso wie für eine von Hand
> berichtigte Länge. Danach Z mit diesem Werkzeug neu setzen. Hat man die Längenkorrektur an und Z mit dem Knopf genullt,
> fragt der Startdialog danach, aber **erst ab mehr als 0,5 mm:** Weniger trägt ein, wer einen abgenutzten Fräser
> nachstellt, und der will genau das. Steckt unter derselben Nummer jetzt ein anderer Fräser, darf man bestätigen.

## Z einrichten, Schritt für Schritt

So stimmen alle Werkzeuge zueinander, ganz ohne Messtaster. Mit einem braucht man es nur einmal, für das Werkzeug, mit
dem man ihn einrichtet. Gebraucht wird ein fester Punkt, den jedes Werkzeug berühren
kann, etwa ein Endmaß auf dem Tisch.

**Einmal: die Bezugshöhe merken.**

1. Werkzeug herausnehmen. Unter **„Werkzeuge“** auf **„Was steckt?“** drücken, „nichts“ wählen, **„So ist es“**.
2. Ansicht **„Einrichten“**: mit der leeren Spindelnase vorsichtig bis zum festen Punkt fahren, am Ende mit 0,01 mm
   Schrittweite.
3. Wieder unter **„Werkzeuge“** auf **„Bezugshöhe“** drücken, dann **„Höhe merken“**.

Reicht die leere Spindel nicht so weit herunter, nimmt man statt ihrer ein Werkzeug, dessen Länge genau bekannt ist und
schon in der Tabelle steht. Dann bei „Was steckt?“ dieses nennen.

**Für jedes Werkzeug: die Länge.** Das geht auch Monate später noch, für ein einzelnes neues Werkzeug, solange die
gemerkte Höhe stimmt. Neu zu merken ist sie,

- wenn der feste Punkt verrutscht ist oder nicht mehr da liegt. Das merkt die Steuerung nicht,
- wenn die Länge des Werkzeugs, mit dem sie gemerkt ist, falsch war und jemand sie berichtigt hat,
- wenn Z **von Hand** referenziert: nach jeder Referenz, denn die Marke trifft man nie zweimal genau gleich,
- wenn im Profil Schritte je mm, Richtung oder Referenz einer Achse geändert sind.

Bei den letzten dreien lehnt die Steuerung ab, statt falsch zu rechnen.

1. Das Werkzeug einsetzen und bis zu **demselben** Punkt fahren.
2. Unter **„Werkzeuge“** das Werkzeug wählen und **„Bearbeiten“** drücken, ein neues mit **„Werkzeug anlegen“**.
3. **„Länge aus Z-Position“** drücken. Die Zahl steht dann im Feld. Es ist die Länge ab der Spindelnase, und sie muss zum
   Augenschein passen.
4. **„Werkzeug speichern“** drücken. Erst dann steht sie in der Tabelle. Steckt das Werkzeug gerade, rechnet die Steuerung
   ab sofort auch damit und sagt es. War damit schon Z genullt, gilt
   [Wenn sich eine Länge ändert](#wenn-sich-eine-länge-ändert).

Welches Koordinatensystem dabei gewählt ist, welche Verschiebung oder welche Längenkorrektur gilt, ist gleich. Die
Steuerung rechnet mit der Höhe der Maschine.

**Für jedes Werkstück: die Höhe setzen.**

1. Das Koordinatensystem G54 wählen.
2. Ein Werkzeug einsetzen und es unter **„Werkzeuge“** mit **„Was steckt?“** nennen.
3. Damit die Oberseite des Werkstücks berühren und **„Z auf 0 setzen“** drücken. Gilt noch die Länge eines anderen
   Werkzeugs, lehnt die Steuerung ab. Dann zuerst Schritt 2. Das geschieht auch, wenn man das Werkzeug erst beim Wechsel
   im Programm eingesetzt und dann „Stopp“ gedrückt hat.

**Danach mit einem zweiten Werkzeug prüfen.** Mit dem ersten stimmt es immer, auch wenn eine Länge falsch ist.

1. Z nach oben fahren, T2 einsetzen und mit **„Was steckt?“** nennen.
2. Den Regler für den Eilgang auf 10 % stellen und eine Hand an den Not-Aus legen.
3. In MDI `G0 Z50` eingeben. Die Spitze muss 50 mm über dem Werkstück stehen. Tut sie es nicht, ist eine der
   beiden Längen falsch.

### Wenn sich eine Länge ändert

**Wer die Länge des Werkzeugs ändert, mit dem Z gesetzt wurde, setzt Z danach neu auf 0.** Nullpunkt und Länge gehören
zusammen. Sonst fährt es um den Unterschied zu tief oder zu hoch. Die Steuerung hilft dabei so:

- **Ist die neue Länge größer,** gilt sie sofort. Die Spitze steht dann höher, als Z anzeigt, und das ist ungefährlich.
- **Ist sie kleiner,** wartet sie. Mit ihr stünde die Spitze tiefer, als Z anzeigt, und die nächste Zeile führe in das Teil.
  Die Steuerung rechnet deshalb vorerst mit der alten weiter und sagt es. Das gilt auch, wenn Z in einem anderen
  Koordinatensystem damit genullt ist, oder wenn niemand weiß, womit, etwa nach `G10` oder `G92` in MDI.
- **Mit „Was steckt?“ gilt sie dann.** Steckt inzwischen ein anderer Fräser unter derselben Nummer, ist damit alles richtig.
  Ist es noch derselbe, jetzt Z neu setzen.
- **Solange beides nicht zusammenpasst,** steht über den Istwerten „Z passt nicht zu T2“, und neben der Länge, mit welcher
  genullt ist. Das geht weg, sobald Z neu gesetzt ist, oder wenn ein Programm zu Ende lief, das vor dem Start danach
  gefragt hat.

![T2 ist jetzt 41 mm lang, genullt ist mit 50: Die Spitze steht 9 mm tiefer, als Z anzeigt](bilder/z-passt-nicht.png)

Bis zu 0,5 mm fragt sie nicht: So viel stellt man einen abgenutzten Fräser nach. Gezählt wird ab der Länge beim Nullen, auch
über mehrere kleine Änderungen.

## Welches Werkzeug steckt?

LinuxCNC sieht das Werkzeug nicht. Es merkt sich nur, was man ihm gesagt hat. Das kann falsch sein:

- **nach jedem Neustart:** Dann glaubt es, die Spindel sei leer. Links steht **„zuletzt T…?“**, wenn vorher eines
  steckte. War gerade ein Wechsel offen, steht dort **„vielleicht T…“** mit beiden, dem alten und dem neuen.
- **nach einem abgebrochenen Wechsel:** Dann glaubt es, das vorige stecke noch. Links steht dann **„vielleicht
  T…“**.

In beiden Fällen nachsehen, unter **„Werkzeuge“** auf **„Was steckt?“** drücken, das richtige antippen und **„So ist
es“** drücken. Steht es nicht zur Wahl, es zuerst in der Tabelle antippen. Danach gelten Nummer **und** Länge. Bewegen
tut sich dabei nichts.

> [!CAUTION]
> In MDI geht es auch, mit `M61 Q3` und danach `G43 H3` für T3, oder `M61 Q0` und danach `G49` für die leere Spindel.
> **`M61` allein ändert nur die Nummer, nicht die Länge.** Der Fräser fährt dann um seine Länge zu tief ins Werkstück.
> Der Knopf macht immer beides.

Steht die Spindel dabei, gilt danach auch keine Drehzahl mehr: Zum nächsten `M3` gehört ein `S`, denn die vorige war
für ein anderes Werkzeug.

## Wo das alles gespeichert ist

Nullpunkte, ihr Verlauf, Werkzeuge, Bezugshöhe und die Nachweise der
[Inbetriebnahme](neue-maschine.md#später-etwas-ändern) gehören zur **Maschine**, nicht zum Profil. Erkannt wird sie am
**„Name der Maschine“** im Profil. Eine Kopie mit anderer Geschwindigkeit behält also alles, solange dieser Name gleich
bleibt. Steht dort ein anderer, fragt **„Prüfen und aktivieren“**, ob es dieselbe Maschine ist. Bei **„Ja, sie heißt nur
anders“** behält sie alles, sonst beginnt sie bei 0.

- Der Simulator und eine echte Maschine teilen sich nie etwas, auch nicht unter demselben Namen.
- Ändert man im Profil Schritte je mm, Richtung oder Referenz einer Achse, liegt dieselbe Stelle danach woanders. Der
  Startdialog fragt dann in jedem Koordinatensystem einmal, zurücknehmen lässt sich nichts mehr von davor, und die
  Bezugshöhe ist neu zu merken. Das steht schon vor dem Aktivieren da.
- Die Dateien liegen unter `~/.xoriancnc/machines/`. Zum Sichern diesen Ordner kopieren, dazu `profiles` und `programs`.
- Wer nach einem Update zur alten Fassung zurückgeht und damit weiterarbeitet, verliert nichts: Das nächste Update nimmt
  den Stand der alten, sagt es in den Meldungen und fragt vor dem nächsten Programm nach jedem Nullpunkt. Was die neue
  bis dahin hatte, liegt daneben in einem Ordner mit `.before-1` am Ende.
