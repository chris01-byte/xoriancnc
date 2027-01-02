import { expect } from 'vitest';

/**
 * Der Fokus liegt auf dem Text des Dialogs. So löst keine Taste einen Knopf aus, und die Pfeil- und
 * Bildtasten rollen, was nicht auf einmal zu sehen ist.
 */
export function expectTextFocused(dialog: HTMLElement): void {
  expect(document.activeElement).toBe(dialog.querySelector('.dialog__body'));
}
