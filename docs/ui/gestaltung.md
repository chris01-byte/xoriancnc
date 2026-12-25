# Gestaltung

Die Oberfläche soll als Steuerung einer Maschine zu erkennen sein. Was dahintersteht, sagt
[ADR-0036](../adr/ADR-0036-gestaltung-nach-cnc-steuerungen.md).

## Wo was steht

| Datei unter `ui/src/styles/` | Inhalt |
|---|---|
| `tokens.css` | alle Farben für hell und dunkel, Schriftgrößen und Maße |
| `base.css` | Grundregeln, Tasten, Eingabefelder |
| `frame.css` | der feste Rahmen, Zustandsfeld, „Stopp", Tastenreihen, Schutz nach dem Drücken |
| `components.css` | Fenster, Istwerte, Regler, Hinweise und andere Bausteine |
| `dialogs.css`, `views.css` | Dialoge, die einzelnen Ansichten |
| `small-screens.css` | alles unter 1280 × 800 |
| `fonts/` | die Schrift Barlow Semi Condensed mit ihrer Lizenz |

## Farben

| Farbe | Bedeutung |
|---|---|
| Rot | Gefahr, Störung und „Stopp" |
| Gelb | ungewöhnlich, erst lesen |
| Grün | in Betrieb, etwas bewegt sich |
| Blau | der Bediener muss etwas tun |
| Akzent (Petrol) | was gewählt ist, als Balken an der Taste |
| Grau | alles andere |

Keine Farbe steht allein: Zeichen oder Wort sagen immer dasselbe.

## Regeln

- Fenster haben eine Titelleiste und stoßen mit 2 Pixeln Abstand aneinander. Keine runden Ecken, keine Schatten,
  keine Verläufe, kein Fenster in einem Fenster.
- Was man drückt, ist mindestens 48 Pixel hoch und hat einen sichtbaren Fokus. Ein Test im Browser misst nach.
- Gedrückt wird „Stopp" dunkler, nie grau. Grau heißt „gesperrt".
- Farben und Maße kommen aus `tokens.css`, auch für die 3D-Vorschau. Neue Token heißen nach ihrer Aufgabe, nicht
  nach ihrer Farbe.
- Laden, Leerstand und Fehler haben einen Platz und schieben keine Taste weg.
- Zeichen sind Vektorgrafiken in `symbols.tsx`, keine Schriftzeichen.

`ui/tests/theme.test.ts` prüft den Kontrast jeder Kombination aus Schrift und Grund in beiden Schemata und lehnt
Farben, Rundungen und Schatten außerhalb der Token ab.
