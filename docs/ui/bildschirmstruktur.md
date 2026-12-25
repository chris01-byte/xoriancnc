# Bildschirmstruktur XorianCNC (Stufe 1, Fräsen)

Bedienparadigma: Hybrid — Touch und Maus/Tastatur gleichwertig (ADR-0004).

## Dauerhaft sichtbarer Rahmen

- **Statusleiste (oben):** Tätigkeit (was die Maschine gerade tut, siehe
  `docs/service/zustandsmaschine.md`), Maschinenzustand (Not-Aus/Aus/Ein), Modus
  (Manuell/Auto/MDI), aktives WCS, aktuelles Werkzeug, referenzierte Achsen, Spindel, Overrides
  (Vorschub/Eilgang/Spindel) als Slider mit Wert. Reicht der Platz nicht, wird ein Text hinten
  abgeschnitten. Deshalb steht das Wichtige vorn, etwa „veraltet" vor der Drehzahl. Die Höhe der
  Leiste hängt nie vom Inhalt ab.
- **Meldungen:** Liste mit Zeit und Herkunft, die neueste oben. Sie sagt, was war. Worauf die
  Maschine wartet, zeigt ein Dialog, solange der Status es nennt.
- **DRO:** X/Y/Z, umschaltbar Absolut / Relativ / Restweg.
- **Navigationsleiste:** sechs Hauptansichten (Reihenfolge = typischer
  Arbeitsablauf von links nach rechts).
- Not-Aus-Zustand wird nur gespiegelt, nie aus der UI ausgelöst.

Nach „Stopp" auf einer Tafel, in einem Dialog oder im Hinweis folgt die **Tafel „Stopp gedrückt"**
mit dem, was die Maschine tut. „Zurück zur Bedienung" unten rechts schließt sie. Auf jeder Tafel
liegt „Stopp" genau in der Mitte des Bildschirms. Bis 3 s lang niemand gedrückt hat, hält auf
dieser Tafel jeder Druck an, der keinem anderen Knopf gilt.

Drei Anzeigen erscheinen nur, wenn etwas nicht stimmt (ADR-0034):

- **Tafel „Keine Verbindung zur Maschine":** deckt die ganze Seite, sobald die Werte 2 s alt
  sind. Darauf steht kein einziger alter Wert, nur „Stopp".
- **„Stopp nicht zugestellt", „nicht bestätigt", „nicht ausgeführt":** oben über allem, auch
  über der Tafel und der Anmeldung. Weil der Hinweis „Stopp" auf der Seite verdecken kann, hat er
  selbst einen, immer oben rechts. Er endet über der Bildmitte, damit „Stopp" auf der Tafel frei
  bleibt. „Gelesen" geht erst, wenn 3 s lang niemand gedrückt hat.
- **„Nicht lesbar":** am unteren Rand, nennt die fehlenden Angaben. An ihrer Stelle steht „—".

## Hauptansichten

1. **Einrichten** — Jogging (Schrittweiten 0,01/0,1/1 mm + kontinuierlich,
   mit Tasten nur nach dem Einschalten), Referenzfahrt, Nullpunkte setzen pro
   Achse und WCS (G54–G59), Antast-Dialoge (Kante, Ecke, Bohrung).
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
  mit expliziter Bestätigung. Den Start bestätigt keine Taste, die noch von
  vorher gedrückt ist.
- Was Spindel und Achsen in Gang setzt, während eine Hand in der Maschine sein
  kann, ist eine Sekunde zu halten: `HoldButton`, freigegeben von `useReadable`.
  Bisher ist das nur der Werkzeugwechsel (ADR-0027).
- Folgt auf einen Dialog gleich ein ähnlicher, liegen die Knöpfe an derselben
  Stelle, wie lang der Text auch ist.
- Große Listen und Bahnen dürfen die Seite nie anhalten, sonst hängt auch
  „Stopp": Gezeichnet wird nur, was sichtbar ist oder sich geändert hat.
- Über „Stopp" steht nichts, was erscheint, verschwindet oder seine Größe ändert. Der Knopf
  liegt während eines Laufs immer an derselben Stelle.
- Was anhält, wirkt beim Drücken, nicht beim Loslassen, und ist nie gesperrt: `StopButton` statt
  `TouchButton`. „Pause" ist nur gesperrt, wenn es nichts anzuhalten gibt.
- Jeder Dialog steckt in `Dialog`, jede Tafel in `StopPanel`. Verschwinden sie, nimmt die Seite nur
  an, was anhält, bis dort 0,7 s lang niemand gedrückt hat, und 2 s lang, wenn sie von selbst
  verschwanden. Sonst träfe der nächste Druck, was darunter lag. Wer etwas Eigenes über die Seite
  legt, ruft `useCover` selbst auf.
- Was von selbst verschwindet, bekommt `closesItself`. Dann bleibt „Stopp" daraus 2 s lang stehen,
  sichtbar und an derselben Stelle (ADR-0034).
- Ein Knopf, der etwas bestätigt oder eine Bewegung freigibt, wartet mit `useSettled`, bis sein
  Inhalt ebenso lange zu lesen war, auch hier 2 s, wenn er von selbst erschien (`surpriseMs`).
  Vorgewählt ist er nie.
- Keine Ansicht ist breiter als der Bildschirm. Sonst vergrößert ein Telefon die ganze Seite, und
  „Stopp" liegt zum Teil daneben.
- „Stopp" in einem Dialog, auf einer Tafel oder im Hinweis ruft `stopOnLayer` aus `app.tsx` auf.
  Dann folgt die Tafel „Stopp gedrückt", und der Knopf verschwindet nicht unter dem Finger.
- Keine Taste bewegt etwas, außer jemand hat es eigens eingeschaltet (`tastenkuerzel.md`).
- Werte, die sich ändern, stehen in der Liste für „grau" in `global.css`. Sonst sieht ein alter Wert
  wie ein neuer aus.
- Ein fehlender Wert sperrt, was von ihm abhängt. Er zählt nie als „nein" oder „null".
- UI-Texte gemäß Glossar, zentral in `ui/src/i18n/de.ts`.
