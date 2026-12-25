# ADR-0012: React/Vite-Toolchain für `xorian-ui`

- Status: angenommen
- Datum: 2026-07-10

## Kontext

Meilenstein 3 benötigt erstmals eine browserbasierte Oberfläche mit einer
dauerhaften Statusanzeige mit 10–20 Hz, einem testbaren WebSocket-Client und
touch- sowie tastaturfähigen Bedienflächen. Die UI soll später im Kiosk laufen,
bleibt aber von einer konkreten Maschinen- oder Hardware-Implementierung
getrennt.

## Entscheidung

`ui/` verwendet React mit TypeScript im strikten Modus und Vite als Build- und
Entwicklungswerkzeug. Reacts `useSyncExternalStore` bindet den kleinen,
frameworkunabhängigen WebSocket-Status-Store ohne zusätzliche
State-Management-Abhängigkeit an die Komponenten an. Vite stellt im
Entwicklungsbetrieb einen WebSocket-Proxy auf den Machine-Service bereit.

Für Qualitätssicherung werden Vitest, Testing Library und jsdom verwendet;
ESLint und Prettier prüfen TypeScript, React und Formatierung. Es kommen kein
UI-Kit, kein Router und kein CSS-Framework hinzu. Die Ansichten werden in M3
lokal geschaltet, um Bundle und Abhängigkeiten im Kiosk klein zu halten.

## Abhängigkeiten

| Paketgruppe | Zweck | Lizenz |
|---|---|---|
| `react`, `react-dom` | Komponenten und externe Store-Anbindung zur Laufzeit | MIT |
| `vite`, `@vitejs/plugin-react` | Entwicklung, Proxy und Produktions-Bundle | MIT |
| `typescript` | Strikte Typprüfung | Apache-2.0 |
| `vitest`, `@testing-library/*`, `jsdom` | UI- und WebSocket-Fake-Tests | MIT |
| `eslint`, `typescript-eslint`, React-Plugins, `prettier` | Linting und Formatierung | MIT |
| `@playwright/test` (seit LP-7) | Tests im echten Browser, als eigenes Paket unter `ui/browser-tests/` (ADR-0035) | Apache-2.0 |

## Konsequenzen

Die UI bleibt ein schlanker Browser-Client, der nur den Vertrag aus
`docs/api/` kennt. React bringt ein gut unterstütztes Ökosystem für
zugängliche Interaktion und Tests; Vites Bundle bleibt für eine einzelne
Kiosk-Anwendung ausreichend klein. Three.js und Routing bleiben ausdrücklich
außerhalb von M3 und werden erst bei ihrem fachlichen Bedarf entschieden.
