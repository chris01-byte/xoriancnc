# ADR-0042: Inbetriebnahme mit Nachweis statt Häkchen

- Status: angenommen
- Datum: 2027-01-01
- Beziehungen: ersetzt die Schrittfolge des Assistenten aus ADR-0007, baut auf ADR-0029 (Profil mit Klemmen), ADR-0030
  (Daten der Maschine) und ADR-0041 (Einrichtbetrieb) auf

## Kontext

Der Assistent kannte nur Name, Karte und Adresse (B-53). Alles andere trug man in den Text ein, und die Vorlage dafür
lag im Repository. Danach hakte man ab, was man geprüft haben wollte. Ein Häkchen beweist nichts: Ein vertauschter
Endschalter fällt damit erst auf, wenn er nicht hält (B-45).

Die Software soll zu jeder Fräse passen und von Menschen eingerichtet werden, die keinen Code lesen.

## Entscheidung

### Zwei Teile

1. **Angaben,** am Schreibtisch: Der Assistent füllt das Profil aus, Seite für Seite, mit Klemmen, Kontakten, Antrieben
   und Spindel. Heraus kommt wie bisher ein vollständig geprüftes Profil, nie ein halbes.
2. **Inbetriebnahme,** an der Maschine: Die Steuerung läuft mit diesem Profil, und Seite für Seite zeigt sich, ob es
   stimmt.

### Was als Nachweis zählt

Der Service sieht zu. Fertig ist ein Punkt erst, wenn er das Signal wirklich gesehen hat:

| Seite | Punkt | Nachweis |
|---|---|---|
| 1 Karte | Karte | Die Steuerung läuft mit ihr. Ihr Treiber findet nur die Klemmen der Karte aus dem Profil |
| | Netzwerkkabel | Es wird abgezogen, und die Steuerung fällt aus, weil die Karte nicht mehr antwortet. Ein Takt, der zu spät kam, oder fehlender Strom an den Klemmen zählt nicht |
| 2 Not-Aus | Not-Aus | Gedrückt, entriegelt, Draht an seinem Hilfskontakt abgezogen, angeklemmt: alle vier Wechsel gesehen. Beim Abziehen meldet sich nur sein Eingang, sonst könnte es auch ein Antrieb sein, dem er den Strom nimmt |
| 3 Schalter | jeder End- und Referenzschalter | Verlangt ist genau dieser, und nur sein Eingang meldet sich und wird wieder frei. Melden sich zwei zugleich, zählt keiner. Der Not-Aus ist dabei entriegelt |
| | jede Störungsmeldung | ebenso |
| | jeder Draht an einem Öffner | Abgezogen meldet sich der Eingang, angeklemmt ist er wieder frei |
| 4 Antriebe | jeder Antrieb | Die Rechnung geht auf, und jemand hat die Zeiten mit dem Datenblatt verglichen |
| | Z ohne Strom | Eingeschaltet, den Not-Aus 30 Sekunden lang gedrückt, und jemand nennt, wie weit Z gesunken ist. Alles, was zu sehen ist, zählt. Nur auszuschalten bewiese nichts: Ohne Ausgang für die Freigabe hat der Motor dann weiter Strom. Steht im Profil das Gegenteil, gilt der Nachweis erst mit dem berichtigten |
| 5 Drehrichtung | jede Achse | Ein Schritt im Einrichtbetrieb ist gefahren, und jemand sagt, wohin. Gefragt ist immer nur nach dem letzten, denn nur den hat gerade jemand gesehen |
| 6 Maßstab | jede Achse | Nach 2 mm Vorlauf mindestens 5 mm in derselben Richtung gefahren, und die Messuhr weicht um weniger als 0,5 % ab |
| 7 Referenzfahrt | jeder Endschalter | Die Achse fährt im Einrichtbetrieb Schritt für Schritt auf ihn. Er meldet sich, während sie in seine Richtung fährt, und die Maschine geht binnen einer halben Sekunde aus, ohne dass jemand den Not-Aus drückt. Z ist immer zuerst dran |
| | jeder Referenzschalter, der nicht zugleich Endschalter ist | ebenso, in der Richtung, in der die Achse ihn sucht. Die Maschine bleibt dabei an |
| | Referenz | Die Achse hat ihren Schalter gefunden, und er ist danach wieder frei |
| 8 Spindel | jede Drehrichtung | Sie lief, „Drehzahl erreicht“ kam und ging, und jemand sagt, wie herum |
| 9 Taster | Taster, Messtaster | wie ein Schalter |

Was im Profil nicht vorkommt, fehlt auch hier. Im Simulator gibt es nur die Seiten 5 bis 8, zum Üben.

**Was nur ein Mensch sieht, sagt er.** Wohin eine Achse fährt und was die Messuhr zeigt, kann die Steuerung nicht wissen.
Seine Antwort zählt aber nur, wenn vorher wirklich etwas gefahren ist.

**Jeder Nachweis hält Datum, Name und Messwert fest.** Sie liegen bei den Daten der Maschine und stehen im Protokoll.

**An welchem Ende ein Schalter sitzt, zeigt erst die Achse.** SAFETY: Wer „Endschalter X minus“ liest und den falschen
drückt, bekommt auf Seite 3 trotzdem ein grünes Ergebnis. Vom Endschalter weg führe die Achse danach tiefer hinein. Darum
nennt der Bildschirm das Ende in Worten, und auf Seite 7 fährt jede Achse selbst darauf. Meldet sich dabei der Schalter
des anderen Endes, widersprechen sich zwei Antworten: wohin sie fährt und wo der Schalter sitzt. Dann fragt der Service
noch einmal nach der Fahrt, und erst daraus folgt, was zu berichtigen ist. Eine Hand am Schalter, während die Achse
sucht, verlangt er nirgends.

**Ein Not-Aus dazwischen beweist nichts.** SAFETY: Er nimmt den Antrieben den Strom, manchmal auch den Schaltern, und dann
fallen ihre Eingänge ab wie unter einer Hand. Auf den Seiten 3 und 9 zählt darum nichts, solange er gedrückt ist. Danach
wartet der Service, bis die Antriebe wieder laufen, mindestens 3 und höchstens 10 Sekunden, und was davor zu sehen war, ist
vergessen. Auf Seite 7 zählt kein Schalter, zu dem die Not-Aus-Kette aufging: Wer bei einem wirkungslosen Endschalter
richtig reagiert, hätte sonst gerade damit nachgewiesen, dass er wirkt. Dasselbe gilt, wenn die Steuerung ausfällt. Dann
stehen im Status nur Platzhalter.

**Meldet sich ein Schalter von Anfang an, entscheidet ein Mensch.** Von außen sieht eine falsch eingetragene Kontaktart
genauso aus wie ein Finger, der zu früh auf dem Schalter lag. SAFETY: Gefragt ist darum immer nach dem, was gerade ist:
„Jemand betätigt ihn gerade“, solange er frei ist, und „Niemand betätigt ihn gerade“, sobald er sich wieder meldet. Ins
Profil kommt die Antwort erst, wenn er danach wieder in Ruhe ist. Kommt er nicht in Ruhe, war sie falsch.

**Am Ende einer Seite ist jeder Schalter in Ruhe.** Was sich dann noch meldet, nennt der Bildschirm. Wer trotzdem beendet,
prüft es neu. Das gilt auch für jede Berichtigung, die nicht zu dem passt, was jetzt zu sehen ist.

**Wer einen Punkt noch einmal prüft, hat ihn angezweifelt.** SAFETY: Mit „Noch einmal“ gilt das bisherige Ergebnis sofort
nicht mehr, auch wenn die neue Prüfung abgebrochen wird. Sonst bliebe nach dem Umklemmen alles grün und freigegeben.

### Die Reihenfolge ist verbindlich

Eine Seite geht erst auf, wenn alle davor fertig sind. SAFETY: Das prüft der Service und nicht der Bildschirm. An einer
Karte hängt daran auch, was sonst geht:

| Kommando | verlangt |
|---|---|
| Maschine einschalten | Seite 1 bis 3: Karte, Not-Aus und jeder Schalter |
| Einrichtbetrieb | dazu Seite 4 |
| Referenz einer Achse, auch von Hand | dazu von dieser Achse: Drehrichtung, Maßstab und alle ihre Schalter angefahren. Erst mit der Referenz fährt sie weit und schnell |
| Programm starten | fehlt auf Seite 1 bis 8 noch etwas, fragt der Startdialog jedes Mal |

Vom Endschalter wegfahren geht auch vorher, sobald sich die Maschine einschalten lässt. Solange Drehrichtung und Enden
einer Achse nicht nachgewiesen sind, fährt sie dabei aber nur 1 mm. Läuft ein Antrieb verkehrt herum oder sitzt der
Schalter am anderen Ende, führt diese Richtung weiter auf den Schalter, und die andere lässt LinuxCNC dort nicht zu. Dann
hilft nur, die Achse stromlos von Hand wegzudrehen. Hat sich das schon gezeigt und fehlt nur noch das berichtigte Profil,
lehnt der Service das Wegfahren ab. Deshalb beginnt die Seite „Drehrichtung“ mit der Achse in der Mitte ihres Wegs.

**Übergehen** lässt sich, was an mancher Maschine nicht geht, etwa eine Störungsmeldung, die sich nicht auslösen lässt, ein
gelöteter Draht oder der untere Endschalter einer Z-Achse mit Bremse, die niemand von Hand bewegen kann. Name und Grund
stehen danach im Protokoll. Nicht übergehen lassen sich Not-Aus, Schalter, Antriebe, Drehrichtung, Maßstab und Referenz.

### Solange jemand prüft, gehört die Prüfung seinem Gerät

SAFETY: Auf den Seiten 1 bis 3 und 9 hat jemand die Hände in der Maschine, weil der Bildschirm es verlangt. So lange
schaltet niemand ein, auch er selbst nicht, bevor er „Prüfen beenden“ gedrückt hat. Das gilt auch nach dem letzten Punkt:
Losgelassen ist der Schalter dann, aber die Hand ist noch darin. Auch ein anderes Profil lässt sich so lange nicht
aktivieren, denn damit bedeuten die Ausgänge vielleicht etwas anderes.

Antworten, übergehen und beenden darf nur das Gerät, das begonnen hat. Geht seine Verbindung verloren, etwa weil ein Tablet
schlafen geht, zählt nichts mehr, und die Maschine bleibt gesperrt. Dann fragt jedes andere Gerät, ob noch jemand
hineinfasst, und darf beenden. Auch ein Neustart der Steuerung hebt die Sperre nicht auf. Startet der ganze Service neu,
weiß er davon nichts mehr, und die Maschine ist aus.

Auf den übrigen Seiten endet die Prüfung mit der Verbindung. Im Einrichtbetrieb fährt auch eine Referenzfahrt nur, wer ihn
eingeschaltet hat.

### Ein Nachweis gilt für die Werte, mit denen er entstand

Zu jedem ist festgehalten, wovon er abhängt, beim Schalter etwa Karte, Eingang und Kontakt. Nennt das Profil etwas anderes,
ist er veraltet und muss neu erbracht werden. Ein anderer Vorschub ändert daran nichts.

Z ohne Strom hält auch fest, was herauskam. Solange das Profil das Gegenteil behauptet, warnt niemand vor dem Absinken.

Zugeordnet sind Nachweise der Maschine, also ihrem Namen, und nicht dem Profil. Wer im Profil nur eine Geschwindigkeit
ändert, beginnt nicht von vorn.

### Stimmt etwas nicht, berichtigt es ein neues Profil

Meldet sich ein anderer Eingang, fährt die Achse andersherum oder stimmt der Maßstab nicht, kennt der Service den richtigen
Wert. Er sammelt diese Berichtigungen bei den Daten der Maschine, und die Prüfung geht mit dem nächsten Punkt weiter. Was
ohne sie nicht mehr gelingt, wartet so lange und wird nicht verlangt: der Draht an einer Klemme, die gleich eine andere
Aufgabe bekommt, oder die Referenz einer Achse, deren Enden vertauscht sind. Auf einen Druck entsteht daraus ein neuer
Entwurf, der denselben Weg geht wie jeder andere: prüfen, Warnungen bestätigen, aktivieren. Das bisherige Profil bleibt,
wie es ist. Warnungen, die für das geltende Profil schon bestätigt sind, kreuzt der Bildschirm nicht noch einmal einzeln
an, er zählt sie auf.

**Jeder Entwurf daraus gilt.** Gehört die gefundene Klemme laut Profil schon etwas anderem, kommt das vorläufig an die frei
gewordene: Meist sind zwei Drähte vertauscht. Sitzt der Referenzschalter von X oder Y mit dem Endschalter am anderen Ende
zusammen, sucht die Achse künftig dorthin. Z sucht weiter nach oben und nimmt den Schalter, der dort sitzt. Ob es stimmt,
zeigt jeder dieser Punkte, wenn er selbst an der Reihe ist.

**Keine Berichtigung überlebt, worauf sie beruht.** Sie verfällt, sobald im Profil etwas anderes steht als das, was sie
ändern soll. Wer die Drehrichtung einer Achse anzweifelt, verwirft damit auch, was sich aus ihrer Fahrt über ihre Enden
ergab. Und jede lässt sich einzeln verwerfen, wenn sich jemand bei seiner Antwort vertan hat.

Dafür liest der Maschinenprozess **jede** Eingangsklemme der Karte, auch die unbenutzten. Die Diagnose zeigt sie.

Einen Eingang schlägt der Service nur vor, wenn sich genau einer gemeldet hat. SAFETY: Ein Not-Aus nimmt den Antrieben den
Strom, und dann fallen auch ihre Störungsmeldungen ab. Welcher Eingang der des Not-Aus ist, zeigt nur sein Draht. Mit der
Antwort nennt der Bildschirm die Nummer, die er gezeigt hat. Gilt sie nicht mehr, lehnt der Service ab.

### Das Profil ändert der Service

Der Bildschirm kennt die Werte eines Profils nur als JSON und nennt Änderungen nach ihrem Pfad. Den TOML-Text dazu rechnet
der Service aus (`POST /profile-edit`), und Kommentare bleiben dabei stehen. Bisher änderte der Bildschirm den Text
selbst, mit eigenen Regeln für TOML.

Gespeichert wird dabei nichts. Der Text, den jemand vor sich hat, liegt im Editor, wie bisher, und wird erst auf seinen
Wunsch zu einem Entwurf. So gibt es nur einen Weg in die Ablage, mit allen Prüfungen, die er schon hat.

Dafür kommt **tomlkit** dazu (MIT-Lizenz, reines Python). Die Standardbibliothek liest TOML nur. SAFETY: Nach jeder
Änderung liest der Service den neuen Text mit `tomllib` zurück. Steht darin etwas anderes als die alten Werte mit genau
dieser Änderung, lehnt er sie ab.

Was noch fehlt, bleibt leer und wird nicht geraten, auch nicht mit einem Beispielwert. Vorbelegt ist nur, was für jede
Fräse gilt: Die Null von Z liegt oben, Z referenziert zuerst und nach oben, und Kontakte sind Öffner, bis jemand etwas
anderes wählt.

## Womit es geprüft ist

Ein Test im Browser (`ui/browser-tests/card.spec.ts`) spielt jemanden ohne Codekenntnis: Er trägt ein, was in Schaltplan
und Datenblatt steht, und tut danach nur, was der Bildschirm verlangt. Darunter laufen der echte Service und das echte
LinuxCNC, nachgebildet sind nur die Karte und die Maschine daran (`service/tests/hal/card_mill.py`). Dort hängt der
Not-Aus an einer anderen Klemme als im Plan und nimmt auch den Antrieben den Strom, zwei Drähte sind vertauscht, eine Achse
läuft verkehrt herum, und eine fährt zu weit. Am Anfang steht dieser Jemand hinter der Maschine und verwechselt die beiden
Enden von X, bis die Achse selbst auf ihren Schalter fährt. Am Ende steht alles davon richtig im Profil und sonst nichts
anders. Der Test wartet auch: Ohne ein echtes Signal geht es nicht weiter.

Dazu kommen 40 ganze Inbetriebnahmen an zufälligen Fräsen (`service/tests/test_commissioning_runs.py`). Im Plan stimmen bis
zu drei Dinge nicht, und bei jeder zweiten drückt jemand mittendrin den Not-Aus, hört auf oder greift zu früh nach einem
Schalter. Am Ende stimmt jedes Profil mit der Maschine überein, und zu jedem Nachweis ist an ihr wirklich geschehen, was er
behauptet. LinuxCNC ist dort nur grob nachgebildet.

## Was die Inbetriebnahme nicht weiß

- **Ob der Draht oder der Schalter es war.** Beides unterbricht denselben Strom. Der Bildschirm sagt, was zu tun ist, und
  der Service sieht nur, dass sich der Eingang meldet.
- **Ob eine Achse hinter ihrem Referenzschalter stand.** Eine kurze Nocke meldet sich auch von dort. Der Bildschirm sagt
  vorher, von welcher Seite sie kommen soll.
- **Welcher von mehreren Schaltern an einem Eingang es war.** Der Bildschirm sagt es dazu.
- **Ob später jemand umklemmt.** Ändert sich im Profil nichts, bleibt der Nachweis. „Noch einmal prüfen“ gibt es für jeden
  Punkt.
- **Ob die Maschine sicher ist.** Das entscheidet eine qualifizierte Person an der Hardware.

## Verworfen

- **Jede Seite mit Angaben und Nachweis zusammen.** Für den ersten Nachweis müsste die Steuerung mit einem halben Profil
  starten, in dem noch keine Antriebe stehen.
- **Fehlende Nachweise nur anzeigen.** Wer es eilig hat, schaltet ein. Not-Aus und Endschalter wären dann das Letzte, was
  jemand prüft.
- **Nachweise nach einer Frist verfallen lassen.** Nichts spricht dafür, dass eine Maschine nach einem Jahr anders
  verdrahtet ist. Es würde nur zur Gewohnheit, sie wegzudrücken.
