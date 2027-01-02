# Installation und Betrieb am Maschinenrechner

Diese Anleitung richtet XorianCNC auf dem Rechner einer Maschine ein, aktualisiert und sichert es. Wie es gebaut ist und
warum so, steht in [ADR-0033](../adr/ADR-0033-ubuntu-2604-installation-bildschirm-update.md). Den Einstieg ohne
Fachwörter gibt das [Wiki](../wiki/installation.md).

Sie ersetzt keine Abnahme: Vor jedem Betrieb mit einer echten Maschine gilt die
[Hardware-Checkliste](hardware-inbetriebnahme.md).

> **Ausprobiert ist alles hier in virtuellen Maschinen mit Ubuntu 26.04.** Offen ist, was nur ein echter Rechner zeigt: eine
> echte Grafikkarte, ein echter Bildschirm und eine Mesa-Karte. Siehe
> [Am echten Rechner zu prüfen](#am-echten-rechner-zu-prüfen).

## Was man braucht

- einen Rechner mit Prozessor von Intel oder AMD, 4 GB Speicher (besser 8) und 20 GB Platz
- **Ubuntu Server 26.04**, frisch installiert. Ein Ubuntu mit Desktop geht auch, der Desktop startet danach nicht mehr von
  selbst. Auf einem anderen Ubuntu lehnt die Installation ab
- für eine Mesa-Karte einen eigenen Netzwerkanschluss. Am selben Kabel darf sonst nichts hängen
- beim Installieren und Aktualisieren eine Internetverbindung. Im Betrieb braucht die Maschine keine

## Installieren

```bash
sudo apt install -y git
```

```bash
git clone --branch claude/hopeful-maxwell-tedi6s https://github.com/chris01-byte/xoriancnc.git
```

```bash
sudo xoriancnc/deploy/install.sh
```

Den Teil `--branch …` braucht es nur, solange der
[Pull Request 13](https://github.com/chris01-byte/xoriancnc/pull/13) offen ist. Ist er übernommen, folgt die Installation beim
nächsten Update von selbst `main`.

Das dauert je nach Leitung einige Minuten. Danach einmal neu starten:

```bash
sudo reboot
```

Dann zeigt der Bildschirm die Steuerung, zuerst mit dem Simulator. Zu einem Textbildschirm kommt man jederzeit mit
`Strg+Alt+F2`, zurück mit `Strg+Alt+F1`. Den geklonten Ordner braucht niemand mehr.

Wer schon ein Maschinenprofil hat, nennt es beim ersten Mal:

```bash
sudo xoriancnc/deploy/install.sh --profile meine-fraese.toml
```

Der Dateiname wird zum Namen des Profils: nur Kleinbuchstaben ohne Umlaute, Ziffern und Bindestriche, vorn ein Buchstabe.
Die Datei liegt danach unter `/etc/xoriancnc`. Hat das Profil Warnungen, startet die Steuerung erst, wenn jemand sie unter
„Konfiguration“ gelesen und das Profil aktiviert hat.

`install.sh` läuft beliebig oft. Bricht es ab, auch durch einen Stromausfall, einfach noch einmal starten.

### Was die Installation einrichtet

| Was | Wo |
|---|---|
| das Programm, je Version ein Ordner | `/opt/xoriancnc/<Version>` |
| welche Version gilt | der Verweis `/opt/xoriancnc/current` |
| Profile, Nullpunkte, Werkzeuge, Programme, Nachweise, Protokoll | `/var/lib/xoriancnc/.xoriancnc` |
| Einstellungen, die root gehören | `/etc/xoriancnc` |
| die Sicherung vor jedem Update | `/var/backups/xoriancnc` |
| Dienste und Regeln, alles Verweise durch `current` | `/etc/systemd/system`, `/etc/udev/rules.d` und andere |
| LinuxCNC, der Echtzeitkernel, `cage`, PySide6 und was zum Bauen nötig ist | Pakete von Ubuntu |

Drei Dienste mit je einem eigenen Konto:

| Dienst | Konto | Aufgabe |
|---|---|---|
| `xoriand.service` | `xorian` | der Service: Oberfläche ausliefern, Kommandos prüfen |
| `xorian-machine@….service` | `xorian-machine` | LinuxCNC mit dem Echtzeitteil. systemd startet ihn, wenn der Service ihn braucht |
| `xorian-screen.service` | `xorian-screen` | das Fenster am Bildschirm |

Eigene Änderungen an einem Dienst gehören in `sudo systemctl edit xoriand.service`. Dort überstehen sie jedes Update.

## Die Mesa-Karte anschließen

Die Karte hat eine feste Adresse, und der Anschluss am Rechner braucht eine im selben Bereich:

```bash
sudo xoriancnc card-port
```

Das Werkzeug zeigt alle Anschlüsse, fragt nach dem richtigen, richtet ihn ein und sagt, ob sich die Karte meldet. Ab Werk hat
sie `192.168.1.121`. Steht ihre Steckbrücke anders, die Adresse nennen: `sudo xoriancnc card-port --card 10.10.10.10`.

Benutzt ein anderer Anschluss des Rechners schon denselben Bereich, lehnt das Werkzeug ab und sagt, was hilft. Sonst fände der
Rechner die Karte nur manchmal, auch mitten im Programm.

## Alle Befehle

| Befehl | Wirkung |
|---|---|
| `sudo xoriancnc status` | welche Version läuft und wie es ihr geht |
| `sudo xoriancnc update` | auf die neueste Version umschalten |
| `sudo xoriancnc rollback` | zur Version davor zurück |
| `sudo xoriancnc backup [Ort]` | alle Daten sichern |
| `sudo xoriancnc restore Datei` | eine Sicherung zurückspielen |
| `sudo xoriancnc card-port` | den Anschluss für die Karte einrichten |
| `sudo xoriancnc lan-access` | anderen Geräten im Netz das Zusehen erlauben |
| `sudo xoriancnc show-link` | Adresse für ein zweites Fenster an diesem Rechner |

Alle außer `status` und `show-link` brauchen die Maschine ausgeschaltet oder ändern erst beim nächsten Start etwas.

## Update

```bash
sudo xoriancnc update
```

1. Ist die Maschine an, endet es hier. Zuerst am Bildschirm **„Stopp“** und **„Maschine ausschalten“** drücken.
2. Die neue Version kommt aus dem Netz und entsteht in ihrem eigenen Ordner. Die alte läuft weiter und bleibt bedienbar.
   Gelingt das Bauen nicht, oder passt sie nicht zum gespeicherten Profil, ist nichts geändert.
3. Der Service endet, aber nur, wenn die Maschine noch aus ist. Das entscheidet er selbst.
4. Alle Daten werden gesichert.
5. Die neue Version startet. Sie hat eine Minute **Probezeit**, so bereit zu sein wie die alte: Service, Steuerung und
   Bildschirm. Schaltet in dieser Zeit jemand die Maschine ein, gilt sie als bewährt.
6. Gelingt das nicht, läuft danach wieder die alte mit allen Daten. Der Bildschirm und der Befehl sagen, warum.

SAFETY: Fällt in der Probezeit der Strom aus, startet beim Einschalten die alte Version. Was sich nicht bewährt hat, startet
nie von selbst.

War die Steuerung schon vorher ausgefallen, etwa weil die Karte keinen Strom hatte, darf sie es nach dem Update auch noch sein.

Nach Schritt 3 lässt sich das Update nicht mehr abbrechen, auch nicht mit `Strg+C` oder einem geschlossenen Terminal. Es
dauert dann höchstens zwei Minuten.

### Zurück zur Version davor

```bash
sudo xoriancnc rollback
```

Auf dem Rechner liegen immer die jetzige Version und die davor. Die Daten bleiben die von heute. Nur wenn die ältere Version sie
nicht versteht, nennt das Werkzeug die Sicherung von damals und fragt, ob deren Daten gelten sollen.

Auch das Zurückgehen hat eine Probezeit. Noch einmal `rollback` führt wieder zur neueren.

## Sicherung

In der Oberfläche steht sie unter „Konfiguration“ auf der Seite **„Sicherung“**, siehe [Wiki](../wiki/installation.md#sichern).
Am Textbildschirm:

```bash
sudo xoriancnc backup /pfad/zum/ordner
```

Ohne Ort liegt sie nur unter `/var/backups/xoriancnc`. Die zehn neuesten bleiben dort, auch die vor jedem Update.

Zurückspielen:

```bash
sudo xoriancnc restore /pfad/zur/datei.xoriancnc.tar.gz
```

Das Werkzeug zeigt zuerst, was sich ändert, und fragt. Stehen in der Sicherung andere eigene HAL-Zeilen als auf diesem Rechner,
zeigt es sie und fragt ein zweites Mal. Aus der Oberfläche kommen diese Zeilen nie zurück.

Was danach gilt:

- **Nullpunkte:** Der Startdialog fragt nach jedem. Seit der Sicherung kann jemand umgespannt haben.
- **Nachweise der Inbetriebnahme:** Es bleiben die von heute. Gibt es auf diesem Rechner noch keinen einzigen, gelten die aus der
  Sicherung. Eine andere Maschine bekommt nie welche aus einer Datei.
- **Protokoll:** Es bleibt. Nur fehlende Monate kommen dazu.
- Der Stand von vorher liegt als eigene Sicherung unter `/var/lib/xoriancnc/.xoriancnc/backups`.

In einer Sicherung stehen nie der Zugangsschlüssel, das Kennwort für das Netz oder dessen Zertifikat.

### Ein neuer Rechner nach einem Schaden

Ubuntu und XorianCNC installieren, die Sicherung zurückspielen, `sudo xoriancnc card-port`. Danach die Nullpunkte prüfen.

## USB-Sticks

Ein Stick wird von selbst eingehängt, und die Oberfläche am Rechner der Maschine zeigt, was darauf liegt. Von dort lassen sich
Programme öffnen und Protokoll und Sicherung speichern. Nach dem Schreiben liest der Service alles noch einmal. Meldet die
Oberfläche, dass es gespeichert ist, darf der Stick heraus. Ausgeführt wird von einem Stick nie etwas.

## Ubuntu aktualisieren

SAFETY: Ubuntu Server spielt Sicherheitsupdates sonst von selbst ein und startet danach Dienste neu, auch mitten im Programm.
Die Installation schaltet beides ab. Deshalb ab und zu selbst, bei ausgeschalteter Maschine:

```bash
sudo apt update && sudo apt upgrade
```

```bash
sudo reboot
```

Startet ein neuer Echtzeitkernel nicht, lässt sich beim Einschalten unter „Advanced options“ ein älterer wählen.

## Der Bildschirm

`cage` zeigt ein einziges Fenster mit der Oberfläche, sonst nichts. Es gibt keinen Desktop, kein Kontextmenü und keine
fremden Seiten.

SAFETY: Ohne dieses Fenster gibt es an der Maschine kein „Stopp“. Es passt deshalb auf sich selbst auf:

| Was geschieht | Was das Fenster tut |
|---|---|
| die Seite stürzt ab | es lädt sie sofort neu |
| die Seite antwortet nicht mehr | nach 5 s lädt es sie neu, auf einem langsamen Rechner etwas später |
| auf dem Bildschirm ist nichts zu sehen | es lädt die Seite neu und zeichnet notfalls anders |
| der Service antwortet nicht | es sagt, dass sich die Maschine von hier aus gerade nicht anhalten lässt, und versucht es weiter |
| das Fenster selbst hängt | systemd startet es nach 20 s neu |

Bis dahin hilft nur der Not-Aus.

## Wer bedienen darf

Bedienen darf nur, wer den Zugangsschlüssel des Service kennt
([ADR-0028](../adr/ADR-0028-rechte-ueber-schluessel-im-netz-nur-beobachten.md)). Das Fenster am Bildschirm bekommt ihn von
allein, aus der Startseite `/run/xoriancnc/start.html`. Dieser Ordner liegt im Arbeitsspeicher, der Schlüssel gilt also, bis
der Rechner neu startet.

Ein zweites Fenster am selben Rechner, etwa über einen SSH-Tunnel, braucht die Adresse mit Schlüssel:

```bash
sudo xoriancnc show-link
```

Die Adresse nicht weitergeben und nicht in ein Skript schreiben. Soll ein Schlüssel sofort ungültig werden, bei
ausgeschalteter Maschine die Datei `/run/xoriancnc/key.json` löschen und `xoriand.service` neu starten.

## Zusehen im Netz

Andere Geräte können zusehen, mehr nicht: kein Kommando, auch kein „Stopp". Einrichten:

```bash
sudo xoriancnc lan-access
```

Nur bei ausgeschalteter Maschine, denn der Service startet danach neu. Das Werkzeug fragt nach den
Namen des Rechners und nach einem Kennwort mit mindestens acht Zeichen, erzeugt ein
Zertifikat und zeigt dessen Fingerabdruck. Danach öffnen andere Geräte
`https://<Name>:8443`. Beim ersten Mal warnt der Browser, weil das Zertifikat selbst
ausgestellt ist: Fingerabdruck vergleichen, dann fortfahren. Das Zertifikat gilt gut zwei
Jahre, danach das Werkzeug noch einmal ausführen.

Ein neues Kennwort vergibt man auf demselben Weg. Bleiben die Namen gleich, bleibt auch das
Zertifikat, und offene Geräte fragen von selbst nach dem neuen Kennwort. Sagt das Werkzeug, dass
das Zertifikat neu ist, muss man die Seite auf jedem Gerät neu laden und den Fingerabdruck noch
einmal vergleichen.

- Eine fremde Adresse in der Adresszeile lehnt der Service ab. Ändert sich die IP-Adresse
  des Rechners oft, den Namen mit `.local` benutzen.
- Nach fünf verschiedenen falschen Kennwörtern ist die Anmeldung 60 s gesperrt, danach jedes
  Mal doppelt so lang. Wer schon zusieht, merkt davon nichts. Ein Gerät, das sein Kennwort
  kennt, meldet sich nach der Sperre von selbst wieder an.
- „Diagnose" zeigt unter „Zusehen im Netz", ob der Zugang offen ist und sonst den Grund.
  Ein Fehler darin hält die Maschine nicht auf. Der Service versucht es alle 30 s noch einmal.
- Nach einem Update laden sich offene Seiten auf anderen Geräten von selbst neu.
- Wer `lan-access.toml` von Hand ändert: Unter `address` steht eine IPv4-Adresse, kein Name.
- Zurücknehmen: `/etc/xoriancnc/lan-access.toml` und `lan-access.pem` löschen, Service neu
  starten.

Aus der Ferne bedienen ist nicht vorgesehen. Den Simulator kann man über einen SSH-Tunnel
bedienen, siehe [README](../../README.md#von-einem-anderen-rechner-aus). An einer echten
Maschine muss man danebenstehen.

## Eigene HAL-Zeilen

Zusätzliche Verdrahtung, etwa für eine Bremse oder ein Handrad, steht in
`/etc/xoriancnc/custom.hal`. Sie folgt unverändert auf das, was der Starter aus dem Profil
erzeugt, und gilt nur für Profile mit einer Karte. LinuxCNC führt sie mit Systemrechten
aus. Deshalb müssen Datei und Ordner root gehören:

```bash
sudo install -m 0644 -o root -g root custom.hal /etc/xoriancnc/custom.hal
```

LinuxCNC lädt keinen Baustein zweimal. Diese gehören schon der Steuerung und fehlen deshalb für
eigene Zeilen: `flipflop`, `logic`, `oneshot`, `watchdog`, `mux2`, `mux4`, `sum2`, `wcomp`, `limit2`, `near`,
`bitslice` und bei einem Taster oder Messtaster `timedelay`.

Z führt immer über die Z-Sperre des [Probelaufs](steuerung.md#probelauf). Wer den Sollwert dieser Achse selbst
verdrahtet, umgeht sie. Der Probelauf merkt das und schaltet die Maschine aus.

Kann jemand anders sie ändern oder ist sie nur ein Verweis auf eine andere Datei, startet
die Steuerung nicht und sagt warum. Steht darin ein Fehler, nennt die Meldung seine Zeile.

SAFETY: Diese Zeilen können die Freigabekette umgehen. Jede Änderung wie eine Änderung an
der Verdrahtung behandeln und nach
[`hardware-inbetriebnahme.md`](hardware-inbetriebnahme.md) neu abnehmen.

## Was der Service nicht darf

Das Programm und alles unter `/etc/xoriancnc` gehört root. Der Service schreibt nur in seine eigenen Daten und auf
USB-Sticks, und er kann sich keine Rechte verschaffen. Das erzwingt systemd. Gebaut wird unter dem Konto `xorian-build`, das
nichts besitzt.

LinuxCNC läuft unter einem anderen Konto. Der Service schickt ihm Angaben, nie Dateien, die LinuxCNC ausführt. Wer den Service
übernimmt, kann die Maschine bedienen, aber nicht den Rechner.

Modbus-Telemetrie, Diagnose und Health sind Beobachtungskanäle und ersetzen weder
Hardware-Not-Aus noch Spindelfreigabe.

## Wenn etwas nicht geht

Zuerst fragen, was läuft:

```bash
sudo xoriancnc status
```

Was die Dienste zuletzt gesagt haben:

```bash
journalctl -b -n 100 -u xoriand -u 'xorian-machine@*' -u xorian-screen
```

| Was zu sehen ist | Was hilft |
|---|---|
| Der Bildschirm sagt länger als zwei Minuten, dass die Steuerung nicht zu erreichen ist | die beiden Befehle oben. Seit dem letzten Update? `sudo xoriancnc rollback` |
| „Die Maschine ist nicht ausgeschaltet“ | am Bildschirm **„Stopp“** und **„Maschine ausschalten“**, dann noch einmal |
| „Der Service antwortet nicht und endet nicht“ | nachsehen, ob Achsen und Spindel stehen, dann der Befehl aus der Meldung |
| „Der neue Stand ließ sich nicht holen“ | das Netz prüfen. Die alte Version läuft weiter |
| „Zum Bauen fehlt Platz“ | `sudo apt clean`, alte Programme löschen |
| Der Echtzeitkernel läuft laut `status` nicht | `sudo reboot`. Bleibt es dabei: `sudo xoriancnc update` oder die Installation noch einmal |

Das Systemjournal behält höchstens 200 MiB und 30 Tage. Das Protokoll der Steuerung liegt getrennt davon, nach Monaten
geteilt, unter `/var/lib/xoriancnc/.xoriancnc/log`.

Zum Herunterfahren die Maschine ausschalten und dann `sudo poweroff`. Der Service hält vorher an und schaltet aus, falls noch
etwas läuft. **Niemals während einer Bearbeitung.**

## Eine Installation von vor Version 0.15

`install.sh` erkennt sie, beendet sie bei ausgeschalteter Maschine und stellt ihr Programm nach `/opt/xoriancnc-before-0.15`.
Die Daten bleiben. Das Fenster mit Chromium und die automatische Anmeldung am Desktop verschwinden. Es ist ein Wechsel ohne
Probezeit: Startet die neue Version nicht, hilft das Journal.

`git pull` und `update.sh` gibt es danach nicht mehr.

## Am echten Rechner zu prüfen

Ausprobiert ist alles in virtuellen Maschinen. Auf einem echten Rechner gehört dazu:

1. Nach `sudo reboot` zeigt der Bildschirm die Steuerung, und `sudo xoriancnc status` nennt den Echtzeitkernel.
2. Die 3D-Vorschau dreht sich flüssig. Wie das Fenster zeichnet, steht im Journal von `xorian-screen`.
3. Finger und Maus treffen, was sie sollen. Ein zweiter Bildschirm ist nicht vorgesehen.
4. Der Bildschirm bleibt an, auch nach Stunden.
5. Ein Stick erscheint, wenn man ihn einsteckt.
6. `sudo xoriancnc update` und `sudo xoriancnc rollback` gelingen.
7. Die Schwankung des Echtzeitkernels (`latency-histogram`), siehe [Hardware-Checkliste](hardware-inbetriebnahme.md).
