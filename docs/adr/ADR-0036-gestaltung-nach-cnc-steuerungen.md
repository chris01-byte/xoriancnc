# ADR-0036: Gestaltung nach dem Vorbild von CNC-Steuerungen

- Status: angenommen
- Datum: 2026-12-25
- Beziehungen: ergänzt ADR-0035 (Aufteilung und Verhalten). Einzelheiten stehen in
  `docs/ui/gestaltung.md`

## Kontext

Die erste Oberfläche sah aus wie eine beliebige Webseite: dunkelblauer Verlauf, abgerundete Karten in
Karten, Schatten, große farbige Knöpfe. Der Betreiber wünscht sich etwas, das man als Steuerung einer
Maschine erkennt, angelehnt an SINUMERIK und HEIDENHAIN, in einer eigenen modernen Form.

## Entscheidung

**Was übernommen ist, ist die Ordnung, nicht das Aussehen einer Marke.** Feste Fenster mit Titelleiste,
große Istwerte, die Buchstaben T, F und S, Tastenreihen am Rand, ein helles und ein dunkles Schema. Namen,
Logos, Hausfarben und Symbole anderer Hersteller kommen nicht vor.

**Flächen statt Karten.** Fenster stoßen aneinander, getrennt durch eine Fuge von 2 Pixeln. Keine runden
Ecken, keine Schatten, keine Verläufe, keine Karte in einer Karte.

**Farbe bedeutet etwas.** Rot, Gelb, Grün und Blau stehen nur für Zustände (ADR-0035). Was gewählt ist,
zeigt eine helle Taste mit einem Balken in der einen Akzentfarbe. Alles andere ist grau.

**Eine technische Schrift.** Barlow Semi Condensed (SIL Open Font License 1.1) ist schmal, erinnert an
DIN-Schilder und hat gleich breite Ziffern, sodass Istwerte nicht zittern. Sie liegt im Repository unter
`ui/src/styles/fonts/`, denn die Maschine hat kein Internet. Eigene Zeichen für Zustände sind kleine
Vektorgrafiken im Code, keine Schriftzeichen, die je nach Rechner anders aussehen.

**Hell und dunkel.** Hell ist vorgegeben, weil es in einer beleuchteten Werkstatt besser zu lesen ist.
Umgeschaltet wird am Bildschirm, jedes Gerät merkt sich seine Wahl.

**Alles an einer Stelle.** Farben, Abstände und Schriftgrößen stehen in `ui/src/styles/tokens.css`, nach
ihrer Aufgabe benannt, für beide Schemata. Auch die 3D-Vorschau liest sie dort. Ein Test rechnet für jede
Kombination von Schrift und Grund den Kontrast nach: mindestens 4,5 zu 1. Istwerte und das Wort im
Zustandsfeld sind dazu groß geschrieben, damit man sie aus einigen Metern liest.

## Verworfen

- **Einen Hersteller nachbauen:** Fremde Marken, und nichts Eigenes.
- **Ein fertiges UI-Paket:** Es sähe wieder aus wie alle, und jede Abhängigkeit muss gepflegt werden.
- **Die Schrift über npm holen:** Es sind vier Dateien, die sich nie ändern.
- **Nur dunkel:** In hellem Licht spiegelt es.

## Konsequenzen

- Wer etwas Neues gestaltet, nimmt vorhandene Bausteine und Token. Ein Test lehnt Farben, Rundungen und
  Schatten außerhalb der Token ab.
- Die Lizenz der Schrift steht in `docs/lizenzen.md` und liegt neben den Dateien.
