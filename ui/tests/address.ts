import { onTestFinished } from 'vitest';

interface TestBrowser {
  reconfigure: (settings: { url: string }) => void;
}

/** Tu bis zum Ende des Tests so, als käme die Seite von einer anderen Adresse. */
export function openAddress(url: string): void {
  // `window.location` lässt sich nicht ersetzen. Vitest gibt dafür den nachgestellten Browser heraus.
  const { jsdom } = globalThis as unknown as { jsdom: TestBrowser };
  const before = window.location.href;
  jsdom.reconfigure({ url });
  onTestFinished(() => jsdom.reconfigure({ url: before }));
}
