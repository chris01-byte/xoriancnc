# Bildschirmstruktur XorianCNC (Stufe 1, Fräsen)

Bedienparadigma: Hybrid — Touch und Maus/Tastatur gleichwertig (ADR-0004).

## Dauerhaft sichtbarer Rahmen

- **Statusleiste (oben):** Tätigkeit (was die Maschine gerade tut, siehe
  `docs/service/zustandsmaschine.md`), Maschinenzustand (Aus/Ein/Referenziert), Modus
  (Manuell/Auto/MDI), aktives WCS, aktuelles Werkzeug, Overrides
  (Vorschub/Eilgang/Spindel) als Slider mit Wert.
- **Meldungen:** Liste mit Zeit und Herkunft, die neueste oben. Sie sagt, was war. Worauf die
  Maschine wartet, zeigt ein Dialog, solange der Status es nennt.
- **DRO:** X/Y/Z, umschaltbar Absolut / Relativ / Restweg.
- **Navigationsleiste:** sechs Hauptansichten (Reihenfolge = typischer
  Arbeitsablauf von links nach rechts).
- Not-Aus-Zustand wird nur gespiegelt, nie aus der UI ausgelöst.

Drei Anzeigen erscheinen nur, wenn etwas nicht stimmt (ADR-0034):

- **Tafel „Keine Verbindung zur Maschine":** deckt die ganze Seite, sobald die Werte 2 s alt
  sind. Darauf steht kein einziger alter Wert, nur „Stopp".
- **„Stopp nicht zugestellt":** oben über allem, auch über der Tafel.
- **„Nicht lesbar":** am unteren Rand, nennt die fehlenden Angaben. An ihrer Stelle steht „—".

## Hauptansichten

1. **Einrichten** — Jogging (Schrittweiten 0,01/0,1/1 mm + kontinuierlich),
   Referenzfahrt, Nullpunkte setzen pro Achse und WCS (G54–G59),
   Antast-Dialoge (Kante, Ecke, Bohrung).
2. **Ausführen** — große 3D-Bahnvorschau (Three.js, Geometrie vom Service,
   ADR-0006) mit gefahrenem/aktivem/verbleibendem Weg, Fortschritt,
   aktueller Zeile, Restzeitschätzung, Start/Pause/Stopp, Einzelsatz. „Start"
   öffnet den Startdialog mit dem Ergebnis der Startprüfung (ADR-0026).
   Probelauf mit festgehaltener Z-Achse ab LP-12.
3. **Werkzeuge** — Werkzeugtabelle (Nummer, Typ, Länge, Radius, Kommentar,
   Magazinplatz für späteren ATC), geführte Längenvermessung nur bei einem
   im aktiven Profil konfigurierten festen Messtaster; der Touch-off-Weg
   bleibt alternativ verfügbar.
4. **Programm** — G-Code-Ansicht mit Syntaxhervorhebung, einfache
   Bearbeitung, MDI-Zeile mit Historie, Dateiverwaltung (lokal + USB).
   Bearbeitet wird immer das Original, geladen bleibt die Laufkopie.
5. **Diagnose** — HAL-Signale live (Endschalter, Taster, Spindelstatus inkl.
   Modbus-Daten), Fehlerlog, Verbindungsstatus Service↔LinuxCNC↔Mesa.
6. **Konfiguration** — geführter Einrichtungsassistent + Expertenmodus
   (ADR-0007); im Alltag hinter einer Bestätigung, um versehentliche
   Änderungen zu vermeiden.

## Bediener-Workflow (Leitfaden fürs UI-Design)

Einschalten → Referenzieren → Einrichten (Nullpunkte) → Werkzeuge prüfen →
Programm laden → Vorschau kontrollieren → Ausführen. Erstinbetriebnahme
einer Maschine: Konfiguration (Assistent) vor allem anderen.

## Designregeln (aus ADR-0004)

- Bedienelemente ≥ ~12 mm / 48 px, keine Hover-only-Funktionen.
- Jede Aktion zusätzlich per Tastenkürzel (zentral dokumentiert).
- Sicherheitsrelevante Aktionen (Start, Referenzfahrt, Assistent-Testläufe)
  mit expliziter Bestätigung. Start und Werkzeugwechsel bestätigt keine Taste,
  die noch von vorher gedrückt ist.
- Große Listen und Bahnen dürfen die Seite nie anhalten, sonst hängt auch
  „Stopp": Gezeichnet wird nur, was sichtbar ist oder sich geändert hat.
- Über „Stopp" steht nichts, was erscheint, verschwindet oder seine Größe ändert. Der Knopf
  liegt während eines Laufs immer an derselben Stelle.
- Was anhält, wirkt beim Drücken, nicht beim Loslassen, und ist nie gesperrt: `StopButton` statt
  `TouchButton`.
- Ein fehlender Wert sperrt, was von ihm abhängt. Er zählt nie als „nein" oder „null".
- UI-Texte gemäß Glossar, zentral in `ui/src/i18n/de.ts`.
