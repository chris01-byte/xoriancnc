# Gestaltungsleitfaden XorianCNC

Dieser Leitfaden konkretisiert ADR-0004 für die sechs Hauptansichten. Die
verbindlichen Tokens liegen zentral in `ui/src/styles/global.css`; Komponenten
verwenden keine eigenen Farbwerte.

## Tokens

| Bereich | Token | Zweck |
|---|---|---|
| Fläche | `--color-bg`, `--color-surface`, `--color-surface-raised` | Dunkles, blendarmes Industriethema. |
| Text | `--color-text`, `--color-text-muted` | Mindestkontrast für Werkstattlicht. |
| Bewegung | `--color-rapid`, `--color-feed` | Eilgang bzw. Vorschub, identisch mit 3D-Vorschau. |
| Zustand | `--color-info`, `--color-warning`, `--color-danger`, `--color-dry-run` | Hinweis, Warnung, Fehler und Probelauf. |
| Geometrie | `--space-1` bis `--space-6`, `--radius-sm`, `--radius-md` | Einheitliche Abstände und Radien. |
| Schrift | `--font-size-base`, `--font-size-lg`, `--font-size-xl` | Mindestens 16 px Grundschrift und gut lesbare Überschriften. |

## Regeln

- Interaktive Flächen haben mindestens 48 px Höhe und einen sichtbaren
  Tastaturfokus. Hover ergänzt, ersetzt aber nie eine Bedienmöglichkeit.
- Jede Ansicht reserviert für Laden, Leerstand und Fehler eine Fläche; sie
  darf nicht zu einer weißen oder layout-springenden Leerstelle werden.
- Warnung, Fehler und Probelauf verwenden immer die Zustands-Tokens, auch in
  Dialogen und der 3D-Vorschau.
- Komponenten enthalten keine Inline-Farben oder ad-hoc-Abstände. Ein Test
  prüft dies außerhalb des zentralen Themes.
- Teil A verändert keine Maschinen- oder Zustandslogik.
