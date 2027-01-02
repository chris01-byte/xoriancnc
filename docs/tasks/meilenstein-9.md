# Meilenstein 9: Konfigurations-Ansicht mit Assistent und Expertenmodus

> **Überholt, kein Auftrag mehr.** Dieser Text ist vom Juli 2026 und bleibt nur als Zeitdokument stehen. Was heute
> gilt, steht im [Wiki](../wiki/README.md) und in den [Entscheidungen](../wiki/referenz/entscheidungen.md), was noch
> kommt, im [Lösungskonzept](../loesungskonzept/loesungskonzept.md).

Aufgabe für einen KI-Agenten (Claude Code). Vorher verbindlich lesen:
`AGENTS.md`, **ADR-0007** (Grundlage dieses Meilensteins), ADR-0003/0015,
`docs/api/`, `docs/ui/bildschirmstruktur.md`,
`docs/service/hardware-inbetriebnahme.md`, `docs/glossar.md`.

## Ziel

Die sechste Hauptansicht **„Konfiguration"** gemäß ADR-0007: ein geführter
Assistent, der Schritt für Schritt ein vollständiges, validiertes
Maschinenprofil erzeugt, plus ein Expertenmodus für direkte
TOML-Bearbeitung. Der Assistent ist ein geführter Profil-Editor — er
schreibt TOML und nutzt die normale API, keine Sonderwege.

## Anforderungen — Service

1. **Profilverwaltungs-API** (Vertrag zuerst, separater Commit + ADR):
   `GET /api/v1/profiles` (Liste inkl. Entwurfsstatus und aktivem Profil),
   `GET/PUT /api/v1/profiles/{name}` (TOML), `POST …/{name}/validate`
   (strukturierte Fehlerliste mit Profilpfad, erwartet/gefunden),
   `POST …/{name}/activate`. **Entwürfe** dürfen unvollständig sein und
   werden gespeichert; nur die Aktivierung verlangt volle Gültigkeit.
2. **Aktivierung = kontrollierter Neustart:** Generierung + Neustart von
   LinuxCNC gegen das neue Profil. Aktivierung wird VERWEIGERT, wenn die
   Maschine eingeschaltet ist oder ein Programm läuft (`wrong_mode` /
   `busy`) — Prüfung im Service, Zustandsmaschinen-Doku erweitern
   (# SAFETY). Das zuletzt aktive Profil bleibt bei fehlgeschlagener
   Aktivierung unverändert nutzbar (Rollback).
3. **Karten-Erkennung:** Aktion `controller.detect` — am Simulator
   simuliert (liefert `sim`), bei Mesa-Profilen Erreichbarkeits-/
   Firmware-Auskunft; reale Verifikation ist in `kiosk-betrieb.md`-Manier
   als „am Zielsystem zu prüfen" gekennzeichnet.

## Anforderungen — UI

4. **Ansicht „Konfiguration":** im Alltag hinter einer Bestätigung
   (ADR-0007). Zwei Modi:
   - **Expertenmodus:** TOML-Editor mit Validierungsanzeige aus
     `…/validate` und **Diff-Ansicht vor dem Übernehmen**.
   - **Assistent:** die sechs Schritte aus ADR-0007 (Grunddaten,
     Mesa-Verbindung mit Erkennen, Achsen & Antriebe, Endschalter &
     Referenzfahrt, Spindel, Zusammenfassung & Validierung) mit
     Fortschrittsanzeige; **jederzeit unterbrechbar**, Zwischenstand wird
     als Entwurf gespeichert und beim Wiedereinstieg angeboten; jeder
     Schritt validiert seine Eingaben, bevor es weitergeht.
5. **Sicherheitsregeln der Testschritte** (ADR-0007, # SAFETY):
   - Jeder Schritt mit Maschinenbewegung verlangt eine eigene, explizite
     Bestätigung mit Hinweis auf den Hardware-Not-Aus.
   - Richtungstest über bestehendes `jog.increment` mit minimaler
     Distanz und reduziertem Override („Fährt die Achse in +X?" →
     Ja / Nein ⇒ Richtung im Profil drehen).
   - Der Assistent bewegt nie mehrere Achsen gleichzeitig.
   - Endschalter-Schritt: Live-Anzeige aus dem `io`-Stream (M6) —
     „Schalter von Hand betätigen", UI bestätigt die Erkennung.
   - Testschritte sind nur mit dem zu prüfenden, bereits AKTIVEN Profil
     möglich; bei einem neuen, noch nicht aktivierten Profil zeigt der
     Assistent diese Schritte als „nach Aktivierung durchführen" an und
     bietet den Wiedereinstieg an dieser Stelle an.
6. **Aktivierungsablauf:** Zusammenfassung zeigt Validierungsergebnis und
   Unterschiede zum aktiven Profil; nach Aktivierung überbrückt die UI
   den Service-Neustart über die vorhandene Reconnect-Logik und meldet
   Erfolg/Fehlschlag samt Rollback-Hinweis.
7. **Umfang Stufe 1:** Karten `sim`, `7i95`, `7i76e` — exakt der Stand
   des Profilschemas; keine neuen Hardware-Varianten.

## Tests

- Service: Entwurf speichern/laden, Validierungsfehler mit korrektem
  Pfad, Aktivierungs-Verweigerung bei eingeschalteter Maschine und bei
  laufendem Programm, Rollback bei fehlschlagender Generierung;
  Integrationsmarker: Sim-Profil per API aktivieren ⇒ Neustart, Stream
  läuft wieder.
- UI: Schrittvalidierung blockiert Weiter, Entwurf-Wiedereinstieg,
  Diff-Anzeige im Expertenmodus, Bestätigungsdialog vor Bewegungstest,
  Reconnect-Ablauf bei Aktivierung (Fake-Backend).

## Rahmenbedingungen

Wie etabliert (Vertrag zuerst als eigener Commit, ADRs, Branch
`agent/meilenstein-9-*`, PR „Ready for review", Lockfile, beide Suiten +
Linting/Format/tsc + shellcheck grün). UI-Texte über Glossar/i18n; neue
Begriffe (Entwurf, Aktivierung, Erkennung) zuerst ins Glossar.

## Abnahmekriterien

- Am Simulator: neues Profil komplett über den Assistenten anlegen —
  Abbruch in Schritt 3, Wiedereinstieg aus dem Entwurf, Abschluss,
  Validierung, Aktivierung; UI verbindet sich nach dem Neustart selbst
  neu und zeigt das neue Profil als aktiv.
- Aktivierung bei eingeschalteter Maschine wird mit verständlicher
  Meldung verweigert.
- Expertenmodus: Wert ändern ⇒ Diff korrekt ⇒ Übernehmen ⇒ validiert.
- Beide Testsuiten grün, Linting/Format/tsc/shellcheck ohne Befunde.

## Ausdrücklich außerhalb des Umfangs

Neue Hardware-Varianten im Schema, Antasten, ATC, Auto-Tuning von
Antriebsparametern, Netzwerk-/Systemkonfiguration, Mehrbenutzer,
Löschen des aktiven Profils.
