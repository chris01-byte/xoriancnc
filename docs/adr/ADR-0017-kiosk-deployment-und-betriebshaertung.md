# ADR-0017: Kiosk-Deployment und Betriebshärtung

**Status:** abgelöst durch [ADR-0033](ADR-0033-ubuntu-2604-installation-bildschirm-update.md)
seit 2027-01-02; davor seit 2026-12-23 geändert durch
[ADR-0023](ADR-0023-maschinenprozess-als-display-programm.md): Der Kiosk wartet nur
noch auf einen erreichbaren Service, nicht auf eine bereite Steuerung, und systemd
beendet nur den Service selbst (`KillMode=process` statt `mixed`); seit 2026-12-26 geändert durch
[ADR-0028](ADR-0028-rechte-ueber-schluessel-im-netz-nur-beobachten.md): Das Programm gehört root,
der Dienst schreibt nur in seinen Datenordner, und ein Zugang im Netz steht nicht mehr im Profil

**Datum:** 2026-07-11

## Kontext

XorianCNC soll auf Ubuntu 24 mit installiertem LinuxCNC wie ein einzelnes
Maschinengerät starten. Bisher stellt der Service API und WebSocket bereit,
das Vite-Frontend läuft jedoch getrennt im Entwicklungsserver. Im Betrieb
wären damit zwei Netzwerkprozesse und ein nicht überprüfbarer Kiosk-Start
nötig. Der Start und ein Update müssen außerdem erkennen, ob LinuxCNC wirklich
bereit ist und dürfen keinen fortsetzbaren Programmlauf trennen.

## Entscheidung

Der bestehende `aiohttp`-Service liefert den gebauten Vite-Ordner unter `/`
aus. Es kommt dafür keine neue Python-Laufzeitabhängigkeit hinzu; `/ws` und
`/api/v1/*` behalten auf demselben Port Vorrang. `GET /api/v1/health` liefert
schema-validiert Service-, LinuxCNC- und Linkzustände sowie ausschließlich den
Programmzustand. Es antwortet nur bei `service: ready` mit `200`; ein
getrennter oder fehlerhafter LinuxCNC-Link liefert denselben Vertragskörper mit
`503`. Damit wartet der Kiosk auf tatsächliche Bereitschaft und `update.sh`
verweigert `running`, `paused` und `tool_change`.

`xoriand.service` ist ein **System-Service**, läuft aber ausdrücklich nicht
als root, sondern als dedizierter Benutzer `xorian` in den Gruppen
`realtime` und `dialout`. `LimitRTPRIO` und `LimitMEMLOCK` unterstützen die
LinuxCNC-Echtzeitvoraussetzungen, ohne den Service mit root-Rechten auszuführen.
Beim Stop wird zuerst der Python-Hauptprozess signalisiert (`KillMode=mixed`):
der Machine-Service ruft seinen sicher markierten Program-Abbruch auf und
beendet danach LinuxCNC geordnet. `xorian-kiosk.service` startet Chromium als
derselbe Benutzer nach Display-Manager und erfolgreichem Health-Check. Die
Installation richtet auf dem vorgesehenen Einzelzweckrechner GDM-Autologin,
X11-Kiosk, DPMS-/Bildschirmschoner-Deaktivierung und `unclutter` ein.

Der Service bindet durch `[network].bind_address = "127.0.0.1"` nur an
localhost. Eine IPv4-LAN-Adresse oder `0.0.0.0` ist möglich, aber eine
ausdrückliche Profiländerung mit dokumentiertem Warnhinweis: Die Steuerung ist
unauthentifiziert. Journald erhält feste Speicher- und Aufbewahrungsgrenzen.

`shellcheck` ist als externe Entwicklungsabhängigkeit (Ubuntu-Paket
`shellcheck`) verbindlich für alle Shell-Skripte in `deploy/`; es ist keine
Laufzeitabhängigkeit des Machine-Service.

## Konsequenzen

- Im Auslieferungsbetrieb hält allein `xoriand` Port 8400; Node.js und pnpm
  werden ausschließlich beim Build durch Install/Update benötigt.
- `install.sh --dry-run` zeigt alle vorgesehenen Änderungen ohne sie
  auszuführen. Install und Update laufen mit root-Rechten, die Prozesse selbst
  nicht.
- GDM-/X11-/Chromium-Details und die Realtime-Wirkung hängen vom Zielsystem ab
  und bleiben explizite Punkte der Betriebs- und Hardwareabnahme.
- Authentifizierung, Mehrbenutzer- und Fernzugriff bleiben außerhalb des
  Umfangs. Eine LAN-Freigabe ohne zusätzliche Netzabsicherung ist nicht
  vertretbar.
