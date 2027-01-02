import { defineConfig } from '@playwright/test';

/**
 * Die Adresse mit Schlüssel, die `python -m xoriand --show-link` zeigt. Dort läuft der Service mit
 * LinuxCNC, gegen den `machine` prüft.
 */
const machineLink = process.env.XORIAN_LINK;
const previewUrl = 'http://127.0.0.1:4173';

/**
 * Drei Reihen (ADR-0035): `frame` prüft die gebaute Oberfläche mit einem nachgestellten Service,
 * `machine` die wichtigsten Abläufe am echten LinuxCNC und `card` die Inbetriebnahme, dort hängt an
 * LinuxCNC eine nachgebildete Karte (`service/tests/hal/card_mill.py`).
 */
export default defineConfig({
  testDir: '.',
  forbidOnly: true,
  // Ein Test, der nur manchmal besteht, ist ein Befund.
  retries: 0,
  reporter: [['list']],
  use: {
    locale: 'de-DE',
    viewport: { width: 1280, height: 800 },
    launchOptions: {
      // Ohne Grafikkarte zeichnet Chromium die Vorschau selbst.
      args: ['--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader'],
    },
  },
  projects: [
    {
      name: 'frame',
      testMatch: 'frame*.spec.ts',
      fullyParallel: true,
      use: { baseURL: previewUrl },
    },
    {
      name: 'machine',
      testMatch: 'machine*.spec.ts',
      // Alle bedienen dieselbe Maschine.
      workers: 1,
      use: { baseURL: machineLink },
    },
    {
      name: 'card',
      testMatch: 'card.spec.ts',
      workers: 1,
      // Sonst wartete jemand vor einer Taste, die es nicht mehr gibt, bis zum Ende des Tests.
      use: { actionTimeout: 10_000, baseURL: machineLink },
    },
  ],
  webServer:
    machineLink === undefined
      ? {
          command: 'npx vite preview --host 127.0.0.1 --port 4173 --strictPort',
          cwd: '..',
          url: previewUrl,
          reuseExistingServer: true,
        }
      : undefined,
});
