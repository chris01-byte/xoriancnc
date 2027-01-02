# ADR-0041: Einrichtbetrieb für die erste Bewegung

- Status: angenommen
- Datum: 2027-01-01
- Beziehungen: ergänzt ADR-0025 (Tätigkeit und Kommandos) und ADR-0035 (Anzeige), gehört zu ADR-0042 (Inbetriebnahme).
  Versuch: P10 im Lösungskonzept, Abschnitt 5 N

## Kontext

Ohne Referenz fährt keine Achse, außer in der Referenzfahrt selbst. Die allererste Bewegung einer neuen Maschine ist
damit eine lange Fahrt, von der niemand weiß, ob sie in die richtige Richtung geht (B-45). Gebraucht wird etwas
davor: ein kleiner Schritt, bei dem jemand danebensteht und zusieht.

Gemessen und nachgelesen an LinuxCNC 2.9.4:

| Frage | Antwort |
|---|---|
| Fährt ein Gelenk auch ohne Referenz? | Ja, im Gelenkbetrieb, um genau den verlangten Weg |
| Wirken die Endschalter dabei? | Ja. Löst einer aus, schaltet LinuxCNC die Maschine aus |
| Wirken die Verfahrgrenzen? | Nur bei einer referenzierten Achse. Führe der Schritt darüber hinaus, lässt LinuxCNC ihn weg und sagt nichts |
| Begrenzt LinuxCNC die Geschwindigkeit? | Nein, im Gelenkbetrieb gilt genau die verlangte. Auch die Regler für Vorschub und Eilgang wirken nicht |

## Entscheidung

**Eine eigene Tätigkeit, `setup`.** `setup.enter` schaltet den Einrichtbetrieb ein, `setup.step` fährt einen Schritt,
`setup.leave` beendet ihn. Die Anzeige oben links heißt so lange „Einrichtbetrieb“, auch während ein Schritt fährt.

**Ein Druck ist ein Schritt.** Er bewegt genau eine Achse um 0,01, 0,1 oder 1 mm mit 2 mm/s, oder langsamer, wenn sie
laut Profil nicht so schnell kann. Dauernd fahren lässt sich nichts. Solange ein Schritt fährt, lehnt die Steuerung den
nächsten ab und merkt ihn sich nicht.

**Sonst geht nichts.** Kein Jog, keine MDI-Zeile, kein Programm, keine Spindel. Ist sie eingeschaltet, beginnt er nicht.

**Er endet von selbst,** denn ein vergessener Einrichtbetrieb fährt ohne Referenz:

- nach fünf Minuten ohne Schritt,
- mit jeder Referenzfahrt, mit „Stopp“ und mit dem Ausschalten,
- wenn die Verbindung abreißt, von der er kam. Auch dann, wenn sie schon weg ist, bevor er angeht.

**Er gehört dem Gerät, das ihn eingeschaltet hat.** SAFETY: Nur von dort fahren Schritte, und auch eine Referenzfahrt
beginnt nur dort. Jemand an einem zweiten Bildschirm sieht nicht, dass gerade eine Hand an der Maschine ist. Stopp und
Ausschalten gehen von überall.

**Alles andere wirkt wie immer:** Endschalter, Not-Aus, Freigabekette und der Taster, der gegen etwas drückt. Waren die
Achsen vorher referenziert, bleiben sie es, denn LinuxCNC zählt weiter mit.

**An einer Karte erst nach den Nachweisen.** Bevor eine Achse zum ersten Mal fährt, hat der Service gesehen, dass
Not-Aus und Schalter wirken (ADR-0042).

## Verworfen

- **Jog ohne Referenz freigeben, nur langsam.** Ein gehaltener Knopf fährt beliebig weit. Der Schaden hängt am Weg, nicht
  nur an der Geschwindigkeit.
- **Ein Schritt nur, solange jemand den Knopf hält.** 1 mm ist nach einer halben Sekunde gefahren. Der Totmann käme nie
  zum Zug und täuschte einen Schutz vor.
- **Größere Schritte.** Für den Maßstab braucht es 10 mm, das sind zehnmal Drücken. Ein Schritt über 10 mm in die
  falsche Richtung trifft an einer kleinen Maschine den Anschlag.
