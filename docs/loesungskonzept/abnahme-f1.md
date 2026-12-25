# Abnahme F1: am Simulator sicher bedienbar

Stand 25.12.2026, nach LP-6.

**F1 steht noch auf „nein".** Was Abschnitt 8 des [Lösungskonzepts](loesungskonzept.md) an Arbeit
und Prüfung verlangt, ist getan. Es fehlt noch zweierlei:

1. der Durchgang des Betreibers, alle Punkte unten abgehakt
2. ein grüner Lauf der CI am selben Stand, sobald GitHub sie wieder startet

F1 erlaubt, die Steuerung am Simulator zu benutzen. Eine Karte, Motoren oder ein Werkzeug gehören
nicht dazu, das ist F2 und F3.

## Was schon belegt ist

| Voraussetzung | Beleg |
|---|---|
| LP-1 bis LP-6 umgesetzt | [Abschnitt 7.1](loesungskonzept.md#71-reihenfolge) |
| Alle Integrationstests grün | 356 Tests am echten LinuxCNC 2.9.4. In der CI zuletzt am Stand `fac6e0d`, danach in der Arbeitsumgebung, weil GitHub die CI wegen der Abrechnung nicht mehr startete |
| Unabhängige Nachprüfung | nach jedem Paket zwei Prüfer, für LP-6 in mehreren Runden und mit einem ganzen Durchgang im Browser, bis nichts Gefährliches mehr offen war |

## Vorbereitung

1. Service starten, wie im [README](../../README.md#schnellstart-am-simulator) beschrieben, und
   <http://localhost:8400> öffnen.
2. Unter **Programm** diese beiden Dateien hochladen: `profiles/beispiele/nut.ngc` und
   `profiles/beispiele/drei-werkzeuge.ngc`.

## Durchgang

Bei jedem Punkt zählt: Die Anzeige sagt, was die Maschine tut, und nichts bewegt sich ungefragt.
Stimmt etwas nicht, den Punkt offen lassen und unter „Diagnose" das Protokoll speichern.

**Einschalten und verfahren** (Ansicht „Einrichten")

- [ ] „Maschine einschalten" drücken. Es steht „Ein" da, noch ist keine Achse referenziert.
- [ ] Vor der Referenzfahrt sind Programmstart und MDI gesperrt.
- [ ] „Alle Achsen referenzieren" drücken. Danach steht „Bereit" da und X, Y, Z sind referenziert.
- [ ] Einen Jog-Knopf halten: Die Achse fährt. Loslassen: Sie steht sofort.
- [ ] Einen Schritt von 1 mm fahren. Die Position ändert sich um genau 1 mm.
- [ ] X auf etwa 30 und Y auf etwa 30 fahren, dann die X-Achse nullen. „Relativ" zeigt X 0.

**Erstes Programm** (geladen wird unter „Programm", gestartet unter „Ausführen")

- [ ] `nut.ngc` laden und „Start" drücken. Der Startdialog nennt Fahrbereich, Nullpunkt und Dauer.
- [ ] „Programm starten" drücken. Zeile, Fortschritt und Bahn laufen mit bis „Fertig".
- [ ] Noch einmal starten. „Pause" hält an, „Fortsetzen" fährt weiter.
- [ ] Noch einmal starten und „Stopp" drücken. Alles steht, danach steht „Bereit" da.

**Zweites Programm mit Werkzeugwechseln**

- [ ] `drei-werkzeuge.ngc` laden und „Start" drücken. Der Start ist gesperrt, weil T1 bis T3 fehlen.
- [ ] Unter **Werkzeuge** T1, T2 und T3 mit den Längen 20, 30 und 40 mm anlegen und neu prüfen. Der
      Dialog nennt jetzt vier Werkzeugwechsel. Starten.
- [ ] Vor jedem Wechsel geht die Spindel aus und Z fährt nach oben. Erst dann erscheint der Dialog.
- [ ] Er sagt, ob die Spindel steht. Vor T3 läuft sie knapp 2 s nach, so lange warnt er davor.
- [ ] „T1 ist eingesetzt" nur antippen: Nichts geschieht. Auf einem Touchscreen mit zwei Fingern
      halten: Auch dann nicht. Eine Sekunde mit einem Finger halten: Es geht weiter.
- [ ] Beim zweiten Wechsel „Programm stoppen" drücken. Eine Warnung sagt, dass LinuxCNC weiter mit
      T1 rechnet. Der nächste Start fragt, ob T1 noch steckt.
- [ ] Bestätigen, starten und das Programm zu Ende fahren. Nach T1 fragt es kein zweites Mal, also
      wartet es noch dreimal: auf T2, auf T3 und auf die leere Spindel.
- [ ] Noch einmal starten, einen Wechsel bestätigen und sofort „Programm stoppen" drücken. Der Knopf
      bleibt noch 2 s stehen, auch wenn der Dialog schon weg ist. Alles steht.

**Stopp in jeder Lage.** Jedes Mal: Alles steht, danach „Bereit", und nichts fährt von selbst weiter.

- [ ] in einem gehaltenen Jog, mit der anderen Hand oder einem zweiten Gerät
- [ ] in der Referenzfahrt (danach ist die Achse nicht referenziert)
- [ ] in einer MDI-Zeile, etwa `G1 X200 F500`
- [ ] im Programm, in der Pause und im Einzelsatz
- [ ] während Z vor einem Wechsel nach oben fährt
- [ ] „Maschine ausschalten" im laufenden Programm: Danach ist eine neue Referenzfahrt nötig

**Wenn etwas ausfällt**

- [ ] Im Programm die Netzverbindung des Bediengeräts trennen oder die Seite schließen: Das Programm
      läuft weiter, und nach dem Wiederverbinden stimmt die Anzeige.
- [ ] Im gehaltenen Jog dasselbe: Die Achse steht nach spätestens einer halben Sekunde.
- [ ] Den Service im laufenden Programm mit `Strg+C` beenden: Beim nächsten Start ist die Maschine
      nicht eingeschaltet („Not-Aus") und nicht referenziert, die Nullpunkte sind noch da.

## Was dabei auffallen wird und bekannt ist

| Beobachtung | Kommt mit |
|---|---|
| „Stopp" steht nicht in jeder Ansicht im Bild, man muss rollen oder die Ansicht wechseln | LP-7 (B-17) |
| Die Referenzfahrt beginnt ohne Rückfrage | LP-7 (B-43) |
| Jede Webseite im selben Browser könnte Kommandos schicken. Am Simulator ohne Folgen | LP-8 (B-19) |
| Nach einem Neustart weiß LinuxCNC nicht, welches Werkzeug steckt | LP-10 |
| Antasten und Längenvermessung sind gesperrt | LP-11 |
| Der Probelauf ist gesperrt | LP-12 |

## Ergebnis

| | |
|---|---|
| Abgenommen am | |
| Fassung (Commit) | |
| Offene Punkte | |
