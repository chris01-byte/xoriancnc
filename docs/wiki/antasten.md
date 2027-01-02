# Antasten

*[Zur Startseite des Wikis](README.md)*

Antasten heißt: Die Maschine findet selbst, wo das Teil liegt und wie lang ein Werkzeug ist. Diese Seite zeigt, wie das
geht, was es dafür braucht und wo die Grenzen sind.

> [!WARNING]
> Geprüft ist es im Simulator und mit einer nachgebildeten Karte. An einem echten Taster lief es noch nie.

- [Taster und Messtaster](#taster-und-messtaster)
- [Im Simulator ausprobieren](#im-simulator-ausprobieren)
- [Den Taster vorbereiten](#den-taster-vorbereiten)
- [Das Teil antasten](#das-teil-antasten)
- [Vom Ergebnis zum Nullpunkt](#vom-ergebnis-zum-nullpunkt)
- [Werkzeuglängen messen](#werkzeuglängen-messen)
- [Fahren mit dem Taster](#fahren-mit-dem-taster)
- [Wenn es nicht geht](#wenn-es-nicht-geht)
- [In das Profil eintragen](#in-das-profil-eintragen)
- [Was es nicht kann](#was-es-nicht-kann)

## Taster und Messtaster

Das sind zwei verschiedene Geräte. Eine Maschine kann eines davon haben, beide oder keines.

| | **Taster** | **Messtaster** |
|---|---|---|
| Was es ist | ein Stift mit einer Kugel, der sich wie ein Werkzeug in die Spindel setzen lässt | ein Schalter, der fest auf dem Tisch steht |
| Was er findet | Kanten, Ecken, Oberflächen, die Mitte einer Bohrung | wie lang ein Werkzeug ist |
| Wo man ihn bedient | **„Einrichten“**, Taste **„Antasten“** | **„Werkzeuge“**, Taste **„Werkzeug messen“** |

Beide sind Schalter und melden nur eines: berührt oder nicht. Die Steuerung merkt sich, wo die Achsen in diesem
Augenblick standen, und rechnet den Radius der Kugel heraus.

## Im Simulator ausprobieren

Im Simulator liegt ein gedachtes Teil auf dem Tisch. Nur der Taster berührt es, ein Fräser fährt hindurch. Den Messtaster
berührt jedes Werkzeug. Alle Angaben sind Maschinenkoordinaten:

| Was | Wo |
|---|---|
| Platte | X 100 bis 220, Y 80 bis 180, Oberseite bei Z −130 |
| Tasche darin | X 115 bis 155, Y 100 bis 160 |
| Bohrung darin | Mitte X 190, Y 130, Durchmesser 30 mm |
| Messtaster | X 390, Y 290, Oberseite bei Z −110 |
| Wirkliche Länge eines Werkzeugs | 40 mm und dazu die halbe Nummer: T5 ist 42,5 mm lang, T99 ist 89,5 mm lang |
| Wirklicher Durchmesser der Kugel am Taster | 3,97 mm |

**Der erste Versuch,** nach Einschalten und Referenzfahrt:

1. Unter **„Werkzeuge“** ein **„Werkzeug anlegen“**: Nummer 99, Tasche 99, Art **„Taster“**, Durchmesser 4, Länge 89,5.
   Dann **„Werkzeug speichern“**.
2. **„Was steckt?“** drücken, T99 wählen, **„So ist es“**.
3. In MDI nacheinander `G53 G0 Z-5`, `G53 G0 X90 Y130` und `G53 G0 Z-45.5`. Die Kugel steht jetzt links neben der Platte,
   5 mm unter ihrer Oberseite.
4. Unter **„Einrichten“** auf **„Antasten“** drücken, dann **„Kante“**, dann **„rechts“**, denn dort liegt das Teil. Zum
   Schluss **„Antasten starten“**.
5. Der Taster fährt hin, hebt ab, sucht noch einmal langsam und hebt wieder ab. Als Ergebnis steht da: X in der Maschine
   100,016 mm, vielleicht auch 100,015. Die Kante liegt in Wirklichkeit bei 100. Der Rest kommt daher, dass die Kugel nur
   3,97 mm groß wirkt und nicht 4 mm, wie auf ihr steht. Genau das findet man beim [Vorbereiten](#den-taster-vorbereiten).

**Eine Werkzeuglänge messen:**

1. T5 mit Länge 42,5 anlegen und mit **„Was steckt?“** nennen.
2. **„Werkzeug messen“** drücken, dann **„Messtaster einrichten“** und **„Mit T5 einrichten“**. Jetzt weiß die Steuerung,
   wie hoch der Messtaster steht.
3. T6 anlegen, ruhig mit einer falschen Länge, etwa 40, und nennen.
4. **„Werkzeug messen“**, **„Werkzeuglänge“**, **„T6 messen“**. Heraus kommt 43, so lang ist T6 wirklich. Mit **„In die
   Tabelle übernehmen“** steht es auch dort, und die Steuerung rechnet gleich damit.

## Den Taster vorbereiten

**Zuerst die Bezugshöhe merken,** noch bevor er in die Spindel kommt, wie unter
[Z einrichten](nullpunkte-und-werkzeuge.md#z-einrichten-schritt-für-schritt) beschrieben. Daran misst er später seine
eigene Länge.

**Einmal, wenn er neu ist oder eine neue Spitze hat:**

1. **In die Werkzeugtabelle eintragen,** unter der Nummer, die im Profil steht, meist 99. Art **„Taster“**. Bei
   **„Durchmesser (mm)“** steht der der Kugel, bei **„Länge (mm)“** vorläufig 0.
2. **Der Steuerung sagen, dass er steckt:** **„Was steckt?“** und dort T99. Vorher keine Achse fahren: Solange sie ihn für
   einen Fräser hält, bremst sie bei einer Berührung nicht rechtzeitig.
3. **Einmal mit dem Finger antippen.** Erst dann sucht er. So merkt die Steuerung, ob das Kabel steckt: Ein loses sieht
   sonst aus wie ein Taster, der nichts berührt, und die Achse drückte ihn in das Teil. Das gilt nach jedem Einschalten
   und jedem Einsetzen neu. Bis dahin joggen die Achsen nur mit 120 mm/min. Im Simulator entfällt es.
4. **Rundlauf einstellen.** Mit einer Messuhr an der Kugel und den Schrauben am Taster, die Spindel dabei von Hand drehen.
   Läuft die Kugel nicht rund, stimmt keine Kante, und die Steuerung kann es nicht merken.
5. **Seine Länge messen.** Den Taster über **dieselbe** Fläche fahren, an der die Bezugshöhe gemerkt ist, und unter
   **„Werkzeuge“** auf **„Werkzeug messen“** und **„Länge des Tasters“** drücken. Danach **„In die Tabelle
   übernehmen“**. Ohne Länge findet er Kanten, aber keine Höhe.
6. **Seine Kugel messen.** Einen Ring fest und eben auf den Tisch legen, dessen Innendurchmesser genau bekannt ist. Ein
   Kugellager genügt, sein Innenring stimmt auf wenige Tausendstel. Den Taster hineinfahren, ungefähr in die Mitte, und
   **„Kugel des Tasters“** wählen. Der Durchmesser, der herauskommt, ist etwas kleiner als der aufgedruckte. Das ist
   richtig: Der Taster schaltet erst, wenn er sich ein wenig bewegt hat.

**Jedes Mal beim Einsetzen,** bevor eine Achse fährt: **„Was steckt?“** beantworten und einmal antippen.

## Das Teil antasten

Den Taster von Hand an seinen Platz fahren, dann unter **„Einrichten“** auf **„Antasten“** drücken. Auf den Tasten sieht
man, wo er stehen muss:

![Ein Druck auf „Antasten“ zeigt, was sich finden lässt](bilder/antasten-auswahl.png)

| Taste | Wo der Taster vorher steht | Was herauskommt |
|---|---|---|
| **„Kante“** | neben der Kante | X oder Y |
| **„Außenecke“** | links oder rechts neben dem Teil, nahe der Ecke | X und Y |
| **„Innenecke“** | in der Tasche, nahe der Ecke | X und Y |
| **„Bohrung“** | darin, ungefähr in der Mitte. Eine rechteckige Tasche geht genauso | die Mitte in X und Y, dazu der Durchmesser |
| **„Oberfläche“** | darüber | Z |

**Wie tief die Kugel stehen muss:** mindestens um ihren ganzen Durchmesser tiefer als die Oberkante, bei einer Fase um
deren Höhe mehr. Mit ihrer runden Unterseite träfe sie die Kante sonst zu spät. Ragt eine Kugel mit 4 mm nur 0,5 mm
darunter, liegt die Kante 0,7 mm daneben, und die Steuerung kann es nicht merken.

1. Wählen, was gesucht wird. Dann bei einer Kante, wo das Teil **vom Taster aus** liegt, und bei einer Ecke, **an
   welcher Ecke des Teils** er steht. Vorgeschlagen ist nichts, denn in der falschen Richtung fährt er ins Leere oder in
   ein Spannmittel.
2. Bei der Außenecke dazu, wie weit er in Y höchstens von der Ecke weg steht. An einer vorderen Ecke ist das der Weg
   hinter die vordere Kante. So weit fährt er um die Ecke herum, und so weit hinter die Kante in X. Also nicht weniger,
   als er wirklich weg ist, und nicht mehr, als das Teil breit ist.
3. Lesen, was über der Taste steht. Es darf nichts im Weg sein, auch keine Hand.
4. **„Antasten starten“** drücken.

![Außenecke: Die Skizze zeigt den Weg](bilder/antasten-ecke.png)

Jede Stelle berührt er zweimal, erst schnell und dann langsam, und es zählt die zweite. Weicht sie mehr als 0,3 mm von der
ersten ab, gilt keine: Dann ist das Teil locker, oder das Signal war eine Störung. Die Regler für Vorschub und Eilgang
wirken dabei nicht.

**Anhalten** geht mit **„Stopp“**, wie bei allem. Danach fährt nichts mehr von selbst. Der Taster drückt dann vielleicht
noch gegen das Teil. Mit den Jog-Tasten wegfahren, am besten nach oben. In die Richtung, in die er gedrückt hat, geht es
so lange nicht weiter.

## Vom Ergebnis zum Nullpunkt

Messen allein ändert keinen Nullpunkt. Zuerst steht da, was gemessen ist:

![Das Ergebnis, bevor ein Nullpunkt daraus wird](bilder/antasten-ergebnis.png)

1. Prüfen, ob die Zahlen zum Augenschein passen.
2. Benutzt man mehrere Koordinatensysteme, das richtige wählen.
3. Soll die Stelle nicht 0 sein, die Zahl eintragen. Liegt die Ecke im Programm bei X −5, also −5.
4. **„Nullpunkt setzen“** drücken.

Der Nullpunkt liegt dann an der **gemessenen** Stelle, auch wenn die Achsen inzwischen woanders stehen. Im
[Verlauf](nullpunkte-und-werkzeuge.md#verlauf-ansehen-und-zurücknehmen) steht dabei „angetastet“, und zurücknehmen lässt
es sich dort wie jede andere Änderung.

> [!IMPORTANT]
> **Jede neue Messung ersetzt die vorige.** Wer erst eine Kante in X misst und dann eine in Y, setzt nach jeder gleich den
> Nullpunkt. Sonst behält X den alten. Eine Ecke misst beide auf einmal.

**Ein Ergebnis gilt zehn Minuten.** Es verfällt früher, wenn jemand die Maschine ausschaltet, einen Nullpunkt oder ein
Werkzeug ändert oder ein anderes Werkzeug einsetzt. Bis dahin findet man es unter **„Antasten“** wieder, mit Achse und
Uhrzeit.

**Wer den Fräser danach einsetzt,** braucht dessen richtige Länge. Sie muss gegen dieselbe Höhe gemessen sein wie die des
Tasters. Wer sich an diese Seite hält, hat das.

## Werkzeuglängen messen

**Der Messtaster will einmal eingerichtet sein,** nach dem Einbauen und wenn er verrutscht ist:

1. Ein Werkzeug einsetzen, dessen Länge in der Tabelle **genau** stimmt, und es mit **„Was steckt?“** nennen. Es bekommt
   seine Länge wie unter [Z einrichten](nullpunkte-und-werkzeuge.md#z-einrichten-schritt-für-schritt). Der Taster geht
   dafür nicht: Zwei federnde Schalter drücken sich gegenseitig, und keiner misst dann richtig.
2. Einmal mit dem Finger auf den Messtaster drücken.
3. **„Werkzeug messen“**, **„Messtaster einrichten“** und dann **„Mit T5 einrichten“**. Auf der Taste steht das Werkzeug,
   das laut Steuerung steckt, und darüber seine Länge. Beides vergleichen.

**Danach geht jedes andere Werkzeug so:** einsetzen, nennen, **„Werkzeug messen“**, **„Werkzeuglänge“** und die Taste mit
seiner Nummer, etwa **„T6 messen“**. Von wo aus, ist gleich: Z fährt zuerst ganz nach oben, dann bis kurz vor den
Messtaster, langsam darüber und langsam hinunter. Neben dem Ergebnis steht, was bisher in der Tabelle steht. Erst **„In
die Tabelle übernehmen“** ändert sie, und dann rechnet die Steuerung auch gleich damit.

![Gemessene Länge neben der in der Tabelle](bilder/laenge-messen.png)

> [!CAUTION]
> **Bei einem breiten Werkzeug fragt das Fenster, wo es am tiefsten ist.** Ein Planfräser ist in der Mitte hohl, ein großer
> Bohrer oder Senker hat dort seine Spitze. An der falschen Stelle gemessen, käme jeder von beiden Millimeter zu kurz
> heraus, und jedes Programm führe um so viel zu tief.
>
> - **„in der Mitte, etwa Bohrer, Senker, Kugel- oder V-Nutfräser“**, also alles mit einer Spitze oder einer Kugel. Es
>   steht dann genau über dem Messtaster.
> - **„außen an den Schneiden, etwa Planfräser oder Schaftfräser“**, auch Bohrer mit Wendeplatten. Dann steht da, wohin
>   eine Schneide zeigen muss. Die Spindel von Hand dorthin drehen und erst dann bestätigen.

![Ein Planfräser wird an einer Schneide gemessen](bilder/breites-werkzeug.png)

**Ein sehr langes Werkzeug** hängt vielleicht auch ganz oben noch tiefer, als der Messtaster hoch ist. Steht es so lang in
der Tabelle, beginnt die Messung gar nicht. Steht es zu kurz darin, stößt es auf dem letzten, langsamen Stück seitlich an,
und die Messung endet mit einer Meldung. Dann bleibt nur das Messen von Hand.

**Ist Z schon mit diesem Werkzeug genullt,** gehören Nullpunkt und alte Länge zusammen. Ist die neue kürzer, rechnet die
Steuerung deshalb vorerst mit der alten weiter und sagt es. Was dann zu tun ist, steht unter
[Wenn sich eine Länge ändert](nullpunkte-und-werkzeuge.md#wenn-sich-eine-länge-ändert).

**Nach dem Ausschalten der Spindel** lehnt die Steuerung die Messung ab, bis die Spindel steht. Meldet kein Umrichter ihre
Drehzahl, rechnet sie so lange damit, wie die Spindel laut Profil zum Hochlaufen braucht. Dann noch einmal drücken.

## Fahren mit dem Taster

- **Die Spindel dreht sich nicht, solange er steckt.** Sie risse Taster und Kabel ab. Ein Programm, das sie einschaltet,
  startet nicht, `M3` in MDI lehnt die Steuerung ab, und auch darunter bleibt der Ausgang aus. Dasselbe gilt, solange er
  nur stecken **könnte**, etwa nach einem Neustart. Dann **„Was steckt?“** beantworten.
- **Fräsen geht mit ihm auch nicht.** Ein Programm, das mit T99 im Vorschub fährt und nirgends antastet, startet nicht,
  auch an einer Spindel mit eigenem Schalter.
- **Von Hand geht es langsamer.** So schnell, dass die Achse nach einer Berührung noch steht, bevor er ganz eingedrückt
  ist. Wie schnell das ist, steht unter der Geschwindigkeit. Solange er noch nicht angetippt ist, sind es 120 mm/min:
  Ohne Signal hielte ihn nichts an.
- **Berührt er etwas, halten alle Achsen an.** In die Richtung, in die eine Achse dabei fuhr, geht es nicht weiter, bis er
  wieder frei ist, auch nicht nach einer Zeile in MDI. Alle anderen gehen mit 120 mm/min, denn wohin es frei ist, weiß die
  Steuerung nicht. **Nach oben geht es immer.** In der Titelzeile von „Joggen“ steht so lange „Taster berührt etwas:
  wegfahren“.
- **Solange er etwas berührt, hält ihn sonst nichts an.** LinuxCNC bemerkt nur den Augenblick, in dem eine Berührung
  beginnt. Deshalb startet so lange kein Programm, und getippte Zeilen, die eine Achse bewegen, lehnt die Steuerung ab.
  Nur `G53 G0 Z0` geht, also ganz nach oben. Auch vor der [Referenzfahrt](bedienung.md#einschalten-und-referenzieren)
  fragt sie nach.
- **Mit `G0` in MDI schützt ihn niemand vor dem Tisch.** Löst er dabei aus, hält LinuxCNC zwar an, aber aus dem Eilgang
  reicht sein Federweg meist nicht.

![Der Taster berührt die Platte: Weiter nach rechts geht es nicht](bilder/taster-beruehrt.png)

## Wenn es nicht geht

| Meldung | Was zu tun ist |
|---|---|
| Unter der Taste steht „nicht im Profil“ | Im Profil steht kein Taster. [Eintragen](#in-das-profil-eintragen) |
| Bitte den Taster einmal mit dem Finger antippen | Genau das tun. Bleibt die Meldung, kommt kein Signal an: Kabel, Stecker und Eingang im Profil prüfen. Unter **„Diagnose“** steht, was er gerade meldet |
| Der Taster ist ausgelöst | Er berührt etwas, dann mit den Jog-Tasten wegfahren, am besten nach oben. Berührt er nichts, ist das Kabel lose, oder im Profil steht der falsche Kontakt |
| Der Taster ist in dieser Richtung schon gegen etwas gefahren | Nach oben oder zurück, also in die Gegenrichtung. Klemmt er nur, geht es wieder, sobald die Achse 20 mm zurück ist |
| Hier drückt schon etwas auf den Messtaster | Dasselbe mit einem Werkzeug, das auf ihm steht: nach oben fahren |
| Dafür muss T99 stecken, der Taster | Unter **„Werkzeuge“** mit **„Was steckt?“** sagen, was wirklich steckt |
| T99 steht nicht als Taster in der Werkzeugtabelle | Dort die Art auf **„Taster“** stellen. Ein Fräser unter dieser Nummer gäbe kein Signal |
| Der Taster hat auf 50 mm nichts berührt | Falsche Richtung, zu weit weg oder zu hoch. Näher heranfahren |
| Bei der Suche stand der Taster schon neben der Ecke | Er hat die Kante nur mit seiner runden Seite gestreift. Weiter zur Mitte der Kante stellen und noch einmal messen |
| Auf dem Weg zur nächsten Stelle ist etwas im Weg | Beim Fahren um die Ecke oder durch die Bohrung kam er an. Bei einer Außenecke war meist der angegebene Abstand zu klein, sonst steht ein Spannmittel dort |
| Der Taster hat beim zweiten Mal nicht an derselben Stelle ausgelöst | Das Teil ist locker, der Stecker sitzt nicht, oder der Taster hat Spiel |
| Es ist keine Bezugshöhe gemerkt | [Z einrichten](nullpunkte-und-werkzeuge.md#z-einrichten-schritt-für-schritt), Teil „Einmal“ |
| Das Werkzeug stößt schon ganz oben seitlich an den Messtaster | Mit den Jog-Tasten zurück, bis er frei ist. Das Werkzeug ist zu lang, um darüberzufahren. [Von Hand messen](nullpunkte-und-werkzeuge.md#z-einrichten-schritt-für-schritt) |
| Die Spindel ist gerade erst ausgeschaltet | Warten, bis sie sicher steht, und dann noch einmal drücken. Wie lange, steht in der Meldung |

## In das Profil eintragen

Am einfachsten geht es unter **„Konfiguration“** auf **„Angaben“**, Seite **„Taster“**. Zu jedem Feld steht dort, was es
bedeutet. Hängen sie an einer Karte, zeigt danach die letzte Seite der
[Inbetriebnahme](neue-maschine.md#teil-2-die-inbetriebnahme), ob beide sich an der richtigen Klemme melden.

Im [Maschinenprofil](maschinenprofil.md) sind es zwei eigene Abschnitte. Jedes Feld erklärt die
[Nachschlageseite](referenz/maschinenprofil.md#probe). Ein Beispiel für eine Mesa-Karte:

```toml
[probe]
tool = 99                       # unter dieser Nummer steht er in der Werkzeugtabelle
input = { input = 20, contact = "normally_closed" }
overtravel_mm = 4.0             # so weit gibt er nach, laut Datenblatt der kleinste Wert
fast_feed_mm_min = 300.0        # erste Suche
fine_feed_mm_min = 60.0         # zweite, genaue Suche
max_search_distance_mm = 30.0   # weiter sucht er nicht
retract_distance_mm = 2.0       # so weit hebt er ab

[toolsetter]
x_mm = 390.0                    # Mitte seiner Tastfläche, in Maschinenkoordinaten
y_mm = 290.0
plate_diameter_mm = 16.0        # bei breiteren Werkzeugen fragt er, wo sie am tiefsten sind
input = { input = 21, contact = "normally_closed" }
overtravel_mm = 5.0
fast_feed_mm_min = 300.0
fine_feed_mm_min = 60.0
retract_distance_mm = 2.0
```

- **Öffner nehmen,** wenn es geht (`normally_closed`). Reißt dann ein Draht ab, wirkt es wie „ausgelöst“, und alles hält
  an. Bei einem Schließer merkt es nur, wer antippt. Die Prüfung verlangt dafür eine eigene Bestätigung.
- **Beide an einem Eingang** gehen auch, dann steht in beiden Abschnitten derselbe. Die Steuerung kann sie aber nicht
  unterscheiden: Liegt der Taster als Öffner ausgesteckt im Schrank, ist auch der Messtaster dauernd „ausgelöst“.
- **Ist der Vorschub der ersten Suche zu schnell,** lehnt die Prüfung ihn ab und nennt den größten, der geht. Er folgt aus
  der Beschleunigung der langsamsten Achse und daraus, wie weit der Taster nachgibt. Für den Messtaster zählt dasselbe,
  denn das letzte Stück zu ihm hin suchen auch X und Y.
- **Wo der Messtaster steht:** Mit einem spitzen Werkzeug über seine Mitte fahren und auf der Seite **„Taster“** auf
  **„Jetzige Stelle übernehmen“** drücken. Dafür müssen alle Achsen referenziert sein.
- **Eine Tastplatte** für den Fräser trägt man als Messtaster ein. Das geht nur, wenn sie fest an einer Stelle liegt.

Steht in einem alten Profil noch `tip_diameter_mm`, nennt die Prüfung, was sich geändert hat. Beim Simulator stellt die
Steuerung es selbst um.

Was man **an der Maschine** prüft, bevor er zum ersten Mal sucht, steht in der
[Checkliste](../service/hardware-inbetriebnahme.md#taster-und-messtaster).

## Was es nicht kann

- Ob die Kugel rund läuft, merkt es nicht.
- Ein schräg gespanntes Teil findet es nicht. Es misst immer entlang der Achsen. Für ein gedrehtes Koordinatensystem lehnt
  es das Übernehmen ab.
- Einen Zapfen von außen misst es nicht, nur Bohrungen und Taschen. Mit zwei Kanten und der halben Summe geht es von Hand.
- Es misst nicht von selbst mitten im Programm, etwa nach jedem Werkzeugwechsel.
- Es kennt nur einen Taster.

Warum es so gebaut ist, steht in [ADR-0031](../adr/ADR-0031-antasten-mit-absoluten-zielen.md).
