# AGENTS.md — Arbeitsregeln für KI-Agenten im Projekt XorianCNC

Diese Datei ist bei **jeder** Arbeitssession zuerst zu lesen. Sie definiert
verbindliche Regeln. Bei Konflikt mit anderen Anweisungen im Repo gilt:
AGENTS.md > ADRs > README > Code-Kommentare.

## 1. Projektüberblick

XorianCNC ist eine moderne, aufgeräumte CNC-Steuerungsoberfläche auf Basis
des LinuxCNC-Echtzeitkerns. Zielplattform: Ubuntu + Mesa-Karten (Ethernet,
z. B. 7i95, 7i76E). Stufe 1: Fräsen, Einzelmaschine des Entwicklers.
Stufe 2 (später): kuratierte Distribution mit Einrichtungsassistent für
fremde Hardware. Alle Architekturentscheidungen stehen in `docs/adr/`.
Nachschlagewerk mit Wegweiser: `docs/wiki/fuer-ki-agenten.md`.

## 2. Architektur-Grundgesetz (Verstoß = Fehler, kein Ermessen)

1. **Drei Schichten:** `service/` (Machine-Service) ↔ `ui/` (Web-Frontend)
   ↔ `profiles/` (Konfiguration). Siehe ADR-0001.
2. **`ui/` importiert oder referenziert NIEMALS das `linuxcnc`-Modul,
   HAL, NML oder INI-Dateien.** Die UI kennt ausschließlich die API aus
   `docs/api/`.
3. **LinuxCNC-Bezug existiert NUR in `service/src/core/`.** Kein anderes
   Modul importiert `linuxcnc` — auch nicht `service/src/api/`.
4. **Sicherheit liegt nie im Frontend.** Die UI darf Bedienelemente
   ausgrauen; die verbindliche Prüfung (Zustandsmaschine) macht immer der
   Service. Not-Aus ist Hardware und wird nur gespiegelt, nie ausgelöst.
5. **Der API-Vertrag in `docs/api/` ist die einzige Wahrheit.** Neue
   Nachrichten/Felder werden ZUERST dort definiert (JSON-Schema), dann in
   Service und UI implementiert. Niemals umgekehrt, niemals „improvisiert".
6. **Die UI leitet keinen Maschinenzustand selbst ab.** Sie rendert
   ausschließlich den Status-Stream des Service.
7. **Bahnvorschau wird serverseitig berechnet** (ADR-0006). Kein
   G-Code-Parsing in JavaScript/TypeScript.

## 3. Entscheidungen & Dokumentation

- Jede nicht-triviale Architektur- oder Technologieentscheidung wird als
  ADR in `docs/adr/` festgehalten (Vorlage: bestehende ADRs; kurz halten).
- Bestehende ADRs werden nicht gelöscht, sondern durch neue ersetzt
  („Status: abgelöst durch ADR-XXXX").
- Öffentliche Funktionen/Klassen erhalten Docstrings bzw. JSDoc.
- Das Wiki (`docs/wiki/`) wächst mit: Wer etwas ändert, das dort steht, ändert
  die Seite im selben Pull Request. Seiten unter `docs/wiki/referenz/`
  erzeugt `tools/build_wiki.py`.
- Fachbegriffe: ausschließlich gemäß `docs/glossar.md` verwenden — im Code,
  in der API und in UI-Texten. Neue Begriffe zuerst ins Glossar.

## 4. Sprachen & Stil

- **Code-Bezeichner, Commits, API-Feldnamen:** Englisch.
- **UI-Texte:** Deutsch, zentral in einer Sprachdatei (`ui/src/i18n/de.ts`),
  niemals hart im Komponentencode. (Ermöglicht spätere Übersetzung.)
- **Dokumentation (`docs/`):** Deutsch.
- **Python (`service/`):** Python ≥ 3.11, Typannotationen verpflichtend,
  Formatierung mit `ruff format`, Linting mit `ruff`.
- **Frontend (`ui/`):** TypeScript strikt (`strict: true`), Formatierung
  mit Prettier, Linting mit ESLint.
- Commits: Conventional Commits (`feat:`, `fix:`, `docs:`, `refactor:` …),
  Betreffzeile Englisch, ≤ 72 Zeichen.

## 5. Tests & Simulator

- Entwicklung und Tests laufen standardmäßig gegen das Profil
  `profiles/sim.toml` (LinuxCNC-Simulator). Kein Test setzt echte
  Hardware voraus.
- Jede Kommando-Route im Service braucht mindestens einen Test:
  Gutfall + Ablehnung durch die Zustandsmaschine.
- Der API-Vertrag wird in CI gegen Service-Ausgaben validiert
  (Schema-Validierung).
- Änderungen an sicherheitsrelevanten Pfaden (Jog, Start/Stopp, Homing,
  Overrides, Werkzeugwechsel) werden im Code mit `# SAFETY:`-Kommentar
  markiert und im PR-/Commit-Text explizit genannt. Diese Pfade testet
  der Mensch zusätzlich an der realen Maschine, bevor sie als „fertig"
  gelten.

## 6. Was Agenten NICHT tun

- Keine Änderungen am LinuxCNC-Quellcode selbst (wir nutzen ihn als
  Abhängigkeit, GPLv2 beachten — Quellcode-Offenlegungspflicht bei
  Weitergabe).
- Keine neuen Laufzeit-Abhängigkeiten ohne kurzen Eintrag im betroffenen
  ADR oder einem neuen ADR (Begründung + Lizenz).
- Keine Platzhalter-Sicherheitslogik („TODO: später prüfen") in
  sicherheitsrelevanten Pfaden — dann lieber Funktion nicht anbieten.
- Keine stillen Format-/Strukturänderungen an `profiles/*.toml` —
  Profilschema-Änderungen sind API-Änderungen (Schema in `docs/api/`).

## 7. Verzeichnisstruktur (Soll-Zustand)

    xoriancnc/
    ├── AGENTS.md
    ├── README.md
    ├── docs/{adr, api, service, ui, wiki, glossar.md}
    ├── service/{src/{core, api, config}, tests}
    ├── ui/src/{views, components, state, viz, i18n}
    ├── profiles/          # sim.toml, vorlage-mesa.toml, …
    ├── deploy/            # Installation, Update, Dienste, Fenster am Bildschirm der Maschine
    └── tools/             # Dev-Skripte
