# ADR-0031: Antasten mit absoluten Zielen, der Taster ist ein Werkzeug

- Status: angenommen
- Datum: 2026-12-31
- Beziehungen: ersetzt ADR-0019 (Antastzyklen), baut auf ADR-0025 (Abläufe im Maschinenprozess), ADR-0029 (Klemmen im
  Profil) und ADR-0030 (Nullpunkte und Bezugshöhe) auf

## Kontext

Das erste Antasten suchte in die falsche Richtung, hob nicht ab, ließ sich 7 s lang nicht anhalten und gab
Werkzeuglängen das falsche Vorzeichen (B-01 bis B-06). Es ist seit LP-0 gesperrt und seit LP-3 gelöscht. Der Neubau
stützt sich auf Messungen an LinuxCNC 2.9.4 im Simulator, mit 300 mm/s² je Achse:

| Frage | Gemessen |
|---|---|
| Wie genau ist die gemeldete Stelle? | Sie liegt ein bis zwei Takte hinter der Berührung: 0,003 mm bei 120 mm/min, 0,067 mm bei 3000 mm/min. Nullpunkt, `G92`, Werkzeuglänge und Drehung ändern daran nichts |
| Wie weit fährt die Achse danach noch? | v²/a, denn LinuxCNC bremst nur mit halber Beschleunigung: 0,35 mm bei 600 mm/min, 8,4 mm bei 3000 mm/min |
| Wirkt der Regler für den Vorschub? | Ja. Mit 200 % fährt die Achse viermal so weit nach. Mit `M50 P0` wirkt er nicht |
| Was tut ein prellender Kontakt? | Er bricht die Fahrt mit einem Fehler ab: Beim zweiten Schließen ist die Suche schon vorbei |
| Was geschieht, wenn der Taster beim Joggen auslöst? | LinuxCNC setzt die Geschwindigkeit sofort auf null, aus 3000 mm/min nach 0,16 mm. Ein Schrittmotor kann das nicht. An der Maschine liefe die Achse nach, und sie fiele mit einem Schleppfehler aus oder verlöre Schritte (B-359) |
| Was macht `G38.3`, wenn der Taster schon ausgelöst ist? | Es meldet sofort eine Berührung, genau dort, wo die Achse steht |

## Entscheidung

### Der Taster ist ein Werkzeug

Er steckt in der Spindel wie ein Fräser und steht in der Werkzeugtabelle, mit eigener Art („Taster“). Seine Länge und
der Durchmesser seiner Kugel stehen dort und nirgends sonst. Unter welcher Nummer, sagt das Profil (`probe.tool`).
Daraus folgt der ganze Schutz:

- Angetastet wird nur, wenn dieses Werkzeug steckt, und zwar sicher: Jemand hat es bestätigt oder eingewechselt, und in
  der Tabelle steht es als Taster. Ein Fräser unter dieser Nummer gäbe kein Signal.
- SAFETY: Mit dem Taster in der Spindel dreht sie sich nicht. Sonst reißt es Taster und Kabel ab, und das passiert
  leicht: Viele Programme für ein einziges Werkzeug enthalten kein `M6`. Die Startprüfung sperrt solche Programme, MDI
  lehnt `M3` und `M4` ab, und wo beides nichts sieht, etwa in einem Unterprogramm, hält der Echtzeitteil die Spindel
  zurück, und der Maschinenprozess bricht mit einer Meldung ab.
- SAFETY: Die Startprüfung sperrt auch ein Programm, das mit ihm im Vorschub fährt und nirgends mit ihm antastet. An
  einer Spindel mit eigenem Schalter steht kein `M3` darin, und es drückte den Taster wie einen Fräser in das Teil
  (B-363).
- Das alles gilt auch, solange er nur stecken kann: während LinuxCNC auf ihn wartet, nach einem abgebrochenen Wechsel
  und nach einem Neustart. LinuxCNC beginnt dann mit einer leeren Spindel, was auch wirklich darin ist. Der Service
  schreibt deshalb auf, was stecken kann, das alte und das neue Werkzeug, bis jemand nachgesehen hat (B-361). Hatte der
  Taster dabei im Profil noch eine andere Nummer, sagt das nichts über ihn, und er kann auch stecken. Ebenso, wenn an
  einer Maschine mit Karte noch gar nichts aufgeschrieben ist (B-379).

Der **Messtaster** ist etwas anderes: ein fester Schalter auf dem Tisch, der Werkzeuge vermisst. Eine Maschine kann
einen von beiden haben, beide oder keinen. Im Profil sind es deshalb zwei Abschnitte, `[probe]` und `[toolsetter]`.

### Joggen mit dem Taster

SAFETY: Beim Vorfahren von Hand geht ein Taster am leichtesten kaputt. Deshalb gilt, solange er steckt oder stecken kann:

- Die Achsen joggen nur so schnell, dass sie nach einer Berührung innerhalb seines Nachgebens stehen.
- Mit höchstens 120 mm/min geht es, solange einer der beiden ausgelöst ist, und bis sich sein Signal gezeigt hat: Ohne
  Stecker hielte nichts die Achse an (B-369). Joggt gerade eine zweite Achse schneller, hält sie an (B-362).
- In die Richtung, in der die Berührung kam, joggt keine Achse weiter, bis er wieder frei ist. Nach einem „Stopp“
  drückt er vielleicht noch gegen das Teil, und zwölf Schritte zu 1 mm fuhren ihn 12 mm hinein (B-364). Alle anderen
  Richtungen bleiben frei, denn welche hinausführt, sieht nur der Bediener. Ist die Achse 20 mm zurück und er noch
  immer ausgelöst, klemmt er, und die Sperre endet.
- Welche Richtung das ist, sagt der Weg, den die Achse in den letzten 60 ms wirklich fuhr, nicht das letzte Kommando.
  Sonst galt nach einer Zeile in MDI gar keine, und wer eine Achse eben umgekehrt hatte, war in der falschen gefangen:
  hinaus gesperrt, hinein frei (B-376).
- Nach oben geht es immer. Reißt das Kabel, während Z nach oben fährt, bliebe sonst nur der Weg nach unten, und dort
  hielte nichts mehr an.

### Solange etwas anliegt

SAFETY: LinuxCNC bricht eine Fahrt nur dort ab, wo eine Berührung beginnt. Drückt der Taster schon gegen das Teil oder ein
Werkzeug auf den Messtaster, hält es nichts mehr an, auch keine zweite Referenzfahrt: Die erste endete am Teil, die zweite
schob den Taster 45 mm daran entlang (B-378). Solange einer der beiden ausgelöst ist, gilt deshalb:

- **Kein Programm startet, und keine getippte Zeile bewegt eine Achse.** Ausgenommen sind `G53 G0 Z0` und der
  Werkzeugwechsel, denn beide fahren ganz nach oben. Das Fortsetzen eines angehaltenen Programms ist nicht gesperrt: Im
  Einzelsatz steht eines, das selbst antastet, nach seiner eigenen Berührung genau dort und muss abheben können.
- **Die Referenzfahrt verlangt eine Bestätigung,** sobald eine Achse zur Seite oder nach unten fährt, bevor Z oben ist. Der
  Dialog nennt den besseren Weg: zuerst Z allein. Ganz verbieten lässt es sich nicht, denn mit einem gerissenen Kabel käme
  sonst niemand mehr zu einer Referenz.

Im Status steht unter `probing.touching`, wer etwas berührt. Ein Messtaster, der schon beim Einschalten ausgelöst war, ist
vielleicht nur ausgesteckt. Er zählt dort erst, wenn eine Achse dabei fuhr oder der Taster stecken kann.

### Jede Fahrt ist eine Suchfahrt

- Gesucht wird mit `G38.3` auf ein **absolutes** Ziel. Der Maschinenprozess rechnet es aus der Maschinenposition in das
  geltende Koordinatensystem um, mit Drehung, `G92` und Werkzeuglänge. Nie steht ein `G91` da, das ein Abbruch stehen
  lassen könnte.
- Zuerst schnell, dann abheben, dann langsam. Es zählt die Stelle im Augenblick der zweiten Berührung, nicht die nach
  dem Bremsen. Liegen beide mehr als 0,3 mm auseinander, gilt keine: Das Teil ist locker, oder das Signal war eine
  Störung.
- Abgehoben wird nie weiter als bis dorthin, wo die Suche begann. In einer engen Nut träfe die Kugel sonst im Eilgang die
  andere Wand.
- Auch auf dem Weg um eine Ecke oder quer durch eine Bohrung fährt der Taster im Suchgang, immer nur eine Achse. Löst er
  dabei aus, ist etwas im Weg, und der Ablauf endet dort.
- Ebenso das letzte Stück zum Messtaster. SAFETY: Ein Werkzeug, das ganz oben noch tiefer hängt, als der Messtaster hoch
  ist, stieß dort im Eilgang seitlich an (B-365). Ist es laut Tabelle so lang, beginnt der Ablauf gar nicht erst.
- Die Spindel muss stehen. Misst niemand ihre Drehzahl, lehnt der Service nach dem Ausschalten so lange ab, wie sie laut
  Profil zum Hochlaufen braucht (B-367). Er wartet nicht von selbst: Sonst führe die Achse los, wenn niemand mehr damit
  rechnet.
- Vor jeder Suche muss er frei sein, und nach jedem Abheben wieder. Das Ziel liegt immer im Verfahrweg.
- Die Regler für Vorschub und Eilgang wirken dabei nicht, auch nicht beim Abheben (`M50 P0`). Nur ganz nach oben und bis
  kurz vor den Messtaster fährt die Maschine so schnell, wie der Regler für den Eilgang steht. Danach stellt der
  Abgleich aus ADR-0025 alles wieder her.
- Endet ein Ablauf vorzeitig, fährt nichts mehr von selbst. Wohin es frei ist, sieht nur der Bediener.
- Angehalten wird mit „Stopp“, wie alles andere. Ein eigenes Kommando `probe.abort` gibt es nicht mehr.

### Das Signal muss sich gezeigt haben

SAFETY: Steckt der Stecker nicht, meldet ein Schließer für immer „frei“, und die Achse drückt den Taster in das Teil.
Deshalb startet die erste Suche nach dem Einschalten erst, wenn das Signal einmal gekommen und wieder gegangen ist: Der
Bediener tippt den Taster mit dem Finger an. Für den Taster gilt das auch nach jedem Einsetzen neu, denn dabei steckt
jemand das Kabel. Hängen beide an einem Eingang, kann die Steuerung nicht unterscheiden, wer angetippt wurde. Dann zählt
es für beide. Im Simulator entfällt der Schritt.

Hängt ein Taster als Schließer im Profil, steht das zusätzlich als Warnung da, die jemand bestätigen muss.

### Der Weg des Signals im Echtzeitteil

Beide Generatoren benutzen denselben Baustein:

- Das Signal des Tasters zählt, außer es steckt sicher etwas anderes in der Spindel. Ein Öffner, der ausgesteckt im
  Schrank liegt, meldet dauernd „ausgelöst“ und machte sonst jede Messung am Messtaster unmöglich. Teilen sich beide
  einen Eingang, geht das nicht, und die Bedingung entfällt.
- Eine Berührung kommt sofort durch, ein Loslassen erst nach 50 ms. So sieht LinuxCNC kein Prellen, und die Genauigkeit
  leidet nicht.
- SAFETY: LinuxCNC bricht eine Fahrt nur dort ab, wo eine Berührung beginnt. War der Messtaster dauernd ausgelöst, etwa
  mit einem gebrochenen Kabel, fuhr der Taster 36 mm in das Teil, ohne dass etwas anhielt. Jeder der beiden hat deshalb
  seine eigene Flanke, und kommt eine zweite Berührung dazu, fällt das gemeinsame Signal für einen Takt ab (B-371).
- Beim Joggen hält nicht mehr LinuxCNC die Achse an, sondern `motion.jog-stop`, mit Rampe (B-359). Dafür steht
  `NO_PROBE_JOG_ERROR` in der INI. Bei Programmen und Referenzfahrt bleibt es bei der Reaktion von LinuxCNC.

### Die Abläufe

| Ablauf | Beginn | Ergebnis |
|---|---|---|
| Kante | neben der Kante, Kugel tiefer als die Oberkante | X oder Y: Berührung plus oder minus Radius der Kugel |
| Oberfläche | darüber | Z: Berührung abzüglich der Länge des Tasters, **ohne** Radius |
| Außenecke | neben der Kante in X, höchstens den genannten Abstand von der Ecke | X und Y |
| Innenecke | in der Ecke | X und Y |
| Bohrung | darin, ungefähr in der Mitte | Mitte in X und Y, dazu der Durchmesser |
| Werkzeuglänge | beliebig. Z fährt zuerst ganz nach oben, dann über den Messtaster | Länge |
| Länge des Tasters | über der Fläche, an der die Bezugshöhe gemerkt ist | seine Länge |
| Kugel kalibrieren | in einem Ring bekannter Größe | wirksamer Durchmesser der Kugel |
| Messtaster einrichten | wie Werkzeuglänge, mit einem Werkzeug bekannter Länge | seine Bezugshöhe |

SAFETY: An der Außenecke zählt nur, was die Kugel mit ihrer Seite berührt. Stand der Taster schon neben der Ecke, streift
sie sie bloß, und die Kante läge bis 1,4 mm daneben. Dann endet der Ablauf ohne Ergebnis (B-368).

Zum Kalibrieren genügt der Innenring eines Kugellagers, der auf wenige Tausendstel stimmt. Dass die Kugel rund läuft,
prüft es nicht: Das stellt man am Taster mit einer Messuhr ein.

### Ein Ergebnis gilt nicht für immer

Messen ändert keinen Nullpunkt. Das Ergebnis steht im Status, und erst `probe.apply` macht daraus einen, in dem
Nullpunktsystem, das der Bediener nennt, und mit einer Zahl je Achse. Es gibt immer nur ein Ergebnis. Es verfällt nach
zehn Minuten, mit der Referenz, mit jeder Änderung an Nullpunkten und mit jedem anderen Werkzeug (B-56). Hat es dann noch
jemand vor sich, bleibt es dort stehen, nur nicht mehr zum Übernehmen: Unter dem Finger läge sonst plötzlich die Taste,
mit der die Achsen losfahren (B-370).

Übernommen wird mit `G10 L2` auf die gemessene Stelle, gleich wo die Achsen inzwischen stehen. Im Verlauf steht
„angetastet“, und zurücknehmen lässt es sich wie jede andere Änderung. Für die Startprüfung zählt es wie Nullen mit dem
Knopf: Hier steht ein Teil, und so hoch ist es. Ein gedrehtes Nullpunktsystem lehnt der Service ab.

### Werkzeuglänge

Die Länge ist die Höhe der Berührung minus eine **Bezugshöhe**, so wie beim Messen von Hand (ADR-0030). Der Messtaster
hat seine eigene. Beide geben dieselbe Länge, wenn sie mit demselben Werkzeug gemerkt sind. Sie verfällt aus denselben
Gründen, und dazu, wenn der Messtaster laut Profil an einer anderen Stelle steht.

Der Taster selbst kommt nie auf den Messtaster: Zwei federnde Schalter drücken sich gegenseitig, und welcher zuerst
schaltet, sagt nichts über die Länge. Seine Länge misst er mit `probe.calibrate_length` an der Fläche, an der die
Bezugshöhe gemerkt ist. So passt sie zu den Längen aller anderen Werkzeuge.

- Kennt der Service sie, sucht Z nur bis 5 mm darüber. SAFETY: Ohne Werkzeug drückte sonst die Spannmutter den
  Messtaster zusammen.
- SAFETY: Bei einem Werkzeug, das breiter ist als die Tastfläche, kommt es darauf an, wo seine tiefste Stelle liegt. Ein
  Planfräser ist in der Mitte hohl, ein Bohrer oder Senker hat dort seine Spitze. An der falschen Stelle gemessen, käme
  beides Millimeter zu kurz heraus, und jedes Programm führe um so viel zu tief (B-366). Der Dialog fragt deshalb,
  „in der Mitte“ oder „außen an den Schneiden“, und ohne Antwort lehnt der Service ab. Außen dreht der Bediener vorher
  eine Schneide nach links oder rechts. Auf welche Seite, nennt der Dialog: auf die, neben der im Verfahrweg mehr Platz
  ist.
- Speichern geht wie bisher über die Werkzeugtabelle, mit dem Stand, von dem sie ausgeht (B-95).
- SAFETY: Steckt das Werkzeug, gilt seine neue Länge sofort (`G43 H…`). Vorher rechnete LinuxCNC mit der alten weiter, bis
  jemand das Werkzeug neu nannte: Auf dem Bildschirm stand Z 15, und die Spitze stand 18 mm im Teil (B-360).

### Länge und Nullpunkt gehören zusammen

SAFETY: Ist Z mit einem Werkzeug genullt, steckt seine Länge im Nullpunkt. Gilt danach eine kürzere, steht die Spitze um den
Unterschied tiefer, als der Bildschirm sagt, und die nächste getippte Zeile fährt in das Teil. Mit einer längeren steht sie
höher. Deshalb:

- **Eine längere Länge gilt sofort, eine kürzere wartet,** falls Z in **irgendeinem** System mit demselben Werkzeug und der
  längeren genullt ist. Ebenso, wenn niemand weiß, womit Z im geltenden System genullt ist, etwa nach `G10` oder `G92` in
  MDI. Dann rechnet LinuxCNC vorerst mit der längeren weiter, und eine Warnung sagt es. Auf dem ersten Entwurf beruhte
  B-377: Er verglich nur mit dem geltenden System und nur mit der letzten Länge. In zwei Schritten, in G55 oder nach einer
  getippten Zeile galt die kürzere sofort.
- **Es wartet, bis jemand sagt, was steckt.** Wer unter derselben Nummer einen anderen Fräser eingesetzt hat, hat recht
  mit der neuen Länge, wer die alte berichtigt hat, muss Z neu setzen. Welches von beidem, weiß nur er.
- **Passt beides danach nicht zusammen, steht es am Istwert,** bis Z neu gesetzt ist: „Z passt nicht zu T2“
  (`position.z_doubt`). Eine Meldung allein ist nach dem nächsten Druck aus dem Blick.
- Bis zu 0,5 mm gelten als Nachstellen eines abgenutzten Fräsers, gezählt ab der Länge beim Nullen.

### Grenzen im Profil

`overtravel_mm` sagt, wie weit ein Taster nachgibt, ohne Schaden zu nehmen. Der Vorschub der ersten Suche ist nur
erlaubt, wenn die langsamste Achse danach innerhalb dieses Wegs steht, mit 5 ms Verspätung des Signals gerechnet. Bisher
nahm das Profil jeden an, auch 100000 mm/min.

### Der Simulator hat ein Teil auf dem Tisch

Die gerechnete Berührung aus `[probe.simulation]` entfällt. Stattdessen liegt im Echtzeitteil ein gedachtes Teil auf dem
Tisch: eine Platte mit einer Bohrung und einer rechteckigen Tasche, daneben ein Messtaster. Nur der Taster berührt es,
ein Fräser fährt hindurch wie bisher. Den Messtaster berührt jedes Werkzeug. Wie lang ein Werkzeug „wirklich“ ist, folgt
aus seiner Nummer, sonst gäbe es nichts zu messen. Maße und Längen stehen im Wiki.

## Verworfen

- **Aus der Art des Werkzeugs schließen, wo es am tiefsten ist.** Ein großer Bohrer hat die Spitze in der Mitte, einer mit
  Wendeplatten nicht, und in der Tabelle steht bei vielen Werkzeugen die Vorgabe.
- **Der Kugeldurchmesser im Profil.** Er ändert sich mit jeder neuen Tastspitze, und das Profil ist schreibgeschützt.
- **Die Richtung einer Berührung aus dem letzten Kommando ablesen.** So war es zuerst gebaut (B-376).
- **Jede Referenzfahrt ablehnen, solange etwas ausgelöst ist.** Ein Öffner mit gerissenem Kabel ist dauernd ausgelöst.
- **Nach einem Abbruch von selbst abheben** (ADR-0019). Wer „Stopp“ drückt, will, dass nichts mehr fährt.
- **Prellen im Service herausrechnen.** LinuxCNC hat die Fahrt dann schon abgebrochen.
- **Ein Endmaß zum Kalibrieren.** Es verlangt Fahrten über das Maß hinweg, der Ring misst dasselbe ohne sie.
- **Messen gleich nach dem Werkzeugwechsel im Programm.** Das wäre bequem, ist aber ein eigener Ablauf mitten in einem
  Lauf und gehört nicht in dieses Paket.
- **Eine Tastplatte unter dem Fräser.** Ohne leitenden Kontakt führe der Fräser in das Teil. Wer eine hat, trägt sie als
  Messtaster ein.

## Folgen

- Entfernt sind `probe.corner` und `probe.abort`, das Ereignis `probe_result` und die Statusfelder `io.probe`,
  `io.probe_configured`, `io.toolsetter_configured` und `io.probe_parameters`. Alles zum Antasten steht im Statusfeld
  `probing`.
- Im Profil entfallen `probe.tip_diameter_mm`, `probe.simulation` und `probe.toolsetter`. Ein Profil des Simulators
  setzt der Service von selbst um. An einer Karte nennt die Prüfung, was fehlt.
- An einem echten Taster ist nichts davon geprüft. Was dort vor der ersten Fahrt zu tun ist, steht in
  `docs/service/hardware-inbetriebnahme.md`.
