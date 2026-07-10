# API-Vertrag XorianCNC (v1, Entwurf)

Dieser Ordner ist die **einzige Wahrheit** für die Kommunikation zwischen
`xoriand` (Machine-Service) und `xorian-ui` (AGENTS.md §2.5). Nachrichten
laufen als JSON über WebSocket (ADR-0002); Dateien und Vorschau-Geometrie
über HTTP (wird ergänzt, sobald die Vorschau konzipiert wird, ADR-0006).

## Dateien

| Datei                 | Inhalt |
|-----------------------|--------|
| `common.schema.json`  | Gemeinsame Definitionen (Achsen, Position, WCS, Zustände) |
| `status.schema.json`  | Status-Stream Service→UI (Vollzustand + Deltas) |
| `command.schema.json` | Kommandos UI→Service und Antwortformat |
| `event.schema.json`   | Asynchrone, quittierbare Ereignisse Service→UI |
| `profile.schema.json` | Schema der TOML-Maschinenprofile (ADR-0003) |

## Regeln

1. **Schema zuerst.** Neue Nachrichten oder Felder werden erst hier
   definiert, dann implementiert — nie umgekehrt.
2. **Versionierung.** Jede Nachricht trägt `v` (ganzzahlig, aktuell 1).
   Additive Änderungen (neue optionale Felder, neue Aktionen, neue
   Ereignisarten) erhöhen `v` nicht; Empfänger ignorieren unbekannte Felder
   tolerant. Entfernte oder umgedeutete Felder erhöhen `v` und erfordern
   einen ADR-Eintrag.
3. **Validierung.** Service-Ausgaben und UI-Eingaben werden in Tests gegen
   diese Schemata geprüft (JSON Schema Draft 2020-12). Das Profilschema
   wird nach dem TOML-Parsen auf die entstandene Struktur angewendet.
4. **Benennung & Einheiten.** Feldnamen englisch, `snake_case`, Begriffe
   gemäß `docs/glossar.md`. Einheiten: mm, mm/min, mm/s², U/min, Sekunden —
   keine impliziten Umrechnungen.
5. **Status: Entwurf.** v1 deckt den Umfang der Bildschirmstruktur
   (docs/ui) ab und wird in der Prototypphase geschärft; ab dem ersten
   nutzbaren Stand gilt Regel 2 strikt.
