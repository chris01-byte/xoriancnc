# XorianCNC

Moderne, aufgeräumte CNC-Steuerungsoberfläche auf Basis des
LinuxCNC-Echtzeitkerns. Zielplattform: Ubuntu + Mesa-Karten (Ethernet).

> [!WARNING]
> **An einer echten Maschine lief noch nichts davon.** Motoren erst anschließen, wenn
> die Stufe davor bestanden ist:
> [Der Weg zur echten Maschine](docs/wiki/inbetriebnahme.md#der-weg-zur-echten-maschine).
> Was die externe Prüfung vom 23. Dezember 2026 fand, steht im
> [Prüfbericht](audit/2026-12-23/pruefbericht.md), die Abhilfe im
> [Lösungskonzept](docs/loesungskonzept/loesungskonzept.md).

**Anleitungen und Nachschlagewerk** stehen im [Wiki](docs/wiki/README.md): von der
[Inbetriebnahme](docs/wiki/inbetriebnahme.md) bis zu jedem einzelnen Kommando. Wer eine eigene Fräse
einrichten will, liest [Eine Maschine einrichten](docs/wiki/neue-maschine.md). KI-Agenten beginnen
[hier](docs/wiki/fuer-ki-agenten.md).

**Stand:** Die zwölf Meilensteine sind programmiert, aber noch nicht
betriebsreif. Der Umbau folgt den Paketen des Lösungskonzepts. Fertig sind
LP-0 (Sperren), LP-1 (Tests und automatische Prüfung), LP-2 (Start, Überwachung
und Freigabekette), LP-3 (Zustand, Kommandos, Totmann), LP-4 (Vorschau,
Laufkopie, Startprüfung), LP-5 (Status, Meldungen, Alter der Werte), LP-6
(Werkzeugwechsel), LP-7 (Bildschirm und Bedienung), LP-8 (IT-Sicherheit), LP-9
(Mesa-Karten und neues Maschinenprofil), LP-10 (Nullpunkte und Werkzeuge je
Maschine, mit Verlauf), LP-11 (Antasten und Werkzeuglänge), LP-12 (Probelauf
und „Sicher anfahren“) und LP-13 (Einrichtbetrieb, Inbetriebnahme mit Nachweis,
Parken). Alles davon läuft mit LinuxCNC 2.9.4 im Simulator oder mit einer
nachgebildeten Karte, nichts davon ist an einer Maschine geprüft. Als Nächstes kommt
LP-15 (Installation, Update und Sicherung).

Der Machine-Service `xoriand` erzeugt eine
LinuxCNC-Simulator-Konfiguration aus `profiles/sim.toml`, liefert einen
validierten Status-Stream und nimmt über dieselbe WebSocket-Verbindung
zustandsgeprüfte Kommandos entgegen. Er verwaltet Programme unter
`~/.xoriancnc/programs/` und stellt serverseitig berechnete
Vorschau-Geometrie bereit. Er liefert den Produktions-Build der UI selbst aus
und zeigt sie am Bildschirm der Maschine in einem eigenen Fenster.
Maschinenprofile werden als Entwürfe unter `~/.xoriancnc/profiles/` geprüft
und erst nach einem sicheren LinuxCNC-Neustart aktiviert.

## Funktionsüberblick

Zustand, Istwerte, Meldungen und „Stopp" stehen in jeder Ansicht an derselben
Stelle, so wie an CNC-Steuerungen üblich
([Bildschirm](docs/ui/bildschirmstruktur.md)). Dazwischen liegen sechs
Ansichten: **Einrichten** (Referenzfahrt, Jog, Nullpunkte, Antasten und Einrichtbetrieb),
**Ausführen** (serverseitige 3D-Vorschau, laufender Satz, Startprüfung, Probelauf),
**Werkzeuge** (Tabelle, Längen messen, was in der Spindel steckt), **Programm** (Bearbeiten, Prüfen und MDI),
**Diagnose** (Schalter, Freigabekette, Verbindungen und Protokoll) und
**Konfiguration** (Maschine beschreiben, Inbetriebnahme mit Nachweis, Expertenmodus).
Alle Bewegungs- und Freigabeentscheidungen bleiben im Machine-Service.

## Idee in einem Absatz

LinuxCNC besteht aus zwei Welten: einem ausgereiften Echtzeitkern (Motion,
Trajektorienplanung, HAL, hostmot2-Treiber für Mesa) und einer historisch
gewachsenen GUI-/Konfigurationsschicht. XorianCNC übernimmt den Kern
unverändert und ersetzt die obere Schicht durch eine klare, moderne
Architektur: ein Machine-Service kapselt LinuxCNC vollständig, ein
Web-Frontend (Bildschirm der Maschine + Netz) spricht ausschließlich dessen API, und
lesbare TOML-Maschinenprofile ersetzen die INI/HAL-Handarbeit — inklusive
geführtem Einrichtungsassistenten.

## Aufbau

| Pfad        | Inhalt |
|-------------|--------|
| `AGENTS.md` | Verbindliche Arbeitsregeln und Konventionen (zuerst lesen) |
| `docs/wiki/` | Anleitungen und Nachschlagewerk, für Menschen und KI-Agenten |
| `docs/adr/` | Architekturentscheidungen ([Liste](docs/wiki/referenz/entscheidungen.md)) |
| `docs/api/` | API-Vertrag (JSON-Schema) — die einzige Wahrheit zwischen Service und UI |
| `docs/ui/`  | Bildschirm, Tasten und Gestaltung |
| `docs/glossar.md` | Verbindliche Fachbegriffe (UI deutsch / API englisch) |
| `service/`  | Machine-Service (Python) — einziger Ort mit LinuxCNC-Bezug |
| `ui/`       | Web-Frontend (TypeScript) — kennt nur die API |
| `profiles/` | TOML-Maschinenprofile: `sim.toml` für den Simulator, `vorlage-mesa.toml` für eine Karte |
| `deploy/`   | Installation, Update, Dienste, das Fenster am Bildschirm der Maschine |
| `tools/`    | Entwicklungsskripte |

## Stufenplan

1. **Stufe 1 (aktuell):** Fräsen, eigene Maschine, Entwicklung gegen den
   LinuxCNC-Simulator; Architektur so geschnitten, dass Stufe 2 ein Ausbau
   ist, kein Neubau.
2. **Stufe 2:** kuratierte Distribution mit Einrichtungsassistent für
   weitere Mesa-Hardware.

## Schnellstart am Simulator

Ausprobiert unter Ubuntu 26.04. Dort liegen LinuxCNC 2.9.4 und Node.js 22 im
normalen Archiv. Alle Befehle laufen im Wurzelverzeichnis des Repositorys.

1. Programme installieren:

   ```bash
   sudo apt install linuxcnc-uspace python3-venv nodejs npm
   ```

2. Service einrichten. Mit `--system-site-packages` sieht er das
   Python-Modul von LinuxCNC:

   ```bash
   python3 -m venv --system-site-packages .venv
   .venv/bin/python -m pip install "./service[dev]"
   ```

3. Oberfläche bauen. Ohne sie startet der Service nicht:

   ```bash
   npm --prefix ui ci
   npm --prefix ui run build
   ```

4. Service starten:

   ```bash
   .venv/bin/python -m xoriand --profile profiles/sim.toml
   ```

5. Die Adresse öffnen, die er im Terminal ausgibt (`http://127.0.0.1:8400/#key=…`).
   Sie enthält den Zugangsschlüssel. Ohne ihn zeigt die Seite nur „Kein Zugang". In
   einem zweiten Terminal steht sie noch einmal da mit:

   ```bash
   .venv/bin/python -m xoriand --show-link
   ```

Die Oberfläche antwortet sofort und zeigt „Steuerung wird gestartet". Nach etwa
zwei Sekunden ist sie bereit, die Maschine steht dann im Not-Aus. Startet die
Steuerung nicht, nennt die Oberfläche die Ursache und die letzten Zeilen von
LinuxCNC. Wie Start, Überwachung und Neustart arbeiten, steht in
[`docs/service/steuerung.md`](docs/service/steuerung.md).

### Von einem anderen Rechner aus

Bedienen geht nur an dem Rechner, auf dem der Service läuft
([ADR-0028](docs/adr/ADR-0028-rechte-ueber-schluessel-im-netz-nur-beobachten.md)).
Den Simulator auf einem anderen Rechner erreicht man über einen SSH-Tunnel, danach
gilt die Adresse aus Schritt 5 auch hier:

```bash
ssh -L 8400:127.0.0.1:8400 benutzer@rechner
```

SAFETY: Nie an einer echten Maschine. Dort steht man daneben, mit der Hand am Not-Aus.

## Entwicklung

Der Service läuft ab Python 3.11. Für jeden Start erzeugt er INI und HAL in einem
eigenen Laufordner unter `~/.xoriancnc/runtime/sim/run/`. Den Status stellt er unter
`ws://127.0.0.1:8400/ws` sowie die Programmablage unter
`http://127.0.0.1:8400/api/v1/programs` bereit. Beide verlangen eine Anmeldung mit dem
Zugangsschlüssel, siehe [`docs/api/README.md`](docs/api/README.md#zugang). Die Werkzeuge
unter `tools/` lesen ihn selbst, wenn sie unter demselben Benutzerkonto laufen wie der
Service. Der Statusbeobachter zeigt die Istwerte an und beendet sich mit einer
Fehlermeldung, falls eine empfangene Nachricht den API-Vertrag verletzt:

```bash
.venv/bin/python tools/watch_status.py
```

## Kommandos und Programmlauf

Der Service reicht jedes Kommando an den Maschinenprozess weiter, den einzigen, der
mit LinuxCNC spricht. Dieser prüft es gegen das, was die Maschine gerade tut, führt es
aus und antwortet auf derselben WebSocket-Verbindung. Ein gehaltener Jog endet beim
Loslassen, beim Ende der Verbindung und spätestens 0,5 s nach der letzten Erneuerung.

Beim Laden eines Programms entsteht eine unveränderliche Laufkopie, und nur sie öffnet
LinuxCNC. Vor jedem Start prüft der Service sie gegen Verfahrweg, Werkzeugtabelle und
Nullpunkt. Ohne gültige Prüfung startet nichts. Die Vorschau dafür rechnet ein eigener
Prozess, den kein Programm aufhalten kann
([ADR-0026](docs/adr/ADR-0026-vorschauprozess-laufkopie-startpruefung.md)).

Für die manuelle Simulator-Abnahme steht ein CLI zur Verfügung. Die Reihenfolge
ist: einschalten, Referenzfahrt abwarten, dann verfahren oder MDI verwenden.

```bash
.venv/bin/python tools/send_command.py machine.enable
.venv/bin/python tools/send_command.py axis.home all
.venv/bin/python tools/send_command.py jog.increment x plus 10 500
.venv/bin/python tools/send_command.py wcs.zero_axis x
.venv/bin/python tools/send_command.py mdi.execute "G0 X20"
.venv/bin/python tools/send_command.py machine.disable
.venv/bin/python tools/send_command.py control.restart   # nur nach einem Ausfall
```

Die vollständigen Formen und Grenzen stehen in
[`docs/api/command.schema.json`](docs/api/command.schema.json); die
verbindliche Zulässigkeitsmatrix in
[`docs/service/zustandsmaschine.md`](docs/service/zustandsmaschine.md).
Die HTTP-Formen für Upload, Download und Vorschau stehen in
[`docs/api/README.md`](docs/api/README.md). Das Beispielprogramm
[`profiles/beispiele/nut.ngc`](profiles/beispiele/nut.ngc) fräst eine
rechteckige Nut mit runden Ecken.

## Automatische Prüfung

Jeder Pull Request und jeder Stand von `main` läuft durch
[diese Aufträge](.github/workflows/ci.yml):

| Auftrag | Prüft | Soll-Ergebnis |
|---|---|---|
| Service ohne LinuxCNC, Teil 1 bis 3 | Stil, Tests, jeder Teil ein Drittel der Dateien, vollständiger API-Vertrag im installierten Paket, Wiki stimmt mit Vertrag und Oberfläche überein | grün |
| Eingebaute Fehler, Teil 1 bis 14 | ob die Tests absichtlich eingebaute Fehler bemerken, jeder Teil ein Vierzehntel der Liste | grün |
| Oberfläche und Shell-Skripte | Typen, Stil, Tests, Produktions-Build | grün |
| Oberfläche, eingebaute Fehler, Teil 1 bis 6 | dasselbe wie beim Service für die Tests der Oberfläche | grün |
| Oberfläche im Browser | „Stopp" in jeder Ansicht, in jedem Zustand, neben jedem Dialog und auf acht Bildschirmgrößen, dazu Verhalten mit Fingern, Maus und Tasten | grün |
| LinuxCNC, Umgebung, Modelle und Mesa-Karten | alle Tests auf Ubuntu 26.04, Prüfstand und Tastermodell, dazu eine Fräse mit nachgebildeter Karte: Störungen, Referenzfahrt, Endschalter, Spindel | grün |
| LinuxCNC, echter Kartentreiber | die erzeugte Verdrahtung am unveränderten Treiber der Mesa-Karten, nachgebildet ist nur die Karte am anderen Ende des Netzwerkkabels | grün |
| LinuxCNC, Start und Ausfälle | der Service am echten LinuxCNC: Starts, Freigabekette, Ausfall jedes einzelnen Teils, kein offener Port im Netz | grün |
| LinuxCNC, Nullpunkte, zwei Aufträge | wonach die Startprüfung fragt, wenn ein Programm, ein Stopp oder ein zweites Gerät etwas verstellt hat | grün |
| LinuxCNC, Programme starten | die Startprüfung: Was sie sagt, das fährt LinuxCNC auch, und wonach sie fragt, das stand wirklich im Weg | grün |
| LinuxCNC, Programme, Lauf und Vorschau | Laufkopie, Fortschritt, Programmende, endlose und abgeschossene Vorschauen | grün |
| LinuxCNC, Werkzeugwechsel und Bahn | Werkzeugwechsel, Vorschau gegen die wirkliche Bahn | grün |
| LinuxCNC, Bewegung | Status und Startprüfung gegen die wirkliche Achslage, auch nach jedem Abbruch, Totmann, Stopp-Leiter, Referenzfahrt mit klemmenden und späten Schaltern, Meilensteine | grün |
| LinuxCNC im Browser, Simulator | die wichtigsten Handgriffe an der echten Oberfläche: einschalten, Einrichtbetrieb, referenzieren, fahren, Programm mit Werkzeugwechsel, Pause, Stopp, parken, ausschalten. Dazu die Angriffe einer fremden Webseite | grün |
| LinuxCNC im Browser, Inbetriebnahme mit Karte | eine Fräse einrichten, vom leeren Profil bis zum letzten Nachweis, an einer nachgebildeten Maschine, an der Drähte vertauscht sind und Achsen falsch laufen | grün |

| Installation in einer virtuellen Maschine | ein frisches Ubuntu Server 26.04: installieren samt Echtzeitkernel, neu starten, ist „Stopp“ wirklich zu sehen, aktualisieren, kaputte Versionen, Stromausfall mitten im Update, zurückgehen, sichern und zurückspielen, USB-Stick | grün |

In den LinuxCNC-Aufträgen darf kein Test fehlen oder übersprungen sein. Seit LP-3 ist
keiner mehr bekannt rot.

[Ein weiterer Auftrag](.github/workflows/dependencies.yml) sucht jeden Monat und bei jeder
geänderten Abhängigkeit nach bekannten Schwachstellen in den fremden Bausteinen. Wird er
rot, sind sie zu aktualisieren. GitHub schaltet ihn ab, wenn im Repository 60 Tage lang
nichts geschieht. Dann unter „Actions" wieder einschalten.

Die Tests in `test_hal_models.py` benutzen LinuxCNC ohne den Service. Scheitern sie,
liegt es an der Umgebung, nicht am Service.

Dieselben Prüfungen auf dem eigenen Rechner:

```bash
(cd service && ../.venv/bin/python -m ruff check . ../tools ../deploy)
(cd service && ../.venv/bin/python -m ruff format --check . ../tools ../deploy)
(cd service && ../.venv/bin/python -m pytest -m "not linuxcnc")
(cd service && ../.venv/bin/python -m pytest -m linuxcnc)
.venv/bin/python tools/mutation_check.py
```

`mutation_check.py` baut absichtlich Fehler in Kopien des Service ein und
meldet, welche kein Test bemerkt. Wer geschützten Code ersetzt, passt die Liste
darin an. Wer eine neue Schutzfunktion baut, ergänzt einen Fehler dafür. Ein
Lauf dauert rund 20 Minuten, `--only TEXT` beschränkt ihn auf passende Einträge.

## UI-Entwicklung

Für die Oberfläche werden Node.js 22 oder neuer und der laufende
Machine-Service benötigt, eingerichtet wie im
[Schnellstart](#schnellstart-am-simulator). Terminal 1 startet den
Simulator-Service aus dem Repository-Wurzelverzeichnis:

```bash
.venv/bin/python -m xoriand --profile profiles/sim.toml
```

In Terminal 2 startet Vite die UI. Der Entwicklungsserver leitet `/ws`
einschließlich WebSocket-Upgrade und `/api` an `http://127.0.0.1:8400` weiter:

```bash
npm --prefix ui run dev
```

Vite nennt eine Adresse, meist `http://localhost:5173/`. Daran gehört wie im Schnellstart der
Teil ab `#key=` aus `--show-link`. Läuft der Service auf einem anderen Rechner, hilft ein
[SSH-Tunnel](#von-einem-anderen-rechner-aus).

Alles Übrige zur Mitarbeit steht im Wiki unter [Entwicklung](docs/wiki/entwicklung.md).

Die UI-Prüfungen laufen ohne Service mit einem WebSocket-Fake:

```bash
cd ui
npm test
npm run typecheck
npm run lint
npm run format:check
npm run build
npm run test:faults      # eingebaute Fehler, rund 40 Minuten
shellcheck ../deploy/*.sh ../deploy/system/*.sh
```

Was jsdom nicht kann, prüft Playwright im echten Browser. Es liegt in einem eigenen
Paket, damit der Maschinenrechner es nicht mitinstalliert:

```bash
cd ui && npm run build && cd browser-tests
npm ci && npx playwright install chromium
npm test                                               # ohne Service
XORIAN_LINK='http://127.0.0.1:8400/#key=…' npm run test:machine  # am laufenden Simulator
```

`test:machine` bewegt Achsen, setzt einen Nullpunkt und legt ein Werkzeug an. **Nur am
Simulator ausführen.**

## Am Rechner der Maschine

Auf einem frischen Ubuntu Server 26.04:

```bash
git clone https://github.com/chris01-byte/xoriancnc.git
```

```bash
sudo xoriancnc/deploy/install.sh
```

Danach startet XorianCNC mit dem Rechner, füllt den Bildschirm und lässt sich mit `sudo xoriancnc update`
aktualisieren und mit `sudo xoriancnc rollback` zurücknehmen. Alles Weitere steht in der
[Anleitung zur Installation](docs/service/installation.md), ohne Fachwörter im
[Wiki](docs/wiki/installation.md). Solange der
[Pull Request 13](https://github.com/chris01-byte/xoriancnc/pull/13) offen ist, gehört beim Klonen
`--branch claude/hopeful-maxwell-tedi6s` dazu.

Der Service ist von sich aus nur am eigenen Rechner zu erreichen. Andere Geräte im Netz können nach einer
eigenen Einrichtung zusehen, mit Kennwort und verschlüsselt, aber nichts bedienen.

Erprobt ist die Installation in virtuellen Maschinen, noch an keinem echten Rechner.

Checklisten für Betrieb und Hardware stehen unter
[`docs/service/`](docs/service/), die vollständige Meilenstein-Historie unter
[`docs/tasks/`](docs/tasks/). Offene Punkte vor dem Maschinenbetrieb bündelt
[`docs/service/offene-punkte.md`](docs/service/offene-punkte.md).

## Lizenz

Copyright (C) 2026 die Mitwirkenden an XorianCNC

XorianCNC ist freie Software: Du darfst sie unter den Bedingungen der GNU
General Public License weitergeben und verändern, nach deiner Wahl in Version 2
oder jeder späteren (SPDX: `GPL-2.0-or-later`). Der vollständige Text steht in
[`LICENSE`](LICENSE). Wer XorianCNC weitergibt, gibt ihn und den Quelltext mit.

XorianCNC wird **ohne jede Gewähr** weitergegeben, auch ohne die implizite
Gewähr der Marktreife oder der Eignung für einen bestimmten Zweck.

Womit XorianCNC zusammenarbeitet und unter welchen Lizenzen das steht, nennt
[`docs/lizenzen.md`](docs/lizenzen.md).
