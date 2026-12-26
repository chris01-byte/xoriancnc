# ADR-0004: Web-Frontend im Kiosk-Modus, Hybrid-Bedienung

- Status: angenommen, die Regel zu den Tastenkürzeln geändert durch ADR-0035
- Datum: 2026-07-10

## Kontext

Bedienparadigma-Entscheidung: Touch-first, klassisch (Maus/Tastatur/
Handrad) oder Hybrid. Gewählt wurde **Hybrid: beides gleichwertig**.
Stack-Kandidaten: Qt/QML nativ vs. Web-Frontend.

## Entscheidung

**Web-Frontend (TypeScript) im Vollbild-Kiosk-Modus** (Chromium auf dem
Maschinenrechner), gespeist vom Machine-Service über WebSocket (ADR-0002).
3D-Bahnvorschau mit Three.js in `ui/src/viz/`.

Begründung: passt zur Schichtentrennung (ADR-0001), Remote-/Tablet-Zugriff
ohne Zusatzaufwand, stärkste KI-Agenten-Unterstützung im Web-Ökosystem,
vorhandene Three.js-Erfahrung. QML böte hier keinen relevanten Vorteil.

## Bedienregeln (verbindlich für alle UI-Arbeit)

- Interaktive Elemente mindestens fingertauglich (~12 mm / 48 px).
- Keine Funktion nur per Hover erreichbar.
- Tastenkürzel gibt es für „Stopp" und die Ansichten, nicht für Bewegungen und Bestätigungen; sie
  sind zentral dokumentiert (ADR-0035). Tasten, die etwas bewegen, wirken nur, wenn jemand sie
  eigens eingeschaltet hat (ADR-0034). Ursprünglich verlangte diese Regel ein Kürzel je Aktion.
- Handrad/Pendant läuft über HAL am UI vorbei; die UI spiegelt nur den
  Zustand. Not-Aus ist Hardware, wird nur angezeigt, nie ausgelöst.
- UI-Texte deutsch, zentral in `ui/src/i18n/de.ts` (AGENTS.md §4).

## Konsequenzen

- Kiosk-Setup (Autostart, Vollbild, Bildschirmschoner aus) gehört zu
  `deploy/` und ist Teil des Produkts.
- Browser-Sandbox erzwingt saubere API-Nutzung — direkter Hardwarezugriff
  aus der UI ist unmöglich, was Regel §2.2 der AGENTS.md technisch absichert.
