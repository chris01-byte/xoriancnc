# XorianCNC

Moderne, aufgeräumte CNC-Steuerungsoberfläche auf Basis des
LinuxCNC-Echtzeitkerns. Zielplattform: Ubuntu + Mesa-Karten (Ethernet).

> [!WARNING]
> **Nicht mit angeschlossenen Motoren betreiben.** Die externe Prüfung vom
> 23. Dezember 2026 fand 22 Fehler der höchsten Stufe. Probelauf, Antasten und
> Längenvermessung sind seitdem gesperrt. Einzelheiten stehen im
> [Prüfbericht](audit/2026-12-23/pruefbericht.md), die Abhilfe im
> [Lösungskonzept](docs/loesungskonzept/loesungskonzept.md).

**Stand:** Die zwölf Meilensteine sind programmiert, aber noch nicht
betriebsreif. Der Umbau folgt den Paketen des Lösungskonzepts. Fertig sind
LP-0 (Sperren), LP-1 (Tests und automatische Prüfung), LP-2 (Start, Überwachung
und Freigabekette), LP-3 (Zustand, Kommandos, Totmann), LP-4 (Vorschau,
Laufkopie, Startprüfung), LP-5 (Status, Meldungen, Alter der Werte) und LP-6
(Werkzeugwechsel). Alles davon läuft mit LinuxCNC 2.9.4 im Simulator, nichts
davon ist an einer Maschine geprüft. Als Nächstes kommt LP-7 (Bildschirm und
Bedienung).

Der Machine-Service `xoriand` erzeugt eine
LinuxCNC-Simulator-Konfiguration aus `profiles/sim.toml`, liefert einen
validierten Status-Stream und nimmt über dieselbe WebSocket-Verbindung
zustandsgeprüfte Kommandos entgegen. Er verwaltet Programme unter
`~/.xoriancnc/programs/` und stellt serverseitig berechnete
Vorschau-Geometrie bereit. Er liefert den Produktions-Build der UI selbst aus
und kann mit systemd und Chromium als lokaler Kiosk betrieben werden.
Maschinenprofile werden als Entwürfe unter `~/.xoriancnc/profiles/` geprüft
und erst nach einem sicheren LinuxCNC-Neustart aktiviert.

## Funktionsüberblick

Die Oberfläche umfasst sechs Ansichten: **Einrichten** (Referenzieren, Jog,
WCS und Antasten), **Ausführen** (serverseitige 3D-Vorschau, Startprüfung,
Fortschritt und Restzeit), **Werkzeuge** (Tabelle und Werkzeugwechsel),
**Programm** (Bearbeiten, Prüfen und MDI), **Diagnose** (I/O, Links und
Telemetrie) und
**Konfiguration** (Assistent sowie Expertenentwurf). Alle Bewegungs- und
Freigabeentscheidungen bleiben im Machine-Service. Gesperrt sind derzeit
Probelauf, Antasten und die geführte Längenvermessung
([Gründe](docs/api/README.md#gesperrte-funktionen)).

## Idee in einem Absatz

LinuxCNC besteht aus zwei Welten: einem ausgereiften Echtzeitkern (Motion,
Trajektorienplanung, HAL, hostmot2-Treiber für Mesa) und einer historisch
gewachsenen GUI-/Konfigurationsschicht. XorianCNC übernimmt den Kern
unverändert und ersetzt die obere Schicht durch eine klare, moderne
Architektur: ein Machine-Service kapselt LinuxCNC vollständig, ein
Web-Frontend (Kiosk + Remote) spricht ausschließlich dessen API, und
lesbare TOML-Maschinenprofile ersetzen die INI/HAL-Handarbeit — inklusive
geführtem Einrichtungsassistenten.

## Aufbau

| Pfad        | Inhalt |
|-------------|--------|
| `AGENTS.md` | Verbindliche Arbeitsregeln und Konventionen (zuerst lesen) |
| `docs/adr/` | Architekturentscheidungen (ADR-0001 … ADR-0034) |
| `docs/api/` | API-Vertrag (JSON-Schema) — die einzige Wahrheit zwischen Service und UI |
| `docs/ui/`  | Bildschirmstruktur und Bedienkonzept |
| `docs/glossar.md` | Verbindliche Fachbegriffe (UI deutsch / API englisch) |
| `service/`  | Machine-Service (Python) — einziger Ort mit LinuxCNC-Bezug |
| `ui/`       | Web-Frontend (TypeScript) — kennt nur die API |
| `profiles/` | TOML-Maschinenprofile (`sim.toml`, maschinenspezifisch) |
| `deploy/`   | Kiosk-Setup, systemd |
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

4. Service starten und <http://localhost:8400> öffnen:

   ```bash
   .venv/bin/python -m xoriand --profile profiles/sim.toml
   ```

Die Oberfläche antwortet sofort und zeigt „Steuerung wird gestartet". Nach etwa
zwei Sekunden ist sie bereit, die Maschine steht dann im Not-Aus. Startet die
Steuerung nicht, nennt die Oberfläche die Ursache und die letzten Zeilen von
LinuxCNC. Wie Start, Überwachung und Neustart arbeiten, steht in
[`docs/service/steuerung.md`](docs/service/steuerung.md).

## Entwicklung

Der Service läuft ab Python 3.11. Für jeden Start erzeugt er INI und HAL in einem
eigenen Laufordner unter `~/.xoriancnc/runtime/sim/run/`. Den Status stellt er unter
`ws://localhost:8400/ws` sowie die Programmablage unter
`http://localhost:8400/api/v1/programs` bereit. Der Statusbeobachter zeigt die
DRO-Positionen an und beendet sich mit einer Fehlermeldung, falls eine
empfangene Nachricht den API-Vertrag verletzt:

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
[`profiles/beispiele/nut.ngc`](profiles/beispiele/nut.ngc) enthält eine
einfache Nut mit Eilgang, Vorschub und Bögen.

## Automatische Prüfung

Jeder Pull Request und jeder Stand von `main` läuft durch
[diese Aufträge](.github/workflows/ci.yml):

| Auftrag | Prüft | Soll-Ergebnis |
|---|---|---|
| Service ohne LinuxCNC | Stil, Tests, vollständiger API-Vertrag im installierten Paket | grün |
| Eingebaute Fehler, Teil 1 bis 3 | ob die Tests absichtlich eingebaute Fehler bemerken, jeder Teil ein Drittel der Liste | grün |
| Oberfläche und Shell-Skripte | Typen, Stil, Tests, Produktions-Build | grün |
| LinuxCNC, Umgebung und Modelle | alle Tests auf Ubuntu 26.04, Prüfstand sowie Taster- und Kartenmodell am echten LinuxCNC | grün |
| LinuxCNC, Start und Ausfälle | der Service am echten LinuxCNC: Starts, Freigabekette, Ausfall jedes einzelnen Teils | grün |
| LinuxCNC, Programme | Startprüfung, Laufkopie, Fortschritt, Programmende, endlose und abgeschossene Vorschauen | grün |
| LinuxCNC, Werkzeugwechsel und Bahn | Werkzeugwechsel, Vorschau gegen die wirkliche Bahn | grün |
| LinuxCNC, Bewegung | Status und Startprüfung gegen die wirkliche Achslage, auch nach jedem Abbruch, Totmann, Stopp-Leiter, Referenz, Meilensteine | grün |

In den LinuxCNC-Aufträgen darf kein Test fehlen oder übersprungen sein. Seit LP-3 ist
keiner mehr bekannt rot.

Die Integrationstests in „Umgebung und Modelle" benutzen LinuxCNC ohne den
Service. Scheitern sie, liegt es an der Umgebung, nicht am Service.

Dieselben Prüfungen auf dem eigenen Rechner:

```bash
(cd service && ../.venv/bin/python -m ruff check . ../tools)
(cd service && ../.venv/bin/python -m ruff format --check . ../tools)
(cd service && ../.venv/bin/python -m pytest -m "not linuxcnc")
(cd service && ../.venv/bin/python -m pytest -m linuxcnc)
.venv/bin/python tools/mutation_check.py
```

`mutation_check.py` baut absichtlich Fehler in Kopien des Service ein und
meldet, welche kein Test bemerkt. Wer geschützten Code ersetzt, passt die Liste
darin an. Wer eine neue Schutzfunktion baut, ergänzt einen Fehler dafür. Ein
Lauf dauert rund 10 Minuten, `--only TEXT` beschränkt ihn auf passende Einträge.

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

Entwicklung und CI benutzen npm mit `package-lock.json`, die Skripte in
`deploy/` noch pnpm mit `pnpm-lock.yaml`. Wer eine Abhängigkeit ändert, muss
beide Dateien erneuern.

Für einen Service auf einem anderen Host können `VITE_SERVICE_WS_URL` und
`VITE_SERVICE_HTTP_URL` auf vollständige `ws://`/`wss://` beziehungsweise
`http://`/`https://`-Adressen gesetzt werden. Einen gehaltenen Jog erneuert die
Oberfläche alle 150 ms. Bleibt das 0,5 s aus, hält der Maschinenprozess die Achse an.
Danach fährt sie erst nach einem neuen Druck, nie von selbst.

Die UI-Prüfungen laufen ohne Service mit einem WebSocket-Fake:

```bash
cd ui
npm test
npm run typecheck
npm run lint
npm run format:check
npm run build
shellcheck ../deploy/*.sh
```

## Kiosk-Betrieb

Die Installation auf dem Ubuntu-24-Maschinenrechner, sichere Updates,
Dienstdiagnose und die zwingenden Zielsystemprüfungen stehen in
[`docs/service/kiosk-betrieb.md`](docs/service/kiosk-betrieb.md). Der Service
bindet standardmäßig ausschließlich an `127.0.0.1`; eine LAN-Freigabe ist
PIN-geschützte Maschinensteuerung und nur als bewusste Profiländerung
zulässig. Simulator und Kiosk lassen sich nacheinander mit
`.venv/bin/python -m xoriand --profile profiles/sim.toml` und
`sudo deploy/install.sh` starten.

Kiosk und Installation sind noch nicht freigegeben, sie werden mit LP-15 auf
Ubuntu 26.04 umgestellt.

Checklisten für Betrieb und Hardware stehen unter
[`docs/service/`](docs/service/), die vollständige Meilenstein-Historie unter
[`docs/tasks/`](docs/tasks/). Offene Punkte vor dem Maschinenbetrieb bündelt
[`docs/service/offene-punkte.md`](docs/service/offene-punkte.md).

## Lizenzhinweis

XorianCNC steht unter GPL-2.0-or-later. Die LinuxCNC-Anbindung und die
Laufzeitlizenzen sind in [`LICENSE`](LICENSE) und
[`docs/lizenzen.md`](docs/lizenzen.md) dokumentiert.
