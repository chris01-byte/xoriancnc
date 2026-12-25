# ADR-0025: Ein Zustand der Maschine, alle Kommandos im Maschinenprozess

- Status: angenommen
- Datum: 2026-12-23
- Beziehungen: ergänzt ADR-0023 und ADR-0024, löst ADR-0011 ab, ändert ADR-0010.
  Behebt B-03, B-07, B-11, B-12, B-14, B-20, B-25, B-27, B-28, B-66, B-81, B-90 und B-91.
  Probelauf und Antasten in ihrer alten Form entfallen, damit auch B-18 und B-22

## Kontext

Der Service leitete aus dem Interpreter ab, was die Maschine tut. Das war oft falsch:
Ein fahrendes Programm erschien als „pausiert", eine Referenzfahrt als „bereit", und
ein Not-Aus als „Programm abgeschlossen". Kommandos wurden angenommen, die LinuxCNC
danach verwarf. Der Totmann lief im selben Prozess wie Netzwerk und Vorschau und kam
unter Last zu spät. Wartete der Service auf LinuxCNC, stand er ganz.

## Entscheidung

**Der Maschinenprozess (ADR-0023) ist der Einzige, der mit LinuxCNC spricht.** Er prüft
jedes Kommando gegen einen einzigen, belegten Zustand, führt es aus und verfolgt es bis
zum Ende. Der Service reicht Kommandos weiter und gibt den Zustand aus.

### Die Tätigkeit

`activity` beantwortet die Frage „Was tut die Maschine?" mit genau einem Wert. Die
Tabelle steht in [`zustandsmaschine.md`](../service/zustandsmaschine.md), berechnet wird
er in `core/machine/activity.py` ohne jeden Zugriff auf LinuxCNC. Geprüft wird das an
aufgezeichneten echten Statusfolgen.

Am echten LinuxCNC zeigte sich, worauf es ankommt:

- Beim Joggen meldet LinuxCNC „fertig, in Position". Nur die Geschwindigkeit der Achsen
  belegt die Bewegung.
- „Pause" gilt erst, wenn alle Achsen stehen *und* nichts mehr aussteht. Wartet im
  Einzelsatz eine Bewegung auf die Spindeldrehzahl, steht die Maschine auch, fährt aber
  gleich von selbst los.
- Im Einzelsatz bleibt „Pause" nach dem Programmende stehen.
- Ein Bohrzyklus steht im Einzelsatz während seiner Verweilzeit, danach fährt Z von
  selbst hoch. Eine Pause beginnt deshalb erst, wenn der nächste Satz an der Reihe ist.
- „Bereit" braucht drei ruhige Takte und die Betriebsart Manuell. Zwischen zwei
  Bewegungen steht sonst kurz alles still.

### Angenommen heißt: belegt oder verfolgt

Kurze Vorgänge beantwortet der Maschinenprozess erst, wenn LinuxCNC die Wirkung zeigt:
Ein- und Ausschalten, Stopp, Nullpunkt, Programm laden, Werkzeugtabelle. Wer eine
Bewegung beginnt, bekommt die Antwort beim Beginn. Scheitert sie später, folgt eine
Meldung. Ein gescheiterter Vorgang hält die Maschine immer an.

Bei der Werkzeugtabelle vergleicht er dafür die Werte im Speicher von LinuxCNC mit denen,
die gelten sollen. Ein Stopp in diesem Augenblick geht vor, aber er hält das Laden nicht
mehr auf. Die Antwort folgt danach und sagt, was LinuxCNC wirklich hat. Dieselben Werte
bekommt der Service nach jeder Änderung, denn `G10 L1` geht an ihm vorbei.

### Stopp-Leiter

Es gibt eine einzige Stopp-Funktion. Wirkt eine Stufe nicht, folgt von allein die nächste:

| Stufe | Maßnahme | Die nächste folgt nach |
|---|---|---|
| 1 | Jog der Achse beenden | Bremszeit + 0,15 s |
| 2 | alles abbrechen | 0,35 s, in denen die Maschine nicht langsamer wird |
| 3 | ausschalten | 0,4 s |
| 4 | Lebenszeichen einstellen, die Freigabekette schaltet ab | – |

Die Bremszeit eines Jogs folgt aus der gefahrenen Geschwindigkeit und der Beschleunigung der
Achse, bei 1500 mm/min sind es 0,08 s. Stopp ist erst fertig, wenn alle Achsen stehen und
LinuxCNC nichts mehr vorhat. Eine Verweilzeit im Programm genügt also nicht.

Für Programme und Zeilen lässt sich keine Bremszeit ausrechnen. LinuxCNC bremst einen Weg, der
in den nächsten übergehen soll, nur mit der halben Beschleunigung, einen Bogen je nach Radius
noch einmal mit der halben, und eine einzelne Zeile zählt dabei als Übergang. Gemessen sind
100, 50 und 25 %. Eine feste Frist schaltete eine Maschine mit 50 mm/s² deshalb mitten im
Bremsen aus, Schritte und Referenz waren weg (B-94). Jetzt zählt, was sie tut: Sinkt die
Geschwindigkeit auf der Bahn, wirkt der Abbruch. Wer mit weniger als 10 % bremst, bremst nicht.
So greift Stufe 3 bei einem überhörten Abbruch sogar früher, an derselben Maschine nach 0,35 s
statt nach 1,4 s und 70 mm.

Damit nichts einen Stopp aufhält:

- Ein wartender Stopp überholt alles, was vor ihm kam, und verwirft es.
- Ein weiterer Stopp schließt sich dem laufenden an. Er beginnt die Leiter nicht von vorn.
- Ein Takt nimmt höchstens 40 ms lang Kommandos an. Sonst käme das Lebenszeichen zu spät.
- Im Service wartet kein Kommando auf die Antwort eines früheren, auch nicht auf derselben
  Verbindung. Sind dort schon 32 offen, lehnt er weitere ab, nur einen Stopp nicht.
- Auf die Festplatte wartet er in eigenen Threads. In der Ereignisschleife bleiben nur kurze
  Zugriffe auf die temporären Dateien einer Vorschau (B-85).

Alles andere verfällt nach 0,5 s. Hing der Service, gilt ein Kommando als so alt wie der
Hänger: Ein Schritt fährt nie Sekunden nach dem Druck los. Nur was der Service selbst zum
Lesen oder Schreiben einer Datei brauchte, zählt nicht mit. Sonst ließe sich an einer
langsamen Platte nie ein Programm laden.

### Totmann

Ein gehaltener Jog hat eine Frist von 0,5 s. Die Oberfläche erneuert sie alle 0,15 s mit
`jog.renew`. Läuft sie ab, hält der Maschinenprozess die Achse an, gleich ob Browser,
Netz oder Service hängt.

**Eine Erneuerung startet nie eine Bewegung.** Deshalb ist sie ein eigenes Kommando. Hat
der Totmann einmal ausgelöst, muss der Bediener neu drücken, auch wenn die Verbindung
wiederkommt.

### Abgleich: Nach jedem Lauf gilt, was der Status nennt

LinuxCNC führt Nullpunkt, Werkzeuglänge und modale G-Codes doppelt. Der Status nennt, womit
die Achsen gerade fahren. Der Interpreter rechnet jede neue Zeile mit seinem eigenen Stand,
und der eilt weit voraus. Bei einem Abbruch setzt LinuxCNC ihn auf den Stand einer früheren
Bewegung zurück, auch einer aus dem vorigen Programm, nach einem Not-Aus gar nicht. Am HAL
gemessen (B-81):

- Nach „Stopp" im Spindelhochlauf stand die Anzeige auf `G55`, gefahren wurde in `G54`.
- Ein `G92` oder `G10`, das das Programm nie erreicht hatte, verschob den Nullpunkt des
  Bedieners.
- Ein nie erreichtes `G20` machte aus getippten 3 mm eine Fahrt auf 76 mm.
- `G91 G28 Z0` steht am Ende vieler Programme. Ein Stopp im nächsten, noch vor dessen erster
  Bewegung, brachte dieses `G91` zurück.

Der Maschinenprozess merkt sich deshalb vor dem Abbruch, was der Status nennt, und gibt es
danach wieder vor: Nullpunkt mit Drehung, `G52` oder `G92`, Werkzeuglänge und die modalen
G-Codes. Jeder Wert steht ausdrücklich da, denn auch was der Interpreter gespeichert hat,
kann aus einer nie erreichten Zeile stammen. Das geschieht nach jedem Programm, jedem
Abbruch, jeder Referenzfahrt und jedem Einschalten, und noch einmal vor jedem Start. Danach
vergleicht er. Weicht etwas ab, fährt weder ein Programm noch eine MDI-Zeile. Unterbricht ein
Stopp den Abgleich, bleibt gemerkt, was gilt. Ein Programm, das nie losgefahren ist,
hinterlässt nichts, weder Einheit noch Nullpunktsystem.

Danach gelten die modalen G-Codes des Programmanfangs, also Millimeter und absolute Maße.
Auch ein getipptes `G20` endet mit dem nächsten Programm. Nach dem Stopp einer MDI-Zeile
bleiben dagegen die, die der Bediener getippt hat.

Ein `G10` für ein anderes als das aktive Nullpunktsystem bleibt gespeichert, auch wenn das
Programm es noch nicht erreicht hatte, ebenso ein `G28.1` oder `G30.1` und der Wert, den
`G92.3` zurückholt. Die Startprüfung rechnet mit dem neuen Wert.

**So kommen die Nullpunkte auch auf die Platte.** LinuxCNC schreibt nach einem Abbruch hinein,
was es schon gelesen hatte. Wer nach einem Not-Aus den Rechner ausschaltete, hatte am nächsten
Morgen einen Nullpunkt aus einer nie erreichten Zeile, im Versuch 60 mm daneben (B-90). Der
Maschinenprozess meldet deshalb, welche Versätze gelten. Der Service führt damit im Speicher eine
eigene Fassung der Datei, die er alle 20 ms nachzieht, und sichert nur diese auf die Platte. Stockt
die Platte, folgt die Fassung im Speicher trotzdem.

Stirbt der Service, endet LinuxCNC erst etwas später und schreibt dabei noch einmal, was es
vorausgelesen hatte. Ein neuer Service, der bis dahin schon lief, übernahm das als Nullpunkt.
LinuxCNC bekommt deshalb für jeden Lauf einen eigenen Ordner. Der nächste Service beginnt mit der
Fassung, die gilt.

**Auch die Anzeige nennt, was gilt.** Nach „Aus" und nach einem Not-Aus fällt der Status von
LinuxCNC auf einen früheren Stand zurück, und abgleichen lässt es sich erst wieder mit Strom. Bis
dahin stand dort `G54` ohne Werkzeuglänge, gewählt waren `G55` und 5 mm. Nullpunkt, Länge und
Werkstückposition kommen deshalb aus denselben Versätzen, mit denen die nächste Bewegung rechnet.

### Der geprüfte Bereich gilt auch im Lauf

`program.start` nennt den Bereich, den die Achsen laut Startprüfung nicht verlassen.
Verlässt eine ihn um mehr als 0,1 mm, bricht der Maschinenprozess das Programm ab. Bei
3000 mm/min steht die Achse nach etwa 10 mm. Das ist ein Netz für alles, was die Vorschau
über LinuxCNC nicht weiß, kein Ersatz für sie. Es bleibt gespannt, bis die Stopp-Leiter
beginnt, also auch nach einer Fehlermeldung: LinuxCNC fährt dann noch, was es schon gelesen
hat. Kennt die Prüfung den Bereich nicht sicher, etwa beim Antasten, entfällt das Netz: Der
Bediener hat das vorher bestätigt.

### Programmanfang

Vorschau und Programm beginnen im selben Zustand: `G8 G17 G21 G40 G64 P0.05 Q0 G80 G90 G91.1
G94 G97 G98`. Der Maschinenprozess stellt ihn vor jedem Start her. Sonst führe ein liegen
gebliebenes `G91` oder `G20` die Achsen woandershin, als die Vorschau zeigt. Sätze mit einem
Schrägstrich am Anfang überspringen beide. Nullpunktsystem und Längenkorrektur (`G43`)
bleiben, wie der Bediener sie gewählt hat.

**Ecken fährt die Maschine auf 0,05 mm genau, wenn das Programm nichts anderes verlangt.**
`G64` ohne `P`, die Vorgabe von LinuxCNC, rundet jede Ecke, so weit es will: gemessen 0,65 mm
bei 1000 mm/min und 1,5 mm bei 3000 mm/min, und eine V-Nut blieb 0,55 mm zu flach. Die Vorschau
zeigte scharfe Ecken (B-91). Der Preis ist Zeit: An Ecken bremst die Maschine jetzt. Nennt ein
Programm selbst `G64` oder `G61`, gilt das. `Q0` hält LinuxCNC davon ab, Bögen durch Geraden zu
ersetzen. Nur wo eine steile Schraubenlinie umkehrt, rechnet LinuxCNC die Ecke falsch: In seinem
eigenen Belastungstest `tort.ngc` fehlten an einer Stelle 0,44 mm. An Spitzen zwischen üblichen
Bögen und Geraden waren es höchstens 0,06 mm.

### Werkzeugwechsel

Die Bestätigung gehört zu genau einer Anforderung. Das stellt der Echtzeitteil sicher, nicht
der Takt: Zwischen zwei Wechseln verschwindet die Anforderung nur für 50 ms. Alles Weitere zum
Wechsel steht in ADR-0027.

### Programmende

Ein Programm endet als `finished`, `aborted` (Bediener) oder `failed` (Störung), jeweils
mit der letzten Zeile. Eine Störung ist jede Fehlermeldung von LinuxCNC während des
Laufs, auch eine ohne Text, jeder Not-Aus und jedes Abschalten, das der Bediener nicht
verlangt hat. Danach schaltet der Maschinenprozess auf Manuell zurück und, falls das
Programm es nicht getan hat, Spindel und Kühlmittel aus.

Hinweise eines Programms (`MSG`, `DEBUG`) gehen an alle Bediengeräte und ins Protokoll, nach
den ersten 30 höchstens zehn je Sekunde. Der Rest wird gezählt und gemeldet.

### Referenzfahrt: Von seinem Schalter fährt niemand ungefragt weg

Von einem Referenzschalter, der schon ausgelöst ist, fährt LinuxCNC eine Achse zuerst weg, gegen die
Richtung aus dem Profil, bis zum doppelten Verfahrweg und ohne auf Grenzen zu achten (B-107). Klemmt der
Schalter oder ist er falsch angeschlossen, hält sie erst ihr Anschlag auf.

SAFETY: Der Service nimmt `axis.home` deshalb nur an, wenn `on_switch` genau die Achsen nennt, deren Schalter
ausgelöst ist. Nennt es weniger, hat niemand nachgesehen. Nennt es mehr, widersprechen sich Mensch und Schalter,
und er ist wohl defekt. Ohne Referenzschalter im Profil gibt es an einer Karte keine Referenzfahrt, denn die
Achse suchte ihn bis zum Anschlag.

SAFETY: Die Prüfung sieht nur einmal hin, und eine Referenzfahrt dauert Minuten. LinuxCNC fährt sie in
Abschnitten, und jeder endet erst am Schalter oder nach dem doppelten Verfahrweg. Löste der Schalter von X
aus, während noch Z fuhr, fuhr X danach 800 mm verkehrt herum. Klemmte er, sobald sie ihn gefunden hatte,
ebenso. Der Maschinenprozess liest deshalb in jedem Takt, in welchem Abschnitt jede Achse ist
(`joint.N.home-state`), und beendet die Fahrt (`homing_watch.py`), wenn

- eine unbestätigte Achse zuerst von ihrem Schalter weg will oder eine bestätigte ihn suchen will, weil er
  inzwischen frei ist. LinuxCNC wartet davor 0,1 s, im Versuch hatte sich in keinem Fall etwas bewegt,
- eine Achse 25 mm vom Schaltpunkt weggefahren ist und der Schalter noch immer ausgelöst ist, oder wenn sie
  ihn auf demselben Weg nicht wiederfindet. Mehr Schaltweg hat kein üblicher. Dazu kommt der Bremsweg aus
  der Suche, zweimal, einmal in jede Richtung,
- sie ihn auf ihrem ganzen Verfahrweg nicht gefunden hat. Bis dahin kann sie schon in ihrem Anschlag sein,
  denn wo sie beim Einschalten steht, weiß niemand (B-08, LP-9).

SAFETY: Und LinuxCNC glaubt jedem Schalter, der auslöst (B-116). Es misst den Schaltpunkt zweimal, erst
schnell, dann langsam, vergleicht die beiden Messungen aber nicht. Mit einem losen Kabel galt X im Versuch als
referenziert und stand 163 mm neben dem angezeigten Platz, ohne jede Meldung. Um so viel lagen auch ihre
Grenzen daneben. Der Maschinenprozess vergleicht deshalb beide Messungen (`joint.N.motor-offset`). Liegen sie
weiter auseinander als 0,25 mm und den Weg in 10 ms, geht die Maschine aus, denn einen Abbruch überlebte die
falsche Referenz. Bei gewöhnlichen Fahrten waren es höchstens 0,09 mm, auch mit prellenden Schaltern und
schweren Achsen, mit losem Kabel rund 4 mm.

Er beendet die Fahrt auch, wenn der Schalter länger als 50 ms nach dem Umschalten noch flackert, während die Achse
auf ihm oder neben ihm wartet, und wenn er wieder ausgeht, bevor sie an seinem Schaltpunkt zurück ist. LinuxCNC
sieht nur am Ende dieser Pausen nach. Gerechnet mit zufällig wackelnden Kontakten galt die Achse vorher in 14 bis
76 % der Fälle als referenziert, jetzt noch in höchstens 5 %. Am echten LinuxCNC mit nachgestellter Karte blieb bei
90 Fahrten mit absichtlich wackelndem Schalter keine falsche Referenz stehen, und 84 gewöhnliche Fahrten mit bis
zu 30 ms Prellen brach niemand grundlos ab. Ausschließen lässt es sich nicht, solange nur ein einziger Schalter
sagt, wo die Achse steht. Prellt ein Schalter länger als 50 ms, bricht jede Fahrt ab.

Die Schalter nennt der Maschinenprozess so, wie LinuxCNC sie sieht (`home_switches`), im Simulator wie an der
Karte. Aus zwei Quellen könnte die eine „frei" sagen, während LinuxCNC schon nach der anderen fährt.

### Ohne Strom keine Referenz

**Entscheidung des Betreibers (E8): Nach jedem Ausschalten ist eine Referenzfahrt
nötig**, für alle Achsen. Takt und Richtung haben keine Rückmeldung, eine stromlose Achse
lässt sich verschieben oder sinkt ab, ohne dass es jemand merkt.

Der Generator setzt dafür `VOLATILE_HOME`. Das genügt nicht: Schaltet der Echtzeitteil
selbst ab, durch die Freigabekette oder einen Schleppfehler, behält LinuxCNC die Referenz.
Deshalb verwirft sie auch der Maschinenprozess, bevor er einschaltet, und zwar Achse für Achse. Geht die Maschine
mitten in einer Referenzfahrt aus, hält LinuxCNC manche Achse weiter für unterwegs und verweigert es für alle
zusammen. Nach einem Not-Aus in „Alle Achsen" ließ sich die Maschine deshalb erst nach einem Neustart des Service
wieder einschalten (B-117).

## Konsequenzen

- Der Service ruft kein Kommando von LinuxCNC mehr auf und kann daran nicht mehr hängen.
  `wait_complete()` gibt es nicht mehr.
- `core/probe.py` und der Probelauf im Adapter sind gelöscht. Die Kommandos bleiben im
  Vertrag und werden mit `not_available` abgelehnt, bis LP-11 und LP-12 sie neu bauen.
- Die Vorschau rechnete bei Annahme noch im Service und blockierte ihn. Seit ADR-0026 hat sie
  einen eigenen Prozess.
- Während sich etwas bewegt, sind nur Stopp, Ausschalten, Overrides und bei Programmen
  Pause möglich. Ein zweiter Schritt während eines Schritts wird abgelehnt statt
  verschluckt.
- Der Werkzeugwechsel hängt an den HAL-Pins von LinuxCNC, weil es sonst keinen verlässlichen
  Beleg für ihn gibt.
- Die Nachrichtenversion bleibt 1, Service und Oberfläche werden zusammen ausgeliefert.

## Verworfen

- **Prüfung im Service:** Er kennt nur einen bis zu 40 ms alten Stand. Zwei Kommandos kurz
  nacheinander kämen beide durch.
- **`jog.start` als Erneuerung:** Eine verspätete Erneuerung setzte die Achse nach dem
  Totmann wieder in Bewegung.
- **Fehlercode von LinuxCNC (`stat.state`) als Zeichen für eine Störung:** Er steht auch
  nach einem gewöhnlichen `M2` auf Fehler, und das nächste Kommando löscht ihn.
