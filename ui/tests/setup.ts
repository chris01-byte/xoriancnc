import '@testing-library/jest-dom/vitest';
import { beforeEach } from 'vitest';

import { pressGuard } from '../src/state/press-guard';

// jsdom ordnet nichts an. Zu sehen ist deshalb, was gerade den Fokus hat.
document.elementFromPoint = () => document.activeElement;

// Was nicht vom Drücken handelt, wartet nicht. Den richtigen Wert prüft press-guard.test.tsx.
beforeEach(() => {
  pressGuard.quietMs = 0;
  // Ein offener Stopp übersteht ein Neuladen der Seite, aber keinen anderen Test.
  sessionStorage.clear();
});
