# Hardware-Inbetriebnahme: die Checkliste

> Diese Liste geht eine qualifizierte Person an der realen Maschine durch. XorianCNC kann keine Hardware- oder
> Sicherheitsfreigabe erteilen. **An einer echten Maschine lief noch nichts davon.** Geprüft ist es im Simulator und mit
> einer nachgebildeten Karte. Kommt etwas anderes heraus als beschrieben, nicht weitermachen: Dann stimmt entweder die
> Maschine oder die Software nicht.

**Zwei Teile gehören zusammen.** Ob das Profil zur Maschine passt, weist die Inbetriebnahme am Bildschirm nach, Seite für
Seite: [Eine Maschine einrichten](../wiki/neue-maschine.md). Diese Liste nennt, was ein Mensch dazu ausprobieren muss, denn
das kann keine Software von selbst: ob die Maschine auch im Fehlerfall tut, was sie soll.

**Manches gehört vor eine Seite am Bildschirm.** In dieser Reihenfolge:

| Stufe | Zuerst hier | Dann am Bildschirm | Danach hier |
|---|---|---|---|
| **F2** Elektrik, Motoren stromlos | | Seite 1 bis 3 | [Karte und Verdrahtung](#karte-und-verdrahtung-motoren-stromlos-f2) |
| **F3** Achsen ohne Werkzeug | [Vor den ersten Bewegungen](#vor-den-ersten-bewegungen-f3) | Seite 4 bis 6 | [Einrichtbetrieb](#einrichtbetrieb) |
| | [Nocken und Platz](#endschalter-und-referenzschalter), Schritt 1 und 2 | Seite 7 | dort ab Schritt 3 |
| | [Umrichter ohne Motor](#spindel), Schritt 1 | Seite 8 und 9 | alle übrigen Abschnitte, der Reihe nach |

Jede Seite am Bildschirm hält Datum, Name und Messwert selbst fest. Was hier steht, notiert man von Hand.

## Karte und Verdrahtung, Motoren stromlos (F2)

**Kein Motor und keine Spindel bekommt Strom,** auch nicht bei entriegeltem Not-Aus. Karte, Schalter und die
Steuerspannung der Antriebe haben welchen. Hat ein Antrieb keine eigene Steuerspannung, ihn ausschalten, sein Motorkabel
abziehen und ihn dann einschalten: Ohne Strom meldet er eine Störung, und weder die Seite **„Schalter“** noch das
Einschalten geht dann. Jeder Kartentyp braucht diesen Durchgang einmal für sich.

1. Das Profil [ausfüllen](../wiki/neue-maschine.md#teil-1-die-angaben) und aktivieren. Pulszeiten und Klemmen gegen
   Datenblatt und Schaltplan prüfen, jede Warnung lesen.
2. Am Bildschirm die Seiten **„Karte“**, **„Not-Aus“** und **„Schalter“** durchgehen, samt jedem Draht. Auf jeder davon
   an einem zweiten Gerät nachsehen: **„Maschine einschalten“** muss grau bleiben, bis hier **„Prüfen beenden“** gedrückt
   ist, auch nach dem letzten Punkt.
3. Unter **„Diagnose“** muss danach „Mesa-Karte: in Ordnung“ stehen und „Antriebe: in Ordnung“.
4. Maschine einschalten, das geht erst jetzt. Einen Endschalter auslösen: Sie muss ausgehen und die Achse nennen. Den
   Schalter festhalten und einschalten: Es muss abgelehnt werden. **„Vom Endschalter wegfahren“** muss genau eine Richtung
   anbieten, weg vom Schalter. Hängen mehrere Schalter an einem Eingang, stehen alle da, zu denen er gehört.
5. Bei eingeschalteter Maschine das **Netzwerkkabel der Karte** abziehen. Alle Ausgänge müssen abfallen, auch die
   Freigabe der Spindel. Die Oberfläche muss melden, dass die Steuerung ausgefallen ist und die Mesa-Karte nicht
   antwortet. Nach dem Einstecken geht es mit **„Steuerung neu starten“** weiter. **Nur 7i76E:** Dasselbe noch einmal,
   aber statt des Kabels die 24 V an den Klemmen abschalten. Die Karte läuft dann weiter, ihre Eingänge aber sind blind.
6. Bei eingeschalteter Maschine die Störungsmeldung **eines** Antriebs auslösen. Die Maschine muss ausgehen und ihn
   nennen, und einschalten darf erst wieder gehen, wenn sie weg ist.
7. Datum und Ergebnis notieren. Erst jetzt ist F2 bestanden.

## Vor den ersten Bewegungen (F3)

1. **Den Not-Aus messen, bevor die Motoren angeschlossen werden:** Gedrückt darf an keinem Antrieb und am Umrichter keine
   Leistung mehr anliegen. Die Karte und ihre Klemmen behalten ihren Strom.
2. Alles ausschalten und die Motoren anschließen. Ab jetzt zu zweit: Eine Person bedient, die andere hat die Hand am
   Not-Aus. Alle Achsen bei gedrücktem Not-Aus von Hand etwa in die Mitte stellen. Die Spindel bleibt leer, der Tisch frei.
3. Am Bildschirm die Seite **„Antriebe“** durchgehen. Sinkt Z ohne Strom ab, **jetzt eine Bremse oder einen
   Gewichtsausgleich nachrüsten.** Bis dahin liegt unter Z bei jedem Ausschalten etwas Weiches.
4. Mit der Seite **„Drehrichtung“** bewegt sich zum ersten Mal etwas, mit der Seite **„Maßstab“** zum ersten Mal genau.

## Endschalter und Referenzschalter

Die ersten beiden Schritte gehören **vor die Seite „Referenzfahrt“**. Der Not-Aus ist dafür gedrückt.

1. **Jeder Referenzschalter muss ausgelöst bleiben, bis die Achse an ihrem Endschalter steht,** und jeder Endschalter bis
   zum Anschlag. Die Achse von Hand ganz ans Ende schieben und in der Diagnose nachsehen. Ist einer dort wieder „frei“, ist
   sein Nocken zu kurz: Eine Achse dahinter sucht ihren Referenzschalter in der falschen Richtung, bis der Endschalter sie
   aufhält. Fehlt der, endet sie im Anschlag.
2. **Hinter jedem Endschalter muss Platz bleiben,** bevor der Anschlag kommt. Den Weg messen und notieren. Er muss länger
   sein als der Bremsweg, den man [weiter unten](#stopp-totmann-und-referenz) misst.
3. Jetzt die Seite **„Referenzfahrt“**. Jede Achse fährt dort zuerst mit 1 mm je Druck auf jeden ihrer Schalter. An einem
   Endschalter muss die Maschine von selbst ausgehen, und **„Vom Endschalter wegfahren“** muss danach von ihm weg fahren.
   Hat dabei jemand den Not-Aus gedrückt, noch einmal: So ist nichts nachgewiesen.
   Hat jemand ein Ende übergangen: nachholen, sobald es geht, etwa wenn die Bremse von Z gelöst werden kann.
4. Steht dort nach der Fahrt, der Schalter sei noch ausgelöst, unter **„Angaben“**, Seite **„Referenz“**, bei **„Danach weg
   vom Schalter“** einen größeren Weg eintragen. Sonst fragt die Oberfläche bei jeder Referenzfahrt nach, und niemand sieht
   mehr nach, bevor er bestätigt.
5. **Ein loses Kabel.** Dafür zieht eine zweite Person im Schaltschrank den Draht des Schalters ab. Mit der Hand geht dabei
   niemand in die Nähe der Achse. Während Z referenziert, den Draht am Referenzschalter von X abziehen: Die Fahrt muss
   enden, bevor X sich bewegt. Danach X allein referenzieren und den Draht unterwegs, weit vor ihrem Ende, abziehen: Sie
   kehrt um und muss nach etwa 25 mm stehen. Dasselbe noch einmal, ihn aber nach einer halben Sekunde wieder anlegen und
   danach mehrmals kurz antippen: „Bereit“ mit referenzierter X-Achse darf danach nicht dastehen. An einem Schließer statt
   abzuziehen die beiden Drähte kurz verbinden. Endet auch eine gewöhnliche Fahrt mit der Frage nach einem losen Kabel,
   obwohl es fest sitzt, prellt der Schalter länger als 50 ms und gehört ersetzt.
6. Die Referenzfahrt aller Achsen zusammen prüfen. Die Reihenfolge muss stimmen, Z zuerst. Eine Achse, die laut Profil von
   Hand referenziert, bewegt sich nicht. Sie muss vorher genau an ihrer Marke stehen.
7. Dieselbe Stelle dreimal anfahren, jedes Mal nach neuem Einschalten und Referenzieren, und mit der Messuhr vergleichen.
   Die Abweichung ist die Wiederholgenauigkeit der Referenzschalter. Notieren.

## Einrichtbetrieb

1. Mit der Messuhr: Jeder Druck fährt genau die gewählte Schrittweite, auch ein Doppelklick nur eine.
2. Im Einrichtbetrieb den Not-Aus drücken und danach einschalten: Er darf nicht mehr an sein.
3. Fünf Minuten nichts drücken: Er geht von selbst aus, und oben links steht wieder „Nicht referenziert“.

## Spindel

Auf der Seite **„Spindel“**, mit leerer Spindel. **Wer an die Klemmen des Umrichters geht, trennt ihn zuerst vom Netz und
wartet die Entladezeit aus seinem Handbuch ab.** Seine Kondensatoren bleiben minutenlang geladen, und der Not-Aus ändert
daran nichts.

1. **Zuerst mit abgeklemmtem Motor:** Auf der Seite **„Laufen lassen“** halten und am Umrichter nachmessen. Die Freigabe
   muss kommen, die Spannung am Analogausgang muss zur Drehzahl passen, und beides muss nach wenigen Sekunden von selbst
   weggehen. Fragt die Seite danach, wie herum sie lief, **„Gar nicht“** antworten.
2. Umrichter vom Netz trennen, warten, den Motor anschließen und die Seite wiederholen. Mit der kleinsten Drehzahl beginnen
   und aus sicherem Abstand hinsehen. Hängt sie nur an einem Relais, läuft sie sofort mit voller.
3. Mit `M3 S…` in MDI die Drehzahl an drei Stellen mit einem Drehzahlmesser vergleichen. „Stopp“ und Not-Aus müssen sie
   jedes Mal ausschalten.
4. Die Zeit vom Stillstand bis zur größten Drehzahl und zurück bis zum Stillstand stoppen. Die längere von beiden gehört ins
   Profil, unter **„Hochlauf“**.

## Freigabekette

Bisher nur im Simulator geprüft. An der Maschine zuerst ohne Werkzeug, mit wenig
Vorschub und der Hand am Not-Aus. Erwartet wird jedes Mal: Die Achse bremst nach 0,15 s,
Achse und Spindel verlieren kurz danach ihre Freigabe, die Oberfläche nennt die Ursache,
und ohne neues Einschalten bewegt sich nichts. Wie lange sie zum Bremsen hat, folgt aus
dem Profil: eine leichte Maschine 0,15 s, eine schwere bis zu einer Sekunde.

1. Während einer langsamen Fahrt mit drehender Spindel `sudo pkill -KILL milltask`.
2. Ebenso `sudo pkill -STOP xorian-machine`, danach `sudo pkill -CONT xorian-machine`.
3. Ebenso `sudo systemctl kill --kill-whom=main --signal=KILL xoriand.service`. Ohne
   `--kill-whom=main` stirbt auch der Echtzeitteil, und die Kette wird nicht geprüft.
4. Ebenso den Not-Aus drücken. Die Maschine muss auch nach dem Entriegeln stehen
   bleiben, bis jemand neu einschaltet.
5. Dieselben Versuche beim gehaltenen Jog.
6. Nach jedem Versuch neu referenzieren und eine bekannte Position mit der Messuhr
   prüfen. Weicht sie ab, verliert der Antrieb beim Abschalten Schritte.

## Stopp, Totmann und Referenz

Ebenfalls bisher nur im Simulator geprüft. Ohne Werkzeug, mit wenig Vorschub und der
Hand am Not-Aus, jede Achse einzeln:

1. Achse mit dem gehaltenen Knopf joggen und loslassen. Sie muss sofort bremsen.
2. Knopf halten und dabei die Netzverbindung trennen oder die Browserseite schließen.
   Die Achse muss nach spätestens einer halben Sekunde stehen und nach dem
   Wiederverbinden stehen bleiben, auch wenn der Knopf noch gedrückt ist.
3. Im laufenden Programm „Stopp" drücken. Alle Achsen müssen stehen, und die Anzeige muss
   danach „Bereit" melden.
4. Während einer Bewegung „Maschine ausschalten" drücken. Die Achse muss erst bremsen und
   dann stromlos werden.
5. Nach jedem Ausschalten darf ohne neue Referenzfahrt weder ein Jog noch eine MDI-Zeile
   angenommen werden.
6. Mit der Anzeige „Pause" und „Bereit" darf sich nichts bewegen. Das über mehrere
   Programme mit Verweilzeit, `M0`, Spindelhochlauf und Einzelsatz beobachten.
7. In einem langen Programm den Service einfrieren:
   `sudo systemctl kill --kill-whom=main --signal=STOP xoriand.service`. Nach 2 s muss
   „Keine Verbindung zur Maschine" alles unter der Kopfzeile decken. „Stopp" oben rechts drücken:
   Es muss „Stopp nicht zugestellt" erscheinen, und das Programm läuft weiter. „Stopp" muss dabei
   ganz frei bleiben. Den Service binnen 60 s mit `--signal=CONT` wecken: Alle Achsen müssen dann
   anhalten. Wer länger braucht, muss neu drücken. Danach dasselbe ohne „Stopp": Ist die Anzeige
   wieder weg, darf die Seite 2 s lang nur annehmen, was anhält.
8. **Bremsweg messen**, je Achse und mit steigendem Tempo: aus dem Eilgang einer einzelnen Zeile
   (`G53 G0 …`), aus einem einzelnen Bogen und im Programm „Stopp" drücken. Der Weg ist zwei- bis
   viermal so lang, wie die Beschleunigung im Profil erwarten lässt. Notieren und am Bildschirm
   aushängen. Die Maschine muss danach „Bereit" melden. Schaltet sie sich stattdessen aus,
   bremst sie nicht so, wie LinuxCNC es vorgibt.
9. Eine Rückfrage schließen, etwa zu „X auf 0 setzen", und sofort weiter auf dieselbe Stelle
   tippen. Eine knappe Sekunde lang darf nur „Stopp" etwas auslösen, kein Knopf darunter. Ebenso nach
   „Stopp": Wer danebentrifft, darf nichts in Gang setzen.
10. Am Touchscreen den Daumen auf die freie Fläche legen und die Seite damit ein Stück
    verschieben, ihn liegen lassen und mit der anderen Hand „Stopp" drücken. Das Programm muss
    sofort anhalten. Dasselbe mit „Maschine ausschalten".
11. „Mit Tasten fahren" ausgeschaltet lassen und alle Pfeil- und Bildtasten drücken, auch während
    ein Regler oder ein Textfeld den Fokus hat. Es darf sich nichts bewegen.
    Dann einschalten, die Seite rollen oder den Griff eines Reglers berühren und dieselben Tasten drücken:
    Auch dann darf sich nichts bewegen. Zuletzt neu einschalten und mit jeder der sechs Tasten
    kurz fahren, Z zuerst weit weg vom Tisch. Die Richtung muss stimmen.
12. „Dauernd" wählen, mit einem Finger eine Achse fahren und dabei mit der Maus auf „1 mm" klicken. Der
    Klick darf nichts ändern, und die Achse muss beim Loslassen stehen.
13. Esc drücken, während ein Programm läuft, auch aus einem Textfeld heraus. Alles muss anhalten.
14. Referenzfahrt: Die Rückfrage muss genau die Reihenfolge und Richtung nennen, in der die Achsen dann
    fahren. Vorher prüfen, dass der Weg frei ist. Danach die Achse von Hand auf ihren Schalter
    schieben (Maschine aus) und noch einmal beginnen: Die Rückfrage muss jetzt sagen, dass sie zuerst
    andersherum fährt, und darf erst nach dem Haken starten.
15. Am Touchscreen quer über die Regler für Vorschub und Spindel wischen und neben ihren Griff tippen. Kein
    Wert darf sich ändern. Dann den Griff ziehen: Er muss folgen.
16. Ein Programm anhalten und „Fortsetzen" nur antippen. Es darf nichts geschehen. Erst nach einer
    Sekunde Halten läuft es weiter.
17. Die Spindel mit hoher Drehzahl laufen lassen und „Stopp" drücken. Oben links muss „Spindel läuft noch
    aus" stehen, bis sie wirklich steht, und nach „Maschine ausschalten" und nach dem Not-Aus die Warnung,
    dass sie noch dreht. Ohne Umrichter am Modbus, oder wenn der Not-Aus ihm den Strom nimmt, steht
    stattdessen „Spindel aus oder im Auslauf" da. „Spindel steht" darf nie erscheinen, solange sie dreht.
18. Von einem zweiten Rechner im selben Netz aus prüfen, dass der Maschinenrechner keinen Port 5005
    anbietet, zum Beispiel mit `nc -z -v ADRESSE 5005`. Er muss die Verbindung ablehnen.

## Startprüfung und Programmlauf

Bisher nur im Simulator geprüft. Ohne Rohteil und mit einem kurzen, bekannten Werkzeug:

1. Nullpunkt setzen, ein kleines Programm laden und „Start" drücken. Der Fahrbereich im
   Startdialog muss zu dem passen, was die Achsen gleich tun, mit Maßstab nachgemessen.
2. Den Nullpunkt so weit verschieben, dass das Programm den Verfahrweg verlässt. Der Start
   muss gesperrt sein und die Achse nennen. Danach zurückstellen.
3. Programm mit reduziertem Vorschub und der Hand am Not-Aus über dem Werkstück laufen
   lassen: Nullpunkt in Z um eine bekannte Höhe anheben, dann im Startdialog kontrollieren.
4. Den Startdialog offen lassen und in einem Terminal eine Achse 1 mm verfahren, mit
   `sudo -u xorian env HOME=/var/lib/xoriancnc /opt/xoriancnc/current/.venv/bin/python
   /opt/xoriancnc/current/tools/send_command.py jog.increment x plus 1 100`. „Programm starten" muss
   danach ablehnen.
5. Im Lauf das Original speichern und löschen. Die Maschine muss unverändert weiterfahren.
6. Zwei Nullpunkte `G54` und `G55` weit auseinander setzen und in `G55` ein Programm starten.
   Einmal „Stopp" und einmal den Not-Aus drücken, während die Spindel hochläuft. Danach muss
   `G0 X0 Y0` in MDI dorthin fahren, wo die Anzeige den Nullpunkt nennt. Dasselbe mit einem
   Programm, das nach der ersten langen Bewegung `G91` und `G20` enthält: Danach muss
   `G0 X10` genau 10 mm neben dem Nullpunkt enden.
7. **Vor dem ersten Werkzeugwechsel** Z auf halbe Höhe fahren und in MDI `G53 G1 Z0 F500` eingeben,
   die Hand am Not-Aus. Z muss nach **oben** fahren und dort vor dem Endschalter stehen. Dann ohne
   Werkzeug `M3 S…` und `T1 M6` eingeben: Die Spindel geht aus, Z fährt nach oben, X und Y stehen,
   und erst dann erscheint die Aufforderung. „Die Spindel steht" darf erst erscheinen, wenn sie
   wirklich steht. Vor der Bestätigung darf sich nichts bewegen.
8. Ein Programm mit zwei verschieden langen Werkzeugen in sicherer Höhe laufen lassen. Beide
   Spitzen müssen gleich hoch über dem Tisch stehen, und Z darf den Fahrbereich aus dem
   Startdialog nicht verlassen.
9. An Restzeit und Fortschritt ablesen, ob die Beschleunigungen im Profil stimmen. Liegt die
   Restzeit weit daneben, passen sie nicht zur Maschine.
10. Ein Programm starten, in dem nach einer langen Bewegung `G92 X0 Y0` steht. Während dieser
    Bewegung den Not-Aus drücken, den Service beenden und den Rechner neu starten. Der Nullpunkt
    muss derselbe sein wie vor dem Programm.
11. Eine Ecke aus zwei langen Wegen mit 3000 mm/min in ein Reststück fräsen. Sie muss auf 0,05 mm
    scharf sein. Ist sie runder, folgt die Achse ihrem Sollweg nicht.

## Probelauf und „Sicher anfahren"

Bisher nur im Simulator und mit einer nachgebildeten Karte geprüft. **Vor dem ersten echten Programm.** Ohne Rohteil und
ohne Spannmittel, mit einem kurzen Werkzeug, die Hand am Not-Aus. Eine Messuhr an der Z-Achse zeigt, ob sie wirklich steht.

1. Ein Programm laden, das `M3` und `M8` enthält und mehrere Zentimeter tief geht. Z in MDI auf halbe Höhe fahren und
   „Probelauf" starten. Zuerst fährt nur Z, ganz nach oben. Erst wenn es steht, fahren X und Y, und fast zugleich
   erscheint oben links „Probelauf". Dann die Messuhr ansetzen: **Sie darf sich bis zum Ende nicht rühren.** Spindel und
   Pumpe bleiben aus.
2. Am Ende verschwindet „Probelauf", und „Bereit" steht da. Dabei darf Z nicht zucken. Danach in MDI `G53 G0 Z-5`: Z muss
   genau 5 mm fahren.
3. Denselben Probelauf mit „Stopp" abbrechen, während der Bildschirm für Z eine große Tiefe nennt und der Regler für den
   Eilgang auf 10 % steht. X und Y halten an, und der Bildschirm bestätigt es nach etwa einer Sekunde. Danach wieder
   `G53 G0 Z-5`.
4. Dasselbe mit dem Not-Aus. Nach dem Entriegeln und Einschalten darf Z nicht zucken. Neu referenzieren und die Höhe
   nachmessen.
5. Während eines Probelaufs in einem Terminal `sudo pkill -KILL milltask`. X und Y halten an, Z bleibt oben, und die
   Spindel läuft nicht an. Nach dem Neustart der Steuerung steht „Probelauf" nicht mehr da.
6. Die Spindel in MDI mit `M3 S…` einschalten und einen Probelauf starten. Sie muss ausgehen, bevor X und Y fahren, und
   danach aus bleiben.
7. Ein Programm mit zwei Werkzeugen als Probelauf fahren. Niemand wird nach einem Werkzeug gefragt. Danach nennt der
   Bildschirm noch das, was steckt, und der echte Start verlangt das erste des Programms.
8. Jetzt ein Spannmittel aufspannen, das höher ist als das Teil, aber sicher unter der obersten Stellung der Spitze bleibt,
   und den Probelauf mit wenig Eilgang darüber hinweg fahren lassen.
9. „Sicher anfahren": Z auf halbe Höhe, X und Y weit weg vom Teil. Im Startdialog „Start", dann „Sicher anfahren" wählen
   und die Stelle mit dem Programm vergleichen. Zuerst muss Z **ganz** oben sein, erst dann dürfen X und Y fahren, und die
   Spitze muss über dem ersten Schnitt ankommen. Erst dort beginnt das Programm.
10. Dasselbe noch einmal und „Pause" drücken, während Z nach oben fährt, dann „Fortsetzen", und noch einmal „Pause",
    während X und Y fahren. Jedes Mal müssen alle Achsen stehen bleiben, und die Spindel darf nicht anlaufen.

## Nullpunkte, Werkzeuge und Profilwechsel

Bisher nur im Simulator geprüft. Ohne Rohteil, die Spindel aus:

1. Mit einem Taststift oder Fräser an eine Kante fahren, den Halbmesser als Zahl eintragen und nullen. Danach muss
   `G0 X0` in MDI, weit genug über dem Teil, die Mitte der Spindel genau über die Kante stellen.
2. Zwei Teile in G54 und G55 aufspannen. Ein Programm in G54 laufen lassen, dann für das zweite Teil nullen und im Dialog
   G55 wählen. Unter „Nullpunkte" darf sich an G54 nichts geändert haben.
3. X an einer falschen Stelle nullen und es unter „Nullpunkte" zurücknehmen. `G0 X0` muss wieder zur alten Stelle fahren.
4. Für den Rechner den Strom ziehen, kurz nachdem ein Nullpunkt gesetzt ist. Nach dem Einschalten und der Referenzfahrt
   muss der Startdialog nach ihm fragen, und `G0 X0 Y0` muss dorthin fahren, wo er war. Wie genau, zeigt die Messuhr:
   Es ist die Wiederholgenauigkeit der Referenzschalter.
5. Bezugshöhe mit der leeren Spindel merken, zwei Werkzeuge über „Länge aus Z-Position" vermessen, und Z mit dem ersten am
   Teil nullen. Mit dem zweiten in MDI `G0 Z5` eingeben und den Abstand mit einem 5-mm-Endmaß prüfen, die Hand am Not-Aus.
   Dasselbe nach einem Neustart: Dafür zuerst „Was steckt?" beantworten. Dann beim ersten die Länge um 1 mm kürzer
   eintragen und ein Programm in diesem Nullpunktsystem prüfen: Der Startdialog muss nach Z fragen. **Abbrechen**, die
   richtige Länge wieder eintragen.
6. Im Profil die Geschwindigkeit einer Achse ändern, prüfen und aktivieren. Nullpunkte und Werkzeuge müssen dieselben sein,
   und der Startdialog darf nicht nach ihnen fragen. Danach die Schritte je mm einer Achse ändern: Jetzt muss er fragen.
7. Zwei verschieden hohe Teile in G54 und G55. Das Programm am höheren laufen lassen, dann eines für das flachere laden,
   das mit `G0 Z5` beginnt und erst danach X und Y fährt. Der Startdialog muss fragen, auch wenn Z ganz oben steht.
   **Abbrechen**, Z ganz nach oben und X und Y von Hand über das flachere fahren, neu prüfen: Jetzt darf er nicht fragen.
   Wieder zurück über das hohe fahren, „Start" und dann „Sicher anfahren" wählen: Auch jetzt darf er nicht fragen.
   Dann laufen lassen, Z ganz nach oben und X und Y so stellen, dass das hohe Teil zwischen Werkzeug und flachem liegt,
   neu prüfen: Jetzt muss er wieder fragen.
8. Nur wenn Z von Hand referenziert: Bezugshöhe merken, ausschalten, einschalten, neu referenzieren. „Länge aus
   Z-Position" muss ablehnen, bis die Höhe neu gemerkt ist.
9. Zum Schluss unter „Einrichten" wieder G54 wählen. Sonst gilt weiter G55 aus Schritt 2 und 7, und ein Programm, das sein
   System nicht nennt, arbeitet dort.

## Taster und Messtaster

Bisher nur im Simulator und an einer nachgebildeten Karte geprüft. Wie man sie benutzt und ins Profil einträgt, steht im
Wiki unter [Antasten](../wiki/antasten.md). Am Bildschirm zuerst die letzte Seite der Inbetriebnahme durchgehen, „Taster“:
Sie zeigt, dass sich jeder an seiner Klemme meldet und dass ein abgezogener Draht auffällt. Hier steht, was danach an der
Maschine zu prüfen ist. Jede Stufe erst, wenn die vorige stimmt. Zum Antasten einen Rest aus Holz oder Kunststoff
aufspannen, und die Hand bleibt am Not-Aus.

**Zuerst mit Reserve:** Im Profil `overtravel_mm` bei beiden nur **halb so groß** eintragen, wie im Datenblatt steht. Aus
diesem Wert folgt, wie schnell die Achsen mit dem Taster fahren. Bremst eine schlechter, als im Profil steht, bleibt er
trotzdem heil. Lehnt die Prüfung dann `fast_feed_mm_min` ab, so lange den kleineren Wert nehmen, den sie nennt.

**Bevor eine Achse ihn bewegt**

1. **Zuerst referenzieren, noch ohne Taster.** Dann in der Werkzeugtabelle unter der Nummer aus dem Profil, meist 99, ein
   Werkzeug der Art „Taster" anlegen, mit dem Durchmesser seiner Kugel. Erst jetzt den Taster einsetzen, sein Kabel
   stecken und unter „Was steckt?" nennen. Unter „Diagnose" steht „Taster" auf „frei, noch nicht geprüft". Solange ihn
   ein Finger drückt, steht dort „ausgelöst", und danach „frei". Dasselbe am Messtaster.
2. Beide Kabel nacheinander abziehen. Bei einem Öffner steht danach „ausgelöst". Bei einem Schließer bleibt es bei „frei":
   Ein loses Kabel fällt dann nur noch beim Antippen auf.
3. Die Maschine aus- und wieder einschalten, **Z ganz oben**, und referenzieren. „Antasten" öffnen, „Kante" und eine Seite
   wählen, ohne den Taster zu berühren. Jetzt fehlt nur noch eines: „Antasten starten" muss grau bleiben, und darüber
   steht, dass jemand ihn antippen soll. Nach dem Antippen geht die Taste. Mit „Zurück" verlassen.
4. **Den Umrichter vom Netz trennen** und am Ausgang der Karte messen, der die Spindel einschaltet. Mit dem Taster laut
   Steuerung in der Spindel `M3 S1000` in MDI eingeben: Sie lehnt ab, und der Ausgang bleibt aus. Die Steuerung neu
   starten und dasselbe versuchen, ohne vorher „Was steckt?" zu beantworten. Erst mit einem Fräser geht er an.

**Von Hand dagegen fahren**

Nach Schritt 4 steckt laut Steuerung ein Fräser, und sie hielte mit dem Taster nirgends an. **Deshalb zuerst:** Z ganz nach
oben, den Taster einsetzen, mit „Was steckt?" nennen, referenzieren und antippen. In der Spalte links muss neben „T" seine
Nummer stehen, und unter den Jog-Tasten „Mit dem Taster höchstens …". Steht dort etwas anderes, nicht fahren.

5. Bei 10 % gegen den Rest joggen. Die Achse hält an, ohne zu rucken, und die Meldung nennt den Taster. In dieselbe
   Richtung geht es danach nicht weiter, in alle anderen nur langsam, nach oben immer. In MDI muss die Steuerung jetzt
   eine Zeile wie `G91 G1 X0.1 F100` ablehnen. Vom Teil wegfahren und den Istwert der Berührung merken.
6. Dasselbe schneller, erst mit 50 %, dann mit 100 %. Unter den Tasten steht, wie schnell das mit dem Taster wirklich ist.
   Wie weit er danach eingedrückt ist, zeigt der Istwert gegenüber Schritt 5. Es muss jedes Mal weniger sein als
   `overtravel_mm`. **Ist es mehr, nicht weitermachen:** Die Achse bremst schlechter, als im Profil steht. Dort eine
   kleinere Beschleunigung eintragen und von vorn beginnen.
7. Mit der Messuhr prüfen, ob die Achse nach diesem Halt noch dort steht, wo der Istwert es sagt. Sonst verliert sie dabei
   Schritte.
8. **Den Messtaster genauso,** bevor zum ersten Mal ein Werkzeug von selbst auf ihn fährt: mit einem stumpfen Rundstab statt
   des Tasters, den man vorher nennt, bei 10 % von oben dagegen. Z hält an und geht nicht tiefer, bis er wieder frei ist.
   **Dann mit dem Finger von der Seite** gegen ihn drücken und unter „Diagnose" nachsehen, ob er „ausgelöst" meldet. Viele
   schalten nur von oben. Dann merkt die Steuerung nicht, wenn ein zu langes Werkzeug seitlich anstößt: Vor jedem Messen
   selbst nachsehen, ob es ganz oben über ihn hinwegkommt.
9. Stimmt es in X, Y und Z, `overtravel_mm` aus dem Datenblatt eintragen und Schritt 6 wiederholen.

**Antasten**

10. Eine Kante antasten und während der schnellen Suche „Stopp" drücken. Alles steht, und nichts fährt von selbst weiter.
11. Dieselbe Kante fünfmal antasten. Streuen die Ergebnisse um mehr als etwa 0,02 mm, hat etwas Spiel: Taster, Spannung
    des Teils oder Achse.
12. **Rundlauf:** Eine Kante in X antasten. Die **Spindel** von Hand um 180° drehen, den Taster dabei nicht in der Zange
    lösen, und dieselbe Kante noch einmal antasten. Der halbe Unterschied ist der Versatz der Kugel in X, eine Messuhr an
    der Kugel zeigt beim Drehen das Doppelte. **Dasselbe an einer Kante in Y:** Liegt der Fehler quer, sieht man ihn in X
    nicht. Mit den Schrauben am Taster nachstellen, bis beide verschwinden.
13. Länge und Kugel messen lassen ([so geht es](../wiki/antasten.md#den-taster-vorbereiten)). Danach ein Endmaß oder eine
    Leiste bekannter Breite links und rechts antasten: Der Unterschied muss ihre Breite sein.
14. Eine Ecke antasten, den Nullpunkt übernehmen, einen Fräser einsetzen und nennen. `G0 X0 Y0`, weit genug über dem Teil,
    muss seine Mitte genau über die Ecke stellen.

**Messtaster**

15. Mit einem spitzen Werkzeug von Hand über seine Mitte fahren und unter „Konfiguration", „Angaben", Seite „Taster",
    „Jetzige Stelle übernehmen" drücken. Dann prüfen und aktivieren.
16. „Messtaster einrichten" mit einem Werkzeug, dessen Länge genau stimmt. Den Regler für den Eilgang dafür auf 10 %
    stellen. Beim ersten Mal nachsehen, ob es wirklich über der Tastfläche ankommt, und sonst sofort „Stopp" drücken.
17. Dasselbe Werkzeug dreimal messen. Die Längen dürfen nicht mehr streuen als beim Antasten.
18. Ein zweites Werkzeug messen, einmal am Messtaster und einmal von Hand über „Länge aus Z-Position". Beide Längen müssen
    zusammenpassen. Sonst stimmen alte und neue Werkzeuge nicht zueinander, und eines von beiden führe zu tief.
19. Mit „Was steckt?" sagen, die Spindel sei leer, und „Werkzeuglänge" wählen. Die Steuerung muss ablehnen: Ohne Werkzeug
    drückte die Spannmutter den Messtaster zusammen.
20. Mit einem Fräser die Spindel kurz ein- und wieder ausschalten und gleich danach messen wollen. Die Steuerung muss
    ablehnen, bis sie sicher steht. Dreht sie dann noch, unter **„Hochlauf“** mehr eintragen.
21. Einen Planfräser messen, der breiter ist als die Tastfläche. Auf die Frage, wo er am tiefsten ist, „außen an den
    Schneiden" wählen. Der Dialog sagt, wohin eine Schneide zeigen muss, und genau sie muss den Messtaster treffen. Danach
    einen breiten Bohrer oder Senker mit „in der Mitte": Dort muss seine Spitze ankommen.

## Parken und ausschalten

Nur, wenn im Profil eine Parkstelle steht. Beim ersten Mal mit leerer Spindel, freiem Tisch und wenig Eilgang.

1. Im Dialog steht jeder Weg. Genau so muss sie fahren: Z ganz nach oben, erst dann X und Y, erst dann Z langsam hinunter.
   Die Maschine geht erst unten aus.
2. Unten angekommen, sinkt Z vielleicht noch ein Stück. Sie muss danach aufliegen oder frei hängen, ohne etwas zu drücken.
   Sonst die Höhe der Parkstelle im Profil ändern.
3. Noch einmal, und „Stopp“ drücken, während Z hinunterfährt: Alles hält an, und die Maschine bleibt ein.
4. Mit „Was steckt?“ ein Werkzeug nennen, das länger ist als **„Längstes Werkzeug dabei“**, und danach eines, dessen Länge
   niemand gemessen hat. Beide Male darf nichts losfahren.

## Abschluss

Datum, Name des Profils, Ergebnis und jede Abweichung notieren. Die Nachweise vom Bildschirm stehen im Protokoll, unter
„Diagnose“ lässt es sich speichern.

Nach einer Änderung zählt, was daran hängt: Eine andere Klemme oder ein anderer Antrieb verlangt am Bildschirm von selbst
einen neuen Nachweis. Danach hier die Abschnitte wiederholen, in denen diese Achse oder dieser Schalter vorkommt. Nach
einem Update der Software gehören mindestens [Freigabekette](#freigabekette) und
[Stopp](#stopp-totmann-und-referenz) noch einmal geprüft.

## Modbus-RTU-Spindeltelemetrie

1. RS485 A und B gemäß Umrichterhandbuch verdrahten; Abschirmung und
   Abschlusswiderstand nur nach dessen Vorgabe prüfen. Dies ist kein Ersatz
   für E-Stop oder die hartverdrahtete Spindelfreigabe.
2. Den stabilen Adapterpfad mit `ls -l /dev/serial/by-id/` ermitteln und
   genau diesen Pfad im Profil eintragen — keinen wechselnden `/dev/ttyUSB*`-
   Namen verwenden.
3. Baudrate, Parität, Slave-ID, Byte-/Wortreihenfolge und jede
   Registeradresse gegen das konkrete Umrichterhandbuch prüfen. Die S3a-
   Vorlage enthält bewusst nur `# TODO`-Platzhalter.
4. Erstverbindung bei stillstehender Maschine ausschließlich in der Diagnose
   prüfen: Ist-Drehzahl, Motorstrom, Temperatur und Fehlercode müssen
   plausibel sein. Ein abgezogenes Datenkabel muss `veraltet` anzeigen und
   darf weder die Bewegungsfreigabe noch den Hardware-Not-Aus ändern.
5. Meldet der Umrichter „einen unmöglichen Wert", stimmen Registeradresse, Datentyp,
   Skalierung oder Bytefolge nicht. Bleibt die Meldung aus, heißt das nicht, dass alles
   stimmt: Die Ist-Drehzahl mit einem Drehzahlmesser vergleichen.
