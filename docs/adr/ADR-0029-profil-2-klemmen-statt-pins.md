# ADR-0029: Profil 2 nennt Klemmen, Kontakte und Zeiten

- Status: angenommen
- Datum: 2026-12-29
- Beziehungen: ändert ADR-0003 (Profilformat), ADR-0007 (Assistent) und ADR-0015 (Mesa-Profile);
  ergänzt ADR-0024 (Freigabekette). Quellen und Versuche: `docs/loesungskonzept/`, Abschnitt 5 K, P13

## Kontext

Mit dem bisherigen Profil lief keine Mesa-Karte. Es nannte GPIO-Nummern der Karte, der Treiber legt für ihre
Schraubklemmen aber ganz andere Namen an, und die erzeugte Datei ließ sich nicht laden (B-26). Es fehlten die
Pulszeiten der Antriebe, jede Überwachung der Karte und der Antriebe (B-21), und niemand erfuhr, ob ein
abgerissener Draht auffällt (B-46).

Die Software soll frei verfügbar sein und nicht zu einer bestimmten Maschine gehören (Betreiber,
29.12.2026). Welche Karte, welche Schalter und welche Spindelansteuerung jemand hat, ist deshalb eine
Einstellung und keine Entscheidung im Code.

## Entscheidung

**Das Profil beschreibt, was an welcher Klemme hängt.** Ein Eingang heißt so, wie er auf der Karte steht, dazu
die Art des Kontakts:

```toml
[axes.x.switches]
min = { input = 1, contact = "normally_closed" }
```

Den HAL-Namen dazu kennt nur `core/mesa_cards.py`, eine Tabelle mit einer Zeile je Karte. Wie viele Klemmen
und Schrittkanäle es gibt, steht in `config/cards.py`, denn das braucht schon die Prüfung.

**Drei Karten zum Anfang:** 7i76E (auch 7i76EU), 7i95 (auch 7i95T) und 7i96S. Für sie sind alle Namen im
Handbuch oder im Einrichtungsprogramm von LinuxCNC 2.9.4 belegt, und der echte Treiber lädt die erzeugte Datei
unverändert. Nachgebildet ist dabei nur die Karte am anderen Ende des Netzwerkkabels (`tests/hal/card_server.c`).
Eine weitere Karte ist eine weitere Zeile und ein Lauf dieser Tests. An einer echten Karte ist nichts davon geprüft.

**Ohne eine Angabe erfindet der Generator nichts.** Pulszeiten, Richtungsvorlauf und Hochlaufzeit der Spindel
sind Pflicht, denn sie stehen im Datenblatt. Was der Antrieb damit nicht schafft, lehnt die Prüfung ab und
rechnet es vor.

**Jeder Schutz wird immer mit erzeugt:** Watchdog der Karte, verlorene Pakete, Störung jedes Antriebs und der
Spindel, Endschalter auch während der Referenzfahrt, der Vorschub wartet auf die Drehzahl. Karte und Antriebe
sind zusätzliche Glieder der Freigabekette. Fällt eines aus, gibt sie keine Achse mehr frei.

An der 7i76E gehört noch etwas dazu: Ihre Klemmen hängen an einer eigenen seriellen Leitung mit eigenen 24 V. Fallen
die aus, gibt der Treiber die Leitung nach 23 Takten auf, und alle Eingänge bleiben stehen, wie sie waren: Not-Aus
frei, Endschalter frei. Die Karte selbst arbeitet weiter und meldet nichts. Die Freigabekette achtet deshalb auch auf
den Zustand dieser Leitung (`sserial.port-0.port_state`).

**Drei Stufen der Prüfung:**

| | Beispiel | Folge |
|---|---|---|
| Fehler | Not-Aus-Rückmeldung als Schließer, Eingang 40 an einer Karte mit 32, eine Karte im Internet, 0,003 Schritte je mm | das Profil lässt sich nicht aktivieren |
| Warnung | Endschalter als Schließer, kein Endschalter, mehrere an einem Eingang, Referenz von Hand | jede einzeln bestätigen, danach steht sie dauerhaft in der Diagnose |
| ohne Hinweis | alles Übrige | – |

**Ein Eingang darf mehrere Schalter tragen,** wenn sie dasselbe bedeuten: mehrere Endschalter in Reihe, mehrere
Störungsmeldungen, der Referenzschalter zusammen mit dem Endschalter, an dem die Achse ihn sucht. Das ist
immer eine Warnung, denn es kann auch ein Tippfehler sein. Alles andere doppelt Belegte ist ein Fehler.

**Endschalter gelten auch in der Referenzfahrt** (`HOME_IGNORE_LIMITS = NO`, B-08). Ist der Endschalter
zugleich der Referenzschalter, blendet der Echtzeitteil nur ihn aus, und nur solange genau diese Achse
unter Strom referenziert.

**Die Bremszeit der Freigabekette kommt aus dem Profil.** Bisher blieben jeder Maschine 0,15 s, eine schwere
fuhr dann noch (B-94). Jetzt ist es die Zeit, in der die langsamste Achse aus voller Fahrt steht, höchstens
eine Sekunde.

**Strom bekommt die Spindel nur mit dreierlei:** Die Freigabekette gibt frei, LinuxCNC hat sie eingeschaltet, und es
gibt eine Drehzahl in einer Richtung, in die sie kann. Keines davon genügt allein. Eingeschaltet ist sie auch bei `S0`.
Und eine Drehzahl mit Richtung nennt LinuxCNC nach jedem Abbruch noch einmal, weil es das `M3` weiter hinten schon
gelesen hat. Eine frühere Fassung hörte nur darauf: Nach „Stopp“ lief die Spindel weiter, und stand sie gerade, lief sie
an. Der Ausgang für die Drehrichtung fällt mit ab. An einem Umrichter mit den Klemmen „vorwärts“ und „rückwärts“ liefe
sie sonst weiter, wenn die Kette abschaltet.

**Der Vorschub wartet auf die Spindel.** LinuxCNC fragt dafür nur einen einzigen Pin, und ohne Draht heißt der
„erreicht“. Deshalb steht er hier auf dreierlei:

1. **Gerechnet wird immer,** wie schnell die Spindel schon sein kann, mit Vorzeichen, denn beim Umkehren braucht sie
   doppelt so lange. Was sie nach dem Ausschalten tut, weiß niemand. Also laufen zwei Rechnungen: In der einen läuft
   sie aus, in der anderen beginnt sie wieder bei null, wie ein Umrichter oder ein Schrittausgang. Die langsamere zählt.
2. **Meldet der Umrichter seine Drehzahl, zählt das zusätzlich.** Allein genügt es nicht: Nach einem neuen Wert meldet er
   noch einen Augenblick lang den alten als erreicht, und mehr will LinuxCNC nicht wissen.
3. **Soll sie laufen und hat keine Freigabe, steht der Vorschub,** etwa bei `S0`.

**Ist sie ausgeschaltet, wartet nichts.** LinuxCNC fragt auch dann, nach jedem `S`, und mit einem `S` endet jeder Lauf. Ein
Umrichter im Stand meldet nichts, und die nächste getippte Fahrt stand ohne Ende (B-209). Oder sie fuhr erst Sekunden
später los, wenn niemand mehr damit rechnete (B-240). Im Simulator ist es genauso verdrahtet, denn dort wird geübt.

**An einem Relais gibt es nur eine Drehzahl.** Bei `output = "on_off"` ist das `rpm_max`, gleich welches `S` im Programm
steht. Der Hochlauf dauert also immer gleich lang. Sie gilt auch nach jedem Lauf weiter, bei jeder anderen Spindel gilt
danach keine (B-225, B-238).

**An der 7i76E schaltet `spinena` immer mit.** Ohne diese Klemme gibt die Karte keine Spannung für die Drehzahl aus,
auch wenn das Profil die Spindel an einer anderen einschaltet.

**Was die Spindel laut Profil nicht kann, startet nicht:** `M4` ohne Ausgang für die Drehrichtung, und alles, was
eine Achse im Takt der Spindel führt (`G33`, `G33.1`, `G76`, `G95`), denn einen Drehgeber an der Spindel gibt es in
diesem Profil nicht. Ebenso, wer sie mit der Drehzahl 0 einschaltet. LinuxCNC nähme all das an und wartete dann ohne
Ende auf eine Spindel, die steht.

**Der Regler für die Drehzahl endet bei 50 %.** Bei 0 bliebe die Spindel mitten im Schnitt stehen, und der Vorschub liefe
weiter: LinuxCNC fragt nur vor dem ersten Schnitt nach ihr.

**Wie weit eine Achse hinter ihrem Referenzschalter noch fährt, rechnet die Prüfung vor.** Aus schneller Suche sind es
leicht einige Millimeter, und dahinter kommt vielleicht der Anschlag. Über 1 mm ist es eine Warnung mit dem Weg und der
Geschwindigkeit, bei der es weniger wäre. Wie viel Platz dort ist, weiß nur der Bediener.

**Freifahren vom Endschalter.** Solange einer ausgelöst ist, lässt sich die Maschine nicht einschalten. Ein eigenes
Kommando fährt die Achse langsam 5 mm von ihm weg. Lösen mehrere zugleich aus, hängen sie vielleicht an einem Eingang.
Dann weiß nur der Bediener, welche Achse wohin muss, und es ist 1 mm. Danach zählen wieder alle. Misslingt es, geht die
Maschine wieder aus, auch bei einem „Stopp“, bevor die Achse losfährt.

**Fällt die Karte aus, endet die Steuerung.** Die Achsen stehen dann schon. Aber der Treiber spricht nie wieder mit der
Karte, und ihre Eingänge zeigen für immer, was sie zuletzt meldeten. Also ist es ein Ausfall wie jeder andere: Die
Oberfläche nennt die Ursache, zeigt keine alten Werte mehr und bietet **„Steuerung neu starten“** an. Fiel sie mitten in
der Fahrt aus, gibt sie dabei noch einzelne Schritte mit der alten Geschwindigkeit aus: Der Treiber schließt ihre
Ausgänge wieder an, bevor er die Geschwindigkeit auf null setzt. An der nachgebildeten Karte waren es 0,5 bis 1,5 µm. Ein
Antrieb mit verdrahteter Freigabe merkt davon nichts.

**Eine Achse ohne Referenzschalter referenziert nur der Maschinenprozess,** nach allen anderen. In LinuxCNC hat sie keine
Nummer in der Referenzfahrt, denn dort käme sie auch nach einem Stopp noch an die Reihe. Vorher verfällt die alte
Referenz jeder Achse, die an der Reihe ist. Sonst gälte sie als die neue: Sobald alle eine haben, wechselt LinuxCNC die
Betriebsart und lehnt weitere ab.

**Die Freigabekette beweist sich, sobald es geht.** Beim Einschalten des Rechners ist der Not-Aus meist noch gedrückt,
und die Antriebe melden ohne Strom eine Störung. Dann prüft die Steuerung beim Start nur, dass die Kette nicht freigibt,
und holt den Rest vor dem ersten Einschalten nach. Fällt währenddessen ein Antrieb aus, zählt der Beweis nicht: Dann
nahm vielleicht er die Freigabe weg und nicht das fehlende Lebenszeichen.

**Alte Profile.** Eines für den Simulator liest der Service weiter und setzt es beim Laden um. Eines für eine
Karte lehnt er ab und nennt den Grund: Gelaufen ist noch keines, und was fehlt, steht nur in den Datenblättern.

## Was es noch nicht gibt

- **Zwei Motoren an einer Achse,** wie bei vielen Portalfräsen, und eine vierte Achse. Beides ändert mehr als
  das Profil, denn bisher ist jedes Gelenk genau eine Achse. Die zwei Motoren kommen mit LP-17.
- **Glasmaßstäbe,** die messen, wo eine Achse wirklich steht. Sie kommen mit LP-18.
- **Servos mit Drehgeber an der Karte.** Der bisherige Weg passte zu keiner dieser Karten. Er entfällt, bis es
  eine Karte in der Tabelle gibt, die ihn hat. Servos mit Takt und Richtung gehen.
- **„Parken und ausschalten“.** Es hängt daran, ob Z gegen Absinken gesichert ist (E7), und ein langes Werkzeug
  träfe zuerst auf. Bis dahin sagt die Warnung zur Freigabe des Z-Antriebs, was beim Ausschalten geschieht.

## Verworfen

- **Alle Karten, die der Treiber kennt.** Für die übrigen sind Klemmen und Namen hier nicht belegt. Eine falsch
  benannte Klemme fällt vielleicht erst auf, wenn der Endschalter nicht hält.
- **Warnungen nur anzeigen.** Ein doppelt vergebener Eingang sieht aus wie Absicht. Wer ihn einmal bestätigt hat,
  hat ihn gelesen.
- **`invert = true` statt der Kontaktart.** Es sagt nicht, ob ein abgerissener Draht auffällt.
