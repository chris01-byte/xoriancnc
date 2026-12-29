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
Handbuch oder im Einrichtungsprogramm von LinuxCNC 2.9.4 belegt. Eine weitere Karte ist eine weitere Zeile und
ein Lauf der Tests mit der nachgebildeten Karte. An einer echten Karte ist nichts davon geprüft.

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
| Fehler | Not-Aus-Rückmeldung als Schließer, Eingang 40 an einer Karte mit 32 | das Profil lässt sich nicht aktivieren |
| Warnung | Endschalter als Schließer, kein Endschalter, mehrere an einem Eingang, Referenz von Hand | jede einzeln bestätigen, danach steht sie dauerhaft in der Diagnose |
| ohne Hinweis | alles Übrige | – |

**Ein Eingang darf mehrere Schalter tragen,** wenn sie dasselbe bedeuten: mehrere Endschalter in Reihe, mehrere
Störungsmeldungen, der Referenzschalter zusammen mit dem Endschalter, an dem die Achse ihn sucht. Das ist
immer eine Warnung, denn es kann auch ein Tippfehler sein. Alles andere doppelt Belegte ist ein Fehler.

**Endschalter gelten auch in der Referenzfahrt** (`HOME_IGNORE_LIMITS = NO`, B-08). Ist der Endschalter
zugleich der Referenzschalter, blendet der Echtzeitteil nur ihn aus, und nur solange genau diese Achse
referenziert.

**Die Bremszeit der Freigabekette kommt aus dem Profil.** Bisher blieben jeder Maschine 0,15 s, eine schwere
fuhr dann noch (B-94). Jetzt ist es die Zeit, in der die langsamste Achse aus voller Fahrt steht, höchstens
eine Sekunde.

**Was die Spindel laut Profil nicht kann, startet nicht:** `M4` ohne Ausgang für die Drehrichtung, und alles, was
eine Achse im Takt der Spindel führt (`G33`, `G33.1`, `G76`, `G95`), denn einen Drehgeber an der Spindel gibt es in
diesem Profil nicht. LinuxCNC nähme beides an und wartete dann ohne Ende auf eine Spindel, die steht.

**Freifahren vom Endschalter.** Solange einer ausgelöst ist, lässt sich die Maschine nicht einschalten. Ein eigenes
Kommando fährt die Achse langsam 5 mm von ihm weg. Lösen mehrere zugleich aus, hängen sie vielleicht an einem Eingang.
Dann weiß nur der Bediener, welche Achse wohin muss, und es ist 1 mm. Danach zählen wieder alle. Misslingt es, geht die
Maschine wieder aus.

**Fällt die Karte aus, endet die Steuerung.** Die Achsen stehen dann schon. Aber der Treiber spricht nie wieder mit der
Karte, und ihre Eingänge zeigen für immer, was sie zuletzt meldeten. Also ist es ein Ausfall wie jeder andere: Die
Oberfläche nennt die Ursache, zeigt keine alten Werte mehr und bietet **„Steuerung neu starten“** an.

**Eine Achse ohne Referenzschalter referenziert nur der Maschinenprozess,** nach allen anderen. In LinuxCNC hat sie keine
Nummer in der Referenzfahrt, denn dort käme sie auch nach einem Stopp noch an die Reihe.

**Die Freigabekette beweist sich, sobald es geht.** Beim Einschalten des Rechners ist der Not-Aus meist noch gedrückt,
und die Antriebe melden ohne Strom eine Störung. Dann prüft die Steuerung beim Start nur, dass die Kette nicht freigibt,
und holt den Rest vor dem ersten Einschalten nach. Fällt währenddessen ein Antrieb aus, zählt der Beweis nicht: Dann
nahm vielleicht er die Freigabe weg und nicht das fehlende Lebenszeichen.

**Alte Profile.** Eines für den Simulator liest der Service weiter und setzt es beim Laden um. Eines für eine
Karte lehnt er ab und nennt den Grund: Gelaufen ist noch keines, und was fehlt, steht nur in den Datenblättern.

## Was es noch nicht gibt

- **Zwei Motoren an einer Achse,** wie bei vielen Portalfräsen, und eine vierte Achse. Beides ändert mehr als
  das Profil, denn bisher ist jedes Gelenk genau eine Achse.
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
