# Aufbau

*[Zur Startseite des Wikis](README.md)*

Diese Seite zeigt, aus welchen Teilen XorianCNC besteht und was welches Teil tut. Sie richtet sich an alle,
die es verstehen oder verändern wollen.

- [Auf einen Blick](#auf-einen-blick)
- [Die Teile](#die-teile)
- [Der Weg eines Kommandos](#der-weg-eines-kommandos)
- [Der Weg eines Programms](#der-weg-eines-programms)
- [Wo Daten liegen](#wo-daten-liegen)
- [Quelltext](#quelltext)
- [Grundsätze](#grundsätze)

## Auf einen Blick

```mermaid
flowchart TB
  ui["Oberfläche im Browser<br/>zeigt an, nimmt Eingaben"]
  service["Service xoriand<br/>Zugang, Dateien, Prüfungen"]
  preview["Vorschauprozess<br/>rechnet die Bahn"]
  starter["Starter<br/>startet LinuxCNC, räumt auf"]
  machine["Maschinenprozess<br/>entscheidet, was erlaubt ist"]
  lcnc["LinuxCNC<br/>führt G-Code aus"]
  rt["Echtzeitteil, Freigabekette<br/>regelt die Achsen,<br/>tausendmal je Sekunde"]
  card["Mesa-Karte, Antriebe, Schalter"]

  ui <-->|"JSON über WebSocket und HTTP"| service
  service -->|"je Anfrage"| preview
  service -->|"Auftrag: Profil, Werkzeuge, Nullpunkte"| starter
  starter -->|"startet"| lcnc
  service <-->|"Socket"| machine
  machine <-->|"Kommandos, Status"| lcnc
  machine -->|"Lebenszeichen alle 20 ms"| rt
  lcnc <--> rt
  rt <--> card
```

LinuxCNC bleibt unverändert. XorianCNC ersetzt nur, was darüber liegt: Oberfläche, Einrichtung und
Überwachung.

## Die Teile

| Teil | Sprache | Aufgabe | Weiß nichts von |
|---|---|---|---|
| **Oberfläche** (`ui/`) | TypeScript, React | anzeigen, was der Service sagt, und Eingaben weiterreichen | LinuxCNC, G-Code, Sicherheit |
| **Service** (`service/src/api`, `core`) | Python | Zugang, Programme, Profile, Werkzeuge, Startprüfung, Protokoll | wie eine Achse fährt |
| **Vorschauprozess** (`core/preview`) | Python | rechnet mit dem Interpreter von LinuxCNC, wohin ein Programm fährt | der laufenden Maschine |
| **Starter** (`core/machine/starter.py`) | Python | schreibt die Dateien für LinuxCNC, startet es und räumt danach auf | Netz und Browser |
| **Maschinenprozess** (`core/machine`) | Python | spricht als Einziger mit LinuxCNC, prüft jedes Kommando, überwacht, hält an | Netz und Browser |
| **LinuxCNC** | fremd, unverändert | führt G-Code aus und plant die Bewegung | XorianCNC |
| **Freigabekette** | Bausteine von LinuxCNC | gibt Achsen und Spindel nur frei, solange das Lebenszeichen kommt | allem anderen |

**Warum so viele Prozesse?** Damit ein Fehler in einem Teil die anderen nicht mitreißt. Eine endlose Vorschau
hält keinen Stopp auf, und ein Absturz des Service lässt keine Achse weiterfahren.

**Am Rechner der Maschine** laufen sie unter drei Konten: der Service mit dem Zugang zum Netz, LinuxCNC mit Starter und
Maschinenprozess, und das Fenster am Bildschirm. Der Service darf LinuxCNC nicht selbst starten. Er schickt dem Starter nur
Angaben, und der prüft sie noch einmal. Wer den Service übernimmt, hat deshalb nicht den Rechner
([ADR-0033](../adr/ADR-0033-ubuntu-2604-installation-bildschirm-update.md)).

## Der Weg eines Kommandos

Beispiel: Jemand drückt „X plus“ mit 1 mm Schrittweite.

1. Die Oberfläche schickt `jog.increment` mit Achse, Weg und Geschwindigkeit, dazu die Zeit der Werte, die sie
   gerade zeigt.
2. Der Service prüft die Form gegen den Vertrag, die Rolle, das Alter der Anzeige und die Grenzen aus dem
   Profil.
3. Der Maschinenprozess prüft, ob es bei dem, was die Maschine gerade tut, erlaubt ist. **Diese Prüfung
   gilt.**
4. Er gibt LinuxCNC das Kommando und beobachtet, ob die Achse wirklich fährt.
5. Die Antwort geht denselben Weg zurück: angenommen oder abgelehnt, mit Grund.
6. Unabhängig davon kommt der neue Status. Nur ihn zeigt die Oberfläche an.

Was wann erlaubt ist, steht in einer Tabelle, die ein Test Zelle für Zelle mit dem Code vergleicht:
[Zustandsmaschine](../service/zustandsmaschine.md).

## Der Weg eines Programms

1. **Hochladen** speichert die Datei. Befehle, die auf dem Rechner Dateien schreiben oder Programme starten,
   lehnt der Service ab.
2. **Laden** macht eine unveränderliche Laufkopie. Nur sie öffnet LinuxCNC.
3. **Vorschau:** Ein eigener Prozess rechnet die Bahn mit demselben Interpreter, den auch LinuxCNC benutzt. Er
   hat höchstens 15 s und 600 MiB.
4. **Startprüfung** vergleicht die Bahn mit Verfahrweg und Werkzeugtabelle und gibt eine Kennung aus.
5. **Start** gilt nur mit dieser Kennung. Hat sich seitdem etwas geändert, ist sie wertlos.
6. **Im Lauf** vergleicht der Maschinenprozess die wirkliche Lage mit dem geprüften Bereich.

## Wo Daten liegen

Alles liegt unter `~/.xoriancnc/`, beim installierten Dienst unter `/var/lib/xoriancnc/.xoriancnc/`:

| Ordner | Inhalt |
|---|---|
| `programs/` | hochgeladene Programme |
| `profiles/` | eigene Maschinenprofile und Entwürfe |
| `machines/<Maschine>/` | was an einer Maschine eingerichtet ist: Nullpunkte (`xoriancnc.var`), ihr Verlauf (`xoriancnc.history`), welche davon der Bediener kennt (`xoriancnc.known`), Werkzeuge (`xoriancnc.tools.json`) und Notizen des Service (`xoriancnc.notes`), darin auch die Nachweise der Inbetriebnahme. Der Ordner heißt nach ihrem Namen im Profil |
| `runtime/<Profil>/run/` | je Start ein Ordner mit den erzeugten LinuxCNC-Dateien und ihrer Ausgabe, am Rechner der Maschine unter `/var/lib/xorian-machine/run/`. Nichts davon muss man sichern |
| `log/` | Protokoll, eine Datei je Monat |
| `access/` | Zugangsschlüssel und Startseite |
| `backups/` | der Stand vor jedem Zurückspielen |

Zum Sichern gibt es eine [eigene Seite und einen Befehl](installation.md#sichern). In einer Fassung von
vor dem 30.12.2026 lagen Nullpunkte und Werkzeuge unter `runtime/<Profil>/`. Der erste Start danach übernimmt sie und
lässt die alten liegen. Danach zählen sie nicht mehr, es sei denn, jemand arbeitet mit der alten Fassung weiter.

Einstellungen, die nur root ändern darf, liegen unter `/etc/xoriancnc/`: Freigabe für das Netz und eigene
HAL-Zeilen.

## Quelltext

| Pfad | Inhalt |
|---|---|
| `docs/api/` | der Vertrag zwischen Service und Oberfläche, als JSON-Schema |
| `service/src/core/state_machine.py` | was wann erlaubt ist |
| `service/src/core/machine/` | Maschinenprozess, Freigabekette, Stopp-Leiter |
| `service/src/core/commissioning/` | Inbetriebnahme: was an dieser Maschine nachzuweisen ist und was als Nachweis zählt |
| `service/src/core/preview/` | Vorschau |
| `service/src/config/` | was ein Maschinenprofil enthalten darf, welche Karten es gibt, einzelne Werte darin ändern |
| `service/src/core/configuration.py`, `mesa_hal.py` | macht aus dem Profil die Dateien für LinuxCNC |
| `service/src/api/` | WebSocket, HTTP, Zugang |
| `ui/src/state/` | Verbindung und Zustand der Oberfläche |
| `ui/src/views/`, `ui/src/features/` | die sechs Ansichten und ihre größeren Teile |
| `ui/src/i18n/de.ts` | alle Texte der Oberfläche |
| `service/tests/`, `ui/tests/`, `ui/browser-tests/` | Tests |
| `service/src/core/backup.py` | Sicherung und Zurückspielen |
| `deploy/installer/` | das Werkzeug `xoriancnc`: einrichten, aktualisieren, zurückgehen |
| `deploy/system/` | Dienste, Konten und Regeln für Ubuntu |
| `deploy/screen/` | das Fenster am Bildschirm der Maschine |
| `tools/` | Hilfsprogramme |

Was jede Datei im Kern tut, steht unter [Steuerung und Meldungen](../service/steuerung.md#für-entwickler).
Dort stehen auch die Eigenheiten von LinuxCNC, die man kennen muss.

## Grundsätze

1. **Sicherheit liegt nie in der Oberfläche.** Sie darf Knöpfe ausgrauen, entscheiden tut der
   Maschinenprozess.
2. **Die Oberfläche leitet nichts selbst ab.** Sie zeigt, was der Status sagt.
3. **Der Vertrag kommt zuerst.** Neue Felder entstehen in `docs/api/`, dann im Code.
4. **Nur `service/src/core/` kennt LinuxCNC.**
5. **Die Vorschau rechnet der Service,** nie der Browser.

Die Regeln im Wortlaut stehen in [`AGENTS.md`](../../AGENTS.md), die Gründe in den
[Entscheidungen](referenz/entscheidungen.md).
