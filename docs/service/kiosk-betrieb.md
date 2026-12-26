# Kiosk-Betrieb

Diese Anleitung installiert XorianCNC als lokale Kiosk-Oberfläche auf einem
Maschinenrechner mit bereits installiertem LinuxCNC. Sie ersetzt weder die
Hardware-Checkliste noch eine qualifizierte Sicherheitsabnahme:
[`hardware-inbetriebnahme.md`](hardware-inbetriebnahme.md) bleibt vor jedem
realen Betrieb verbindlich.

> **Entwurf.** Installation, Dienst und Update sind auf Ubuntu 26.04 ausprobiert, ohne Bildschirm und ohne Karte.
> Der Teil mit GDM und Chromium stammt noch aus der Zeit von Ubuntu 24.04 und ist dort wie hier ungeprüft. Ihn
> ersetzt LP-15.

## Voraussetzungen

- Ubuntu 26.04 mit GDM und LinuxCNC
- Python 3.11+ mit dem Paket `python3-venv`, Node.js 22+ mit npm, Git, curl und openssl
- Chromium (`chromium` oder `chromium-browser`), `xset` und `unclutter`
- ein Clone dieses Repositorys unter `/opt/xoriancnc`. In den Ordnern von Benutzern
  (`/home`, `/root`) sieht der Dienst ihn nicht

Node.js und npm werden nur beim Bauen der Oberfläche benötigt. Im normalen
Maschinenbetrieb hält ausschließlich `xoriand` den lokalen Port 8400; Chromium
greift auf `http://127.0.0.1:8400/` zu.

## Installation

Prüfe zuerst ohne Änderungen, welche Voraussetzungen und Aktionen der
Installer erkennt:

```bash
cd /opt/xoriancnc
sudo deploy/install.sh --dry-run
```

Der Trockenlauf darf auch auf einem Entwicklungssystem fehlende Zielsystem-
Voraussetzungen nennen; er verändert nichts. Auf dem vorbereiteten
Maschinenrechner führt der folgende Befehl den idempotenten Installationslauf
aus:

```bash
sudo deploy/install.sh
```

Der Installer legt den nicht privilegierten Benutzer `xorian` an (falls
nötig), gibt das Programm root, baut Python-Umgebung und UI, installiert die beiden
systemd-Units, die Regeln für Chromium und die Journald-Grenzen, richtet
GDM-Autologin ein und startet Dienst und Kiosk. Welche Fassung der Python-Bausteine er
nimmt, steht in `service/constraints.txt`.

Profile, Nullpunkte, Werkzeuge, Programme und Protokoll liegen unter
`/var/lib/xoriancnc/.xoriancnc`. Aus einer älteren Installation
(`/home/xorian/.xoriancnc`) übernimmt der Installer sie einmal, erst nachdem der alte
Dienst steht. Reicht der Platz nicht, bricht er ab, und die alte Fassung läuft weiter.
Das Original bleibt liegen.

Die ursprüngliche GDM-Datei wird einmalig als
`/etc/gdm3/custom.conf.xoriancnc-backup` gesichert. Autologin gewährt jeder
Person mit physischem Zugang eine angemeldete Bedienersitzung; der Rechner ist
deshalb als Einzelzweck-Maschinenrechner zu betreiben.

Für ein anderes Profil vor der Installation bewusst den absoluten Pfad
angeben:

```bash
sudo env XORIAN_PROFILE=/opt/xoriancnc/profiles/meine-maschine.toml deploy/install.sh
```

## Dienststatus und Logs

```bash
systemctl status xoriand.service
systemctl status xorian-kiosk.service
curl --fail http://127.0.0.1:8400/api/v1/health
journalctl -u xoriand.service -u xorian-kiosk.service -f
```

Der Health-Vertrag steht in
[`docs/api/health.schema.json`](../api/health.schema.json). `200` mit
`service: ready` bedeutet, dass die Steuerung bereit ist. `503` heißt, dass sie
noch startet oder ausgefallen ist, die Ursache steht in `cause`. Der Kiosk startet
auch dann, denn die Oberfläche zeigt, was fehlt. `activity` wird nur für die
sichere Update-Sperre gemeldet und ist keine Steuerfreigabe.

Start, Ausfall, Neustart und das Protokoll des Service beschreibt
[`steuerung.md`](steuerung.md).

Die Datei `deploy/journald/xoriancnc.conf` begrenzt das Systemjournal auf
200 MiB, einzelne Dateien auf 25 MiB und die Aufbewahrung auf 30 Tage. Diese
Grenzen gelten für das lokale Systemjournal, nicht nur für XorianCNC.

## Update und geordnetes Herunterfahren

Vor einem Update Maschine sicher anhalten und das Programm mit der Oberfläche
beenden. Dann:

```bash
cd /opt/xoriancnc
sudo deploy/update.sh
```

So läuft es ab:

1. Ruht die Maschine nicht (bereit, ausgeschaltet oder im Not-Aus), endet `update.sh` hier.
2. Es zieht mit `git pull --ff-only` den Stand, baut die neue Fassung neben der alten und
   probiert, ob sie mit dem gespeicherten Profil starten kann. Das dauert Minuten. So lange
   laufen Dienst und Bildschirm der alten Fassung weiter, mit „Stopp".
3. Es fragt noch einmal, ob die Maschine ruht. Fährt sie inzwischen, endet es hier.
4. Es hält den Dienst an, tauscht die Fassungen, startet Dienst und Kiosk und wartet, bis die
   Steuerung bereit ist. Das dauert wenige Sekunden. Was auch dabei scheitert, der Dienst
   startet wieder.

Bis Schritt 3 ändert ein Abbruch nichts, auch keiner mit `Strg+C`.

Ist die Steuerung ausgefallen oder antwortet der Dienst nicht, weiß niemand, ob die
Maschine steht. Dann nennt `update.sh` den Ausweg: selbst nachsehen, den Dienst mit
`systemctl stop xoriand.service` anhalten und noch einmal beginnen.

Sagt `update.sh` am Ende, dass sich die Einrichtung des Rechners geändert hat, danach
noch einmal `install.sh` ausführen, mit demselben Profil wie beim ersten Mal. Dasselbe
gilt für eine Installation aus der Zeit vor LP-8: Dort zuerst `git pull`, dann gleich
`install.sh`. Läuft der Service, fragt auch `install.sh` zweimal, ob die Maschine ruht.

Gilt das aktive Profil nach einem Update nicht mehr, bleibt der Bildschirm an und nennt den
Grund. Unter „Konfiguration" dann eine Kopie berichtigen und aktivieren.

Ein manuelles Stoppen des Service ist kein normaler Bedienweg. Falls es für
Wartung nötig ist, Programm zuvor sicher stoppen und dann `systemctl stop
xoriand.service` verwenden. Der Service behandelt SIGTERM als Shutdown:
kontinuierliche Jogs und ein möglicher Programmlauf werden abgebrochen, die
Maschine wird ausgeschaltet, dann endet LinuxCNC. Auch ein Absturz des Service
hält die Achsen an, das ist aber kein Bedienweg: systemd beendet dabei nur den
Service selbst (`KillMode=process`), alles Übrige räumt der Maschinenprozess auf.
Niemals den Rechner während einer Bearbeitung ausschalten.

## Wer bedienen darf

Bedienen darf nur, wer den Zugangsschlüssel des Service kennt
([ADR-0028](../adr/ADR-0028-rechte-ueber-schluessel-im-netz-nur-beobachten.md)). Der Kiosk
bekommt ihn von allein: Er öffnet die Startseite, die der Service unter
`/var/lib/xoriancnc/.xoriancnc/access/start.html` ablegt. Der Schlüssel gilt, bis der
Rechner neu startet.

Ein zweites Fenster am selben Rechner braucht die Adresse mit Schlüssel:

```bash
sudo -u xorian env HOME=/var/lib/xoriancnc /opt/xoriancnc/.venv/bin/python -m xoriand --show-link
```

Die Adresse nicht weitergeben und nicht in ein Skript schreiben. Soll ein Schlüssel sofort
ungültig werden, den Ordner `/var/lib/xoriancnc/.xoriancnc/access` löschen und Service und
Kiosk neu starten, bei ausgeschalteter Maschine.

Der Kiosk zeigt nur die eigene Oberfläche. Das legt
`/etc/chromium/policies/managed/xoriancnc.json` fest, und zwar für jedes Chromium auf
diesem Rechner. „Protokoll speichern" legt die Datei im Kiosk unter
`/home/xorian/Downloads` ab. Dieselben Zeilen stehen, nach Monaten geteilt, unter
`/var/lib/xoriancnc/.xoriancnc/log`.

## Zusehen im Netz

Andere Geräte können zusehen, mehr nicht: kein Kommando, auch kein „Stopp". Einrichten:

```bash
sudo /opt/xoriancnc/deploy/configure-lan-access.py
sudo systemctl restart xoriand.service
```

Den Service nur bei ausgeschalteter Maschine neu starten. Das Werkzeug fragt nach den
Namen des Rechners und nach einem Kennwort mit mindestens acht Zeichen, erzeugt ein
Zertifikat und zeigt dessen Fingerabdruck. Danach öffnen andere Geräte
`https://<Name>:8443`. Beim ersten Mal warnt der Browser, weil das Zertifikat selbst
ausgestellt ist: Fingerabdruck vergleichen, dann fortfahren. Das Zertifikat gilt gut zwei
Jahre, danach das Werkzeug noch einmal ausführen.

- Eine fremde Adresse in der Adresszeile lehnt der Service ab. Ändert sich die IP-Adresse
  des Rechners oft, den Namen mit `.local` benutzen.
- Nach fünf verschiedenen falschen Kennwörtern ist die Anmeldung 60 s gesperrt, danach jedes
  Mal doppelt so lang. Wer schon zusieht, merkt davon nichts. Ein Gerät, das sein Kennwort
  kennt, meldet sich nach der Sperre von selbst wieder an.
- „Diagnose" zeigt unter „Zusehen im Netz", ob der Zugang offen ist und sonst den Grund.
  Ein Fehler darin hält die Maschine nicht auf. Der Service versucht es alle 30 s noch einmal.
- Zurücknehmen: `/etc/xoriancnc/lan-access.toml` und `lan-access.pem` löschen, Service neu
  starten.

Aus der Ferne bedienen ist nicht vorgesehen. Den Simulator kann man über einen SSH-Tunnel
bedienen, siehe [README](../../README.md#von-einem-anderen-rechner-aus). An einer echten
Maschine muss man danebenstehen.

## Eigene HAL-Zeilen

Zusätzliche Verdrahtung, etwa für eine Bremse oder ein Handrad, steht in
`/etc/xoriancnc/custom.hal`. Sie folgt unverändert auf das, was der Service aus dem Profil
erzeugt, und gilt nur für Profile mit einer Karte. LinuxCNC führt sie mit Systemrechten
aus. Deshalb müssen Datei und Ordner root gehören:

```bash
sudo install -m 0644 -o root -g root custom.hal /etc/xoriancnc/custom.hal
```

Kann jemand anders sie ändern oder ist sie nur ein Verweis auf eine andere Datei, startet
die Steuerung nicht und sagt warum.

SAFETY: Diese Zeilen können die Freigabekette umgehen. Jede Änderung wie eine Änderung an
der Verdrahtung behandeln und nach
[`hardware-inbetriebnahme.md`](hardware-inbetriebnahme.md) neu abnehmen.

## Was der Dienst nicht darf

Das Programm unter `/opt/xoriancnc` und alles unter `/etc/xoriancnc` gehört root. Der
Dienst schreibt nur nach `/var/lib/xoriancnc`, das erzwingt systemd. Gebaut wird bei
Installation und Update unter dem Benutzerkonto `xorian-build`, das nichts besitzt.

**Grenze:** Der Echtzeitteil von LinuxCNC (`rtapi_app`) läuft mit Systemrechten und lädt
Module aus jedem Ordner. Wer das Konto `xorian` übernimmt, kommt darüber an den ganzen
Rechner. Das schließt erst LP-15 mit zwei getrennten Diensten. Bis dahin gehört auf diesen
Rechner kein weiteres Programm unter diesem Konto.

Modbus-Telemetrie, Diagnose und Health sind Beobachtungskanäle und ersetzen weder
Hardware-Not-Aus noch Spindelfreigabe.

## Am Zielsystem zu prüfen

- GDM-Autologin startet nach einem vollständigen Neustart tatsächlich den
  Benutzer `xorian`; vorhandene lokale Anmelde- und Unternehmensrichtlinien
  dürfen nicht unbeabsichtigt überschrieben sein.
- Das verwendete Chromium kann aus der systemd-Unit auf die X11-Sitzung
  `DISPLAY=:0` zugreifen. GPU- und Mehrschirm-Konfigurationen können zusätzliche
  lokale Einstellungen benötigen.
- Chromium als Snap, wie Ubuntu es mitbringt, darf Ordner unter `/var/lib` nicht
  lesen, also weder die Startseite noch seinen eigenen Datenordner. Damit startet der
  Kiosk nicht. LP-15 ersetzt ihn.
- Bildschirm bleibt wach: DPMS, Bildschirmschoner und Mauszeiger verhalten
  sich im echten Kiosk wie erwartet. `unclutter` versteckt den Zeiger nur in
  der X11-Sitzung; Wayland ist hierfür in der GDM-Konfiguration abzuschalten.
- Der Benutzer `xorian` besitzt wirksam `realtime`-/`dialout`-Rechte und
  LinuxCNC startet mit den erforderlichen Echtzeitgrenzen. Das ist keine
  automatische Realtime- oder Sicherheitsprüfung.
- Die Konfigurationsansicht darf ein Mesa-Board nur als erreichbar erkennen.
  Board-Variante, Firmwarestand, Pinbelegung und die tatsächliche Wirkung von
  Endschaltern müssen am angeschlossenen Zielsystem gegen die vorgesehene
  Hardware geprüft werden; eine positive Erkennung ist keine Freigabe für
  Bewegung oder Produktion.
- Danach die vollständige reale
  [`Hardware-Inbetriebnahme`](hardware-inbetriebnahme.md) durchführen,
  einschließlich Not-Aus, Endschaltern, Richtungen und Modbus bei stehender
  Maschine.
