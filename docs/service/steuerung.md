# Steuerung: Start, Überwachung, Neustart

Die Steuerung ist LinuxCNC samt [Maschinenprozess](../adr/ADR-0023-maschinenprozess-als-display-programm.md).
Der Service startet sie im Hintergrund und läuft auch dann weiter, wenn sie fehlt.

## Was der Bediener sieht

| Anzeige | Bedeutung | Was zu tun ist |
|---|---|---|
| Steuerung wird gestartet | dauert etwa zwei Sekunden, höchstens 20 je Versuch | warten |
| keine besondere | bereit | – |
| Steuerung ausgefallen | Ursache steht darunter, alle Werte sind leer | Steht die Maschine nicht: **Not-Aus**. Sonst „Steuerung neu starten", einschalten, referenzieren, **Nullpunkte prüfen** |
| Verbindung unterbrochen | Netz oder Browser fehlen, oder der Service ist beendet. Nur im zweiten Fall hält die Maschine von selbst an, sonst läuft ein Programm weiter | Soll sie stehen: **Not-Aus** |

Die Nullpunkte gehören dazu: Fällt der Strom des Rechners in dem Augenblick aus, in dem
sie gesetzt werden, können die letzten 0,3 s fehlen, ohne Meldung. Die Rückfrage danach
kommt mit LP-10.

Von allein startet nichts neu. Stopp und Ausschalten bleiben auch nach einem
Ausfall anklickbar. Der Service antwortet dann aber ehrlich, dass sie die
Maschine nicht erreicht haben.

## Was bei einem Ausfall geschieht

Gemessen im Simulator, X-Achse mit 1500 mm/min, wahre Achslage aus dem HAL:

| Ausfall | Wer hält an | Achse steht nach | Weg |
|---|---|---|---|
| `milltask` beendet | Freigabekette | 0,25 s | 5 mm |
| `milltask` eingefroren | Freigabekette | 0,25 bis 0,35 s | 5 bis 7,5 mm |
| Maschinenprozess eingefroren | Freigabekette | 0,25 s | 5 mm |
| Maschinenprozess beendet | LinuxCNC beendet sich, ohne Bremsrampe | 0,05 s | 1 mm |
| Service beendet, auch mit `kill -9` | Maschinenprozess, geregelt | 0,15 s | 2 mm |

Die [Freigabekette](../adr/ADR-0024-freigabekette-im-hal.md) bremst 0,15 s nach
dem letzten Lebenszeichen und nimmt nach 0,3 s die Freigabe weg. Sie ersetzt
keinen Not-Aus und ist **noch an keiner Maschine geprüft**.

Die letzte Zeile gilt auch unter systemd, weil `xoriand.service` nur den Hauptprozess
beendet (`KillMode=process`). Ein `systemctl kill` ohne `--kill-whom=main` tötet
dagegen auch den Echtzeitteil. Dann bremst niemand mehr, und die Ausgänge bleiben
stehen, bis die Karte selbst abschaltet.

Stockt der Rechner nur kurz, löst sie ebenfalls aus. Die Steuerung läuft dann
weiter, meldet „Das Lebenszeichen blieb … s aus", und die Maschine muss neu
eingeschaltet und referenziert werden.

Einen Jog hält sie genauso an wie ein Programm. Eine Referenzfahrt endet dagegen ohne
Bremsrampe. Schon ein Stocken von 0,15 s beendet einen Schritt-Jog vor seinem Ziel,
die Oberfläche nennt dann den Grund.

Zwei weitere Meldungen kommen, obwohl kein Prozess gestorben ist:

| Meldung | Bedeutung |
|---|---|
| LinuxCNC hat den Not-Aus nicht bemerkt | Die Not-Aus-Kette war offen, LinuxCNC meldete 0,5 s später noch „ein". Kommt das wieder, die Rückmeldung am Eingang der Karte prüfen: Auch ein kurzer Wackler zählt |
| Der Echtzeitteil von LinuxCNC steht | Er rechnet nicht mehr, seine Ausgänge blieben stehen. Die Steuerung wird deshalb beendet |

## Anhalten

„Stopp" bricht alles ab und meldet sich erst zurück, wenn alle Achsen stehen. Wirkt ein
Schritt nicht, folgt von allein der nächste
([ADR-0025](../adr/ADR-0025-zustandsmodell-und-kommandos-im-maschinenprozess.md)):

| Meldung | Was geschehen ist |
|---|---|
| Der Jog der Achse … endet nicht, alles wird abgebrochen | LinuxCNC nahm das Loslassen nicht an |
| Der Abbruch wirkt nicht, die Maschine wird ausgeschaltet | LinuxCNC fuhr nach dem Abbruch weiter |
| LinuxCNC hat die Maschine nicht ausgeschaltet | Es reagiert auf nichts mehr. Die Freigabekette hat abgeschaltet, die Steuerung ist ausgefallen |
| Achse … angehalten: Der Jog wurde nicht mehr erneuert | Der Totmann: Browser, Netz oder Service haben gestockt. Zum Weiterfahren neu drücken |

Die ersten drei dürfen im Betrieb nie vorkommen. Erscheint eine davon, die Maschine nicht
weiter benutzen, sondern das Protokoll sichern und die Ursache suchen.

**Nach jedem Ausschalten ist eine neue Referenzfahrt nötig**, auch nach Not-Aus und
nachdem die Freigabekette abgeschaltet hat. Stromlose Achsen lassen sich verschieben, und
die Steuerung merkt es nicht.

## Wenn die Steuerung nicht startet

Die Oberfläche nennt die Ursache und die letzten Zeilen von LinuxCNC. Häufige
Ursachen:

| Meldung | Ursache |
|---|---|
| LinuxCNC ist auf diesem Rechner nicht installiert | Paket `linuxcnc-uspace` fehlt |
| Das Python-Modul von LinuxCNC fehlt | `.venv` ohne `--system-site-packages` angelegt |
| Auf diesem Rechner läuft schon ein anderes LinuxCNC | Es läuft ohne XorianCNC. Der Service beendet es absichtlich nicht |
| … hat sich beim Start beendet (Exit-Code …) | meist ein Fehler in der HAL-Datei. Datei und Zeile stehen in der Ausgabe |
| Die Freigabekette … | Der Selbsttest ist gescheitert. Eigene HAL-Zeilen verdrahten `motion.enable`, `motion.feed-inhibit` oder `motion.jog-stop` anders |

Alles zu einem Start liegt in seinem Laufordner
`~/.xoriancnc/runtime/<Profil>/run/<Zeitpunkt in UTC>/`: INI, HAL,
Werkzeugtabelle und `linuxcnc.log`. Laufordner verschwinden nach 30 Tagen, die
letzten fünf bleiben immer. Die Nullpunkte liegen darüber in `xoriancnc.var` und
gelten für alle Läufe. LinuxCNC arbeitet mit einer Kopie im Speicher, die der Service
laufend dorthin sichert.

## Protokoll

Der Service zeichnet Kommandos mit Absender, Ergebnis und Dauer auf, dazu
Zustandswechsel, Meldungen und Störungen:

- in der Oberfläche unter „Diagnose", auch zum Speichern,
- als Datei je Monat unter `~/.xoriancnc/log/`, eine JSON-Zeile je Eintrag,
- im Systemjournal, dort auch jede Zeile von LinuxCNC:
  `journalctl -u xoriand.service -p warning` zeigt nur Warnungen und Fehler.

## Für Entwickler

| Datei in `service/src/core/machine/` | Aufgabe |
|---|---|
| `release_chain.py` | Freigabekette als HAL-Baustein beider Generatoren |
| `process.py`, `__main__.py` | Takt, Lebenszeichen, Selbsttest und Einstieg des Maschinenprozesses |
| `operations.py` | Kommandos prüfen, ausführen, verfolgen, Stopp-Leiter, Programmende |
| `jogs.py`, `tool_change.py` | gehaltene Jogs mit Totmann, Werkzeugbestätigung |
| `activity.py`, `readings.py` | Zustandsmodell und Übersetzung der Statuswerte von LinuxCNC |
| `driver.py` | der einzige Ort, der LinuxCNC Kommandos gibt |
| `pins.py`, `supervision.py` | HAL-Anschlüsse und Aufsicht über die LinuxCNC-Prozesse |
| `channel.py` | Socket zwischen beiden Seiten |
| `control.py`, `run_directory.py` | Start, Beobachtung und Ende im Service, Laufordner |

Die Regeln, was wann erlaubt ist, stehen in `service/src/core/state_machine.py` und gelten
für Service und Maschinenprozess.

Wer am Takt arbeitet, muss diese Eigenheiten von LinuxCNC 2.9.4 kennen:

- **Der Echtzeitteil tastet jede Millisekunde ab.** Wechselt ein Signal schneller
  hin und zurück, ist es für ihn nie geschehen. Ein verspäteter Takt wird deshalb
  nicht sofort nachgeholt.
- **Der HAL-Baustein `watchdog` überwacht nichts, solange `enable-in` aus ist, und
  behält dabei seinen Ausgang.** Das Handbuch sagt etwas anderes. Deshalb gibt die
  Kette nur frei, wenn sie zugleich scharf ist, und nur eine ausgelöste Kette wird
  neu geschärft.
- **Ein Kommando an ein totes `milltask` blockiert 5 s** und meldet keinen Fehler.
  Der Maschinenprozess verliert dadurch sein Lebenszeichen, die Kette schaltet ab.
- **Jedes Kommando dauert 20 bis 50 ms**, ein Zustandswechsel bis zu 180 ms. In einem
  Vorgang folgt deshalb auf jedes ein Takt, und Kommandos des Service warten, sobald ein
  Takt 40 ms gedauert hat.
- **Beim Joggen meldet LinuxCNC die ganze Zeit „fertig, in Position".** Nur die
  Geschwindigkeit der Gelenke belegt die Bewegung.
- **Die Richtung eines Schritts steckt allein im Vorzeichen der Geschwindigkeit.** Ein
  negativer Weg dazu dreht sie wieder um (B-66).
- **`VOLATILE_HOME` wirkt nur, wenn LinuxCNC selbst ausschaltet.** Schaltet der
  Echtzeitteil ab, bleibt die Referenz stehen. Vor dem Einschalten wird sie deshalb
  ausdrücklich verworfen.
- **Die Werkzeugdaten bindet LinuxCNC beim ersten `stat.poll()` in einen Prozess ein.**
  Ohne sie stürzt der Vorschauinterpreter beim ersten Werkzeug ab.
- **`AUTO_RESUME` setzt den Lesezustand der letzten Pause wieder ein.** Nach Einzelschritten
  ist der veraltet, und LinuxCNC liest hinter `M2` weiter. Vor jedem Fortsetzen kommt
  deshalb eine Pause (B-69).
- **Im Einzelsatz sieht eine Verweilzeit aus wie eine Pause.** Zu Ende ist ein Schritt erst,
  wenn `current_line` eine andere Zeile nennt. So entscheidet auch LinuxCNC.
- **Eine stehende Werkzeugbestätigung gilt auch für den nächsten Wechsel.** Dazwischen zieht
  LinuxCNC die Anforderung nur 50 ms lang zurück. Ein Flipflop im Echtzeitteil vergisst die
  Bestätigung deshalb, sobald LinuxCNC sie genommen hat.
- **Nach 25 ungelesenen Meldungen wartet `milltask` auf den Leser.** Ein Kommando in dem
  Augenblick bliebe hängen. Jeder Takt holt deshalb zuerst alle Meldungen ab.
- **`milltask` wartet bei jedem Schreiben der Parameterdatei auf die Platte.** Sie liegt
  deshalb im Speicher, siehe `core/parameter_file.py`. Steht im Protokoll „Lebenszeichen …
  ausgeblieben, davon … in LinuxCNC", hat etwas anderes es aufgehalten.
- **Ein Fehler im Programm schaltet die Spindel nicht aus**, ein Ende nur mit `%` auch
  nicht (B-70).

| Tests in `service/tests/` | Prüfen |
|---|---|
| `test_status_truth.py` | Status gegen die wirkliche Achslage in 19 Lagen, Referenz nach dem Ausschalten |
| `test_program_run.py` | Vorschau gegen die gefahrene Bahn, Programmende, Einzelsatz, Werkzeugwechsel |
| `test_stop_ladder.py` | Totmann und Stopp-Leiter, auch wenn LinuxCNC Kommandos überhört |
| `test_release_chain.py`, `test_control_start.py` | Ausfälle, Freigabekette, Starts |
| `test_operations.py`, `test_machine_process.py`, `test_activity.py` | dasselbe ohne LinuxCNC. Die Nachbildung verhält sich wie an 2.9.4 gemessen, die Statusfolgen sind dort aufgezeichnet |

Nach einem Wechsel der LinuxCNC-Version die Statusfolgen mit
`service/tests/hal/record_status.py` neu aufzeichnen.
