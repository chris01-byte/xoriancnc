# ADR-0023: Maschinenprozess als DISPLAY-Programm von LinuxCNC

**Status:** angenommen

**Datum:** 2026-12-23

**Verhältnis:** ergänzt ADR-0001, löst ADR-0009 ab, ändert ADR-0017 und ADR-0018, geändert durch
ADR-0029 (wie lange die Steuerung schweigen darf)

## Kontext

Der Service startete LinuxCNC und riet, wann es bereit ist. Dieses Raten
scheiterte bei jedem Start (B-23, B-24). Fiel LinuxCNC später aus, merkte es
niemand: Die Oberfläche zeigte eine stehende Maschine, während die Achse fuhr
(B-09). Außerdem lief alles in einem Prozess. Hing dort irgendetwas, hing auch
jede Schutzfunktion.

Das Startskript von LinuxCNC startet als Letztes das Programm aus
`[DISPLAY]DISPLAY` und räumt alles auf, sobald es endet.

## Entscheidung

**Ein eigener Prozess wird dieses DISPLAY-Programm.** Er liegt in
`service/src/core/machine/` und heißt Maschinenprozess. Er startet damit erst,
wenn alles andere steht, gehört immer zur richtigen Instanz, und endet er, endet
LinuxCNC.

- **Takt.** Alle 20 ms: Kommandos annehmen, Prozesse prüfen, `milltask` rufen,
  Status lesen, laufenden Ablauf einen Schritt weiterführen, melden. Zuletzt gibt
  er das Lebenszeichen (ADR-0024), also nur nach einem vollständig gelungenen Takt.
  Er wartet nie auf eine Bewegung und erledigt keine Netzwerk- oder Dateiarbeit.
- **Verbindung.** Unix-Socket vom Typ `SOCK_SEQPACKET` in einem Ordner, den nur der
  Dienstbenutzer lesen darf. Ein Paket ist genau eine JSON-Nachricht, halbe
  Nachrichten gibt es nicht. Vertrag: `docs/api/machine-process.schema.json`.
- **Bereit** ist die Steuerung, wenn alle vier LinuxCNC-Prozesse mit der eigenen
  INI laufen, der Status zu dieser INI gehört, `milltask` einen Ruf quittiert hat
  und die Freigabekette ihren Selbsttest bestanden hat. Frist: 20 s. Der Name der
  INI ist bei jedem Start neu, liegengebliebener Speicher kann deshalb nicht
  verwechselt werden.
- **Überwachung.** Das Ende eines Prozesses meldet ein `pidfd` im nächsten Takt.
  Hängt `milltask`, bleibt die Quittung auf den Ruf alle 0,2 s aus, und mit ihr das
  Lebenszeichen. Als Ruf dient `set_optional_stop` mit unverändertem Wert.
- **Kommandos verfallen.** Jedes trägt seine Sendezeit. Kommt es mehr als 0,5 s zu
  spät an, etwa nach einem Hänger, wird es abgelehnt statt ausgeführt. Nur was
  anhält, verfällt nie.
- **Schweigen.** Hört der Service nichts mehr, gilt die Steuerung als ausgefallen, und er
  beendet sie: 0,2 s, nachdem die Freigabekette abgeschaltet hat (ADR-0029), im Simulator nach
  0,7 s. Früher nähme er bremsenden Achsen den Echtzeitteil weg. Zurück kehrt ein
  Maschinenprozess ohne Takt nicht: Niemand wüsste, was inzwischen lief, etwa ein Jog ohne
  Totmann.
- **LinuxCNC muss mitarbeiten.** Zwei Fälle bemerkt sonst niemand, weil alle Prozesse
  noch leben. In beiden endet die Steuerung.
  - LinuxCNC meldet 0,5 s nach dem Öffnen der Not-Aus-Kette noch „ein". Dann hängt
    sein Teil für Ein- und Ausgänge, das Programm liefe weiter, und nach dem
    Entriegeln führe die Maschine los. Gewöhnlich reagiert es nach 0,06 s: Der
    Generator lässt es die Kette alle 10 statt der üblichen 100 ms abfragen.
  - Der Echtzeitteil gibt 0,3 s lang kein Lebenszeichen zurück. Dann steht er, und
    seine Ausgänge bleiben, wie sie sind.
- **Ende des Service.** Schließt sich die Verbindung, bricht der Maschinenprozess
  die Bewegung ab, wartet auf Stillstand, schaltet aus und endet, spätestens 3 s, nachdem
  die Maschine zuletzt langsamer geworden ist.
  Dafür muss er den Service überleben. systemd beendet deshalb nur den Service selbst
  (`KillMode=process`). Stirbt der Echtzeitteil mit, enden die Achsen ohne Rampe, und
  seine Ausgänge bleiben stehen, wie sie waren.
- **Hängt der Service** (seit 26.12.2026), läuft ein Programm weiter, und „Stopp" kommt
  nirgends mehr an. Im Versuch fuhr eine Achse 45 s lang. Aus seiner Ereignisschleife gibt er
  systemd deshalb alle 2,5 s ein Lebenszeichen. Bleibt es 10 s aus, beendet systemd ihn, und
  der Maschinenprozess hält an wie nach jedem anderen Ende. Danach startet der Service neu.
  Kürzer darf die Frist nicht sein: Ein Rechner, der nur stockt, bräche sonst Programme ab.
  Der schnelle Weg bleibt der Not-Aus.
- **Nie neben einem fremden LinuxCNC.** Das Startskript beendet jedes laufende
  LinuxCNC. Fährt gerade eines ohne XorianCNC, startet der Service seine Steuerung
  deshalb nicht und nennt den Grund.
- **Nach einem Ausfall** nennt der Service die Ursache. Von allein startet nichts
  neu, der Bediener löst `control.restart` aus.
- **Starten, Neustarten und Profilwechsel** laufen im Hintergrund. Der Service
  antwortet währenddessen auf jede Anfrage.
- **Ausschalten gewinnt immer.** Es bricht jede Bewegung ab, lässt den Achsen
  ihre Bremszeit und schaltet dann aus, auch wenn sie nicht stehen. Es ersetzt ein
  laufendes Einschalten und gilt erst als erledigt, wenn LinuxCNC aus ist.
  Ignoriert LinuxCNC den Befehl, nimmt die Freigabekette den Achsen die Freigabe. Der
  Service fragt davor nicht einmal den Zustand ab: Ist der unlesbar, muss Anhalten
  erst recht gehen (B-13).

Mit [ADR-0025](ADR-0025-zustandsmodell-und-kommandos-im-maschinenprozess.md) laufen
alle Kommandos über den Maschinenprozess.

## Konsequenzen

- Der Service antwortet auch ohne LinuxCNC. Er zeigt dann, warum es fehlt, und
  Health liefert `503`.
- `halui` entfällt, es gab keine Auskunft über den Zustand.
- Es entstehen keine neuen Laufzeitabhängigkeiten.

## Verworfen

- **Überwachung nur im Service:** Hängt der Service, fehlt die Überwachung.
- **`debug` als Ruf:** Während `M6` wartet, reicht LinuxCNC es an den Werkzeugteil
  weiter und blockiert.
- **Einen hängenden Service im Maschinenprozess erkennen:** Er hielte schneller an, aber auch
  bei jedem Stocken, und der Bildschirm käme davon nicht zurück.
- **Selbsttätiger Neustart:** Er verdeckt die Ursache, und die Achsen haben danach
  keine Referenz mehr.
