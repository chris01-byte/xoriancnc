# Abnahme F1: am Simulator sicher bedienbar

Stand 02.01.2027, nach LP-13. Seit LP-8 öffnet sich die Oberfläche nur noch mit dem Zugangsschlüssel.

**F1 steht noch auf „nein".** Was Abschnitt 8 des [Lösungskonzepts](loesungskonzept.md) an Arbeit
und Prüfung verlangt, ist getan. Es fehlt nur noch der Durchgang des Betreibers, alle Punkte unten
abgehakt.

F1 erlaubt, die Steuerung am Simulator zu benutzen. Eine Karte, Motoren oder ein Werkzeug gehören
nicht dazu, das ist F2 und F3.

## Was schon belegt ist

| Voraussetzung | Beleg |
|---|---|
| LP-1 bis LP-13 umgesetzt | [Abschnitt 7.1](loesungskonzept.md#71-reihenfolge) |
| Alle Integrationstests grün | 756 Tests am echten LinuxCNC 2.9.4, bei jedem Stand auch in der CI |
| Unabhängige Nachprüfung | nach jedem Paket zwei Prüfer, für LP-6, LP-7 und LP-9 in mehreren Runden, für die Oberfläche mit einem ganzen Durchgang im Browser, bis nichts Gefährliches mehr offen war. Für LP-8 zwei Code-Prüfungen, aber kein unabhängiger Angriffstest |

## Vorbereitung

1. Service starten, wie in der [Inbetriebnahme](../wiki/inbetriebnahme.md#teil-1-im-simulator)
   beschrieben, und die Adresse öffnen, die er im Terminal ausgibt. Läuft er auf einem anderen Rechner:
   [über einen SSH-Tunnel](../../README.md#von-einem-anderen-rechner-aus).
2. Unter **Programm** diese beiden Dateien hochladen: `profiles/beispiele/nut.ngc` und
   `profiles/beispiele/drei-werkzeuge.ngc`.

## Durchgang

Bei jedem Punkt zählt: Die Anzeige sagt, was die Maschine tut, und nichts bewegt sich ungefragt.
Stimmt etwas nicht, den Punkt offen lassen und unter „Diagnose" das Protokoll speichern.

**Der Bildschirm**

- [ ] In jeder der sechs Ansichten stehen oben links der Zustand, oben rechts „Stopp" und links die
      Istwerte, immer an derselben Stelle.
- [ ] Hell und dunkel ausprobieren (unten rechts, bei der Uhr). Alles bleibt gut zu lesen.
- [ ] F7, Strg+F und Strg+P drücken: Der Browser legt nichts über die Seite.

**Einschalten und verfahren** (Ansicht „Einrichten")

- [ ] „Maschine einschalten" drücken. Links oben steht gelb „Nicht referenziert", darunter
      „Referenzfahrt fehlt: X, Y, Z".
- [ ] Vor der Referenzfahrt sind Programmstart und MDI gesperrt.
- [ ] „Referenzfahrt" drücken. Eine Rückfrage nennt, welche Achse zuerst wohin fährt. „Referenzfahrt
      starten" drücken: So fahren sie auch. Danach steht „Bereit" da.
- [ ] Noch einmal starten und sofort „Stopp" drücken: Alles steht.
- [ ] „Dauernd" wählen und eine Taste des Kreuzes halten: Die Achse fährt. Loslassen: Sie steht sofort.
- [ ] „1 mm" wählen und eine Taste drücken. Der Istwert ändert sich um genau 1 mm, in die Richtung, die
      auf der Taste steht.
- [ ] Neben den Griff des Reglers für den Vorschub drücken, dann quer darüberwischen: Er bleibt stehen. Den
      Griff ziehen: Er folgt.
- [ ] X auf etwa 30 und Y auf etwa 30 fahren, dann „X auf 0 setzen". Nach der Rückfrage zeigt X 0.
- [ ] Aus- und wieder einschalten: Die Geschwindigkeit steht auf 10 %, und es braucht eine neue
      Referenzfahrt.

**Erstes Programm** (geladen wird unter „Programm", gestartet unter „Ausführen")

- [ ] `nut.ngc` laden und „Start" drücken. Der Startdialog nennt Fahrbereich, Nullpunkt und Dauer.
- [ ] „Programm starten" drücken. Zeile, Fortschritt und Bahn laufen mit bis „Fertig".
- [ ] Noch einmal starten. „Pause" hält an. „Fortsetzen" nur antippen: Nichts geschieht. Eine Sekunde
      halten: Es geht weiter.
- [ ] Noch einmal starten und „Stopp" drücken. Alles steht, danach steht „Bereit" da.

**Probelauf und „Sicher anfahren"** (noch mit `nut.ngc`)

- [ ] In MDI `G53 G0 X200 Y150` und `G53 G0 Z-60` eingeben, dann unter „Ausführen" „Probelauf" drücken. Der Dialog sagt,
      dass Z oben gesperrt bleibt und X und Y wirklich fahren. „Probelauf starten" drücken.
- [ ] Zuerst fährt nur Z nach oben. Dann steht oben links „Probelauf", und X und Y fahren los. Unter dem Istwert von Z
      steht gelb „gesperrt bei Maschine 0.000", auch während darüber −12 steht, und bei der Spindel „gesperrt".
- [ ] Am Ende steht „Nur geprobt" da, nicht „Fertig". „Bereit" erscheint erst, wenn „Probelauf" verschwunden ist.
- [ ] Noch einmal als Probelauf starten und „Stopp" drücken, während der Regler für den Eilgang auf 10 % steht. „Stopp" ist
      nach etwa einer Sekunde bestätigt, und nach „Z wird entsperrt" steht „Bereit" da. Den Regler wieder auf 100 %
      stellen. Danach fährt `G53 G0 Z-5` in MDI ganz normal.
- [ ] Wieder `G53 G0 X200 Y150` und `G53 G0 Z-60`. „Start" drücken und „Sicher anfahren" wählen. Der Dialog nennt die
      Stelle, X 20 und Y 20, und prüft noch einmal. „Anfahren und starten" drücken: Erst fährt Z ganz nach oben, dann X und Y
      über diese Stelle. Unterwegs „Pause" drücken: Alles hält an. Nach „Fortsetzen" geht es weiter, und erst dort beginnt
      das Programm.

**Zweites Programm mit Werkzeugwechseln**

- [ ] `drei-werkzeuge.ngc` laden und „Start" drücken. Der Start ist gesperrt, weil T1 bis T3 fehlen.
- [ ] Unter **Werkzeuge** T1, T2 und T3 mit den Längen 20, 30 und 40 mm anlegen und neu prüfen. Der
      Dialog nennt jetzt vier Werkzeugwechsel. Starten.
- [ ] Vor jedem Wechsel geht die Spindel aus und Z fährt nach oben. Erst dann erscheint der Dialog.
- [ ] Er sagt, ob die Spindel steht. Vor T3 läuft sie knapp 2 s nach, so lange warnt er davor.
- [ ] „T1 ist eingesetzt" nur antippen: Nichts geschieht. Auf einem Touchscreen mit zwei Fingern
      halten: Auch dann nicht. Eine Sekunde mit einem Finger halten: Es geht weiter.
- [ ] Beim zweiten Wechsel „Stopp" drücken. Unter „Meldungen" steht eine Warnung, dass LinuxCNC weiter mit
      T1 rechnet. Der nächste Start fragt, ob T1 noch steckt.
- [ ] Bestätigen, starten und das Programm zu Ende fahren. Nach T1 fragt es kein zweites Mal, also
      wartet es noch dreimal: auf T2, auf T3 und auf die leere Spindel.
- [ ] Noch einmal starten, einen Wechsel bestätigen und sofort „Stopp" drücken. Alles steht.
- [ ] `nut.ngc` noch einmal laden und „Start" drücken. Der Dialog fragt jetzt nach der Werkzeuglänge: In der
      Tabelle stehen Längen, und dieses Programm rechnet ohne. Im Simulator bestätigen. An der Maschine kann
      es so um die ganze Länge zu tief fahren. Deshalb kommt es auch dem Teil von `drei-werkzeuge.ngc` näher als
      dieses, und der Dialog fragt, ob das noch dort steht. War Z seit dem „Stopp" nicht ganz oben, fragt er auch
      danach.

**Nullpunkte und Werkzeuge**

- [ ] Unter **Einrichten** „G55" wählen, X ein Stück verfahren und „X auf 0 setzen". Der Dialog fragt jetzt, in welchem
      Koordinatensystem. Nichts ist vorgewählt. G55 wählen und als Zahl −3 eintragen: Danach zeigt X −3.
- [ ] „Nullpunkte" drücken: G54 und G55 stehen da, und die letzte Änderung oben. Sie zurücknehmen. X zeigt wieder, was
      es vorher war, und G54 hat sich nicht geändert.
- [ ] „Strecke messen" drücken: Alle Achsen zeigen 0. Y mit „1 mm" fünfmal verfahren: Es zeigt 5. „Werkstück G55" zeigt
      weiter die Stelle am Teil.
- [ ] Unter **Werkzeuge** T2 in der Tabelle antippen, dann „Was steckt?" drücken, T2 wählen und „So ist es". Links stehen
      T2 und seine Länge, 30 mm.
- [ ] Die Steuerung ist noch an: In einem Terminal den Service mit `Strg+C` beenden und neu starten, dann einschalten und
      referenzieren. Links steht „zuletzt T2?", und die Nullpunkte und Werkzeuge sind noch da.

**Einrichtbetrieb, Inbetriebnahme und Parken**

- [ ] „Maschine ausschalten" und wieder einschalten, aber nicht referenzieren. Unter **Einrichten** „Einrichtbetrieb" drücken,
      die Rückfrage lesen und einschalten. Oben links steht gelb „Einrichtbetrieb".
- [ ] „1 mm" wählen und „X+" schnell doppelt drücken: Die Achse fährt trotzdem nur 1 mm. Eine andere Ansicht öffnen und
      zurückkommen: Er ist wieder aus.
- [ ] Referenzieren und mit „Was steckt?" sagen, dass nichts steckt. Unter **Konfiguration** „Inbetriebnahme" drücken, ein
      Kürzel eintragen und „Seite beginnen". Die Seite verlangt einen Schritt mit X. **Einen Augenblick nichts tun:** Es geht
      nicht von selbst weiter. Erst nach dem Schritt fragt sie, wohin X gefahren ist.
- [ ] Die vier Seiten durchgehen, so weit man mag. Im Simulator fährt Z nach der Referenzfahrt nur mit „Z−", denn sie steht
      oben. Auf der Seite „Maßstab" vor „Seite beginnen" zwei Schritte zu 1 mm fahren, sonst sagt die Seite selbst, dass sie
      fehlen. Die gedachte Messuhr zeigt danach genau so viel, wie gefahren ist.
- [ ] Bei einem nachgewiesenen Punkt „Noch einmal" drücken: Die Seite fragt, bevor das Ergebnis verfällt. Abbrechen.
- [ ] Unter **Einrichten** „Parken und ausschalten" drücken. Der Dialog nennt vier Schritte. Die Taste eine Sekunde halten:
      Z fährt ganz nach oben, dann X und Y zur Seite, dann Z langsam hinunter, und erst dort geht die Maschine aus.
- [ ] Einschalten und referenzieren. Dasselbe noch einmal, und „Stopp" drücken, während X fährt: Alles steht, und die
      Maschine bleibt ein.

**Antasten** (Ansicht „Einrichten", das gedachte Teil liegt bei X 100 bis 220 und Y 80 bis 180)

- [ ] Unter **Werkzeuge** T99 anlegen, Tasche 99, Art „Taster", Durchmesser 4, Länge 89,5, und mit „Was steckt?" nennen.
      `M3 S1000` in MDI lehnt die Steuerung jetzt ab.
- [ ] In MDI nacheinander `G53 G0 Z-5`, `G53 G0 X90 Y130` und `G53 G0 Z-45.5`. „Antasten", „Kante", „rechts" und
      „Antasten starten" drücken: X in der Maschine ist auf wenige Hundertstel 100. Der Nullpunkt hat sich noch nicht
      geändert.
- [ ] „Nullpunkt setzen" geht erst, wenn G54 oder G55 gewählt ist, denn beide sind in Benutzung. G54 wählen und
      setzen: Jetzt hat er sich geändert. Unter „Nullpunkte" steht „angetastet" dabei, und zurücknehmen geht auch.
- [ ] In MDI wieder `G53 G0 X90`. Noch einmal antasten und dabei „Stopp" drücken: Alles steht, und der Dialog sagt,
      dass nichts gemessen ist.
- [ ] Noch einmal `G53 G0 X90`. Dann mit „X+" und „1 mm" gegen die Kante fahren, bis nichts mehr geht: Weiter nach
      rechts lehnt die Steuerung ab, und oben im Feld „Joggen" steht, dass der Taster etwas berührt. Nach links geht es,
      langsam. Wegfahren.
- [ ] Unter **Werkzeuge** T5 mit der Länge 42,5 anlegen und nennen. „Werkzeug messen", „Messtaster einrichten", „Mit T5
      einrichten". Dann T2 nennen, „Werkzeuglänge" und „T2 messen" drücken: Es sind 41 mm. Nicht übernehmen.

**Stopp in jeder Lage**, abwechselnd mit dem Knopf und mit Esc. Jedes Mal: Alles steht, danach „Bereit",
und nichts fährt von selbst weiter.

- [ ] in einem gehaltenen Jog, mit der anderen Hand
- [ ] in der Referenzfahrt (danach ist die Achse nicht referenziert)
- [ ] in einer MDI-Zeile, etwa `G1 X200 F500`
- [ ] im Programm, in der Pause und im Einzelsatz
- [ ] während Z vor einem Wechsel nach oben fährt
- [ ] „Maschine ausschalten" im laufenden Programm: Danach ist eine neue Referenzfahrt nötig

**Wenn etwas ausfällt**

- [ ] Im Programm die Seite schließen und wieder öffnen (`--show-link` nennt die Adresse): Das Programm
      läuft weiter, und die Anzeige stimmt.
- [ ] Im gehaltenen Jog dasselbe: Die Achse hält von selbst an, in weniger als einer Sekunde.
- [ ] Den Service im laufenden Programm mit `Strg+C` beenden: Beim nächsten Start ist die Maschine
      nicht eingeschaltet („Not-Aus") und nicht referenziert, die Nullpunkte sind noch da. Neben dem
      Werkzeug steht „zuletzt T…?", bis jemand „Was steckt?" beantwortet.

**Zugang**

- [ ] <http://127.0.0.1:8400> ohne den Teil ab `#` in einem neuen Fenster öffnen: Es erscheint „Kein
      Zugang", und nichts lässt sich bedienen.
- [ ] Im Fenster, das bedient, die Adresszeile ansehen: Der Schlüssel steht nicht mehr darin. Die Seite
      neu laden: Sie geht ohne Nachfrage wieder auf.

## Was dabei auffallen wird und bekannt ist

| Beobachtung | Kommt mit |
|---|---|
| Nach einem Neustart weiß LinuxCNC nicht, welches Werkzeug steckt. Der Bildschirm nennt das letzte und fragt | bleibt so, nachsehen kann nur ein Mensch |

## Ergebnis

| | |
|---|---|
| Abgenommen am | |
| Fassung (Commit) | |
| Offene Punkte | |
