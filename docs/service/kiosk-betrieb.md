# Kiosk-Betrieb auf Ubuntu 24

Diese Anleitung installiert XorianCNC als lokale Kiosk-Oberfläche auf einem
Maschinenrechner mit bereits installiertem LinuxCNC. Sie ersetzt weder die
Hardware-Checkliste noch eine qualifizierte Sicherheitsabnahme:
[`hardware-inbetriebnahme.md`](hardware-inbetriebnahme.md) bleibt vor jedem
realen Betrieb verbindlich.

## Voraussetzungen

- Ubuntu 24.04 mit GDM, LinuxCNC und dessen Gruppe `realtime`
- Python 3.11+, Node.js 22+, pnpm, Git und curl
- Chromium (`chromium` oder `chromium-browser`), `xset` und `unclutter`
- ein Clone dieses Repositorys an einem für den Benutzer `xorian` lesbaren,
  dauerhaften Ort, empfohlen: `/opt/xoriancnc`

Node.js und pnpm werden nur beim Bauen der Oberfläche benötigt. Im normalen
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
nötig), baut Python-Umgebung und UI, installiert die beiden systemd-Units und
die Journald-Grenzen, richtet GDM-Autologin ein und startet Dienst und Kiosk.
Die ursprüngliche GDM-Datei wird einmalig als
`/etc/gdm3/custom.conf.xoriancnc-backup` gesichert. Autologin gewährt jeder
Person mit physischem Zugang eine angemeldete Bedienersitzung; der Rechner ist
deshalb als Einzelzweck-Maschinenrechner zu betreiben.

Für ein anderes Profil vor der Installation bewusst den absoluten Pfad
angeben:

```bash
sudo XORIAN_PROFILE=/opt/xoriancnc/profiles/meine-maschine.toml deploy/install.sh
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

`update.sh` liest zuerst Health. Nur wenn die Maschine bereit, ausgeschaltet oder
im Not-Aus ist, geht es weiter. Sonst bricht es mit einer klaren Meldung ab, auch
bei nicht bereitem Service.
Erst danach stoppt es den Kiosk, zieht mit `git pull --ff-only` den Stand,
installiert Service-Abhängigkeiten, baut das UI neu, startet `xoriand`, wartet
auf Health und startet den Kiosk wieder.

Ein manuelles Stoppen des Service ist kein normaler Bedienweg. Falls es für
Wartung nötig ist, Programm zuvor sicher stoppen und dann `systemctl stop
xoriand.service` verwenden. Der Service behandelt SIGTERM als Shutdown:
kontinuierliche Jogs und ein möglicher Programmlauf werden abgebrochen, die
Maschine wird ausgeschaltet, dann endet LinuxCNC. Auch ein Absturz des Service
hält die Achsen an, das ist aber kein Bedienweg: systemd beendet dabei nur den
Service selbst (`KillMode=process`), alles Übrige räumt der Maschinenprozess auf.
Niemals den Rechner während einer Bearbeitung ausschalten.

## Netzwerk und bekannte Grenzen

`profiles/sim.toml` und der Standard ohne `[network]` binden ausschließlich
an `127.0.0.1`. Eine Freigabe etwa als
`[network] bind_address = "192.168.1.20"` oder `0.0.0.0` ist eine bewusste
LAN-Öffnung und verlangt zusätzlich `/etc/xoriancnc/lan-access.toml` mit
einem scrypt-PIN-Hash und Modus `0600`. Der Kiosk auf localhost bleibt ohne
Anmeldung Bedienen-Rolle. LAN-Clients melden sich als Beobachten oder Bedienen
an; Beobachten erhält Status/Vorschau, aber keine Maschinenkommandos.

Die PIN wird ausschließlich interaktiv gehasht und lokal abgelegt; sie gehört
nicht in ein Profil, eine Shell-Historie oder das Repository. Nach der
bewussten Änderung der Bind-Adresse die Freigabe als Dienstbenutzer erzeugen
und danach den Service neu starten:

```bash
cd /opt/xoriancnc
sudo -u xorian .venv/bin/python deploy/configure-lan-access.py
sudo systemctl restart xoriand.service
```

Das Werkzeug fragt die PIN zweimal ab, schreibt nur einen scrypt-Hash nach
`/etc/xoriancnc/lan-access.toml` und setzt den Modus `0600`. Ohne diese Datei
startet ein bewusst ins LAN gebundenes Profil absichtlich nicht.

Die Freigabe bedeutet weiterhin Maschinensteuerung. TLS, Zertifikate,
Firewall und Netztrennung liegen beim Betreiber; die PIN ersetzt diese
Schutzmaßnahmen nicht und ist kein Fernzugriffskonzept. Modbus-Telemetrie,
Diagnose und Health sind Beobachtungskanäle und ersetzen weder Hardware-
Not-Aus noch Spindelfreigabe.

## Am Zielsystem zu prüfen

- GDM-Autologin startet nach einem vollständigen Neustart tatsächlich den
  Benutzer `xorian`; vorhandene lokale Anmelde- und Unternehmensrichtlinien
  dürfen nicht unbeabsichtigt überschrieben sein.
- Das verwendete Chromium kann aus der systemd-Unit auf die X11-Sitzung
  `DISPLAY=:0` zugreifen. Ubuntu-Snap-, GPU- und Mehrschirm-Konfigurationen
  können zusätzliche lokale Einstellungen benötigen.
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
