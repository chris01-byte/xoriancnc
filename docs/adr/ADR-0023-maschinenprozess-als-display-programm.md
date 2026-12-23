# ADR-0023: Maschinenprozess als DISPLAY-Programm von LinuxCNC

**Status:** angenommen

**Datum:** 2026-12-23

**Verhältnis:** ergänzt ADR-0001, löst ADR-0009 ab, ändert ADR-0017 und ADR-0018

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
  spät an, etwa nach einem Hänger, wird es abgelehnt statt ausgeführt. Nur das
  Ausschalten verfällt nie.
- **Schweigen.** Hört der Service 0,5 s nichts, gilt die Steuerung als ausgefallen,
  und er beendet sie. So lange schweigt nur ein Maschinenprozess ohne Takt, die
  Freigabekette hat dann schon ausgelöst. Zurück kehrt er nicht: Niemand wüsste, was
  inzwischen lief, etwa ein Jog ohne Totmann.
- **LinuxCNC muss mitarbeiten.** Zwei Fälle bemerkt sonst niemand, weil alle Prozesse
  noch leben. In beiden endet die Steuerung.
  - LinuxCNC meldet 0,5 s nach dem Öffnen der Not-Aus-Kette noch „ein". Dann hängt
    sein Teil für Ein- und Ausgänge, das Programm liefe weiter, und nach dem
    Entriegeln führe die Maschine los. Gewöhnlich reagiert es nach 0,06 s: Der
    Generator lässt es die Kette alle 10 statt der üblichen 100 ms abfragen.
  - Der Echtzeitteil gibt 0,3 s lang kein Lebenszeichen zurück. Dann steht er, und
    seine Ausgänge bleiben, wie sie sind.
- **Ende des Service.** Schließt sich die Verbindung, bricht der Maschinenprozess
  die Bewegung ab, wartet auf Stillstand, schaltet aus und endet, spätestens nach 3 s.
  Dafür muss er den Service überleben. systemd beendet deshalb nur den Service selbst
  (`KillMode=process`). Stirbt der Echtzeitteil mit, enden die Achsen ohne Rampe, und
  seine Ausgänge bleiben stehen, wie sie waren.
- **Nie neben einem fremden LinuxCNC.** Das Startskript beendet jedes laufende
  LinuxCNC. Fährt gerade eines ohne XorianCNC, startet der Service seine Steuerung
  deshalb nicht und nennt den Grund.
- **Nach einem Ausfall** nennt der Service die Ursache. Von allein startet nichts
  neu, der Bediener löst `control.restart` aus.
- **Starten, Neustarten und Profilwechsel** laufen im Hintergrund. Der Service
  antwortet währenddessen auf jede Anfrage.
- **Ausschalten gewinnt immer.** Es bricht jede Bewegung ab, lässt den Achsen
  höchstens 0,5 s zum Bremsen und schaltet dann aus. Es ersetzt ein laufendes
  Einschalten und gilt erst als erledigt, wenn LinuxCNC aus ist.
  Ignoriert LinuxCNC den Befehl, nimmt die Freigabekette den Achsen die Freigabe. Der
  Service fragt davor nicht einmal den Zustand ab: Ist der unlesbar, muss Anhalten
  erst recht gehen (B-13).

Übergang: Bis LP-3 sendet der Service die übrigen Kommandos noch selbst an
LinuxCNC. Ein- und Ausschalten laufen schon über den Maschinenprozess: Einschalten
schaltet die Freigabekette scharf, und auf getrennten Wegen überholte das eine das
andere.

## Konsequenzen

- Der Service antwortet auch ohne LinuxCNC. Er zeigt dann, warum es fehlt, und
  Health liefert `503`.
- `halui` entfällt, es gab keine Auskunft über den Zustand.
- Es entstehen keine neuen Laufzeitabhängigkeiten.
- Bis LP-3 kann ein Kommando, das genau im Augenblick eines Ausfalls eintrifft, den
  Service bis zu 5 s aufhalten: So lange wartet das Python-Modul von LinuxCNC auf
  eine Quittung und gibt dabei den Interpreter nicht frei. Die Achsen stehen
  trotzdem, denn die Freigabekette hängt nicht am Service. Als angenommen gilt ein
  solches Kommando nicht.

## Verworfen

- **Überwachung nur im Service:** Hängt der Service, fehlt die Überwachung.
- **`debug` als Ruf:** Während `M6` wartet, reicht LinuxCNC es an den Werkzeugteil
  weiter und blockiert.
- **Selbsttätiger Neustart:** Er verdeckt die Ursache, und die Achsen haben danach
  keine Referenz mehr.
