import { defineConfig } from '@playwright/test';

/** Hier läuft der Service mit LinuxCNC, gegen den `machine` prüft. Er liefert auch die Oberfläche. */
const machineUrl = process.env.XORIAN_URL;
const previewUrl = 'http://127.0.0.1:4173';

/**
 * Zwei Reihen (ADR-0035): `frame` prüft die gebaute Oberfläche mit einem nachgestellten Service,
 * `machine` die wichtigsten Abläufe am echten LinuxCNC.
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
      use: { baseURL: machineUrl },
    },
  ],
  webServer:
    machineUrl === undefined
      ? {
          command: 'npx vite preview --host 127.0.0.1 --port 4173 --strictPort',
          cwd: '..',
          url: previewUrl,
          reuseExistingServer: true,
        }
      : undefined,
});
