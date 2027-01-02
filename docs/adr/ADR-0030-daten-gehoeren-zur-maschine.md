# ADR-0030: Nullpunkte und Werkzeuge gehören zur Maschine

- Status: angenommen
- Datum: 2026-12-30
- Beziehungen: ändert ADR-0014 (Werkzeugtabelle), ADR-0018 (Profile) und ADR-0026 (Startprüfung), baut auf ADR-0037 auf

## Kontext

Nullpunkte und Werkzeuge lagen in einem Ordner je Profilname. Ein Profil, das gilt, ist schreibgeschützt. Wer nur eine
Geschwindigkeit ändert, braucht also einen neuen Namen, und danach stand G54 auf 0/0/0 und die Werkzeugtabelle war leer
(B-30). Der Service sichert jede Änderung an Nullpunkten schon auf die Platte (ADR-0024), aber niemand sieht, was sich
geändert hat, und niemand kann es zurücknehmen. Nach einem Stromausfall kann die letzte Änderung fehlen, und das nächste
Programm fragt nicht danach (Rest von B-29). Die Werkzeuglänge aus der Z-Position rechnete der Browser, und zwar im
gerade gewählten Nullpunktsystem (B-41, B-118).

## Entscheidung

### Eine Maschine erkennt man an ihrem Namen

Alles, was jemand an der Maschine einrichtet, liegt unter `~/.xoriancnc/machines/<Maschine>/`: Nullpunkte, ihr Verlauf,
Werkzeuge, Bezugshöhe und welches Werkzeug steckt. Welche Maschine es ist, sagt der Name im Profil (`machine.name`),
zusammen mit der Art der Steuerung (Simulator oder Karte). Zwei Profile mit demselben Namen sind zwei Stände derselben
Maschine und teilen sich alles. Groß- und Kleinschreibung und Leerzeichen zählen nicht.

Das Konzept sah dafür eine eigene Kennung vor (`machine_id`). Sie stünde in einer Zeile, die niemand liest: Wer sein
Profil für eine zweite Fräse kopiert, behielte sie, und T1 der einen gälte still an der anderen. Den Namen sieht man im
Assistenten, beim Aktivieren und an der Steuerung.

- Hat eine Maschine noch keine Daten, und bisher galt eine andere, steht das vor dem Aktivieren als Warnung da, die
  jemand bestätigen muss. Seit 01.01.2027 fragt sie dabei, ob es dieselbe Maschine unter einem neuen Namen ist. Dann
  zeigt der neue Name auf denselben Ordner (ein Verweis, `machines/<neu>` auf `<alt>`), und der alte gilt weiter. Eine
  Kopie wäre gefährlich: Wer zum alten Profil zurückkehrt, fände die Nullpunkte von dem Tag, an dem jemand sie umbenannt
  hat.
- Simulator und Karte teilen sich nie etwas, auch unter demselben Namen.
- Laufordner, INI und HAL bleiben unter `runtime/<Profil>/`. Sie entstehen bei jedem Start neu.
- Beim ersten Start übernimmt der Service die Daten aus dem Ordner des Profils, mit `--runtime-directory` auch die eine
  Ebene höher. Er kopiert sie nur: Geht das Update schief, hat die alte Fassung noch alles.
- Übernommen wird nur einmal. In den alten Ordner legt er dazu eine Notiz mit den Prüfsummen. Sonst kämen mit einem
  neuen Namen der Maschine die Nullpunkte vom Tag des Updates zurück (B-298). Hat die alte Fassung danach
  weitergearbeitet, zählen ihre Daten noch einmal, auch wenn die Uhr des Rechners nachgeht. Was die neue bis dahin
  hatte, bleibt als `<Maschine>.before-1` daneben liegen. Das meldet der Service.

### Drei Anlässe, nach denen jeder Nullpunkt einmal bestätigt wird

| Was geschah | Warum |
|---|---|
| Der Rechner ging aus, ohne dass die Steuerung beendet war | Die letzte Änderung kann fehlen |
| Im Profil zählt eine Achse anders: Schritte je mm, Richtung, Referenzschalter oder das Verfahrende, an dem er sitzt | Eine Stelle hat dann andere Maschinenkoordinaten. Geschwindigkeit, Beschleunigung, Pulszeiten und das andere Verfahrende verschieben nichts |
| Seit dem letzten Mal hat eine ältere Fassung gearbeitet, und es gelten ihre Daten | Das sind vielleicht noch die Nullpunkte vom Tag des Updates (B-309) |

Der Startdialog fragt dann in jedem Nullpunktsystem einmal, sobald es auf ihn ankommt, und nennt den Anlass. Das ist
dieselbe Frage wie nach allem anderen, was der Bediener nicht kennt (ADR-0026), keine neue Regel. Eine Bezugshöhe gilt
nach geänderten Achsen und nach einer älteren Fassung nicht mehr. Was geänderte Achsen bewirken, steht schon vor dem
Aktivieren als Warnung da, die jemand bestätigt. Und es gilt erst, wenn die Steuerung damit wirklich lief: Scheitert das
Aktivieren, ist für das vorige Profil alles wie davor (B-299).

### Verlauf und Zurücknehmen

Der Service hält die letzten 50 Änderungen an Nullpunkten fest, auch an den festen Stellen von `G28` und `G30`: wann,
wodurch (Knopf, Zeile in MDI, Programm, zurückgenommen, außerhalb der Steuerung) und die Werte davor und danach. Was ein
Programmlauf ändert, ist eine einzige Änderung, auch wenn er in jeder Lage neu nullt.

Zurücknehmen lässt sich eine Änderung nur, solange noch gilt, was sie gesetzt hat. Bei mehreren an derselben Stelle ist
das die jeweils letzte, danach die davor. Zurück kommen genau die Werte von davor, und auch das steht im Verlauf. Nach
geänderten Achsen geht es für alles Ältere nicht mehr.

Ob danach eine Frage kommt, entscheidet derselbe Vergleich wie immer: Wer zurücknimmt, was ein Programm verstellt hat,
hat wieder, was er kennt, und keiner fragt. Wer ein Versehen zurücknimmt, bestätigt den alten Nullpunkt einmal. Der
Startdialog sagt dabei, was ihn zuletzt geändert hat: welches Programm, welche Zeile in MDI oder das Zurücknehmen.

### Nullen nennt sein Nullpunktsystem

Nach jedem Programm gilt G54. Wer für das Teil in G55 nullt und das Wählen vergisst, verstellt G54, und niemand konnte
das erkennen (B-176). Deshalb nennt `wcs.zero_axis` jetzt, welches gemeint ist, und wählt es, falls ein anderes gilt.
Benutzt jemand mehrere, fragt die Oberfläche bei jedem Nullen, in welchem, ohne Vorgabe. Benutzt jemand nur eines,
bleibt es bei einem Knopf. Benutzt ist ein System, das irgendwo einen Wert hat. Dabei steht, welches Programm zuletzt
darin gefräst hat.

Dasselbe Kommando nimmt auch eine Zahl: „X ist hier −3“ an einer Kante, statt nach `G10 L20` in MDI. Und statt mit `G92`
oder in einem freien System misst man eine **Strecke** mit einem Knopf: Der Service merkt sich die Stelle, und die
Anzeige nennt den Weg von dort. Nullpunkte ändern sich dabei nicht.

### Werkzeuge

- **Tabelle speichern** nennt, von welchem Stand sie ausgeht. Hat ein anderes Gerät oder ein Programm inzwischen etwas
  geändert, lehnt der Service ab (B-95). Rechnet LinuxCNC mit anderen Maßen, etwa nach `G10 L1`, zeigt die Tabelle
  beide, und der Bediener entscheidet. Bis dahin lässt sich nichts anderes speichern: Die gemessene Länge verschwand
  sonst, wenn jemand nebenbei ein weiteres Werkzeug anlegte (B-296).
- **Die Länge aus der Z-Position** rechnet der Service in Maschinenkoordinaten, gegen eine gemerkte **Bezugshöhe**.
  Welches Nullpunktsystem, welche Verschiebung und welche Längenkorrektur gelten, ist dann gleich. Gesetzt wird sie mit
  der leeren Spindel oder einem Werkzeug bekannter Länge. Sie gilt, bis eines davon eintritt (B-300): Die Achsen zählen
  anders. Die Länge ihres Werkzeugs ist seither berichtigt, dann war vielleicht auch die Höhe falsch. Oder Z ist von
  Hand neu referenziert, denn die Marke trifft niemand zweimal genau gleich.
- **Welches Werkzeug steckt,** vergisst LinuxCNC bei jedem Neustart. Der Service merkt es sich und zeigt es mit einem
  Fragezeichen, bis es jemand bestätigt. Von selbst setzt er es nicht: Ausgeschaltet kann jeder das Werkzeug getauscht
  haben. Bestätigen nennt LinuxCNC Nummer und Länge zusammen. In MDI waren das zwei Zeilen, und wer die zweite vergaß,
  fuhr um die ganze Länge zu tief.

### Zahlen

Jede Zahl, die der Service in G-Code oder in die Werkzeugdatei schreibt, hat feste Nachkommastellen. `1e-07` liest
LinuxCNC als Zahl mit einem Wort `E` dahinter und lehnt die ganze Zeile ab (B-57).

### Profilstände

Beim Aktivieren hält der Service fest, welche Werte und welche bestätigten Warnungen gelten. Beim Start vergleicht er.
Hat jemand das aktive Profil in der Ablage von Hand geändert, oder kennt eine neue Fassung zu ihm eine Warnung, die
niemand bestätigt hat, bleibt die Steuerung aus, bis jemand entscheidet, so wie bei einer geänderten Datei vom Start
(ADR-0018). Er hebt auch den Wortlaut auf, der aktiviert wurde. Damit vergleicht der Expertenmodus, und an ihm sieht der
Service, um welche Maschine es bisher ging, auch wenn sich die Datei nicht mehr lesen lässt.

Ein Entwurf lässt sich löschen, auch einer, dessen Datei beschädigt ist. Was gilt oder je galt, nicht: Zu ihm geht
jemand zurück, wenn ein neues nicht taugt.

### Z und die Länge, mit der es genullt ist

Im Nullpunkt von Z steckt die Länge des Werkzeugs, mit dem er gesetzt ist. Hat ein Programm T2 mit 36,25 mm vermessen,
Z ist damit genullt, und dann wählt jemand unter „Vergleichen“ die 30 mm der Tabelle, fuhr das nächste Programm 6,25 mm
zu tief, und die Startprüfung fand nichts (B-311). Genauso, wenn jemand die Länge von Hand kürzer einträgt.

Der Service merkt sich deshalb zu jedem Nullen von Z mit dem Knopf das Werkzeug und die Länge, mit der LinuxCNC da
rechnete. Rechnet es seither um mehr als 0,5 mm kürzer, fragt der Startdialog in diesem Nullpunktsystem. Wer einen
abgenutzten Fräser nachstellt, bleibt darunter. Länger ist harmlos: Dann fräst es in der Luft. Lief ein Programm danach
bis zu seinem Ende, gilt die neue Länge als bestätigt.

### Zwei verschieden hohe Teile

Das Programm für das hohe Teil endet 5 mm darüber. Das für das flache daneben beginnt mit `G0 Z5` und führe von dort
hinein (Rest von B-130), auch wenn Z dazwischen ganz oben stand: Es kommt genau dort wieder herunter. Wo die Teile
stehen und wie hoch sie sind, sagt dem Service niemand. Er weiß aber, wo jedes Programm gefräst und wo jemand mit dem
Knopf genullt hat. Diese Stellen, die **Arbeitsplätze**, merkt er sich über das Ausschalten hinaus, höchstens 60. Jede
Kopie in einem Nest zählt einzeln. Was darüber hinausgeht, vergisst er, und dann fragt er einmal wie nach einem Update
(B-333). Zu jedem weiß er:

- Wo gefräst wurde, als Rechtecke in X und Y, und an welchem Nullpunkt. Das Teil reicht wohl bis zu ihm und bis zu 50 mm
  über alles hinaus: Eine Platte ist größer als das Loch in ihr. Ein breiterer Fräser kommt ihm um so viel eher zu nahe,
  wie er breiter ist. Hat dort nur jemand genullt, weiß niemand, wie weit es reicht, und jeder Weg zählt. Nur durch das
  Teil, an dem das Programm gerade fräst, reicht kein anderes hindurch. Sonst fragte der Dialog in einer Serie aus zwei
  Schraubstöcken bei jedem Stück (B-357). Mehr als 30 Rechtecke sind es nie. Dann werden die zwei eines, die am nächsten
  beieinanderliegen, und nie zwei über eine Lücke hinweg, in der ein anderes Teil stehen könnte (B-339).
- Ab welcher Höhe der Spitze dort sicher Luft war: so hoch, wie das Programm vor dem Schnitt zur Seite fuhr. Die Tiefe
  neben dem Teil oder zwischen zwei Lagen zählt nicht, und die Höhe, in der es beim Start zufällig stand, auch nicht.
  Wer Z nullt, sagt es genauer, 1 mm über der Spitze. Fuhr es nur ganz oben, weiß es niemand.
- Wo seine Oberseite ist, falls man das weiß. Dort hat jemand Z genullt, oder kein Schnitt liegt über dem Nullpunkt,
  dann ist der sie wohl. Ein Schnitt allein zeigt sie nicht, der erste geht vielleicht gleich 5 mm tief. Und wer von
  mehr als 20 mm darüber im Vorschub eintaucht, schneidet vielleicht eine dicke Platte in einem Zug bis auf den Tisch
  durch, auf dem der Nullpunkt liegt (B-343). Ebenso, wer von so hoch im Eilgang neben ihr bis dicht über ihn hinabfährt
  (B-355). Hat jemand Z mitten auf dem Teil genullt, zählt trotzdem das (B-356). Eine Rampe oder Wendel beginnt in der
  Luft und zählt nur mit ihrem Ende (B-326).

Drei Mal gilt eine Höhe nicht, die jemand beim Nullen gezeigt hat: wenn die Spitze für X oder Y höher stand als für Z,
denn vielleicht ist Z daneben auf dem Tisch gesetzt (B-328), wenn er das Nullen zurücknimmt, denn dann stand sie wohl
nicht auf dem Teil (B-329), und wenn das Werkzeug keine Länge hat und mit ihm seither ein anderer Nullpunkt in Z gesetzt
ist. Vielleicht steckt unter derselben Nummer jetzt ein längerer Fräser (B-331). Nur wer zwei Teile gleich nacheinander
nullt, ohne dass dazwischen etwas läuft, hat ihn wohl nicht gewechselt.

Von einem Nullpunkt aus lassen sich auch zwei Teile fräsen. Deshalb zählt jede Stelle für sich: Wer danach nur im
rechten Schraubstock fräst oder nullt, sagt nichts über das Teil im linken. Und wer immer nur G54 benutzt und es für ein
zweites Teil neu nullt, nimmt das erste damit nicht vom Tisch (B-327). Weg ist davon nur, was dort lag, wo das neue
berührt oder gefräst ist, samt dem Stück dazwischen. So fragt der Dialog bei Einzelstücken im selben Schraubstock nicht
nach den Bohrungen des letzten (B-332). Liegt in diesem Stück die Ecke eines anderen oder eine Stelle, an der daran
gearbeitet ist, etwa eines schmalen hohen zwischen zwei flachen, steht es noch da (B-341, B-354). Ebenso das, was ein
Messerkopf beim Überlauf nur überfährt: In der Richtung seiner Bahnen geht er weit über das eigene Teil hinaus (B-342,
B-356). Umgekehrt verliert das andere nur seinen eigenen Überlauf, wenn das neue allein darin liegt (B-351). Und zeigt
eine Kontur, wo ein geplantes Teil endet, gilt dessen Überlauf nicht mehr als Teil (B-357).

Zwei Teile stehen nie an derselben Stelle. Überdeckt das neue das alte um 15 mm und ragt daneben heraus, ist es ein
anderes, und vom alten ist nichts mehr da, auch nicht sein anderes Ende 200 mm weiter. Sonst fragte der Dialog auf einem
großen Tisch, auf dem jedes Stück woanders liegt, bei zwei von drei Starts nach Resten, die es nicht gibt (B-358). Das
gilt nur, wenn eine Bahn einmal um das alte herumging und es sein Rechteck fast ganz füllt. In einer geplanten Fläche
standen vielleicht zwei, und in der freien Ecke einer L-förmigen Platte hat ein anderes Platz.

Ein Teil ist nicht so groß wie das, das gestern an seiner Stelle lag. War das eine große Platte oder der geplante Tisch,
galten sonst alle kleinen Teile darauf als eines, und wer an einem fräste, nahm das andere mit weg (B-338). Von einem
großen Rechteck ist deshalb nach einem neuen Teil nur das weg, was höchstens 50 mm neben dessen Schnitten liegt, auch
wenn jemand nur G54 benutzt und schon nach einer einzigen Bahn (B-353). So bleibt auch von zwei Rohteilen, die in einem
Zug geplant sind, das eine stehen, wenn das andere getauscht wird. Und liegt der Nullpunkt eines anderen Systems an
derselben Ecke, nur tiefer, ist es wohl der zweite am selben Teil, etwa auf dem Boden einer Tasche. Wer von dort
graviert, hat kein neues Teil an diese Stelle gelegt (B-349).

Wer ein Teil umspannt oder von einem zweiten Nullpunkt aus bohrt, fräst daran oft nur ein paar Stellen. Wo sein Rand
ist, hat nur das Programm davor gezeigt. Was von ihm höchstens 50 mm neben den neuen Schnitten liegt, geht deshalb auf
das neue über (B-350). Es sagt aber nur, wie weit das Teil wohl reicht, und nicht, dass dort dieses steht: Sind zwei in
einem Zug geplant und ist das rechte jetzt ein anderes, liegt sein Stück der Fläche auch auf dem linken. Als eigener
Grund zählt es darum nie.

Welche Berührungen zu einem Teil gehören: Bis Z gesetzt ist, richtet jemand es noch ein, und jede zählt dazu. Danach nur
noch die an derselben Ecke und dort, wo an ihr schon gefräst oder berührt ist. Liegt sie weiter weg, ist es ein anderes
Teil, auch wenn X oder Y zufällig gleich sind: Wer es sich anders überlegt und G54 am Nachbarn nullt, hat das erste
nicht vom Tisch genommen (B-337).

Zwei Versehen fallen dabei auf (B-336): Ist nur Z neu gesetzt, und das weit weg von dort, wo das Programm fräst, hat
jemand X und Y vergessen, und dort steht noch das alte. Und berührte die Spitze eine Kante höher, als das Programm
zwischen seinen Schnitten fährt, hat er am höheren Teil Z vergessen. Eine Kante berührt, wer „X ist hier −3“ sagt. Bei 0
steht das Werkzeug darüber, nach Augenmaß oder mit einem Laserkreuz angepeilt, und das sagt über die Höhe nichts.

Die Startprüfung geht jede Fahrt des Programms durch, von dort aus, wo die Maschine wirklich steht, bis zu seinem Ende.
Führt eine tiefer an einem Arbeitsplatz vorbei, als dort Luft war, fragt der Startdialog. 0,5 mm zählen nicht, denn zwei
Schraubstöcke sind nie genau gleich hoch. Nicht im Weg ist ein Arbeitsplatz nur aus einem von vier Gründen:

1. Das Programm fräst dort selbst. Dann steht dort jetzt sein Teil. Wie hoch das ist, zeigt es selbst: Vor dem ersten
   Schnitt darf es nicht tiefer darüber fahren als später zwischen den Schnitten. Zeigt es das nicht, zählt der letzte
   Lauf an diesem Nullpunkt oder der Nullpunkt selbst. Unter die bekannte Oberseite am selben Nullpunkt darf es davor
   nie, auch wenn es immer so tief fährt: Dann fehlt ihm eher `G43`. Fährt es X, Y und Z in einem Satz schräg neben das
   Teil hinab, zählt nur, ob es dabei über das führt, was es gleich fräst. Hat dort vorher nur jemand genullt, steht das
   Teil auch danach noch da, außer wo das Programm wirklich fräst. Benutzt es mehrere Nullpunkte, beginnt mit jedem ein
   neuer Weg zu einem Teil: Welche Höhe es am vorigen genannt hat, sagt am nächsten nichts. Und was es am vorigen
   gefräst hat, steht noch da. Hängt jemand zwei Programme aneinander und geht es nach `G55` mit `G0 Z5` weiter, ist das
   5 mm über dem flachen Teil und 35 mm tief im hohen, das es eben gefräst hat (B-325). Lagen, die sich nur in Z
   unterscheiden, sind ein Teil.
2. Die Fahrt zählt vom selben Nullpunkt und bleibt über der Oberseite. Dort ist es fast immer dasselbe Teil, und zwei
   Programme fahren oft verschieden hoch darüber.
3. Die Fahrt bleibt über eigenem Grund: über einem eigenen Schnitt und dem Stück bis zum eigenen Nullpunkt, wenn der
   höchstens 50 mm weg ist, oder über dem, was ein Programm davor am selben Nullpunkt gefräst hat (B-334). Dann zählt
   vom anderen nur, was zwischen seinem Nullpunkt und seinen Schnitten liegt, denn zwei Teile dürfen dicht nebeneinander
   stehen. So rät es auch der Dialog: Z ganz nach oben, dann über das eigene Teil. Zwischen zwei eigenen Stellen gilt
   das nur, wenn sie höchstens 50 mm auseinander sind und dort kein bekanntes Teil steht, und im Umkreis von 50 mm um
   eine Stelle, an der am anderen eben jemand genullt hat, gar nicht: Vielleicht ist das schon das neue Teil. Weiter weg
   gilt es auch dann. Sonst fragte der Dialog von Loch zu Loch, wenn jemand zuerst alle Teile nullt (B-348). Wo es zum
   ersten Mal fräst, darf ein Programm am eigenen Teil so tief hinab, wie es will. Nur im Eilgang genau auf die Stelle,
   an der eben jemand genullt hat, darf es das nicht: Dort stand die Spitze gerade auf dem Teil (B-324). Und auch ein
   Schnitt ist eine Frage, wenn er durch das führt, was an einem anderen gefräst ist und noch dasteht, etwa wenn die
   eigene Bahn in ihm endet (B-351).
4. Auf demselben Weg, höchstens 2 mm daneben, ist nach einer Bestätigung schon ein Programm bis zu seinem Ende gekommen.
   Mehr darf es nicht sein: Vielleicht führte er 2 mm am hohen Teil vorbei (B-346). Das gilt, bis dort wieder ein
   Programm fräst oder jemand nullt, und auch danach, wenn der Weg über der Oberseite dieses Teils liegt. Sonst fragte
   der Dialog in einer Serie bei jedem Stück, und wer immer dasselbe bestätigt, liest nicht mehr. Kennt niemand die
   Oberseite, fragt er wieder: Eine Kontur in voller Tiefe zeigt nicht, wie hoch das Teil ist (B-330). Fräst dort
   dasselbe Programm, ändert das nichts: Mancher lädt eine Datei für beide Schraubstöcke und wählt nur das
   Nullpunktsystem von Hand. Ausgenommen ist allein der Weg über das eigene Teil, bevor es daran fräst, denn dort steht
   es bei jedem Lauf. Das gilt nur, solange er über allem liegt, was es dort fräst (B-352). Fährt es zu tief über eines,
   das es schon gefräst hat, wird dieser Weg nie frei. Dass er bei einem Trockenlauf ohne Teile frei war, beweist nichts
   (beides B-340). Ein Programm erkennt der Service am Inhalt, nicht am Namen: Mancher speichert jedes Teil als
   „job.ngc“.

Manches CAM schreibt jede Fahrt mit `G1`, auch die zum Teil. Als Schnitt gilt deshalb nur, was tiefer liegt als die
Höhe, in der es kurz davor fuhr, und nie die erste Fahrt zu seinem Teil. Steht das Werkzeug beim Start schon genau am
Nullpunkt, ist es dort angekommen: Viele nullen X, Y und Z und beginnen gleich mit `G1 Z-1` (B-323). Nennt ein Programm
keine Höhe, zählt eine Fahrt nicht, von der aus es gleich noch tiefer geht. Hielte der Service sie für einen Schnitt,
hätte das Programm überall gefräst, wo es entlangfuhr, und dort stünde angeblich nichts anderes mehr.

Nach einem Update, einem Stromausfall, mit geänderten Achsen oder mit mehr als 60 Teilen kennt der Service nicht alles.
Dann fragt er einmal auch ohne bekanntes Teil, wenn ein Programm nicht zuerst ganz oben über sein eigenes fährt, und
sagt dazu, dass er danach nur kennt, woran seither jemand gearbeitet hat. Als beantwortet gilt das erst, wenn es
wirklich im Dialog stand und nicht hinter einer wichtigeren Frage zurücktrat (B-345).

Der Rat im Dialog muss helfen. Trifft das Programm noch auf dem Weg zu seinem Teil auf ein anderes, genügt es, Z ganz
nach oben und X und Y über das eigene zu fahren. Fährt es zuerst von selbst an einen festen Platz, etwa zum
Werkzeugwechsel, oder kommt es erst später daran vorbei, hilft nur `G53 G0 Z0` im Programm oder eine größere
Sicherheitshöhe im CAM. Haben zwei Programme an einem Teil gefräst, nennt er das, dessen Höhe zählt (B-347). Und nach
einem „Stopp“ fragt er nach beidem: ob der Fräser noch im Teil steckt und ob weiter hinten ein anderes im Weg ist
(B-344).

Drei Fassungen davor sind gescheitert, weil sie errieten, was jemand meint. Die erste verglich die Höhe der Nullpunkte
(B-297). Die zweite kannte nur das letzte Teil und hielt jedes am selben Nullpunkt für das eigene: Nach dem Parken am
Programmende, nach der Referenzfahrt am Morgen und mit dem hohen Teil zwischen zwei flachen fuhr das Werkzeug ohne Frage
hinein. Die dritte hielt alles, was von einem Nullpunkt aus gefräst ist, für ein Teil: Wer an einem von zweien fräste,
räumte das andere damit vom Tisch (beides B-306). Jetzt zählt nur noch, wo etwas steht und wo die Spitze entlangfährt.
Die Tests stellen dafür Klötze auf eine nachgebildete Werkbank und lassen Programme, „Stopp“, Umspannen und Nullen
durcheinander laufen. Ob etwas getroffen wird, sagen allein die Klötze.

Was sie nicht sieht:

- was jemand von Hand oder in MDI fräst, ohne dort zu nullen, und Spannmittel, die höher sind, als das Programm für ihr
  Teil darüber fährt;
- wie dick eine Platte ist, die mit dem Nullpunkt auf dem Tisch in einem Zug durchgeschnitten ist, wenn der Fräser dafür
  höchstens 20 mm hinabging;
- ein Teil, das mehr als 50 mm über alles hinausragt, was daran gefräst oder berührt ist;
- ob das Teil wirklich getauscht ist. Fräst ein Programm dort, wo zuletzt ein anderes gefräst hat, hält der Service das
  alte für weg. Fragte er hier, käme die Frage bei jedem neuen Teil im selben Schraubstock;
- ein höheres Teil im selben Schraubstock, wenn niemand neu nullt, etwa weil Z immer auf dem Tisch liegt;
- ein Teil, an dem jemand nur X und Y genullt hat, ehe er mit demselben Nullpunktsystem am Nachbarn weitermacht: Bis Z
  gesetzt ist, hält er alle Berührungen für eines;
- wo genau der Rand eines Nachbarn ist, an dem nur gebohrt oder genullt ist. Fährt ein Fräser am eigenen Teil beim
  Überlauf in diesen Rand, ohne die Bohrungen zu erreichen, fällt das nicht auf. Fragte er hier, käme die Frage bei
  jeder Kontur neben einem anderen Teil. **Das ist die größte Lücke** (siehe die Messung unten);
- dass ein Messerkopf diesmal gar nicht überlief. Endet seine Bahn schon auf dem Teil und liegt darin eine Kontur, hält
  er es für so klein wie sie;
- ein Teil, das im Überlauf eines gestoppten Programms steht, wenn für beide dasselbe Nullpunktsystem gilt;
- ein Teil, das nach einer Bestätigung wieder an seinem alten Platz steht, bevor daran jemand arbeitet;
- dass ein Teil irgendwo höher ist als dort, wo es berührt und gefräst wird, zum Beispiel eine Nabe auf einem Flansch,
  wenn der Nullpunkt auf dem Flansch liegt;
- zwei Teile von einem einzigen Nullpunkt aus in einem Programm: Ist das erste das höhere und fährt es danach gleich auf
  die Höhe des zweiten, geht es ohne Frage durch das, woran es eben gefräst hat. Mit zwei Nullpunkten fällt es auf;
- die wahre Form. Als gefräst gilt das Rechteck um eine Bahn. Was in der freien Ecke einer L-förmigen Platte, in einem
  Rahmen oder neben einem schräg gespannten Teil steht, hält er deshalb für weg;
- dass zwei Teile auf einmal umfräst sind. Eine Bahn außen herum hält er für den Umriss eines einzigen;
- ein höheres Teil, das zwischen den eigenen Schnitten und dem eigenen Nullpunkt hereinragt, bis zu 50 mm weit, oder
  eines, das so nah neben dem neuen steht, dass er die Kante des einen für die des anderen hält;
- dass eine Werkzeuglänge falsch war, als er die Höhe eines Teils damit lernte, und einen Fräser ohne Länge in der
  Tabelle, den jemand zwischen zwei Teilen wechselt, die er gleich nacheinander nullt.

Umgekehrt fragt er manchmal nach einem Teil, das längst weg ist. Von selbst vergisst er es erst, wenn dort wieder jemand
arbeitet.

**„Hier steht keines mehr“** (LP-14, 02.01.2027). Der Startdialog nennt dann jeden Bereich auf dem Tisch, in dem der Service
außer am Nullpunkt dieses Programms noch ein Teil vermutet, in Maschinenkoordinaten, mit Programm und Nullpunktsystem. Wo
noch eines steht, kreuzt man an. Die übrigen vergisst er, wenn jemand den Knopf eine Sekunde hält. Vorgemerkt war der Knopf
als „Tisch ist leer“. Im Startdialog ist das aber nie wahr, denn dort steht ja das neue Teil.

Gefragt ist nach dem Bereich und nicht nach dem Teil. Er ist genau der, in dem der Service bis dahin warnt: alles, was dort
gefräst oder berührt ist, bis zum Nullpunkt und 50 mm darüber hinaus. Wer ihn ganz ansieht, nimmt also keine Warnung weg,
die noch nötig wäre. Davor stand in der Liste das Programm und die Mitte dessen, was es gefräst hat, und damit ließ auch ein
aufmerksamer Bediener vergessen, was noch dastand:

- Mancher nennt jedes Teil `1001.nc` und nimmt immer G54. Hinter einer Zeile stand dann mehr als ein Teil (B-457).
- Ein Programm fräst eine ganze Reihe, und nur das mittlere Teil kommt weg. Genannt war die Mitte der Reihe, und dort stand
  wirklich nichts mehr (B-466).
- Zwei Teile sind in einem Zug geplant, und das rechte bekommt noch ein eigenes Programm. Was so nah daneben liegt, gilt
  seitdem als ersetzt. Kam das rechte weg, stand nur dessen Platz in der Liste, und vor dem linken warnte danach niemand
  mehr (B-467).

Fräst auch dieses Programm in einem Bereich, ist er **von Anfang an angekreuzt**, und es steht dabei, warum: Nach dem ersten
Programm kommt oft ein zweites am selben Teil, mit einem eigenen Nullpunkt (B-458). Ganz weglassen hilft nicht. Auf einem
großen Tisch liegt das neue Stück meist ein Stück weit dort, wo das vorige lag. Genau danach fragt der Dialog am öftesten,
und der Knopf nützte dort in keinem einzigen Fall. Haken bleiben, solange der Dialog offen ist, auch nach der nächsten
Prüfung (B-459).

Was der Knopf nie tut: Er behauptet nicht, dass irgendwo Luft ist, er vergisst nicht, was am Nullpunkt dieses Programms
steht, und weiß der Service nach einem Update nicht, was sonst noch dasteht, fragt er danach weiter.

**Wie gut die Regel ist,** sagen drei nachgebildete Werkstätten, in denen allein Klötze entscheiden, ob etwas getroffen
wird:

- Auf zufälligen Werkbänken führten 1.201 von 7.945 Starts in ein bekanntes Teil, und jedes Mal kam die Frage. Was ein
  Messerkopf am eigenen Teil beim Überlauf trifft, zählt dort nicht mit.
- In einer engen Werkstatt, in der die Teile dicht nebeneinander stehen, zählt es mit. Dort führten 1.950 von 11.893
  Starts in ein Teil, 90 davon ohne Frage. Bei 71 davon kennt niemand den Rand des anderen. Bei den 19 übrigen läuft der
  Fräser durch bekannte Stellen, und beide Teile haben dasselbe Nullpunktsystem: Für den Service hat das eigene dort das
  andere ersetzt.
- In einer Werkstatt mit dem Interpreter von LinuxCNC, auch mit L-förmigen Platten und Rahmen, führten 784 von 12.522
  Starts in ein Teil, 43 davon ohne Frage. Bei 42 davon läuft der Fräser am eigenen Teil in das daneben. Einmal hatte
  jemand für ein neues Teil nur Z genullt und X und Y vergessen.

Stehen Teile dicht nebeneinander, bleibt also etwa jede zwanzigste solche Fahrt ohne Frage, und fast immer liegt es am
Rand des Teils daneben.

Wie oft er umsonst fragt, hängt am Arbeiten. Bei Einzelstücken im selben Schraubstock war das bei 7 von 540 Starts der
Fall. Auf einem großen Tisch, auf dem jedes Stück woanders liegt, waren es bei Programmen, die ganz oben beginnen, 15
von 100 Starts. Beginnen sie mit `G0 Z5`, waren es im Mittel 39 und im ungünstigsten Fall 71, nämlich mit Z auf dem
Tisch und dem Start aus der Referenzlage. Wer auf einem Endmaß nullt, wird beim ersten Programm meist gefragt, denn ob
es noch daliegt, weiß niemand.

Der Knopf „Hier steht keines mehr“ senkt das. In einer anderen Nachrechnung stand auf dem großen Tisch immer nur ein
Teil, jedes an einer anderen Stelle, und gezählt sind alle Starts, auch die wiederholten. Umsonst gefragt hat er dort bei
85 von 960, mit dem Knopf bei 54. Im ungünstigsten Fall waren es 85 von 640 und mit dem Knopf 42. Die übrigen sind jeweils
die erste Frage nach einem Teil, und die muss sein: Erst danach weiß er, dass es weg ist.

**Die Frage ist also eine Hilfe und kein Schutz.** Sicher ist der Weg zum Teil nur, wie das Wiki ihn rät: Jedes Programm
fährt zuerst Z ganz nach oben, dann über das Teil, dann hinab. Ob daneben genug Platz für einen breiten Fräser ist, muss
der Bediener selbst sehen.

## Verworfen

- **Sich beim Nullen Werkzeug und Länge merken,** damit die Startprüfung nicht mehr fragt, ob Z ohne Längenkorrektur
  mit genau diesem Werkzeug gesetzt ist (B-119). Wird ein Fräser unter derselben Nummer getauscht und seine Länge
  berichtigt, sieht das genauso aus wie eine berichtigte Länge desselben Fräsers. Im einen Fall ist der Nullpunkt
  falsch, im anderen nicht. Schwiege die Prüfung hier, führe sie im schlimmsten Fall um den Unterschied zu tief. Sie
  fragt also weiter. Was sie sich beim Nullen merkt, bringt eine Frage dazu und nimmt keine weg.

## Folgen

- Eine Kopie des Profils mit einer Änderung kostet weder Nullpunkte noch Werkzeuge.
- Wer den Namen der Maschine ändert, sagt vor dem Aktivieren, ob es dieselbe bleibt. Ist es eine andere, fängt sie neu
  an, und mit dem alten Namen ist alles wieder da.
- Wer zwei Maschinen gleich nennt, mischt ihre Werkzeuge. Beim Aktivieren steht deshalb, wessen Daten gelten und wie
  viele Werkzeuge es sind.
- Zum Sichern genügt es, `machines/`, `profiles/` und `programs/` zu kopieren (LP-15). Verweise in `machines/` müssen
  dabei Verweise bleiben.
- Das Protokoll bleibt eines je Rechner. Es sagt, was geschah, und nicht, was an einer Maschine eingerichtet ist.
