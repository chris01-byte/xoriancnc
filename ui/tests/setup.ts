import '@testing-library/jest-dom/vitest';
import { beforeEach } from 'vitest';

import { pressGuard } from '../src/state/press-guard';

// Was nicht vom Drücken handelt, wartet nicht. Den richtigen Wert prüft press-guard.test.tsx.
beforeEach(() => {
  pressGuard.quietMs = 0;
});
