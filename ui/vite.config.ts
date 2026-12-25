import react from '@vitejs/plugin-react';
import { defineConfig } from 'vitest/config';

export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:8400',
        changeOrigin: true,
      },
      '/ws': {
        target: 'ws://127.0.0.1:8400',
        ws: true,
      },
    },
  },
  test: {
    // Die Tests im echten Browser laufen mit Playwright.
    include: ['tests/**/*.test.{ts,tsx}'],
    // Sonst wären die Stilvorlagen leer, die ein paar Tests als Text lesen.
    css: true,
    environment: 'jsdom',
    setupFiles: './tests/setup.ts',
    restoreMocks: true,
    // Ein überlasteter Rechner macht keinen Test rot. Endlos warten soll trotzdem keiner.
    testTimeout: 20_000,
  },
});
