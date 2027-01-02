# Meilenstein 11: Programm-Komfort — Editor, Probelauf, Laufzeitschätzung

> **Überholt, kein Auftrag mehr.** Dieser Text ist vom Juli 2026 und bleibt nur als Zeitdokument stehen. Was heute
> gilt, steht im [Wiki](../wiki/README.md) und in den [Entscheidungen](../wiki/referenz/entscheidungen.md), was noch
> kommt, im [Lösungskonzept](../loesungskonzept/loesungskonzept.md).

Aufgabe für einen KI-Agenten (Claude Code). Vorher verbindlich lesen:
`AGENTS.md`, ADR-0006/0013, `docs/api/`, `docs/ui/bildschirmstruktur.md`,
`docs/service/zustandsmaschine.md`, `docs/glossar.md`.

## Ziel

Die Ansicht „Programm" wird vom Anzeiger zum Arbeitsplatz: G-Code
bearbeiten mit Sicherheitsnetz, dazu der Probelauf aus der
Bildschirmstruktur (Z angehoben / Spindel aus) und eine ehrlichere
Restzeitanzeige während des Laufs.

## Anforderungen — Editor (UI + Service)

1. **G-Code-Editor** in „Programm": Bearbeiten mit Zeilennummern,
   Syntaxhervorhebung (vorhandene Anzeige erweitern), Suchen/Ersetzen,
   Ungespeichert-Markierung. Speichern nutzt den bestehenden
   `PUT /programs/{name}`; „Speichern unter" legt neue Datei an.
2. **Sicherheitsnetz:** Ein GELADENES Programm ist nicht gleichzeitig
   editierbar — Bearbeiten erfordert Entladen oder erzeugt eine
   Arbeitskopie (Entwurfsprinzip wie M9; Entscheidung per ADR).
   Nach dem Speichern eines geladenen Programms wird es automatisch neu
   geladen und die Vorschau neu angefordert (Schnappschuss-Regel);
   während eines Programmlaufs ist Speichern auf die laufende Datei
   VERBOTEN — Service lehnt ab (`busy`), UI spiegelt (# SAFETY).
3. **Syntax-Rückmeldung ohne Frontend-Interpretation:** Der bestehende
   Vorschau-Endpunkt liefert bereits Interpreterfehler mit Zeilennummer —
   der Editor bekommt einen „Prüfen"-Knopf, der genau diesen Weg nutzt
   und Fehler an der Zeile markiert. KEIN eigener Parser in der UI
   (AGENTS.md §2.7 bleibt unangetastet).

## Anforderungen — Probelauf

4. **Vertrag + Zustandsmaschine** (separater Commit + ADR): Option beim
   Start (`program.start` mit `dry_run`-Parameter o. ä.): Spindel bleibt
   aus, Z wird um einen im Profil definierten Sicherheitsabstand
   angehoben gefahren (Pflichtfeld ohne Default, `[program] dry_run_z_lift_mm`).
   Der Probelauf-Zustand ist im Status-Stream als solcher gekennzeichnet
   und in der UI unübersehbar („PROBELAUF" in der Statusleiste) —
   niemand darf einen Probelauf für einen Echtlauf halten oder umgekehrt
   (# SAFETY). Werkzeugwechsel-Aufforderungen erscheinen auch im
   Probelauf (Ablauf identisch prüfen).
5. **UI:** Umschalter in der Ausführen-Ansicht (Standard: Echtlauf; die
   Wahl wird nie still gemerkt — nach Programmende fällt sie auf
   Echtlauf-Abfrage zurück), Vorschau zeigt die angehobene Z-Bahn.

## Anforderungen — Restzeit

6. **Laufzeitschätzung im Stream:** Der Service verfeinert die grobe
   Vorschau-Schätzung zur Laufzeit aus dem Fortschritt (verbleibende
   Bahnlänge je Bewegungsart ÷ aktuelle Override-faktoren), Feld im
   `program`-Teilbaum (Vertrag). Kennzeichnung als Schätzung; bei
   Pause/Einzelsatz pausiert sie sichtbar. Keine Pseudo-Präzision —
   Anzeige gerundet (z. B. „~12 min").

## Tests

- Service: Ablehnung Speichern-während-Lauf, Neuladen nach Speichern,
  Probelauf-Zustandsmaschine (Spindel bleibt aus, Z-Anhebung in der
  Bewegung nachweisbar am Sim), Restzeit-Berechnung (Override ändert
  Schätzung), Schema-Erweiterungen.
- UI: Editor-Arbeitskopie/Entladen-Pfad, Prüfen-Knopf markiert
  Fehlzeile, Probelauf-Kennzeichnung + Rückfall auf Echtlauf-Abfrage,
  Restzeit-Anzeige pausiert bei Pause.

## Rahmenbedingungen

Wie etabliert (Vertrag zuerst, ADRs inkl. etwaiger Editor-Abhängigkeit
mit Lizenz, Glossar zuerst — Probelauf, Arbeitskopie —, Branch
`agent/meilenstein-11-*`, PR „Ready for review", Lockfile, beide Suiten
+ Linting/Format/tsc/shellcheck grün).

## Abnahmekriterien

- Simulator: Programm editieren → Prüfen zeigt eingebauten Fehler an
  der richtigen Zeile → korrigieren, speichern, Vorschau aktualisiert →
  Probelauf: Statusleiste kennzeichnet, DRO zeigt angehobenes Z, Spindel
  bleibt aus → Echtlauf danach nur nach erneuter bewusster Wahl.
- Speichern der laufenden Datei während des Laufs wird abgelehnt.
- Restzeit reagiert sichtbar auf Override-Änderung.
- Beide Testsuiten grün, alle Prüfwerkzeuge ohne Befunde.

## Ausdrücklich außerhalb des Umfangs

CAM-Funktionen, Werkzeugbahn-Editierung in der 3D-Ansicht,
Radiuskorrektur-Assistenz, Programm-Versionierung über die Arbeitskopie
hinaus, Antasten (fertig), Echthardware.
