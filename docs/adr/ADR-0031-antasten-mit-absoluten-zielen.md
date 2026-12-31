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
- Das gilt auch, solange er nur stecken kann: nach einem abgebrochenen Wechsel auf ihn, und nach einem Neustart, wenn er
  vorher steckte. LinuxCNC beginnt dann mit einer leeren Spindel, was auch wirklich darin ist.
- Mit dem Taster in der Spindel joggt die Maschine nur so schnell, dass sie nach einer Berührung innerhalb seines
  Nachgebens steht. Solange er etwas berührt, geht es nur mit 120 mm/min: Niemand außer dem Bediener weiß, in welcher
  Richtung es frei ist.

Der **Messtaster** ist etwas anderes: ein fester Schalter auf dem Tisch, der Werkzeuge vermisst. Eine Maschine kann
einen von beiden haben, beide oder keinen. Im Profil sind es deshalb zwei Abschnitte, `[probe]` und `[toolsetter]`.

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
- Vor jeder Suche muss er frei sein, und nach jedem Abheben wieder. Das Ziel liegt immer im Verfahrweg.
- Die Regler für den Vorschub wirken nicht (`M50 P0`). Danach stellt der Abgleich aus ADR-0025 alles wieder her.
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

Zum Kalibrieren genügt der Innenring eines Kugellagers, der auf wenige Tausendstel stimmt. Dass die Kugel rund läuft,
prüft es nicht: Das stellt man am Taster mit einer Messuhr ein.

### Ein Ergebnis gilt nicht für immer

Messen ändert keinen Nullpunkt. Das Ergebnis steht im Status, und erst `probe.apply` macht daraus einen, in dem
Nullpunktsystem, das der Bediener nennt, und mit einer Zahl je Achse. Es gibt immer nur ein Ergebnis. Es verfällt nach
zehn Minuten, mit der Referenz, mit jeder Änderung an Nullpunkten und mit jedem anderen Werkzeug (B-56).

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
- SAFETY: Ein Werkzeug, das breiter ist als die Tastfläche, misst er an der Schneide statt in der Mitte. Ein Planfräser
  ist dort hohl, seine Länge käme Millimeter zu kurz heraus, und jedes Programm führe um so viel zu tief. Dafür dreht
  der Bediener vorher eine Schneide nach links oder rechts. Auf welche Seite, nennt der Dialog: auf die, neben der im
  Verfahrweg mehr Platz ist.
- Speichern geht wie bisher über die Werkzeugtabelle, mit dem Stand, von dem sie ausgeht (B-95).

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

- **Der Kugeldurchmesser im Profil.** Er ändert sich mit jeder neuen Tastspitze, und das Profil ist schreibgeschützt.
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
