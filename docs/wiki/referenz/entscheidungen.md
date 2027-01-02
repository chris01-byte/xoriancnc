# Architekturentscheidungen

<!-- Erzeugt von tools/build_wiki.py aus docs/adr/. Nicht von Hand ändern. -->

*Erzeugt aus `docs/adr/`. [Zur Startseite des Wikis](../README.md)*

Jede Entscheidung steht mit Grund und verworfenen Wegen in einer eigenen Datei (ADR). Bei
„abgelöst“ gilt die genannte neuere.

| Nr. | Entscheidung | Datum | Stand |
|---|---|---|---|
| 0001 | [Drei-Schichten-Architektur](../../adr/ADR-0001-drei-schichten-architektur.md) | 2026-07-10 | angenommen |
| 0002 | [WebSocket/JSON als Protokoll zwischen UI und Service](../../adr/ADR-0002-websocket-json-protokoll.md) | 2026-07-10 | angenommen, ergänzt durch ADR-0034 (lesbare Felder, Warteschlangen, Alter der Werte) |
| 0003 | [TOML-Maschinenprofile statt direkter INI/HAL-Pflege](../../adr/ADR-0003-toml-maschinenprofile.md) | 2026-07-10 | angenommen, geändert durch [ADR-0028](../../adr/ADR-0028-rechte-ueber-schluessel-im-netz-nur-beobachten.md): `[custom_hal]` gibt es im Profil nicht mehr |
| 0004 | [Web-Frontend im Kiosk-Modus, Hybrid-Bedienung](../../adr/ADR-0004-web-kiosk-frontend.md) | 2026-07-10 | angenommen, die Regel zu den Tastenkürzeln geändert durch ADR-0035 |
| 0005 | [Projektname XorianCNC und Namensschema](../../adr/ADR-0005-name-xoriancnc.md) | 2026-07-10 | angenommen |
| 0006 | [Serverseitige Bahnvorschau über den LinuxCNC-Interpreter](../../adr/ADR-0006-serverseitige-bahnvorschau.md) | 2026-07-10 | angenommen, ergänzt durch ADR-0026 (eigener Prozess, Startlage, Startprüfung) |
| 0007 | [Geführter Einrichtungsassistent statt Konfigurationsdateien-Handarbeit](../../adr/ADR-0007-einrichtungsassistent.md) | 2026-07-10 | angenommen, die Schrittfolge abgelöst durch ADR-0042 |
| 0008 | [Python-Laufzeitabhängigkeiten des Machine-Service](../../adr/ADR-0008-python-laufzeitabhaengigkeiten-service.md) | 2026-07-10 | angenommen |
| 0009 | [Kopflose LinuxCNC-Simulator-Sitzung mit HALUI](../../adr/ADR-0009-headless-linuxcnc-simulator.md) | 2026-07-10 | abgelöst durch [ADR-0023](../../adr/ADR-0023-maschinenprozess-als-display-programm.md) |
| 0010 | [Präzisierung des Kommandovertrags vor Meilenstein 2](../../adr/ADR-0010-command-contract-milestone-2.md) | 2026-07-10 | angenommen, geändert durch [ADR-0025](../../adr/ADR-0025-zustandsmodell-und-kommandos-im-maschinenprozess.md): Die Zulässigkeit prüft der Maschinenprozess gegen `activity` |
| 0011 | [Statusfeld `busy` für die UI-Spiegelung](../../adr/ADR-0011-status-busy-fuer-ui-spiegelung.md) | 2026-07-10 | abgelöst durch [ADR-0025](../../adr/ADR-0025-zustandsmodell-und-kommandos-im-maschinenprozess.md) |
| 0012 | [React/Vite-Toolchain für `xorian-ui`](../../adr/ADR-0012-react-vite-ui-toolchain.md) | 2026-07-10 | angenommen |
| 0013 | [Programm-API, Vorschau-Frische und gemeinsamer HTTP/WS-Server](../../adr/ADR-0013-programm-api-und-vorschau.md) | 2026-07-10 | angenommen, ergänzt durch ADR-0026 (Laufkopie, `program.check`, eigener Prozess) |
| 0014 | [Persistente Werkzeugtabelle und quittierter Werkzeugwechsel](../../adr/ADR-0014-werkzeugtabelle-und-werkzeugwechsel.md) | 2026-07-11 | angenommen, geändert durch ADR-0034 (die offene Anforderung und die Prüfsumme der Tabelle stehen im Status, die Ereignisse `tool_change_request` und `tool_table_changed` entfallen) und durch ADR-0027 (`tool_change.confirm` mit Werkzeugnummer statt `event.ack`, Z fährt vorher hoch) |
| 0015 | [Geschlossene Mesa-Profile und beobachtbare Diagnose](../../adr/ADR-0015-mesa-profile-und-diagnose.md) | 2026-07-11 | angenommen, geändert durch [ADR-0028](../../adr/ADR-0028-rechte-ueber-schluessel-im-netz-nur-beobachten.md): `[custom_hal]` gibt es im Profil nicht mehr |
| 0016 | [Lesender Modbus-RTU-Poller für Spindeltelemetrie](../../adr/ADR-0016-modbus-rtu-spindeltelemetrie.md) | 2026-07-11 | angenommen, geändert durch ADR-0034 (jeder Messwert wird geprüft) |
| 0017 | [Kiosk-Deployment und Betriebshärtung](../../adr/ADR-0017-kiosk-deployment-und-betriebshaertung.md) | 2026-07-11 | abgelöst durch [ADR-0033](../../adr/ADR-0033-ubuntu-2604-installation-bildschirm-update.md) seit 2027-01-02; davor seit 2026-12-23 geändert durch [ADR-0023](../../adr/ADR-0023-maschinenprozess-als-display-programm.md): Der Kiosk wartet nur noch auf einen erreichbaren Service, nicht auf eine bereite Steuerung, und systemd beendet nur den Service selbst (`KillMode=process` statt `mixed`); seit 2026-12-26 geändert durch [ADR-0028](../../adr/ADR-0028-rechte-ueber-schluessel-im-netz-nur-beobachten.md): Das Programm gehört root, der Dienst schreibt nur in seinen Datenordner, und ein Zugang im Netz steht nicht mehr im Profil |
| 0018 | [Profilverwaltung und kontrollierte Aktivierung](../../adr/ADR-0018-profilverwaltung-und-kontrollierte-aktivierung.md) | 2026-07-11 | angenommen; seit 2026-12-23 läuft die Aktivierung im Hintergrund, ohne WebSocket-Verbindungen zu trennen ([ADR-0023](../../adr/ADR-0023-maschinenprozess-als-display-programm.md)) |
| 0019 | [Service-geführte Antastzyklen und getrennte Ergebnisübernahme](../../adr/ADR-0019-antastzyklen-und-messtaster.md) | 2026-07-11 | abgelöst durch [ADR-0031](../../adr/ADR-0031-antasten-mit-absoluten-zielen.md) (2026-12-31) |
| 0020 | [Arbeitskopie und expliziter Probelauf](../../adr/ADR-0020-programm-arbeitskopie-und-probelauf.md) | 2026-07-11 | abgelöst. Arbeitskopie und `dry_run` durch Laufkopie, Startprüfung und `mode` (ADR-0026), der Probelauf durch die Z-Sperre (ADR-0032). Die alte Umsetzung war seit 2026-12-23 gesperrt und ist mit ADR-0025 gelöscht |
| 0021 | [Bewusste LAN-Freigabe und Rollen](../../adr/ADR-0021-lan-freigabe-und-rollen.md) | 2026-07-11 | abgelöst durch [ADR-0028](../../adr/ADR-0028-rechte-ueber-schluessel-im-netz-nur-beobachten.md). Weiter gilt nur der Abschnitt „LinuxCNC selbst ist nicht im Netz" |
| 0022 | [GPL-Lizenzierung und Drittlizenzen](../../adr/ADR-0022-gpl-lizenzierung-und-drittlizenzen.md) | 2026-07-11 | angenommen |
| 0023 | [Maschinenprozess als DISPLAY-Programm von LinuxCNC](../../adr/ADR-0023-maschinenprozess-als-display-programm.md) | 2026-12-23 | angenommen |
| 0024 | [Freigabekette im HAL](../../adr/ADR-0024-freigabekette-im-hal.md) | 2026-12-23 | angenommen |
| 0025 | [Ein Zustand der Maschine, alle Kommandos im Maschinenprozess](../../adr/ADR-0025-zustandsmodell-und-kommandos-im-maschinenprozess.md) | 2026-12-23 | angenommen |
| 0026 | [Vorschau im eigenen Prozess, Laufkopie und Startprüfung](../../adr/ADR-0026-vorschauprozess-laufkopie-startpruefung.md) | 2026-12-24 | angenommen |
| 0027 | [Werkzeugwechsel mit Z ganz oben und bestätigter Nummer](../../adr/ADR-0027-werkzeugwechsel-z-oben-und-bestaetigung.md) | 2026-12-25 | angenommen |
| 0028 | [Rechte über Schlüssel, im Netz nur Beobachten](../../adr/ADR-0028-rechte-ueber-schluessel-im-netz-nur-beobachten.md) | 2026-12-26 | angenommen |
| 0029 | [Profil 2 nennt Klemmen, Kontakte und Zeiten](../../adr/ADR-0029-profil-2-klemmen-statt-pins.md) | 2026-12-29 | angenommen |
| 0030 | [Nullpunkte und Werkzeuge gehören zur Maschine](../../adr/ADR-0030-daten-gehoeren-zur-maschine.md) | 2026-12-30 | angenommen |
| 0031 | [Antasten mit absoluten Zielen, der Taster ist ein Werkzeug](../../adr/ADR-0031-antasten-mit-absoluten-zielen.md) | 2026-12-31 | angenommen |
| 0032 | [Probelauf mit Z-Sperre im Echtzeitteil, und „Sicher anfahren“](../../adr/ADR-0032-probelauf-mit-z-sperre-sicher-anfahren.md) | 2027-01-01 | angenommen |
| 0033 | [Ubuntu 26.04, drei Konten, eigenes Fenster, Update mit Rückweg](../../adr/ADR-0033-ubuntu-2604-installation-bildschirm-update.md) | 2027-01-02 | angenommen |
| 0034 | [Status Feld für Feld, nachgelieferte Meldungen, Alter der Werte](../../adr/ADR-0034-status-meldungen-und-alter-der-werte.md) | 2026-12-24 | angenommen |
| 0035 | [Fester Rahmen, ein „Stopp", Tastenreihen](../../adr/ADR-0035-fester-rahmen-ein-stopp-tastenreihen.md) | 2026-12-25 | angenommen |
| 0036 | [Gestaltung nach dem Vorbild von CNC-Steuerungen](../../adr/ADR-0036-gestaltung-nach-cnc-steuerungen.md) | 2026-12-25 | angenommen |
| 0037 | [Programme starten nur ohne Verschiebung](../../adr/ADR-0037-programme-starten-ohne-verschiebung.md) | 2026-12-27 | angenommen |
| 0041 | [Einrichtbetrieb für die erste Bewegung](../../adr/ADR-0041-einrichtbetrieb.md) | 2027-01-01 | angenommen |
| 0042 | [Inbetriebnahme mit Nachweis statt Häkchen](../../adr/ADR-0042-inbetriebnahme-mit-nachweis.md) | 2027-01-01 | angenommen |
| 0043 | [„Parken und ausschalten“ als Einstellung im Profil](../../adr/ADR-0043-parken-und-ausschalten.md) | 2027-01-01 | angenommen |
| 0044 | [Niemand überschreibt, was er nicht gesehen hat](../../adr/ADR-0044-niemand-ueberschreibt-ungesehen.md) | 2027-01-02 | angenommen |
