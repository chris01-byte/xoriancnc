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
  jemand bestätigen muss. Dort steht auch, wie es dieselbe bleibt: mit demselben Namen.
- Simulator und Karte teilen sich nie etwas, auch unter demselben Namen.
- Laufordner, INI und HAL bleiben unter `runtime/<Profil>/`. Sie entstehen bei jedem Start neu.
- Beim ersten Start übernimmt der Service die Daten aus dem Ordner des Profils, mit `--runtime-directory` auch die eine
  Ebene höher. Er kopiert sie nur: Geht das Update schief, hat die alte Fassung noch alles.

### Zwei Anlässe, nach denen jeder Nullpunkt einmal bestätigt wird

| Was geschah | Warum |
|---|---|
| Der Rechner ging aus, ohne dass die Steuerung beendet war | Die letzte Änderung kann fehlen |
| Im Profil sind Verfahrweg, Referenzfahrt oder Antrieb einer Achse geändert | Eine Stelle hat dann andere Maschinenkoordinaten. Geschwindigkeit und Beschleunigung zählen nicht |

Der Startdialog fragt dann in jedem Nullpunktsystem einmal, sobald es auf ihn ankommt, und nennt den Anlass. Das ist
dieselbe Frage wie nach allem anderen, was der Bediener nicht kennt (ADR-0026), keine neue Regel. Eine Bezugshöhe gilt
nach einer geänderten Z-Achse nicht mehr.

### Verlauf und Zurücknehmen

Der Service hält die letzten 50 Änderungen an Nullpunkten fest, auch an den festen Stellen von `G28` und `G30`: wann,
wodurch (Knopf, Zeile in MDI, Programm, zurückgenommen, außerhalb der Steuerung) und die Werte davor und danach. Was ein
Programmlauf ändert, ist eine einzige Änderung, auch wenn er in jeder Lage neu nullt.

Zurücknehmen lässt sich eine Änderung nur, solange noch gilt, was sie gesetzt hat. Bei mehreren an derselben Stelle ist
das die jeweils letzte, danach die davor. Zurück kommen genau die Werte von davor, und auch das steht im Verlauf. Nach
geänderten Achsen geht es für alles Ältere nicht mehr.

Ob danach eine Frage kommt, entscheidet derselbe Vergleich wie immer: Wer zurücknimmt, was ein Programm verstellt hat,
hat wieder, was er kennt, und keiner fragt. Wer ein Versehen zurücknimmt, bestätigt den alten Nullpunkt einmal.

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
  beide, und der Bediener entscheidet.
- **Die Länge aus der Z-Position** rechnet der Service in Maschinenkoordinaten, gegen eine gemerkte **Bezugshöhe**.
  Welches Nullpunktsystem, welche Verschiebung und welche Längenkorrektur gelten, ist dann gleich. Gesetzt wird sie mit
  der leeren Spindel oder einem Werkzeug bekannter Länge.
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
(ADR-0018).

Ein Entwurf lässt sich löschen, auch einer, dessen Datei beschädigt ist. Was gilt oder je galt, nicht: Zu ihm geht
jemand zurück, wenn ein neues nicht taugt.

### Zwei verschieden hohe Teile

Das Programm für das hohe Teil endet 5 mm darüber. Das für das flache daneben beginnt mit `G0 Z5` und führe von dort
hinein (Rest von B-130). Der Service merkt sich deshalb, wie hoch der Nullpunkt in Z lag, mit dem das letzte Programm
zuletzt fuhr. Beginnt das nächste mit einem anderen und war Z seither nicht ganz oben, fragt der Startdialog wie nach
einem Abbruch. Wer Z mit dem Knopf nullt, steht an dem Teil, um das es geht. Dann entfällt die Frage, sonst käme sie
ohne Werkzeuglängen nach jedem Wechsel.

## Verworfen

- **Sich beim Nullen Werkzeug und Länge merken,** damit die Startprüfung nicht mehr fragt, ob Z ohne Längenkorrektur
  mit genau diesem Werkzeug gesetzt ist (B-119). Wird ein Fräser unter derselben Nummer getauscht und seine Länge
  berichtigt, sieht das genauso aus wie eine berichtigte Länge desselben Fräsers. Im einen Fall ist der Nullpunkt
  falsch, im anderen nicht. Schwiege die Prüfung hier, führe sie im schlimmsten Fall um den Unterschied zu tief. Sie
  fragt also weiter.

## Folgen

- Eine Kopie des Profils mit einer Änderung kostet weder Nullpunkte noch Werkzeuge.
- Wer den Namen der Maschine ändert, fängt neu an. Das steht vorher da, und mit dem alten Namen ist alles wieder da.
- Wer zwei Maschinen gleich nennt, mischt ihre Werkzeuge. Beim Aktivieren steht deshalb, wessen Daten gelten und wie
  viele Werkzeuge es sind.
- Zum Sichern genügt es, `machines/`, `profiles/` und `programs/` zu kopieren (LP-15).
- Das Protokoll bleibt eines je Rechner. Es sagt, was geschah, und nicht, was an einer Maschine eingerichtet ist.
