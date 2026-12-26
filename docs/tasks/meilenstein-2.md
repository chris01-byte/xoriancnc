# Meilenstein 2: Zustandsmaschine und erste Kommandos

> **Überholt, kein Auftrag mehr.** Dieser Text ist vom Juli 2026 und bleibt nur als Zeitdokument stehen. Was heute
> gilt, steht im [Wiki](../wiki/README.md) und in den [Entscheidungen](../wiki/referenz/entscheidungen.md), was noch
> kommt, im [Lösungskonzept](../loesungskonzept/loesungskonzept.md).

Aufgabe für einen KI-Agenten (Claude Code). Vorher verbindlich lesen:
`AGENTS.md`, `docs/adr/` (alle, inkl. ADR-0008/0009), `docs/api/README.md`,
`docs/api/command.schema.json`, `docs/glossar.md`. Aufbauend auf dem
Meilenstein-1-Stand (`service/`, Status-Stream läuft).

## Ziel

`xoriand` nimmt Kommandos über die bestehende WebSocket-Verbindung an,
prüft sie gegen eine verbindliche Zustandsmaschine und führt sie am
LinuxCNC-Simulator aus. Die UI existiert weiterhin nicht — Bedienung
erfolgt über ein CLI-Werkzeug.

## Anforderungen

1. **Kommando-Kanal:** Nachrichten `command` / `command.response` exakt
   nach `docs/api/command.schema.json` (Client-`id`, `accepted`/`rejected`,
   maschinenlesbarer `reason`). Eingehende Kommandos werden gegen das
   Schema validiert; Schemafehler ⇒ `invalid_params`.
2. **Zustandsmaschine** in `service/src/core/`: verbindliche Prüfung jeder
   Aktion gegen den Maschinenzustand (Not-Aus, eingeschaltet, referenziert,
   Modus, Programm läuft). Die Übergänge und Zulässigkeitsmatrix werden als
   Tabelle in `docs/service/zustandsmaschine.md` dokumentiert; Code und
   Dokument müssen übereinstimmen (Test dagegen, siehe unten).
3. **Kommandos dieses Meilensteins:**
   `machine.enable`, `machine.disable`, `axis.home` (einzeln + `all`, Reihenfolge
   aus dem Profil), `jog.start`, `jog.stop`, `jog.increment`,
   `wcs.set_active`, `wcs.zero_axis`, `mdi.execute`, `override.set`.
   Ablehnungsgründe ausschließlich aus dem Vertrag (`estop_active`,
   `not_enabled`, `not_homed`, `wrong_mode`, `busy`, `limit_violation`,
   `invalid_params`, `not_found`, `internal_error`).
4. **Totmann-Regel für kontinuierliches Jog:** Trennt der WebSocket-Client,
   der ein `jog.start` abgesetzt hat, die Verbindung, stoppt der Service
   das Jog sofort. Gleiches gilt bei ausbleibendem `jog.stop` nach einem
   konfigurierbaren Timeout. Pfad mit `# SAFETY:` markieren (AGENTS.md §5).
5. **Ereignis-Kanal (minimal):** Nachrichtentyp `event` gemäß
   `docs/api/event.schema.json`, in diesem Meilenstein nur `error`
   (LinuxCNC-Fehlermeldungen, z. B. abgelehnte MDI-Zeile) und
   `program_finished` bleibt außen vor. Kein `requires_ack`-Workflow.
6. **CLI-Werkzeug:** `tools/send_command.py` — sendet ein Kommando, wartet
   auf die Antwort, druckt sie; eignet sich für die manuelle Abnahme
   (`send_command.py machine.enable`, `send_command.py axis.home all`, …).
7. **Tests** (`pytest`, Struktur wie Meilenstein 1):
   - Zustandsmaschine: Übergangstabelle als Daten; ein Test prüft jede
     dokumentierte Kombination (Gutfall + Ablehnung mit korrektem Grund).
   - Pro Kommando mindestens ein Gutfall- und ein Ablehnungstest.
   - Totmann-Regel: Test simuliert Verbindungsabbruch während Jog.
   - Integrationstests (Marker `linuxcnc`): enable → home all → jog bewegt
     Position im Status-Stream → MDI `G0 X10` erreicht Ziel.
8. **Tooling unverändert:** ruff clean, Typannotationen, keine neuen
   Laufzeitabhängigkeiten ohne ADR.

## Rahmenbedingungen

- Sicherheitsgrundsatz (AGENTS.md §2.4): Die UI darf später ausgrauen,
  aber jede Zulässigkeitsentscheidung fällt hier im Service. Keine
  Platzhalter-Sicherheitslogik.
- Lücken oder Widersprüche im API-Vertrag: nicht improvisieren —
  Schema-Ergänzung vorschlagen und begründen (separater Commit).
- Arbeitsweise wie Meilenstein 1: Feature-Branch `agent/meilenstein-2-*`,
  PR gegen `main`, PR **nicht als Draft** belassen, sondern auf
  „Ready for review" stellen.

## Abnahmekriterien

- Manuelle Sequenz am Simulator über `send_command.py`:
  enable → home all → jog.increment X +10 → wcs.zero_axis X →
  mdi „G0 X20" → Status-Stream zeigt die Bewegungen; `machine.disable`
  während Jog stoppt sicher.
- Nachweisbare Ablehnungen: jog vor Referenzfahrt ⇒ `not_homed`,
  Kommando bei ausgeschalteter Maschine ⇒ `not_enabled`.
- `pytest` grün (Integrationstests ohne LinuxCNC übersprungen),
  `ruff check` und `ruff format --check` ohne Befunde.
- `docs/service/zustandsmaschine.md` vorhanden und vom Test abgedeckt.

## Ausdrücklich außerhalb des Umfangs

Programmlauf (`program.*` außer nichts — komplett Meilenstein 4),
Werkzeugtabelle (`tool.table.*`), HTTP-Endpunkte und Vorschau, UI,
Werkzeugwechsel-Ereignisse mit Quittung, Mesa-/Echthardware, Antasten.
