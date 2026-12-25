# ADR-0024: Freigabekette im HAL

**Status:** angenommen

**Datum:** 2026-12-23

**Verhältnis:** ergänzt ADR-0015

## Kontext

Kein Programm kann sich selbst zuverlässig überwachen. Stirbt oder hängt die
Steuerung, muss etwas anderes die Maschine anhalten. Bisher tat das niemand: Nach
dem Ende von `milltask` fuhr die Achse ihr Restprogramm weiter, und der
Spindelbefehl blieb stehen (B-09).

## Entscheidung

Der Echtzeitteil hält die Maschine an, sobald das Lebenszeichen des
Maschinenprozesses (ADR-0023) ausbleibt. Die Kette besteht aus fertigen
LinuxCNC-Bausteinen und läuft im Takt der Achsregelung.

| Lebenszeichen fehlt seit | Baustein | Wirkung |
|---|---|---|
| 0,15 s | `oneshot` | `motion.feed-inhibit` und `motion.jog-stop`: Programme und Jogs bremsen geregelt |
| 0,30 s | `watchdog` und Tor `logic` | `motion.enable` aus: Achsen und Spindelausgang werden abgeschaltet |

- **Ein Tor hinter dem Watchdog.** Solange der Baustein `watchdog` nicht scharf ist,
  überwacht er nichts und behält seinen Ausgang. Das Handbuch sagt etwas anderes.
  Frei gibt die Kette deshalb nur, wenn sie zugleich scharf ist *und* der Watchdog
  zustimmt.
- **Der Spindelausgang** ist nur an, wenn die Achsen freigegeben sind *und* der
  Spindelbefehl ansteht. `motion.enable` allein genügt nicht: Stirbt `milltask`,
  bleibt der Spindelbefehl im HAL stehen.
- **Nach dem Auslösen bleibt die Kette aus**, bis jemand „Maschine ein" wählt. Nur
  das Einschalten schärft sie neu, und nur bei laufendem Lebenszeichen. Eine Kette,
  die freigibt, fasst es nicht an.
- **Kein Signal kürzer als ein Takt der Achsregelung.** Wechselt ein Pegel innerhalb
  einer Millisekunde hin und zurück, sieht der Echtzeitteil nichts davon. Zwischen
  zwei Lebenszeichen liegen deshalb mindestens 5 ms, auch nach einem verspäteten Takt,
  und der Pegel zum Schärfen steht 20 ms.
- **Der Generator erzeugt sie immer**, für Simulator und Mesa-Karte aus demselben
  Baustein. Es gibt keinen Schalter, der sie weglässt.
- **Der Echtzeitteil gibt das Lebenszeichen zurück** (`xorian-echo`). Nur so ist
  sicher, dass er überhaupt rechnet.
- **Selbsttest bei jedem Start.** Vor der Bereitschaft setzt der Maschinenprozess
  das Lebenszeichen absichtlich aus und prüft an `motion.feed-inhibit`,
  `motion.jog-stop` und `motion.enable`, dass beide Stufen greifen. Tun sie es nicht,
  etwa weil eigene HAL-Zeilen die Kette überbrücken, wird die Steuerung nicht bereit.

Der Status zeigt die Kette im Feld `release`. Es ist reine Anzeige.

## Konsequenzen

- Ein Start dauert durch den Selbsttest etwa eine halbe Sekunde länger.
- Setzt das Lebenszeichen kurz aus (0,15 bis 0,3 s), bremst die Maschine. Ein
  Programm fährt danach von selbst weiter, ein Jog endet. Gemessen wurden zwischen
  zwei Lebenszeichen höchstens 87 ms unter Volllast und 91 ms nach einem Not-Aus.
- **LinuxCNC darf nie auf die Platte warten.** Es schreibt seine Parameterdatei bei jeder
  MDI-Zeile, jedem Stopp und jedem Werkzeugwechsel und wartete, bis sie dort war. Auf einem
  Rechner mit träger Platte dauerte das 0,4 s, und die Kette schaltete ab. Die Datei liegt
  deshalb im Speicher (`/dev/shm`), der Service sichert jede Änderung binnen 0,3 s auf die
  Platte (`core/parameter_file.py`), mit den Nullpunkten, die gelten (ADR-0025).
- Beim Abschalten endet die Schrittausgabe ohne Rampe. Deshalb bremst die erste
  Stufe vorher, 0,15 s lang. Bei 300 mm/s² reicht das auf einer Geraden bis 2700 mm/min,
  auf Bögen und an einer schweren Maschine nicht (ADR-0025). Dann enden die Achsen aus dem
  Rest ihrer Geschwindigkeit. Nach einem Auslösen immer neu referenzieren.
- **Die Referenzfahrt hat keine erste Stufe**, LinuxCNC bietet dafür keinen Eingang.
  Sie endet nach 0,3 s aus voller Fahrt. Wer sie danach wiederholt, bekommt die
  richtige Lage trotzdem.
- Störungen der Karte und der Antriebe kommen mit LP-9 in dieselbe Kette. Bis dahin
  meldet `release` dafür `null`.
- Die Kette **ersetzt keinen Not-Aus**. Der trennt die Motorleistung in Hardware.

## Verworfen

- **Nur `motion.enable` ohne Vorstufe:** Eine schnelle Achse verliert beim
  schlagartigen Ende der Schrittausgabe leicht Schritte. Bei 1500 mm/min war die
  Achse mit Vorstufe beim Abschalten schon fast gestoppt (0,2 statt 25 mm/s).
- **Watchdog der Mesa-Karte allein:** Er bemerkt nur den Ausfall des Echtzeitteils,
  nicht den der Programme darüber.
