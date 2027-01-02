import '@testing-library/jest-dom/vitest';
import { configure } from '@testing-library/react';
import { beforeEach } from 'vitest';

import { pressGuard } from '../src/state/press-guard';

// `waitFor` gäbe sonst nach einer Sekunde auf, und so lange hängt ein überlasteter Rechner leicht.
configure({ asyncUtilTimeout: 5000 });

// jsdom ordnet nichts an. Zu sehen ist deshalb, was gerade den Fokus hat.
document.elementFromPoint = () => document.activeElement;

// Was nicht vom Drücken handelt, wartet nicht. Die richtigen Werte prüft press-guard.test.tsx.
beforeEach(() => {
  pressGuard.quietMs = pressGuard.surpriseMs = pressGuard.calmMs = pressGuard.letGoMs = 0;
  // Ein offener Stopp übersteht ein Neuladen der Seite, aber keinen anderen Test. Ebenso eine Hand,
  // die im vorigen noch etwas drückte.
  sessionStorage.clear();
  window.dispatchEvent(new Event('blur'));
  delete document.body.dataset.guarded;
});

// jsdom rollt nichts. Neuere Browser geben hier ein Promise zurück. Aus einem Effekt weitergereicht,
// hielt es React für dessen Aufräumen, und die ganze Seite war weg (B-433).
Element.prototype.scrollIntoView = () => Promise.resolve() as unknown as undefined;
