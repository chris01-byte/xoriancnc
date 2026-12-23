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

Die Nullpunkte gehören dazu, weil LinuxCNC eine Änderung erst mit dem nächsten Befehl
oder beim geordneten Ende auf die Platte schreibt. Nach einem Ausfall kann deshalb der
zuletzt gesetzte fehlen, ohne Meldung (B-29, kommt mit LP-10).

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
LinuxCNC meldet dann „Jog aborted by jog-stop".

Zwei weitere Meldungen kommen, obwohl kein Prozess gestorben ist:

| Meldung | Bedeutung |
|---|---|
| LinuxCNC hat den Not-Aus nicht bemerkt | Die Not-Aus-Kette war offen, LinuxCNC meldete 0,5 s später noch „ein". Kommt das wieder, die Rückmeldung am Eingang der Karte prüfen: Auch ein kurzer Wackler zählt |
| Der Echtzeitteil von LinuxCNC steht | Er rechnet nicht mehr, seine Ausgänge blieben stehen. Die Steuerung wird deshalb beendet |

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
gelten für alle Läufe.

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
| `process.py`, `__main__.py` | Takt, Abläufe und Einstieg des Maschinenprozesses |
| `pins.py`, `supervision.py` | HAL-Anschlüsse und Aufsicht über die LinuxCNC-Prozesse |
| `channel.py` | Socket zwischen beiden Seiten |
| `control.py`, `run_directory.py` | Start, Beobachtung und Ende im Service, Laufordner |

Wer am Takt arbeitet, muss drei Eigenheiten von LinuxCNC 2.9.4 kennen:

- **Der Echtzeitteil tastet jede Millisekunde ab.** Wechselt ein Signal schneller
  hin und zurück, ist es für ihn nie geschehen. Ein verspäteter Takt wird deshalb
  nicht sofort nachgeholt.
- **Der HAL-Baustein `watchdog` überwacht nichts, solange `enable-in` aus ist, und
  behält dabei seinen Ausgang.** Das Handbuch sagt etwas anderes. Deshalb gibt die
  Kette nur frei, wenn sie zugleich scharf ist, und nur eine ausgelöste Kette wird
  neu geschärft.
- **Ein Kommando an ein totes `milltask` blockiert 5 s** und meldet keinen Fehler.
  Der Maschinenprozess verliert dadurch nur sein Lebenszeichen. Den Service hält es
  bis LP-3 so lange auf, falls ein Kommando genau im Augenblick des Ausfalls kommt.

Die Tests am echten LinuxCNC stehen in `service/tests/test_control_start.py` und
`service/tests/test_release_chain.py`. Ohne LinuxCNC spielt
`service/tests/hal/fake_linuxcnc.py` ein Drehbuch ab.
