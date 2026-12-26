# Meilenstein 3: UI-Rohbau — Rahmen, DRO und Ansicht „Einrichten"

> **Überholt, kein Auftrag mehr.** Dieser Text ist vom Juli 2026 und bleibt nur als Zeitdokument stehen. Was heute
> gilt, steht im [Wiki](../wiki/README.md) und in den [Entscheidungen](../wiki/referenz/entscheidungen.md), was noch
> kommt, im [Lösungskonzept](../loesungskonzept/loesungskonzept.md).

Aufgabe für einen KI-Agenten (Claude Code). Vorher verbindlich lesen:
`AGENTS.md`, ADR-0001/0002/0004/0010, `docs/api/` (README + Schemata),
`docs/ui/bildschirmstruktur.md`, `docs/service/zustandsmaschine.md`,
`docs/glossar.md`. Der Service aus Meilenstein 1+2 läuft und ist die
Gegenstelle; er wird in diesem Meilenstein NICHT verändert (Ausnahme:
begründete Vertragslücken, separater Commit + ADR wie in M2).

## Ziel

Ein lauffähiger Rohbau von `xorian-ui` in `ui/`: dauerhafter Rahmen
(Statusleiste, DRO, Navigation) plus voll funktionsfähige Ansicht
**„Einrichten"** gegen den Simulator. Die übrigen fünf Ansichten existieren
als beschriftete Platzhalter.

## Anforderungen

1. **Toolchain:** Vite + TypeScript (`strict: true`), ESLint + Prettier
   (AGENTS.md §4). Die Framework-Wahl (z. B. React/Vue/Svelte) trifft der
   Agent und begründet sie in einem neuen ADR (Kriterien: Eignung für
   dauerhafte Echtzeit-Statusanzeige, Reife, Bundle-Größe im Kiosk).
2. **WebSocket-Client** (`ui/src/state/`): verbindet zu `/ws`, verarbeitet
   `status.full` und `status.delta` gemäß Vertrag, prüft `seq` auf Lücken —
   bei Lücke oder Reconnect: Neuaufbau über frisches `status.full`.
   Verbindungsverlust wird prominent im Rahmen angezeigt (Maschine
   weiterhin bedienbar über Hardware, UI macht keine Annahmen).
   Grundsatz AGENTS.md §2.6: kein selbst abgeleiteter Maschinenzustand.
3. **Kommando-Versand:** Korrelation über Client-`id`, `rejected` wird dem
   Bediener mit übersetztem Grund angezeigt (Zuordnung `reason` →
   deutscher Text in `ui/src/i18n/de.ts`, Begriffe gemäß Glossar).
   Buttons werden entsprechend der Zulässigkeitsmatrix ausgegraut —
   als Komfort-Spiegelung; die Entscheidung fällt im Service (§2.4).
4. **Rahmen:** Statusleiste (Maschinenzustand, Modus, aktives WCS,
   Werkzeug, Overrides als bedienbare Slider mit `override.set`,
   Fehler-/Ereignisbereich), DRO (X/Y/Z, umschaltbar
   Absolut/Relativ/Restweg), Navigation mit sechs Ansichten gemäß
   `docs/ui/bildschirmstruktur.md` (fünf als Platzhalter).
5. **Ansicht „Einrichten":**
   - Referenzfahrt: einzelne Achse + „alle" (`axis.home`).
   - Jog inkrementell: Schrittweiten 0,01 / 0,1 / 1 mm (`jog.increment`).
   - Jog kontinuierlich: Halten eines Richtungs-Buttons ⇒ `jog.start`,
     Loslassen/Verlassen/Pointer-Abbruch/Fensterwechsel ⇒ sofort
     `jog.stop`. Klientseitige Totmann-Disziplin zusätzlich zur
     Service-Absicherung; mit `// SAFETY:`-Kommentar markieren.
   - WCS wählen (G54–G59) und Achse im aktiven WCS nullen
     (`wcs.zero_axis`) mit Bestätigungsdialog.
6. **Bedienregeln** (ADR-0004): Interaktionsziele ≥ 48 px, keine
   Hover-only-Funktionen, Tastenkürzel für Jog (Pfeiltasten + Bild↑/↓ für
   Z, Umschalt für Schrittweitenwechsel) — Kürzel zentral dokumentiert in
   `docs/ui/tastenkuerzel.md`. Kürzel lösen dieselben Kommandopfade aus
   wie Buttons (inklusive Totmann-Verhalten bei Loslassen der Taste).
7. **Tests** (`vitest` oder Framework-Äquivalent, via ADR):
   - Status-Store: Delta-Merge, Lückenerkennung, Reconnect-Resync.
   - Kommando-Korrelation inkl. Ablehnungsanzeige.
   - Totmann-Verhalten: simuliertes pointerup/blur sendet `jog.stop`.
   Testläufe ohne echten Service (WebSocket-Fake in `ui/tests/`).
8. **Entwicklungskomfort:** `npm run dev` mit Proxy auf `:8400`;
   Abschnitt „UI-Entwicklung" im Haupt-README (Voraussetzungen, Start
   gegen den Simulator, Testbefehle).

## Rahmenbedingungen

- `ui/` kennt ausschließlich den API-Vertrag (AGENTS.md §2.2) — keine
  LinuxCNC-Begriffe, -Pfade oder -Annahmen im Frontend-Code.
- Alle Bedienertexte über `ui/src/i18n/de.ts`, keine hartkodierten Texte
  in Komponenten (AGENTS.md §4).
- Neue Abhängigkeiten (Framework, Testrunner) je in einem ADR mit Zweck
  und Lizenz.
- Feature-Branch `agent/meilenstein-3-*`, PR gegen `main`,
  „Ready for review".
- Gestaltung: klar und aufgeräumt, dunkles Grundthema (Werkstatt),
  Feinschliff ist NICHT Ziel dieses Meilensteins — Funktion vor Politur.

## Abnahmekriterien

- Manuelle Sequenz gegen den Simulator: UI verbinden → Statusleiste und
  DRO zeigen live → enable → home all → inkrementelles und gehaltenes
  Jog bewegen das DRO → WCS G55 wählen, X nullen → Ablehnung sichtbar
  (z. B. Jog vor Referenzfahrt zeigt „Nicht referenziert").
- Verbindungstest: Service beenden ⇒ UI zeigt Verbindungsverlust;
  Service starten ⇒ UI resynchronisiert ohne Neuladen.
- `npm test`, ESLint und Prettier-Check ohne Befunde; TypeScript
  kompiliert ohne Fehler in `strict`.
- Tastenkürzel funktionieren und sind dokumentiert.

## Ausdrücklich außerhalb des Umfangs

Programm-/Ausführen-Funktionalität, 3D-Vorschau (Meilenstein 4),
Werkzeugtabelle, Antast-Dialoge, Diagnose- und Konfigurationsansicht
(nur Platzhalter), Kiosk-Deployment, Mesa-/Echthardware, i18n über
Deutsch hinaus (nur saubere Struktur dafür).
