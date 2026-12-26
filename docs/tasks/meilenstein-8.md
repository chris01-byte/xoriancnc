# Meilenstein 8: Kiosk-Deployment und Betriebshärtung

> **Überholt, kein Auftrag mehr.** Dieser Text ist vom Juli 2026 und bleibt nur als Zeitdokument stehen. Was heute
> gilt, steht im [Wiki](../wiki/README.md) und in den [Entscheidungen](../wiki/referenz/entscheidungen.md), was noch
> kommt, im [Lösungskonzept](../loesungskonzept/loesungskonzept.md).

Aufgabe für einen KI-Agenten (Claude Code). Vorher verbindlich lesen:
`AGENTS.md`, ADR-0001–0016 (besonders ADR-0004),
`docs/service/hardware-inbetriebnahme.md`.

## Ziel

XorianCNC läuft auf dem Maschinenrechner wie ein Gerät, nicht wie ein
Entwicklerprojekt: Einschalten ⇒ nach dem Boot steht die Oberfläche im
Vollbild, ohne Terminal, ohne Handgriffe. Zielsystem Ubuntu 24 mit
installiertem LinuxCNC. Alles landet in `deploy/`.

## Anforderungen

1. **Produktions-Build der UI:** `npm run build`-Artefakte werden vom
   Service selbst ausgeliefert (statisches Hosting unter `/`), damit im
   Betrieb genau ein Prozess Netzwerkports hält. Entwurfsentscheidung
   und ggf. Abhängigkeit per ADR.
2. **systemd-Units:** `xoriand.service` (User-Service oder System-Service
   — Entscheidung per ADR mit Begründung; LinuxCNC-Realtime-Anforderungen
   beachten) mit Restart-Policy, Abhängigkeiten, Journal-Logging;
   `xorian-kiosk.service` startet Chromium im Kiosk-Modus auf die lokale
   UI, wartet auf Service-Bereitschaft (Health-Endpunkt, siehe 3).
3. **Health-Endpunkt:** `GET /api/v1/health` (Vertrag + ADR): Service-,
   LinuxCNC- und Linkzustand knapp; dient systemd-Readiness und
   Kiosk-Start.
4. **Installationsskript:** `deploy/install.sh` — idempotent, prüft
   Voraussetzungen (LinuxCNC, Python, Node nur zur Buildzeit), legt
   Verzeichnisse an, installiert Units, richtet Autologin+Kiosk ein
   (Bildschirmschoner/DPMS aus, Mauszeiger ausblenden). Ein
   `deploy/update.sh` zieht Repo-Stand, baut UI neu, startet Dienste
   kontrolliert neu — verweigert Update bei laufendem Programm
   (Abfrage über Health/Status — # SAFETY).
5. **Betriebshärtung:** UI-Zugriff im Auslieferungszustand nur von
   localhost; optionale Freigabe im LAN als dokumentierte, bewusste
   Profil-/Konfigurationsentscheidung mit Warnhinweis (unauthentifizierte
   Maschinensteuerung!). Log-Rotation über journald-Grenzen konfiguriert;
   sauberes Herunterfahren (systemd stop ⇒ Service beendet LinuxCNC
   geordnet, niemals während laufendem Programm ohne Stopp).
6. **Dokumentation:** `docs/service/kiosk-betrieb.md` — Installation,
   Update, Dienststatus prüfen, Logs lesen, bekannte Grenzen. README
   um Kurzverweis ergänzen.
7. **Tests:** Health-Endpunkt (Schema, Zustände), statisches Hosting
   (Index + Asset abrufbar), Update-Verweigerung bei laufendem Programm
   (Fake-Status). Shell-Skripte laufen durch `shellcheck` (per ADR als
   Dev-Abhängigkeit); ein Trockenlauf-Modus (`install.sh --dry-run`)
   listet alle Aktionen ohne Ausführung und wird im Test aufgerufen.

## Rahmenbedingungen

Wie etabliert (Vertrag zuerst, ADRs, Branch `agent/meilenstein-8-*`,
PR „Ready for review", Lockfile, beide Suiten + Linting/Format/tsc
grün). Der Agent kennzeichnet alles, was nur auf echter Zielhardware
verifizierbar ist (Autologin, DPMS, Realtime), ausdrücklich als
„am Zielsystem zu prüfen" in `kiosk-betrieb.md`.

## Abnahmekriterien

- Simulator-Umgebung: `install.sh --dry-run` listet plausibel;
  `xoriand` liefert UI-Build unter `/` aus; Health-Endpunkt antwortet
  korrekt in den Zuständen „bereit" und „LinuxCNC getrennt".
- `update.sh` verweigert bei simuliertem laufendem Programm mit klarer
  Meldung.
- Beide Testsuiten grün, shellcheck ohne Befunde.
- `kiosk-betrieb.md` vollständig, inklusive Abschnitt „am Zielsystem
  zu prüfen".

## Ausdrücklich außerhalb des Umfangs

Authentifizierung/Mehrbenutzer (bewusst verschoben; localhost-Default
deckt den Kiosk ab), Antasten, Konfigurations-Assistent, ATC,
Fernzugriff über das LAN hinaus, automatische OS-Updates.
