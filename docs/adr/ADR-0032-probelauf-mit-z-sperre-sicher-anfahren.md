# ADR-0032: Probelauf mit Z-Sperre im Echtzeitteil, und „Sicher anfahren“

- Status: angenommen
- Datum: 2027-01-01
- Beziehungen: ersetzt den Probelauf aus ADR-0020, baut auf ADR-0024 (Freigabekette), ADR-0025 (Abläufe im
  Maschinenprozess), ADR-0026 (Startprüfung), ADR-0027 (Maschinennull liegt oben) und ADR-0030 (Teile auf dem Tisch) auf

## Kontext

Ein Probelauf soll zeigen, ob ein Programm an der richtigen Stelle arbeitet, ohne dass etwas kaputtgehen kann. Der erste
hob Z nur einmal an und fuhr dann auf volle Tiefe (B-01). Die Anzeige „PROBELAUF“ verschwand sofort wieder (B-18), und
danach konnte „Achse nullen“ die Spindel anlaufen lassen (B-22). Seit LP-0 ist er gesperrt.

Eine zweite Frage kam mit der Startprüfung dazu. Viele Programme beginnen mit `G0 Z5` und fahren erst danach zu ihrem
Teil. Steht die Spindel vorher über einem höheren Teil, ist das mitten darin. Die Prüfung fragt dann nach, und der
Bediener fährt von Hand nach oben und hinüber. Das könnte die Steuerung selbst tun.

Gemessen an LinuxCNC 2.9.4:

| Frage | Gemessen |
|---|---|
| Reicht es, Z anzuheben? | Nein. Mit `G55`, `G53` und `G92` fährt das Programm trotzdem dorthin, wo es will. Ein externer Versatz um 10 mm hebt ein 60 mm tiefes Programm auf 50 mm Tiefe |
| Merkt LinuxCNC etwas, wenn der Echtzeitteil Z festhält und ihm seinen eigenen Sollwert zurückgibt? | Nein. Der Schleppfehler ist 0, Bahn und Dauer sind die des echten Laufs. Z bewegt sich um 0,000000 mm |
| Was geschieht, wenn die Maschine dabei ausgeht? | LinuxCNC übernimmt im nächsten Takt die Lage, die der Antrieb meldet. Zeigt man ihm dann wieder die wirkliche, stimmen beide nach höchstens 2 ms überein |
| Wartet das Programm auf die gesperrte Spindel? | An einer Karte ja, und zwar für immer: Der Vorschub beginnt erst, wenn sie ihre Drehzahl hat |
| Was bleibt nach einem Werkzeugwechsel, den niemand ausgeführt hat? | LinuxCNC rechnet mit dem falschen Werkzeug weiter und verlangt es beim nächsten Programm nicht mehr. `M61` nennt ihm wieder das richtige, die Länge ändert sich davon nicht. Steht es nicht in der Tabelle, lehnt LinuxCNC ab |
| Hält „Pause“ auch eine Fahrt an, die nicht aus einem Programm kommt? | Ja, und „Weiter“ führt sie zu Ende. Eine neue Zeile führt LinuxCNC aber trotz der Pause aus |
| Und wenn sie beim letzten Bremsen kommt? | Dann ist die Fahrt trotzdem zu Ende. Gemerkt hat sich LinuxCNC „liest noch“, auch über einen Wechsel der Betriebsart hinweg. Ein „Weiter“ in Auto liest dann das Programm, ohne dass es jemand gestartet hat |
| Wirkt der Regler für den Eilgang auf die Achse, die LinuxCNC sich nur vorstellt? | Ja. Auf 10 % kam sie nach 29 s zurück, auf null nie. `M50 P0` nimmt ihn weg, auch im Eilgang |

## Entscheidung

### Die Z-Sperre

Im Probelauf steht Z ganz oben und bleibt dort. Ein Baustein im HAL hält den Sollwert zum Antrieb fest und meldet
LinuxCNC als Istwert zurück, was es selbst verlangt hat. LinuxCNC rechnet das ganze Programm, X und Y fahren wirklich.

SAFETY: Was die Sperre beendet, steht im Echtzeitteil und nicht im Service. Drei Dinge müssen zugleich gelten:

1. Der Maschinenprozess verlangt sie nicht mehr.
2. Die Lage, an die LinuxCNC glaubt, ist wieder die wirkliche, auf 0,002 mm. Sonst spränge die Achse dorthin, wo das
   Programm zuletzt war.
3. Der Spindelbefehl ist aus. Sonst liefe sie in diesem Augenblick an.

Fällt der Maschinenprozess aus, bleibt Z also gesperrt, bis LinuxCNC beendet ist.

SAFETY: Solange die Sperre hält, bekommt die Spindel keine Freigabe, und Kühlmittel fließt nicht: Gefräst wird nichts,
und wer zusieht, steht dicht davor. Der Vorschub wartet so lange nicht auf die Spindel.

Ist die Maschine aus, sieht LinuxCNC die wirkliche Lage und übernimmt sie. So endet die Sperre auch nach einem Not-Aus
mitten im Lauf von selbst, und beim nächsten Einschalten springt nichts.

Der Baustein ist für Simulator und Karte derselbe (`core/machine/z_lock.py`).

### Der Ablauf

Der Maschinenprozess führt ihn, und zwar innerhalb von `program.start`:

1. Nullpunkt, Längen und Programm vergleichen wie bei jedem Start.
2. Z ganz nach oben fahren, warten, bis es steht, und nachsehen, ob es oben ist.
3. Sperren, und nachsehen, ob die Sperre hält.
4. Das unveränderte Programm starten. Pause, Einzelsatz, Regler und „Stopp“ wirken wie immer.
5. Am Ende, nach „Stopp“ und nach einem Fehler: Spindel und Pumpe für LinuxCNC ausschalten und den Lauf beenden. Jetzt
   stehen alle Achsen, und ein „Stopp“ ist damit bestätigt.
6. Die gedachte Achse nach oben holen, die Sperre freigeben, und nachsehen, ob sie weg ist. Erst dann ist die Maschine
   „Bereit“.

SAFETY: Schritt 6 dauert Sekunden, und es fährt nichts. Wer „Stopp“ gedrückt hat, darf nicht so lange auf die Antwort
warten: Der Bildschirm schickte ihn zum Not-Aus, obwohl alles stand. Der Regler für den Eilgang zählt dabei nicht.

SAFETY: „Pause“ hält auch den Weg zum Programm an, in jeder Laufart und ab dem ersten Augenblick. Das Programm beginnt
erst nach „Fortsetzen“. Solange jemand pausiert, gibt der Maschinenprozess LinuxCNC keine neue Zeile, und er wechselt
auch nicht in die Betriebsart, in der das Programm läuft. Sonst begänne LinuxCNC es mit „Fortsetzen“ von selbst, und im
Einzelsatz hielte es nicht vor der ersten Zeile.

SAFETY: Löst sich die Sperre nicht, schaltet er die Maschine aus. Einschalten lässt sie sich erst wieder ohne Sperre.
Solange sie hält, nimmt er kein Kommando an, das etwas bewegt: LinuxCNC weiß dann nicht, wo Z steht.

SAFETY: Er vergleicht in jedem Takt, ob Z wirklich dort bleibt, wo es gesperrt wurde. Bewegt es sich um mehr als
0,05 mm, etwa wegen eigener HAL-Zeilen, schaltet er die Maschine aus.

### Werkzeuge wechselt niemand

LinuxCNC verlangt im Probelauf jedes Werkzeug des Programms. Der Maschinenprozess bestätigt das selbst und sagt es als
Meldung. Der Bediener muss nichts tun, und in der Spindel bleibt, was steckt.

SAFETY: Danach rechnet LinuxCNC mit einem Werkzeug, das nicht steckt, und das nächste Programm verlangte es nicht mehr.
Es führe mit der Länge des einen und dem Fräser des anderen. Deshalb gehört das wirkliche Werkzeug zum Abgleich nach
jedem Lauf (ADR-0025): Bevor das nicht gelungen ist, nimmt LinuxCNC keine Zeile und kein Programm an. Status und Notizen
nennen die ganze Zeit das wirkliche, auch wenn die Maschine dabei ausgeht. Die Länge von vorher gilt genau einmal
wieder, am Ende des Laufs. Was jemand danach misst, zählt.

Ohne Eintrag in der Tabelle nimmt LinuxCNC das wirkliche nicht zurück. Ein Probelauf ist dann gesperrt. Verschwindet der
Eintrag erst danach, gilt die Spindel als leer: LinuxCNC verlangt dann jedes Werkzeug, und jemand sagt, was steckt.

Den Bediener wirklich wechseln zu lassen, wäre einfacher gewesen. Aber im Probelauf tippt jeder auf „ist eingesetzt“,
ohne etwas einzusetzen, und dann stimmt es danach auch nicht.

### Was die Startprüfung sagt

Sie rechnet den Probelauf von dort, wo er beginnt: X und Y wie jetzt, Z ganz oben. `program.check` bekommt dafür die
Laufart, und starten lässt sich nur mit derselben.

- Alles, was sperrt, sperrt auch den Probelauf: Achse über ihrem Ende, fehlendes Werkzeug, unzulässiger Code. LinuxCNC
  bräche dort ebenso ab.
- Fragen zu Werkzeuglänge, Spindel und Höhe entfallen. Sie kommen beim echten Start.
- Zusätzlich gesperrt ist ein Programm, das seine Höhe ab der Stelle zählt, an der das Werkzeug beim Start steht (`G91`,
  `G92 Z0` oder `G10 L20 Z0` am Anfang). Im Probelauf steht es ganz oben, und der Nullpunkt läge danach dort.
- Ebenso eines, dessen Achse im Takt der Spindel fährt (`G33`, `G33.1`, `G76`, `G95`). Sie steht, und die Achse wartete
  ohne Ende.
- SAFETY: Ebenso eines, das antastet. Der Taster berührt nichts, und `G38.3` endet trotzdem ohne Fehler. Ein Nullpunkt,
  den das Programm daraus macht, läge irgendwo und bliebe danach stehen.
- SAFETY: Steckt der Taster oder kann er stecken, gibt es keinen Probelauf. Beim echten Start käme er mit dem ersten `M6`
  heraus. Hier wechselt niemand, und X und Y führen ihn so schnell wie sonst an jedem Spannmittel vorbei.
- SAFETY: Reicht das Werkzeug in der Spindel selbst ganz oben noch in ein Teil, das der Service kennt, und führt das
  Programm darüber, fragt er danach. Höher geht es nicht, und gewechselt wird im Probelauf nicht.

Der Service merkt sich aus einem Probelauf nichts: kein Teil auf dem Tisch, keine bestätigte Höhe, kein bestätigter
Nullpunkt. SAFETY: Gesehen hat der Bediener nur X und Y.

### Was man sieht

„Probelauf“ kommt direkt vom Signal der Sperre (`z_lock` im Status). Neben dem Programm steht es, solange Z gesperrt ist,
und keinen Augenblick länger oder kürzer. Oben links steht es ebenso lange, nur in der Pause steht dort „Pause“ und
darunter „Z gesperrt“. Die Istwerte nennen in Z die programmierte Höhe und darunter die wirkliche.
`program.mode` sagt, was das für ein Lauf ist oder war. Ein zu Ende gelaufener Probelauf heißt deshalb nicht „Fertig“.

### „Sicher anfahren“

Das ist die dritte Laufart, `safe_approach`. Der Startdialog bietet sie an, sobald feststeht, wo das Programm zum ersten
Mal schneidet. Dann fährt zuerst Z ganz nach oben, danach fahren X und Y über diese Stelle, und erst dort beginnt das
Programm. Es ist nichts anderes, als der Bediener von Hand täte, und die Prüfung rechnet von dort.

SAFETY: Ein Programm, das dort beginnt, wo das Werkzeug steht, fräste danach an einer anderen Stelle. Deshalb rechnet der
Service es von beiden Anfängen aus. Liegt ein Schnitt nicht beide Male an derselben Stelle und gleich tief, oder nullt
das Programm selbst dort, wo es beginnt, lehnt er die Laufart ab. Der erste Schnitt allein genügt nicht: `#1=#5420` und
`G28.1` merken sich die Stelle vom Start, und ein späterer liegt dort oder beginnt dort. Auch eine Suche mit `G38` gehört
dazu, selbst vor dem ersten Schnitt: Liegt die Antastplatte unter dem Werkzeug, tastete es danach daneben. Verglichen
werden alle Fahrten im Vorschub ab dem ersten Schnitt und alle Suchfahrten, zusammengefasst in wenigen Summen
(`core/preview/cuts.py`). Wo eine beginnt, zählt nur, wenn sie zur Seite führt. Gerade hinab ist gleich, von wie hoch.

SAFETY: Mit dem Taster in der Spindel gibt es auch „Sicher anfahren“ nicht. Das Programm verlangt den Fräser erst danach.

SAFETY: Ganz oben ist nicht überall Platz. Führt der Weg zum ersten Schnitt über ein Teil, das der Service kennt, und
reicht das Werkzeug selbst dort noch hinein, fragt der Dialog danach. Ein normaler Start rät dann auch nicht zu „Sicher
anfahren“, sondern außen herum. Dasselbe gilt für Fahrten, die das Programm selbst ganz oben macht.

Auch das eigene Teil zählt dazu: Ein Programm fräst das hohe mit einem kurzen Fräser und fährt dann mit einem langen
darüber. Oder das Werkzeug, das beim Start steckt, ist länger als alle, die das Programm danach verlangt. Wie hoch das
Teil ist, sagt sein Nullpunkt. Nur wo der Nullpunkt höher liegt, als eine Spitze dort je hinaufkommt, sagt er nichts: Z
ist dann noch nie genullt, und er liegt an der Spindelnase. So beginnt jeder im Simulator, und dort fragte der Dialog
sonst nach einem Teil, das bis zur Spindel reicht.

Die Fragen nach anderen Teilen auf dem Tisch verschwinden damit nicht alle. Es entfallen die zum Weg bis zum ersten
Schnitt. Was das Programm später zu tief überfährt, fragt die Prüfung weiter.

### Kein Statusfeld für gesperrte Funktionen mehr

Der Probelauf war die letzte gesperrte Funktion. `unavailable_functions` ist damit entfernt.

## Verworfen

- **Nullpunkt oder Achse anheben.** Siehe oben. Der Schutz wäre von der Tiefe des Programms abhängig.
- **Z-Befehle aus dem Programm streichen.** Dann liefe ein anderes Programm als das geprüfte, und wer `G0 X10 Z-5` in
  zwei Wege zerlegt, fährt eine andere Bahn.
- **Nullpunkte nach dem Probelauf zurückstellen.** Setzt ein Programm selbst welche, gelten sie danach, wie nach einem
  echten Lauf. Sie stehen im Verlauf und lassen sich dort zurücknehmen (ADR-0030).
- **Probelauf und „Sicher anfahren“ zugleich.** Im Probelauf ist Z ohnehin ganz oben.

## Grenzen

- Wie tief ein Programm fährt, zeigt nur die Vorschau.
- X und Y fahren wirklich. Was bis zur Spitze in der obersten Stellung reicht, wird getroffen. Nach Teilen, an denen
  ein Programm gefräst oder jemand genullt hat, fragt der Dialog vorher. Spannmittel kennt er nicht. Ob ein längeres
  Werkzeug über sie hinweg passt, zeigt der Probelauf nur mit diesem Werkzeug in der Spindel.
- Fährt ein Programm am Ende im Vorschub dorthin zurück, wo das Werkzeug beim Start stand, ist „Sicher anfahren“
  gesperrt, obwohl jeder Schnitt gleich liegt. Im Eilgang stört es nicht.
- Ganz oben ist es am sichersten, aber nicht überall sicher. Beide Laufarten ziehen das Werkzeug zuerst gerade nach oben
  heraus. Steckt ein T-Nutenfräser in seiner Nut, muss ihn vorher jemand von Hand herausfahren.

## Konsequenzen

- Die Freigabekette hat eine Bedingung mehr für die Spindel, und der Vorschub einen Grund weniger zu warten.
- Im Simulator berührt das gedachte Teil die wirkliche Spitze, nicht die gedachte.
- An einer echten Maschine ist noch nichts davon geprüft. Was dort zu prüfen ist, steht in der
  [Checkliste](../service/hardware-inbetriebnahme.md).
