# ADR-0034: Status Feld für Feld, nachgelieferte Meldungen, Alter der Werte

- Status: angenommen
- Datum: 2026-12-24
- Geändert durch: ADR-0035. Statt mehrerer „Stopp", die sich ablösen, gibt es nur noch eines an fester
  Stelle. Was hier dazu steht (Tafel „Stopp gedrückt", stehen bleibendes „Stopp", „Stopp" in der
  Bildmitte und im Hinweis, Weiterreichen des Fokus), gilt nicht mehr
- Beziehungen: ergänzt ADR-0002, ändert ADR-0014 (Anforderung eines Werkzeugs) und ADR-0016
  (geprüfte Messwerte). Behebt B-10, B-33, B-34 und B-42. Die Nummern 0027 bis 0033 sind für
  spätere Pakete vergeben

## Kontext

Die Oberfläche konnte alte Werte zeigen, ohne es zu merken. Nachgemessen am Stand vor dieser
Änderung:

| Auslöser | Folge |
|---|---|
| Eine Angabe im Status ist nicht lesbar | Der Statusstrom endet für immer, die Verbindung bleibt offen. Oben steht „Verbunden", darunter eine alte Position |
| Der Umrichter liefert „keine Zahl" | Seine Abfrage endet für immer. Angezeigt sind 12 000 U/min, tatsächlich sind es 5, ohne den Zusatz „veraltet" |
| Ein Gerät liest nichts mehr, etwa ein Tablet im Standby | Sobald sein Puffer voll ist, bekommt kein Gerät mehr eine Meldung |
| Beim Auftreten einer Meldung ist niemand verbunden | Sie steht nur im Protokoll |
| Ein Gerät öffnet tausend Verbindungen | Niemand kommt mehr herein, auch der Kiosk nicht |
| Nach der Aufforderung zum Werkzeugwechsel kommen fünf Meldungen | Der Dialog verschwindet, die Maschine wartet weiter |

## Entscheidung

### Der Status gilt Feld für Feld

Der Service liest und prüft jedes Feld für sich. Lässt sich eines nicht lesen, oder passt es
nicht zum Vertrag, fehlt es in der Nachricht, und sein Name steht in `invalid`. Alles andere
geht weiter. Ein Fehler beendet nie den Statusstrom.

Gebaut wird der Status einmal je Takt für alle Geräte, geprüft nur, was sich geändert hat.

### Jede Verbindung hat eine eigene Warteschlange

Ein eigener Ablauf je Verbindung schickt, was in ihrer Warteschlange liegt: Antworten und
Meldungen der Reihe nach, vom Status immer nur den neuesten. Niemand wartet auf ein anderes
Gerät.

| Grenze | Wert | Danach |
|---|---|---|
| Ping | alle 5 s | Antwortet das Gerät 2,5 s lang nicht, wird es getrennt |
| Warteschlange | 200 Nachrichten | Das Gerät wird getrennt und bekommt beim Verbinden alles Nötige neu |
| Verbindungen je Gerät | 32 | Der Service schließt überzählige |
| Verbindungen aller Geräte im Netz | 256 | Der Service schließt überzählige |

Angemeldete Verbindungen bleiben. Von den übrigen fallen die ältesten zuerst: Aus einer neuen
wird vielleicht gerade die des nächsten Bedieners. Der Bildschirm an der Maschine zählt nicht
zum Netz, ihn kann kein anderes Gerät aussperren.

SAFETY: Wer nicht angemeldet ist, darf sich nur anmelden. Jede andere Nachricht trennt ihn, denn
sie zu prüfen kostet Zeit, die allen anderen beim Stopp fehlt. Im Versuch waren das mit 32
Verbindungen bis zu 14 s.

### Meldungen sagen, was war. Der Status sagt, was ist

Eine Meldung hat Nummer, Zeit, Schwere und Herkunft. Der Service merkt sich die letzten 50 und
schickt sie jedem, der sich verbindet. Dieselbe `event_id` heißt: dieselbe Meldung.

Worauf die Maschine wartet, steht im Status (`pending`), nicht in einer Meldung. Sonst müsste
jede Oberfläche aus der Reihenfolge von Meldungen schließen, ob die Aufforderung zum
Werkzeugwechsel noch gilt. Aus demselben Grund steht die Prüfsumme der Werkzeugtabelle im
Status, und das Ereignis `tool_table_changed` entfällt.

### Jeder Wert hat ein Alter

`sent_at` nennt, wann die Maschinenwerte gemessen wurden, nicht wann der Service sie
verschickt. So fallen auch Werte auf, die in ihm selbst hängen geblieben sind.

| Alter | Oberfläche | Service |
|---|---|---|
| unter 0,5 s | normal | – |
| ab 0,5 s | Werte grau | – |
| ab 2 s | Eine Tafel über der ganzen Seite sagt es. Keine Werte, nur noch Stopp | lehnt alles ab, was nicht anhält |

SAFETY: Verbindlich ist die Sperre im Service. Die Oberfläche schickt mit jedem Kommando
`seen_at`, also das `sent_at` der Werte, die der Bediener vor sich hatte. Damit verfällt auch
ein Kommando, das in einem schlechten Netz sekundenlang unterwegs war, und ein gehaltener Jog
endet, wenn die Anzeige stehen bleibt.

Auch was der Service selbst aus dem Status schließt, zählt nur unter 2 s: ob die Maschine für
einen Profilwechsel oder ein Update in Ruhe ist.

**Gehaltener Jog.** Verzögert eine Leitung alles gleich, kommen Erneuerungen und Stopp gleich
spät an, und die Frist des Totmanns läuft nie ab. Im Versuch fuhr eine Achse nach dem Loslassen
bis zu 1,9 s und 90 mm weiter. Für `jog.start` und `jog.renew` darf die Anzeige deshalb nur 0,5 s
alt sein, und die Frist zählt höchstens ab 0,2 s nach ihr. Damit bremst die Achse spätestens
0,7 s nach dem Loslassen. Der Preis: Ab etwa 0,25 s Verzögerung je Richtung geht nur noch
schrittweises Joggen. An einer guten Leitung war die Anzeige im Versuch höchstens 0,16 s alt.
Beide Grenzen gelten auch für die Bestätigung eines Werkzeugwechsels (ADR-0027) und für
`program.resume`: Wer nach dem Halten nichts geschehen sieht, hält noch einmal, und das zweite
„Fortsetzen" kam im Versuch erst beim nächsten `M0` an. Das Programm lief darüber hinweg.

**Alter ohne gemeinsame Uhr.** Die Uhren von Gerät und Service stimmen nicht überein und laufen
nicht gleich schnell. Die Oberfläche fragt den Service deshalb jede Sekunde nach seiner Zeit
(`clock.request`). Seit sie gefragt hat, ist bei ihm höchstens so viel vergangen wie bei ihr.
Daraus folgt, wie alt ein Status höchstens ist. Von den letzten 20 Antworten zählt die
schnellste.

SAFETY: Geschätzt wird nichts. Eine träge Leitung, auch wenn sie von Anfang an oder seit Stunden
träge ist, und eine ausbleibende Antwort lassen die Werte älter aussehen, nie jünger. Bis zur
ersten Antwort gelten sie als so alt wie die Verbindung. Stand die Uhr des Geräts, weil es im
Standby war, zählt gar nichts mehr, bis neue Werte da sind.

### Stopp geht nie verloren

Stopp und Ausschalten sind immer bedienbar, auch ohne Verbindung. Sie wirken schon beim
Drücken, auch mit der Tastatur: Wer erschrickt, hält den Knopf fest, und ein Klick kommt erst
beim Loslassen. Liegt noch ein anderer Finger auf dem Bildschirm, etwa auf der Jog-Taste, meldet
der Browser gar keinen Klick. Ist dieser Finger verrutscht und verschiebt die Seite, meldet er
für jeden weiteren nur noch die Berührung (`touchstart`). „Stopp" hört deshalb auf alles davon,
auch auf jede Maustaste, und ein Druck zählt trotzdem nur einmal (im Versuch bestätigt).

SAFETY: Nichts verdeckt „Stopp" oder schiebt ihn aus dem Bild. Die Seite lässt sich weder mit
zwei Fingern noch mit dem Touchpad vergrößern, keine Ansicht ist breiter als der Bildschirm, und
das Menü der rechten Maustaste öffnet sich nur in Textfeldern. Der Hinweis „Stopp nicht
zugestellt" endet über der Bildmitte, wo auf jeder Tafel „Stopp" liegt, und hat in der Ecke einen
eigenen. Was darin keinen Platz hat, lässt sich rollen.

SAFETY: Der Fokus der Tastatur geht von „Stopp" zu „Stopp" mit: auf eine Tafel, auf einen Dialog
und danach zurück. Sonst verpuffen die nächsten Drücke, und das Programm läuft weiter. Lag er
woanders, hält keine Taste etwas an: Im Versuch rollte jemand mit der Leertaste, nach zwei
Sekunden Funkloch brach sie das laufende Programm ab. Auch wer mit dem Finger ausschaltet, nimmt
den Fokus mit. Sonst schaltete die nächste Taste wieder ein.

Der Service bestätigt ihn sofort beim Empfang (`command.received`). Die eigentliche Antwort
kommt erst im Stillstand, und das kann Sekunden dauern. Bleibt die Bestätigung 1 s aus, steht
groß „Stopp nicht zugestellt, Not-Aus benutzen". Kommt nach ihr 5 s lang keine Antwort, heißt es
„Stopp nicht bestätigt".

Sobald die Verbindung wieder steht, schickt die Oberfläche ihn noch einmal, höchstens 60 s nach
dem Drücken. Danach könnte er eine Arbeit abbrechen, die inzwischen jemand anders begonnen hat.
Das gilt auch, wenn jemand die Seite inzwischen neu lädt. Der Hinweis steht danach sofort wieder
da, auch zu einem Stopp, der verfallen ist, bis ihn jemand gelesen hat. Verlangt der Service eine
Anmeldung, solange der Stopp wartet, geht sie nur als „Bedienen", denn ein Beobachter kann nicht
anhalten. Ging nur die Antwort verloren, erkennt der Service ihn an derselben Kennung mit `resent`
und hält nicht noch einmal an.

SAFETY: Ein Stopp, der zu Unrecht als erledigt gilt, wäre der gefährlichste Fehler von allen. Als
derselbe gilt er nur vom selben Gerät, mit derselben Aktion und höchstens 90 s lang. Die Kennung
ist zufällig, auch ohne HTTPS, wo der Browser kein `randomUUID` anbietet.

### Ein Druck gilt dem, was zu sehen war

Verschwindet eine Tafel oder ein Dialog, liegt unter demselben Finger plötzlich ein anderer
Knopf. Wer auf „Stopp" hämmerte, während die Verbindung zurückkam, löste im Versuch eine
Referenzfahrt aus, ein anderes Mal einen Jog. Ein Doppelklick auf „Werkzeug eingesetzt —
fortsetzen" bestätigte auch den nächsten Wechsel, ungelesen.

SAFETY: Danach nimmt die Seite 0,7 s lang nur noch an, was anhält: „Stopp", „Ausschalten" und
„Pause". Wer dort weiterdrückt, wo die Tafel oder der Dialog lag, verlängert das, und die Seite
sagt es ihm. Verschwindet mehreres nacheinander, zählen alle Stellen, bis es ruhig war. Alle
Knöpfe, die etwas bestätigen, gelten erst, wenn ihr Inhalt ebenso lange zu lesen war. Ein Dialog
hält fest, was ihn trifft, auch solange seine Knöpfe noch nicht gehen. Ausgenommen ist ein Knopf, der
zu halten ist: Er wartet selbst, und wie lange, steht in ADR-0027.

SAFETY: 0,7 s genügen dem, der selbst etwas geschlossen hat. Verschwindet etwas von selbst, sind es
2 s, denn eine Hand kann noch dorthin unterwegs sein. Im Versuch blitzte die Tafel nur 0,3 s auf,
der Finger zu ihrem „Stopp" kam eine Sekunde später und startete einen Jog. Ebenso lange wartet
die Bestätigung eines Werkzeugwechsels, denn auch dieser Dialog kommt von selbst.

SAFETY: Loslassen hält nur an, was beim Aufsetzen schon da war. Der Browser klickt erst dann, und
zwar auf das, was gerade unter dem Finger liegt. Nach dem Bestätigen eines Wechsels ist der Dialog da
schon weg: Im Versuch lag am Telefon „Pause" darunter, und das Programm stand gleich wieder. Wer
dagegen den Rand des Nachbarknopfs trifft und den Finger auf „Stopp" abhebt, meint es auch so.

SAFETY: Verschwindet ein „Stopp" von selbst, bleibt es 2 s lang sichtbar stehen, genau an seiner
Stelle und über allem, was darunter schon offen war. Wer einen Wechsel bestätigt und im selben
Augenblick den Fehler sieht, drückt auf „Programm stoppen" im Dialog. Der ist nach 50 ms weg, und der
Druck ging ins Leere (B-106). Nur über einem wartenden Werkzeugwechsel bleibt nichts stehen: Er hat
sein eigenes „Stopp", solange er da ist, bewegt sich nichts, und das große von der Tafel verdeckte
2 s lang, welches Werkzeug verlangt ist.

SAFETY: Wer langsamer drückt, etwa einmal je Sekunde, käme damit noch durch. Nach „Stopp" auf
einer Tafel, in einem Dialog oder im Hinweis erscheint deshalb eine Tafel mit einem eigenen
„Stopp". Sie zeigt, was die Maschine tut, und bleibt, bis jemand „Zurück zur Bedienung" drückt.
Auf jeder Tafel liegt „Stopp" genau in der Mitte des Bildschirms, wie lang der Text auch ist, und
„Zurück" in der Ecke. So gerät beides nie unter denselben Finger.

SAFETY: Beruhigt gilt jemand, der 3 s lang nichts gedrückt hat. So lange hält auf dieser Tafel
jeder Druck an, auch neben dem Knopf, denn „Programm stoppen" im Dialog lag an anderer Stelle.
Ebenso lange wartet „Gelesen" im Hinweis. Am Telefon war die Warnung sonst nach jedem zweiten
Druck weg, ungelesen.

### Tasten bewegen nichts nebenbei

Dieselben Pfeil- und Bildtasten fahren Achsen und bedienen Listen, Regler und die Seite. Im
Versuch wählte der erste Druck auf „Pfeil ab" ein anderes Koordinatensystem, die Liste verlor
dabei den Fokus, und der zweite fuhr Y. Bei einem Regler genügten 0,1 s ohne Netz.

SAFETY: Das Fahren mit Tasten muss jemand einschalten. Es gilt nur, solange der Schalter den Fokus
hat und zu sehen ist. Der Fokus allein genügt nicht: Weder ein Finger auf einem Regler noch das
Mausrad nehmen ihn weg. Deshalb schaltet jede Berührung daneben und jedes Rollen es ab, ebenso
eine Minute ohne Taste. Mit Strg, Alt oder der Befehlstaste gehören die Tasten dem Browser.

### Umrichterwerte werden geprüft

Keine Zahl, unendlich oder außerhalb dessen, was ein Umrichter messen kann: Dann ist nur
dieser eine Wert leer (`null`), und eine Meldung nennt ihn. Die Abfrage läuft weiter, was auch
geschieht.

| Größe | Gültig |
|---|---|
| Drehzahl | −200 000 bis 200 000 U/min |
| Strom | −1000 bis 1000 A |
| Temperatur | −60 bis 250 °C |
| Fehlercode | ganze Zahl von 0 bis 4 294 967 295 |

Die Grenzen sind weit, weil das Profil keinen Messbereich nennt. Sie finden falsche
Datentypen und vertauschte Bytes, keine kleinen Messfehler.

War eine Störung kürzer als 10 s weg, gilt sie nicht als neu. Sonst füllte ein Wackelkontakt
an der Leitung zum Umrichter die Meldungsliste. Kommt derselbe Fehler immer wieder, wachsen die
Abstände zwischen den Meldungen: 1, 2, 4 Minuten und so weiter, höchstens eine Stunde. Den
jetzigen Fehler nennt immer der Status. Verschiedene Fehlercodes meldet der Service bis zu fünf
auf einmal, danach einen je Minute.

Kehrt eine Abfrage nicht mehr zurück, gelten die Werte nach wenigen Sekunden als veraltet.

## Verworfen

- **Nur die Zeit seit der letzten Nachricht messen.** In einem überlasteten Funknetz kommen die
  Werte gleichmäßig an, aber Sekunden zu spät.
- **Aus der Ankunft der Nachrichten auf ihr Alter schließen.** Die Oberfläche merkte sich zuerst
  den kürzesten Abstand zwischen Messung und Ankunft. Eine Leitung, die beim Verbinden schon träge
  war, galt damit als gut. Und weil Uhren verschieden schnell laufen, musste sie sich langsam an
  jeden Abstand gewöhnen: Um 1 s verspätete Werte wären nach einer Viertelstunde wieder „frisch"
  gewesen.
- **Alte Werte sofort löschen.** Bei jeder kurzen Störung flackerte die Anzeige.
- **Das Ereignis zum Werkzeugwechsel behalten und wiederholen.** Zwei Stellen für dieselbe
  Auskunft widersprechen sich irgendwann.
- **Nach dem Verschwinden an der leeren Stelle anhalten.** Im Versuch brach jedes Wischen über die
  Bildmitte das Programm ab, bis zu 7 s später. Und lag unter dem Werkzeugwechsel noch ein Dialog,
  traf der Druck ihn statt „Stopp".

## Konsequenzen

- Ein Gerät mit langsamer Leitung sieht seltener neue Werte, aber nie alte als neue.
- Wer ohne `seen_at` Kommandos schickt, etwa ein Skript, verzichtet auf die Altersprüfung.
- Fehlt ein Feld, sagt die Oberfläche das. Hängt eine Freigabe daran, ist der Knopf gesperrt.
- Nach mehr als 50 verpassten Meldungen bleibt eine Lücke. Die Nummern zeigen sie, das
  Protokoll füllt sie.
