# Meilenstein 1: Service-Skelett gegen den Simulator

> **Überholt, kein Auftrag mehr.** Dieser Text ist vom Juli 2026 und bleibt nur als Zeitdokument stehen. Was heute
> gilt, steht im [Wiki](../wiki/README.md) und in den [Entscheidungen](../wiki/referenz/entscheidungen.md), was noch
> kommt, im [Lösungskonzept](../loesungskonzept/loesungskonzept.md).

Aufgabe für einen KI-Agenten (Claude Code). Vorher verbindlich lesen:
`AGENTS.md`, `docs/adr/` (alle), `docs/api/README.md`, `docs/glossar.md`.

## Ziel

Ein lauffähiges Skelett des Machine-Service `xoriand` in `service/`, das
den LinuxCNC-Simulator aus dem Profil `profiles/sim.toml` startet und den
Status-Stream gemäß API-Vertrag über WebSocket ausliefert. **Nur lesend** —
Kommandos, Ereignisse und HTTP-Endpunkte sind spätere Meilensteine.

## Anforderungen

1. **Profil laden & validieren:** `profiles/sim.toml` mit `tomllib` lesen
   und gegen `docs/api/profile.schema.json` validieren. Fehler mit klarer
   Meldung (Pfad ins Profil, erwartet vs. gefunden) abbrechen.
2. **Konfiguration generieren:** Aus dem Profil deterministisch eine
   LinuxCNC-Sim-Konfiguration (INI + HAL) in ein Laufzeitverzeichnis
   (`~/.xoriancnc/runtime/<profilname>/`) erzeugen. Gleiches Profil ⇒
   byte-identische Ausgabe (Testkriterium).
3. **LinuxCNC starten & anbinden:** LinuxCNC mit der generierten INI
   starten und über das `linuxcnc`-Python-Modul Status pollen.
   LinuxCNC-Bezug ausschließlich in `service/src/core/` (AGENTS.md §2.3).
4. **Status-Stream:** WebSocket-Server auf `:8400/ws`. Pro Verbindung
   zuerst `status.full`, danach `status.delta` (nur geänderte Teilbäume)
   mit fortlaufender `seq`, Zielrate 10–20 Hz. Alle Nachrichten müssen
   gegen `docs/api/status.schema.json` validieren.
5. **CLI-Einstieg:** `python -m xoriand --profile profiles/sim.toml`
   (Argument optional, Standard: sim.toml). Sauberes Herunterfahren bei
   SIGINT/SIGTERM inklusive Beenden des LinuxCNC-Prozesses.
6. **Tests** (`service/tests/`, lauffähig via `pytest`):
   - Profil-Validierung: Gutfall + mindestens zwei Fehlfälle.
   - Generator: Determinismus (zweimal generieren, Ausgaben identisch).
   - Status-Stream: Integrationstest verbindet einen WS-Client und
     validiert empfangene Nachrichten gegen das Schema; per Marker
     überspringbar, wenn LinuxCNC nicht installiert ist.
7. **Tooling:** `service/pyproject.toml` (Python ≥ 3.11), `ruff` für
   Format + Lint, Typannotationen verpflichtend (AGENTS.md §4).

## Rahmenbedingungen

- Neue Laufzeit-Abhängigkeiten (z. B. WebSocket-Bibliothek) sind erlaubt,
  aber je Abhängigkeit kurz in einem neuen ADR begründen (Name, Zweck,
  Lizenz) — AGENTS.md §6.
- Keine Platzhalter-Sicherheitslogik; was nicht geprüft werden kann, wird
  nicht angeboten.
- Feldnamen und Zustände exakt wie in `docs/api/` — bei Lücken oder
  Widersprüchen im Vertrag: nicht improvisieren, sondern Schema-Ergänzung
  vorschlagen und begründen.

## Abnahmekriterien

- `python -m xoriand` startet den Simulator; ein Testskript
  (`tools/watch_status.py`, Teil der Lieferung) verbindet sich, zeigt
  DRO-Positionen live an und meldet Schema-Verstöße.
- `pytest` läuft grün; ohne installiertes LinuxCNC werden nur die
  Integrationstests übersprungen.
- `ruff check` und `ruff format --check` ohne Befunde.
- Kurzer Abschnitt „Entwicklung" im Haupt-README: Voraussetzungen,
  Startbefehle, Teststrategie.

## Ausdrücklich außerhalb des Umfangs

Kommandos/Zustandsmaschine (Meilenstein 2), UI (Meilenstein 3),
HTTP/Vorschau (Meilenstein 4), Mesa-/Echthardware, ATC, Antasten.
