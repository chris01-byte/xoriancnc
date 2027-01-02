# Entwicklung

*[Zur Startseite des Wikis](README.md)*

Für alle, die am Quelltext arbeiten, Menschen wie KI-Agenten. Verbindlich ist [`AGENTS.md`](../../AGENTS.md),
diese Seite erklärt, wie man damit arbeitet.

- [Einrichten](#einrichten)
- [Prüfen, bevor man etwas abgibt](#prüfen-bevor-man-etwas-abgibt)
- [Rezepte](#rezepte)
- [Womit man rechnen muss](#womit-man-rechnen-muss)
- [Abgeben](#abgeben)

## Einrichten

Wie unter [Inbetriebnahme, Teil 1](inbetriebnahme.md#teil-1-im-simulator), nur mit den Werkzeugen für Tests:

```bash
.venv/bin/python -m pip install "./service[dev]"
```

An der Oberfläche arbeitet man mit einem Entwicklungsserver, der jede Änderung sofort zeigt. Der Service läuft
daneben:

```bash
npm --prefix ui run dev
```

Die Adresse, die er nennt, braucht wie sonst den Teil ab `#key=` aus `--show-link`.

## Prüfen, bevor man etwas abgibt

| Was | Befehl | Dauer |
|---|---|---|
| Service ohne LinuxCNC | `cd service && ../.venv/bin/python -m pytest -m "not linuxcnc"` | 15 min, auf GitHub in drei Teilen |
| Service am echten LinuxCNC | `cd service && ../.venv/bin/python -m pytest -m linuxcnc` | 45 min |
| Verdrahtung am echten Kartentreiber | als root `service/tests/hal/run_with_card.sh su BENUTZER -c 'cd service && ../.venv/bin/python -m pytest -m linuxcnc tests/test_mesa_driver.py'` | 1 min |
| Installation und Update an einem frischen Ubuntu | `python3 tools/installation_check.py ABBILD ORDNER` | 30 min, braucht KVM |
| Das Fenster am Bildschirm der Maschine | `python3 tools/screen_check.py`, auf einem Rechner mit installiertem XorianCNC | 1 min |
| Stil Python | `cd service && ../.venv/bin/python -m ruff check . ../tools ../deploy` | Sekunden |
| Oberfläche | `cd ui && npm test && npm run typecheck && npm run lint && npm run format:check` | 1 min |
| Oberfläche im Browser | `cd ui && npm run build && cd browser-tests && npm ci && npm test` | 4 min |
| Eine neue Fräse einrichten, im Browser | siehe unten | 6 min |
| Wiki aktuell? | `python3 tools/build_wiki.py --check` | Sekunden |

Alles zusammen läuft bei jedem Pull Request auf GitHub. Was welcher Auftrag prüft, steht im
[README](../../README.md#automatische-prüfung).

**Eine neue Fräse einrichten.** Ein Test füllt im Browser ein leeres Profil aus und tut danach an einer nachgebildeten
Maschine nur, was der Bildschirm verlangt. Darunter laufen der echte Service, das echte LinuxCNC und ein Kartenmodell, an
dem der Not-Aus an einer anderen Klemme hängt, zwei Drähte vertauscht sind, eine Achse verkehrt herum läuft und eine zu
weit fährt. Den Service dazu startet man in einem Terminal:

```bash
cd service && ../.venv/bin/python -m tests.hal.card_mill --profile ../profiles/sim.toml --ui-directory ../ui/dist
```

Im zweiten läuft der Test. `LINK` ist die Adresse, die der Service nennt:

```bash
cd ui/browser-tests && XORIAN_LINK='LINK' npm run test:card
```

**Eingebaute Fehler.** Zwei Listen bauen absichtlich Fehler ein und melden, welche kein Test bemerkt:
`tools/mutation_check.py` für den Service und `npm run test:faults` für die Oberfläche. Wer eine
Schutzfunktion ändert, passt die Liste an.

## Rezepte

### Ein neues Kommando

1. **Entscheiden:** Ist es eine Architekturfrage? Dann zuerst eine Entscheidung unter `docs/adr/`.
2. **Vertrag:** Aktion und Parameter in `docs/api/command.schema.json`, mit Beschreibung. Neue Begriffe ins
   [Glossar](../glossar.md).
3. **Regel:** in `service/src/core/state_machine.py`, wann es erlaubt ist. Dieselbe Zeile in die Tabelle von
   [`zustandsmaschine.md`](../service/zustandsmaschine.md). Ein Test vergleicht beide.
4. **Test, der heute scheitert:** Gutfall und Ablehnung.
5. **Umsetzung** im Maschinenprozess (`core/machine/operations.py`), im Service (`core/commands.py`), dann in
   der Oberfläche.
6. Fehlerliste und Wiki ergänzen, `python3 tools/build_wiki.py` ausführen.

Ändert es Lage, Nullpunkt, Werkzeug oder Programm, macht es die Startprüfung ungültig. Das geschieht von
allein, außer man trägt es in `KEEPS_THE_CHECK_VALID` ein.

### Ein neues Statusfeld

1. `docs/api/status.schema.json`, mit Beschreibung
2. `service/src/core/status_fields.py` liest es
3. Die Oberfläche bekommt es über den Typ in `ui/src/api/protocol.ts`
4. Sie muss auch den Fall zeigen, dass es gerade **nicht lesbar** ist

### Ein neuer Text

Nur in `ui/src/i18n/de.ts`, mit Begriffen aus dem Glossar. Steht er im Wiki, dann fett und in
Anführungszeichen: Ein Test vergleicht ihn mit der Sprachdatei.

### Etwas, das die Maschine bewegt oder anhält

- Im Code mit `# SAFETY:` markieren und den Grund dazuschreiben.
- Ein Test muss **ohne** die Änderung rot sein. Das ausprobieren, nicht annehmen.
- Im Commit mit „SAFETY:“ nennen. Ein Mensch liest es, bevor es auf `main` kommt, und prüft es später an der
  Maschine.
- Lieber die Funktion nicht anbieten als eine halbe Prüfung einbauen.

### Etwas an Installation oder Update

- Jede Änderung am Rechner geht durch `deploy/installer/computer.py`. `service/tests/test_installer.py` tauscht genau
  diesen Teil aus und lässt **an jeder einzelnen Stelle den Strom ausfallen.** Was daran vorbei schreibt, prüft niemand.
- Eine neue Version muss die Daten der alten lesen können. Geht das nicht, zählt `DATA_FORMAT` in
  `service/src/core/backup.py` eins weiter, und `rollback` fragt dann nach der Sicherung von damals.
- Dienste und Regeln gelten immer aus dem Ordner der Version, die gerade läuft (`deploy/system/`). Kommt eine Datei oder
  ein Paket dazu, steht das in `deploy/installer/host.py`. Das richtet die neue Version selbst ein, noch vor dem Umschalten.
- An einer Maschine nichts davon ausprobieren. Auf GitHub läuft alles in einer virtuellen Maschine, samt Stecker ziehen.

## Womit man rechnen muss

- **LinuxCNC verhält sich oft anders als beschrieben.** Was gemessen ist, steht unter
  [Für Entwickler](../service/steuerung.md#für-entwickler). Vor einer Annahme dort nachsehen, sonst im
  Simulator messen.
- **Auf einem Rechner läuft nur ein LinuxCNC zugleich.** Tests am echten LinuxCNC deshalb nie gleichzeitig
  starten.
- **Der Status und der Interpreter von LinuxCNC sind zweierlei.** Was angezeigt wird, muss nicht das sein,
  womit er rechnet.
- **Was jemand drücken kann, gehört in einen Browsertest.** Die schnellen Tests kennen weder Finger noch
  verdeckte Knöpfe.
- **Eine Attrappe beweist nichts über LinuxCNC.** Wichtige Zusagen brauchen einen Test am echten.
- **Ein Rechner stockt.** In der CI steht manchmal eine halbe Sekunde lang alles still. Wer prüft, ob etwas
  inzwischen weiterläuft, misst deshalb keine Zeit, sondern zählt es (`service/tests/loop_turns.py`).
- **Auch ein Browser schickt nicht immer dasselbe.** Was er bei einer Anfrage mitschickt, hängt von der Adresse
  ab. Einen Browsertest vor dem Hochschicken deshalb einmal wirklich laufen lassen.

## Abgeben

- Ein Thema je Pull Request, Commits auf Englisch nach dem Muster `feat:`, `fix:`, `docs:` …, höchstens 72
  Zeichen in der ersten Zeile
- Kein Test wird übersprungen oder abgeschwächt, damit er grün wird
- Keine neue Abhängigkeit ohne kurze Begründung und Lizenz in einer Entscheidung
- Die Doku ändert sich im selben Pull Request wie der Code
- Die Versionsnummer steht nur in `service/src/xoriand/__init__.py`. Wer etwas abgibt, das an die Maschinen soll, zählt
  sie weiter. Holen würde `sudo xoriancnc update` es auch sonst, aber niemand könnte die Versionen auseinanderhalten.
