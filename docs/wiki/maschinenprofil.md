# Maschinenprofil

*[Zur Startseite des Wikis](README.md)*

Ein Maschinenprofil beschreibt eine Maschine: Verfahrwege, Geschwindigkeiten, Spindel, Schalter und Klemmen.
XorianCNC baut daraus die Einstellungen für LinuxCNC. Von Hand schreibt sie niemand mehr.

> [!WARNING]
> Mit einer echten Mesa-Karte lief noch nichts davon. Geprüft ist es mit dem echten LinuxCNC und seinem echten
> Kartentreiber, die Karte dahinter ist nachgebildet. Bis zur [Freigabestufe F2](inbetriebnahme.md#der-weg-zur-echten-maschine) keine Motoren anschließen.

- [Aufbau](#aufbau)
- [Welche Karten gehen](#welche-karten-gehen)
- [Ein Profil anlegen](#ein-profil-anlegen)
- [Welche Angaben man braucht](#welche-angaben-man-braucht)
- [Öffner oder Schließer](#öffner-oder-schließer)
- [Fehler und Warnungen](#fehler-und-warnungen)
- [Was es noch nicht gibt](#was-es-noch-nicht-gibt)
- [Alte Profile](#alte-profile)
- [Was nicht ins Profil gehört](#was-nicht-ins-profil-gehört)

## Aufbau

Ein Profil ist eine Textdatei im Format TOML. Es nennt jeden Anschluss so, wie er auf der Karte steht. Dieser
Ausschnitt beschreibt eine Achse:

```toml
[axes.x]
travel_min_mm = 0.0
travel_max_mm = 400.0
max_velocity_mm_min = 3000.0
max_accel_mm_s2 = 300.0

[axes.x.homing]
method = "switch"          # sie sucht ihren Referenzschalter
sequence = 1               # nach Z, denn Z hat die 0
direction = "minus"
velocity_mm_min = 600.0

[axes.x.drive]
type = "step_dir"
channel = 0                # Schrittkanal der Karte
steps_per_mm = 800.0
reverse = false
pulse_ns = 2500            # diese vier stehen im Datenblatt des Antriebs
pause_ns = 2500
dir_setup_ns = 5000
dir_hold_ns = 5000
fault = { input = 4, contact = "normally_closed" }

[axes.x.switches]
min = { input = 1, contact = "normally_closed" }
max = { input = 2, contact = "normally_closed" }
home = { input = 3, contact = "normally_closed" }
```

| Abschnitt | Inhalt | Pflicht |
|---|---|---|
| `profile_version` | `2` | ja |
| `[machine]` | Name der Maschine. Zu ihm gehören [Nullpunkte und Werkzeuge](#was-nicht-ins-profil-gehört) | ja |
| `[controller]` | Simulator oder Mesa-Karte mit Kartentyp und Adresse | ja |
| `[axes.x]`, `[axes.y]`, `[axes.z]` | Verfahrweg, Geschwindigkeit, Beschleunigung, Referenz | ja |
| `[axes.x.drive]`, `[axes.x.switches]` | Antrieb und Schalter jeder Achse | bei einer Mesa-Karte |
| `[spindle]` | Drehzahlen, Ansteuerung, Messwerte vom Umrichter | ja |
| `[coolant]` | Ausgänge für Kühlmittel und Nebel | nein |
| `[safety.estop_feedback]` | Rückmeldung der Not-Aus-Kette | bei einer Mesa-Karte |
| `[probe]` | der Taster, der wie ein Werkzeug in der Spindel steckt. [So trägt man ihn ein](antasten.md#in-das-profil-eintragen) | nein |
| `[toolsetter]` | der Messtaster, ein fester Schalter auf dem Tisch für Werkzeuglängen | nein |

**Jedes Feld mit Grenzen und Bedeutung** nennt die [Nachschlageseite](referenz/maschinenprofil.md).

Zwei Profile liegen bei: [`sim.toml`](../../profiles/sim.toml) für den Simulator und
[`vorlage-mesa.toml`](../../profiles/vorlage-mesa.toml) als Vorlage für eine Maschine mit Mesa-Karte. Die Vorlage
startet absichtlich nicht, solange noch ein `TODO` darin steht.

## Welche Karten gehen

| Karte | `board` | Eingänge | Ausgänge | Schrittkanäle | Drehzahl als |
|---|---|---|---|---|---|
| 7i76E, 7i76EU | `7i76e` | 32, Nummer 0 bis 31 | 16, dazu `spinena` und `spindir` | 5 | Analogsignal, Takt, nur ein/aus |
| 7i95, 7i95T | `7i95` | 24, Nummer 0 bis 23 | 6 | 6 | Takt, nur ein/aus |
| 7i96S | `7i96s` | 11, Nummer 0 bis 10 | 6 | 5 | Analogsignal, Takt, nur ein/aus |

Drei Achsen mit allen Schaltern brauchen 15 bis 17 Eingänge. An der 7i96S müssen sich deshalb mehrere Schalter einen
Eingang teilen. Das geht, siehe [Fehler und Warnungen](#fehler-und-warnungen).

**Anschluss:** Die Karte braucht am Rechner einen eigenen Netzwerkanschluss, ohne Router oder Switch dazwischen. Er
bekommt eine feste Adresse im selben Netz, zur Karte `192.168.1.121` etwa `192.168.1.1`. Die 7i76E braucht außerdem 24 V
an ihren Klemmen, bevor die Steuerung startet. **Weder diese 24 V noch der Strom der Karte dürfen am Not-Aus hängen.** Er
nimmt nur den Antrieben und der Spindel die Leistung. Sonst fällt mit jedem Not-Aus die Karte aus, und die Steuerung
muss neu starten.

**Antwortet die Karte?** Im Assistenten fragt **„Steuerung erkennen“** die Karte nach ihrem Namen und sagt, ob sie zum
Profil passt. Läuft die Steuerung schon mit einer Karte, fragt der Service nicht.

## Ein Profil anlegen

1. Maschine ausschalten, denn nur dann lässt sich ein Profil aktivieren. Dann die Ansicht **„Konfiguration“** öffnen und
   die Rückfrage bestätigen.
2. **„Entwurf aus Profil erstellen“** kopiert ein Profil. Eines, das gilt oder schon einmal galt, lässt sich selbst nicht
   ändern.
3. **Für eine Mesa-Karte** im **„Expertenmodus“** den ganzen Text durch den Inhalt von
   [`vorlage-mesa.toml`](../../profiles/vorlage-mesa.toml) ersetzen und jede Zeile mit `TODO` ausfüllen. Der
   **„Assistent“** kennt bisher nur Name, Art der Steuerung, Karte und Adresse. Sind sie anders geschrieben als in der
   Vorlage, sagt er das, statt zu raten.
4. **„Entwurf speichern“** geht auch, wenn noch etwas fehlt. Bis dahin steht der Text nur auf der Seite: Einen Wechsel
   der Ansicht übersteht er, ein neues Laden der Seite nicht.
5. **„Prüfen“** nennt die Fehler, jeden mit Stelle, erwartetem und gefundenem Wert. Nach jeder Korrektur noch
   einmal prüfen: Manche zeigen sich erst, wenn andere behoben sind.
6. Ist kein Fehler mehr da, nennt es die **Warnungen**. Jede lesen und einzeln abhaken.
7. **„Profil „…“ aktivieren“** drücken. Auf der Taste steht, welches aktiv wird, und es wird genau der Text, der dabei im
   Editor steht. Die Steuerung startet neu. Scheitert das, startet das vorige Profil wieder. Welches gilt, steht neben
   der Taste, und auch, ob es dieselben Werte hat wie das im Editor. Ging es nicht, sagt es die Meldungszeile oben.

**Danach an der Maschine prüfen:** **„Funktionstests“** beim aktiven Profil bietet den Richtungstest der X-Achse an und
zeigt dahinter, welcher Endschalter gerade ausgelöst ist. Beides gibt es nur, solange im Editor genau das steht, womit
die Maschine läuft. Wer den Text ändert oder die Steuerung neu startet, muss auch die Haken neu setzen.

**Zurück zu einem früheren Profil:** Maschine ausschalten, dann unter **„Konfiguration“** in der Liste bei ihm
**„Wieder verwenden“** drücken, danach **„Prüfen“** und **„Profil „…“ aktivieren“**. Es ist noch genau so, wie es zuletzt
lief.

**Werkzeuge und Nullpunkte bleiben,** solange der Maschinenname derselbe ist
([mehr dazu](#was-nicht-ins-profil-gehört)). Einschalten und referenzieren muss man neu.

> [!IMPORTANT]
> Ein aktiviertes Profil gilt auch nach jedem Neustart. Die Datei hinter `--profile` übernimmt die Steuerung nur beim
> allerersten Start von selbst, und auch dann nur ohne Warnungen. Sonst liegt sie als Entwurf unter **„Konfiguration“**, und die
> Steuerung bleibt aus, bis jemand die Warnungen bestätigt und es aktiviert. Solange noch niemand den Entwurf geändert
> hat, darf man stattdessen die Datei berichtigen und **„Steuerung neu starten“** drücken. Ohne diesen Neustart lässt sich
> der Entwurf nicht aktivieren, denn darin stehen noch die alten Werte.
>
> **Ist an dieser Datei später etwas anders, muss jemand entscheiden:** wenn sie andere Werte nennt, wenn sie fehlt oder
> sich nicht lesen lässt und wenn beim Start eine andere genannt ist. Die Steuerung bleibt dann aus. Der Inhalt der Datei
> steht unter **„Konfiguration“**, und die Meldung nennt den Namen: Meist ist es ein neuer Entwurf. Gibt es schon ein
> Profil mit denselben Werten, ist es dieses. Entweder ihn oder das bisherige Profil prüfen und aktivieren. Kommentare,
> Reihenfolge und Zeilenenden ändern nichts, und lautet die Datei wie das Profil, das gilt, fragt auch niemand.
>
> **Die Datei gehört auf die Platte dieses Rechners,** nicht auf einen Stick oder ins Netz. Was dort erst nach dem Service
> auftaucht, fehlt ihm bei jedem Start. Hat das einmal jemand bestätigt, bemerkt er auch keine Änderung darin mehr.
>
> **Von Hand gestartet, zählt jedes Mal, welche Datei genannt ist,** im Terminal ebenso wie in einem Skript. Wer den
> Simulator nennt, während das Profil einer Karte gilt, muss zuerst eines von beiden aktivieren. Ohne `--profile` startet
> die Steuerung gleich mit dem Profil, das gilt. Der eingerichtete Dienst nennt ohne eigene Datei `profiles/sim.toml`. Die
> gehört zum Programm, und nach ihr fragt er nur, wenn er davor eine andere nannte.
>
> Ist das aktive Profil selbst verloren gegangen, startet nie ein anderes an seiner Stelle. Die Steuerung bleibt aus, und
> die Seite sagt, was fehlt.

## Welche Angaben man braucht

| Angabe | Woher |
|---|---|
| Verfahrwege | vom Schaltpunkt des Referenzschalters aus messen. Er liegt `backoff_mm` außerhalb des Verfahrwegs, ohne Angabe 1 mm. Lieber einige Millimeter weniger als bis zum Anschlag |
| Schritte je Millimeter | Schritte je Umdrehung × Mikroschritte ÷ Spindelsteigung. Danach mit der Messuhr prüfen. Unter 1 lehnt die Prüfung ab, das wären meist Millimeter je Schritt |
| Pulszeiten (`pulse_ns`, `pause_ns`, `dir_setup_ns`, `dir_hold_ns`) | Datenblatt des Antriebs, in Nanosekunden. 2,5 µs sind 2500. Unter 100 lehnt die Prüfung ab, das wäre meist eine Angabe in µs. Zu kurz verliert er Schritte, zu lang schafft er die Geschwindigkeit nicht. Das zweite rechnet die Prüfung nach |
| Höchstgeschwindigkeit, Beschleunigung | Datenblatt des Antriebs, dann vorsichtig herantasten. Aus beiden folgt auch, wie lange die Achsen bei einem Ausfall noch bremsen dürfen |
| Richtung und Reihenfolge der Referenzfahrt | **Z zuerst und nach oben,** damit das Werkzeug frei ist. Alles andere muss man bestätigen |
| Geschwindigkeit der Referenzfahrt (`homing.velocity_mm_min`) | langsam anfangen, etwa 300. Hinter dem Schalter bremst die Achse erst. Sind das mehr als 1 mm, warnt die Prüfung und nennt den Weg und eine Geschwindigkeit, bei der es weniger ist |
| Eingänge und Ausgänge | Handbuch der Karte und eigener Schaltplan |
| Drehzahlen der Spindel, Hochlaufzeit `spinup_s` | Datenblatt, die Zeit vom Stillstand bis zur größten Drehzahl gemessen. Lieber etwas zu lang: So lange wartet der Vorschub |

## Die Spindel

| `output` | Wofür | Was dazugehört |
|---|---|---|
| `analog` | Umrichter mit Sollwert 0 bis 10 V | `rpm_max` ist die Drehzahl bei vollem Sollwert. An der 7i76E schaltet die Klemme `spinena` immer mit ein, ohne sie gibt die Karte keine Spannung aus. Sie bleibt also für die Spindel frei |
| `step_dir` | Servospindel mit Takt und Richtung | ein eigener Schrittkanal |
| `on_off` | Relais, etwa für eine Oberfräse mit Drehknopf | `rpm_max` ist die Drehzahl, die am Knopf steht. Das `S` im Programm ändert daran nichts. Verlangt es eine andere, fragt der Startdialog nach |

**Eine Oberfräse, die nur ihren eigenen Schalter hat, gehört an ein Relais.** Sonst schalten weder „Stopp“ noch die
Freigabekette sie aus, und die Steuerung weiß nicht, ob sie läuft. Auch der Not-Aus muss ihr den Strom nehmen.

**Der Vorschub wartet, bis die Spindel ihre Drehzahl haben kann.** Das rechnet LinuxCNC aus `spinup_s`: vom Stillstand
bis zur größten Drehzahl die ganze Zeit, zu einer kleineren entsprechend kürzer, beim Umkehren doppelt so lang. Meldet
der Umrichter „Drehzahl erreicht“ (`at_speed`), wartet er auch darauf.

**Die Störungsmeldung (`fault`) anschließen, wenn der Umrichter eine hat.** Nur an ihr merkt die Steuerung, dass die
Spindel mitten im Schnitt stehen geblieben ist. Nach „Drehzahl erreicht“ fragt LinuxCNC nur vor dem Schnitt.

**Die Drehrichtung (`reverse`)** schaltet zusätzlich zur Freigabe ein. Der Umrichter muss also auf „Ein“ und „Richtung“
gestellt sein. Hat er stattdessen zwei Klemmen „vorwärts“ und „rückwärts“, bekäme er bei `M4` beide zugleich. Lässt er
sich nicht umstellen, `reverse` weglassen, dann startet nichts mit `M4`.

## Öffner oder Schließer

Jeder Eingang braucht die Art seines Kontakts:

- `normally_closed` ist ein **Öffner.** Im Ruhezustand fließt Strom. Reißt der Draht, sieht das aus wie ein
  ausgelöster Schalter, und die Maschine hält an.
- `normally_open` ist ein **Schließer.** Reißt sein Draht, merkt es niemand, und der Schutz ist weg.

Für alles, was schützt, gehören Öffner an die Maschine. Bei der Rückmeldung des Not-Aus ist ein Schließer ein
Fehler, bei Endschaltern und Störungsmeldungen eine Warnung.

## Fehler und Warnungen

**Ein Fehler sperrt die Aktivierung.** Einige Beispiele:

- Die Klemme gibt es an dieser Karte nicht, oder sie ist doppelt vergeben.
- Der Antrieb schafft mit seinen Pulszeiten die Geschwindigkeit nicht. Die Meldung rechnet es vor.
- Die Null der Z-Achse liegt nicht oben (`travel_max_mm = 0`). Vor jedem Werkzeugwechsel fährt Z dorthin.
- Die Reihenfolge der Referenzfahrt hat eine Lücke. LinuxCNC ließe sonst Achsen aus.

**Eine Warnung ist erlaubt, hat aber Folgen.** Jede ist einzeln zu bestätigen. Danach steht sie dauerhaft unter
**„Diagnose“**. Ändert jemand die Angabe, kommt die Frage neu.

| Warnung | Was daran hängt |
|---|---|
| kein Endschalter an einem Ende | Dort endet die Fahrt erst am Anschlag |
| Endschalter, Referenzschalter oder Störungsmeldung als Schließer | Ein abgerissener Draht fällt nicht auf |
| ein Antrieb meldet keine Störung | Fällt er aus, fahren die anderen weiter |
| mehrere Schalter an einem Eingang | Die Steuerung weiß nicht, welcher ausgelöst hat. Ist ein Referenzschalter dabei, schützt dort während seiner Referenzfahrt kein Endschalter |
| Referenz von Hand | Steht die Achse nicht genau an ihrer Marke, stimmen Verfahrweg und Nullpunkte nicht |
| Z referenziert nicht zuerst oder nicht nach oben | Ein Werkzeug über dem Teil trifft es, wenn X und Y fahren |
| Freigabe für den Antrieb der Z-Achse | Bei „Maschine aus“ wird ihr Motor stromlos, und sie sinkt vielleicht ab |
| die Spindel meldet weder Drehzahl noch Störung | Der Vorschub beginnt nach der gerechneten Zeit, auch wenn sie steht |
| die Spindel meldet keine Störung | Bleibt sie im Schnitt stehen, fahren die Achsen weiter, und das Werkzeug bricht |
| eine Achse fährt hinter ihrem Referenzschalter noch mehr als 1 mm weiter | Ist dort weniger Platz, trifft sie den Endschalter oder den Anschlag |
| „Drehzahl erreicht“ als Öffner | Reißt der Draht, gilt sie als erreicht |
| eine Achse bremst langsamer als eine Sekunde | Fällt die Steuerung aus, bleibt sie ohne Rampe stehen und verliert vielleicht Schritte |

**An einem Eingang** dürfen sich nur Schalter treffen, die dasselbe bedeuten: mehrere Endschalter in Reihe, mehrere
Störungsmeldungen, oder ein Referenzschalter zusammen mit dem Endschalter, zu dem die Achse ihn sucht.

## Was es noch nicht gibt

- **Zwei Motoren an einer Achse,** wie bei vielen Portalfräsen, und eine vierte Achse. Die zwei Motoren sind
  [geplant](../loesungskonzept/loesungskonzept.md#72-die-pakete).
- **Glasmaßstäbe an den Achsen.** Auch sie sind geplant.
- **Servos mit Drehgeber an der Karte.** Servos, die Takt und Richtung verstehen, gehen.
- **Einen Drehgeber an der Spindel.** Programme mit `G33`, `G33.1`, `G76` oder `G95` starten an einer Karte deshalb
  nicht. Ohne Ausgang für die Drehrichtung startet auch nichts mit `M4`, `G74` oder `G84`.
- **Andere Karten.** Jede weitere ist eine Zeile in einer Tabelle, dazu ein Durchlauf der Tests, siehe
  [ADR-0029](../adr/ADR-0029-profil-2-klemmen-statt-pins.md).

## Alte Profile

Bis zum 29. Dezember 2026 gab es eine andere Fassung, ohne `profile_version`. Ein altes Profil für den **Simulator**
läuft weiter, der Service setzt es beim Laden um. Eines für eine **Karte** lehnt er ab. Gelaufen ist damit nie etwas, und
was fehlt, steht nur in den Datenblättern. Also mit der Vorlage neu anfangen.

## Was nicht ins Profil gehört

- **Eigene HAL-Zeilen,** etwa für eine Bremse. Sie stehen in `/etc/xoriancnc/custom.hal` und gehören root,
  siehe [Kiosk-Betrieb](../service/kiosk-betrieb.md#eigene-hal-zeilen). LinuxCNC führt sie mit Systemrechten
  aus, und ein Profil, das jemand weitergibt, soll das nicht können. Stehen in einem alten Profil noch Zeilen
  unter `[custom_hal]`, startet die Steuerung nicht. Die Oberfläche nennt den Grund. Dann unter
  **„Konfiguration“** eine Kopie ohne diese Zeilen anlegen und aktivieren.
- **Zugang aus dem Netz.** Er gehört zum Rechner, nicht zur Maschine.
- **Nullpunkte und Werkzeuge.** Die stellt man an der Oberfläche ein. Sie gehören zur Maschine, und die erkennt der
  Service an ihrem Namen im Profil. Wer eine Kopie des Profils ändert und aktiviert, behält alles, solange dieser Name
  gleich bleibt. Mit einem anderen Namen ist es eine andere Maschine, und alles beginnt bei null. Vor dem Aktivieren
  steht das da. Wer eine zweite Fräse an denselben Rechner anschließt, gibt ihr deshalb einen eigenen Namen.
- **Änderungen mit einem Editor.** Was unter **„Konfiguration“** aktiviert ist, lässt sich dort nicht ändern, nur als
  Entwurf kopieren. Ändert jemand die Datei in der Ablage trotzdem, steht dort **„von Hand geändert“**. Die Maschine
  arbeitet weiter mit den alten Werten, und nach dem nächsten Einschalten bleibt sie aus, bis jemand das Profil geprüft
  und wieder aktiviert hat. Löscht oder beschädigt jemand die Datei, steht dort **„Datei fehlt oder ist unlesbar“**.
  **„Entwurf aus Profil erstellen“** holt dann den Wortlaut zurück, mit dem es zuletzt aktiviert wurde.
- **Geänderte Achsen verschieben Nullpunkte.** Sind Schritte je mm, Richtung oder Referenzfahrt einer Achse anders als
  bisher, fragt der nächste Start in jedem Koordinatensystem einmal, ob der Nullpunkt noch stimmt. Geschwindigkeit und
  Beschleunigung zählen nicht, ebenso wenig ein Verfahrende, an dem kein Referenzschalter sitzt.
