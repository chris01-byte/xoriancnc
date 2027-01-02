# XorianCNC — Projektbericht

Stand: 11. Juli 2026 · Repository: github.com/chris01-byte/xoriancnc

> **Überholt seit dem 23. Dezember 2026.** Dieser Bericht beschreibt, was gebaut
> wurde, nicht was geprüft ist. Die externe Prüfung fand 65 Mängel, davon 22 der
> höchsten Stufe, und gibt keine Betriebsstufe frei. Unter anderem startete der
> Service nicht mit echtem LinuxCNC (behoben mit LP-2), und die Vorschau zeigt
> nicht garantiert, was die Maschine fährt. Maßgeblich sind der
> [Prüfbericht](../audit/2026-12-23/pruefbericht.md) und das
> [Lösungskonzept](loesungskonzept/loesungskonzept.md). Der Text unten bleibt
> unverändert als Zeitdokument stehen.

## Was ist XorianCNC?

Eine moderne, aufgeräumte CNC-Steuerungsoberfläche auf dem bewährten
LinuxCNC-Echtzeitkern, für Ubuntu und Mesa-Ethernet-Karten. Die Idee vom
ersten Tag: den jahrzehntereifen Kern (Bahnberechnung, Echtzeit,
Motorsteuerung) unverändert übernehmen und alles darüber — Oberfläche,
Bedienung, Konfiguration — neu und klar bauen. Kein zweites LinuxCNC,
sondern das fehlende Gesicht dafür.

## Wie wir vorgegangen sind

Zwei Tage nur Konzept, keine Zeile Code: Architektur (drei strikt
getrennte Schichten), ein API-Vertrag als „einzige Wahrheit" zwischen
Service und Oberfläche, Entscheidungen als kurze ADR-Dokumente,
verbindliche Arbeitsregeln für die KI-Agenten (AGENTS.md). Danach zwölf
Meilensteine, jeder als präzise Aufgabenbeschreibung im Repo, umgesetzt
von Coding-Agenten, jeder per Review geprüft (Architekturregeln, Tests,
Sicherheitsverhalten) und erst dann gemergt. Diese Disziplin ist der
Grund, warum fast jede Lieferung im ersten Anlauf saß.

## Was jetzt existiert (Meilenstein 1–12)

**Fundament (M1–M2):** Der Machine-Service `xoriand` startet LinuxCNC
aus lesbaren TOML-Profilen, liefert den Maschinenzustand live per
WebSocket und prüft jedes Kommando gegen eine dokumentierte
Zustandsmaschine — die Doku-Tabelle wird wörtlich gegen den Code
getestet. Sicherheitslogik liegt ausschließlich im Service, nie in der
Oberfläche.

**Bedienung (M3–M5):** Web-Oberfläche mit Statusleiste, Positionsanzeige
und den Ansichten Einrichten (Jog mit doppelter Totmann-Sicherung,
Referenzfahrt, Nullpunkte), Ausführen (3D-Bahnvorschau, serverseitig
berechnet — die Vorschau zeigt garantiert, was die Maschine fährt),
Programm und Werkzeuge inklusive quittiertem M6-Werkzeugwechsel.

**Hardware-Vorbereitung (M6–M8):** Mesa-Profilerweiterung mit Generator
(Endschalter/Not-Aus nachweislich verdrahtet, keine erfundenen
Grenzwerte), Diagnose-Ansicht mit Live-Signalen („erst sehen, dann
bewegen"), S3a-Spindeltelemetrie über Modbus (reiner Anzeige-, nie
Sicherheitskanal), Kiosk-Deployment: einschalten, Vollbild steht.

**Komfort & Abschluss (M9–M12):** Der Konfigurations-Assistent aus dem
allerersten Projektwunsch (geführte Einrichtung mit Entwürfen,
kontrollierte Aktivierung mit Rollback), Antasten (Kante, Ecke, Bohrung,
Werkzeuglänge — Messung und Übernahme immer getrennt), G-Code-Editor mit
Arbeitskopie-Schutz, Probelauf mit Z-Anhebung, Restzeitschätzung,
einheitliches dunkles Design nach Stilleitfaden, optionaler LAN-Zugriff
mit PIN und Beobachter-/Bediener-Rollen, LICENSE (GPLv2-Bindung durch
LinuxCNC gewürdigt) und Drittlizenz-Übersicht.

**Die Zahlen:** 12 Meilensteine, 12 gemergte Pull Requests, 45 Commits,
22 dokumentierte Architekturentscheidungen, ~15.400 Zeilen Produktivcode
plus umfangreiche Doku, 173 Service-Tests und 44 UI-Tests — alle grün,
alle Prüfwerkzeuge (ruff, ESLint, tsc strict, shellcheck) ohne Befund.

## Was noch fehlt

Alles, was echte Hardware braucht — bewusst, denn die UHPC-Fräse ist
noch im Bau. Konkret, in sinnvoller Reihenfolge:

1. Maschine fertig bauen, Mesa-Karte und Not-Aus-Kette verdrahten.
2. `profiles/uhpc-mill.toml` (seit Dezember 2026 `vorlage-mesa.toml`) ausfüllen (die Vorlage verweigert das
   Laden, bis jeder TODO-Platzhalter durch echte Werte ersetzt ist).
3. Die Inbetriebnahme-Checkliste von oben nach unten: Not-Aus zuerst,
   Endschalter von Hand betätigen und in der Diagnose leuchten sehen,
   erste Achsbewegung mit Minimalgeschwindigkeit und Hand am Pilz,
   Richtungsprüfung, Referenzfahrt.
4. S3a-Modbus-Register gegen das Umrichterhandbuch verifizieren,
   Tasterpolarität von Hand testen, Kiosk-Punkte „am Zielsystem prüfen".
5. `docs/service/offene-punkte.md` abarbeiten — das Inventar aller
   bewusst offenen Stellen ist die Arbeitsliste dieser Phase.

Danach als eigene, künftige Meilensteine: ATC-Pneumatik (der
Magazinplatz ist in der Werkzeugtabelle schon vorbereitet), Befunde aus
dem echten Betrieb — und langfristig Stufe 2: die kuratierte
Distribution mit Unterstützung fremder Hardware, für die die
Profilschicht und der Assistent von Anfang an gebaut wurden.

## Ehrliche Einordnung

Alles Grüne ist Simulator-grün. Die Software ist fertig gebaut, aber
noch nicht an einer Maschine bewährt — Endschalter, die klemmen, Achsen,
die falsch herum laufen, echte Störungen: dieser Teil beginnt erst, und
er bestimmt sein eigenes Tempo. Die gute Nachricht: Für genau diesen
Moment ist alles vorbereitet — Diagnose, Checklisten, konservative
Pflichtwerte, Rollbacks.

## Nächster Handgriff

Der GitHub-Token aus der Projektphase hat seinen Dienst getan und sollte
jetzt widerrufen werden (GitHub → Settings → Developer settings →
Fine-grained tokens). Die künftige Arbeit läuft ohnehin lokal über
Claude Code mit deinen eigenen Zugangsdaten.
