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
- Übernommen wird nur einmal. In den alten Ordner legt er dazu eine Notiz mit den Prüfsummen. Sonst kämen mit einem
  neuen Namen der Maschine die Nullpunkte vom Tag des Updates zurück (B-298). Hat die alte Fassung danach
  weitergearbeitet, sind ihre Daten die neueren und zählen noch einmal. Was die neue bis dahin hatte, bleibt als
  `<Maschine>.before-1` daneben liegen.

### Zwei Anlässe, nach denen jeder Nullpunkt einmal bestätigt wird

| Was geschah | Warum |
|---|---|
| Der Rechner ging aus, ohne dass die Steuerung beendet war | Die letzte Änderung kann fehlen |
| Im Profil zählt eine Achse anders: Schritte je mm, Richtung, Referenzschalter oder das Verfahrende, an dem er sitzt | Eine Stelle hat dann andere Maschinenkoordinaten. Geschwindigkeit, Beschleunigung, Pulszeiten und das andere Verfahrende verschieben nichts |

Der Startdialog fragt dann in jedem Nullpunktsystem einmal, sobald es auf ihn ankommt, und nennt den Anlass. Das ist
dieselbe Frage wie nach allem anderen, was der Bediener nicht kennt (ADR-0026), keine neue Regel. Eine Bezugshöhe gilt
nach geänderten Achsen nicht mehr. Beides steht schon vor dem Aktivieren als Warnung da, die jemand bestätigt. Und es
gilt erst, wenn die Steuerung damit wirklich lief: Scheitert das Aktivieren, ist für das vorige Profil alles wie davor
(B-299).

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

### Zwei verschieden hohe Teile

Das Programm für das hohe Teil endet 5 mm darüber. Das für das flache daneben beginnt mit `G0 Z5` und führe von dort
hinein (Rest von B-130), auch wenn Z dazwischen ganz oben stand: Es kommt genau dort wieder herunter. Wo die Teile
stehen und wie hoch sie sind, sagt dem Service niemand. Er weiß aber, wo das Werkzeug zuletzt war, und merkt es sich
auch über das Ausschalten hinaus:

- an welchem Nullpunkt: dem letzten, zu dem das vorige Programm in X und Y fuhr, oder an dem jemand mit dem Knopf
  genullt hat,
- ab welcher Höhe dort Luft war: so hoch das Programm darüber fuhr, ohne ganz oben zu sein, und wenigstens 1 mm über
  seinem Nullpunkt. Beim Nullen 1 mm über der Spitze,
- wo es gefräst hat.

Endete ein Lauf vorzeitig, kann es an jedem Nullpunkt stehen, zu dem das Programm fuhr, und noch dort, wo es davor war.

Fährt ein Programm zuerst ganz oben über seine eigene Stelle in X und Y und dann hinab, fragt niemand. Fährt es vorher
hinab oder zur Seite, muss für jede Stelle, an der das Werkzeug stehen kann, einer von drei Sätzen stimmen. Sonst fragt
der Startdialog:

1. Es ist derselbe Nullpunkt, also sein eigenes Teil.
2. Es kommt nicht tiefer, als dort Luft war. Höchstens 0,5 mm, denn zwei Schraubstöcke sind nie genau gleich hoch.
3. Jemand hat das Werkzeug schon über das Teil dieses Programms gefahren, und dort liegt nicht das andere. So rät es der
   Dialog. Ein Teil reicht dabei von allem, was gefräst wird, bis zu seinem Nullpunkt und noch 5 mm darüber hinaus: Eine
   Platte ist größer als das Loch in ihr, und wer sein Teil anfährt, fährt nach X0 Y0.

Weiß der Service nicht, wo es war, etwa nach einem Update, einem Stromausfall oder mit geänderten Achsen, zählt nur der
dritte.

Die erste Fassung verglich nur die Höhe der Nullpunkte. Sie schwieg, wenn seit dem Einschalten noch nichts lief, nach
einem „Stopp“ während des Startens und wenn beide Nullpunkte auf dem Tisch liegen, und sie fragte ohne Grund bei 0,05 mm
Unterschied (B-297).

Was sie nicht sieht: Fräst ein Programm nur außen herum und liegt sein Nullpunkt auf dem Tisch, verrät nichts, wie hoch
das Teil ist. Und wer das Werkzeug danach selbst über ein anderes Teil fährt, weiß, wo es steht. Sicher ist nur, was das
Wiki rät: Jedes Programm fährt zuerst Z ganz nach oben, dann über das Teil, dann hinab.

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
