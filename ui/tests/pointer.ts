import { createEvent, fireEvent } from '@testing-library/react';

type PointerEventName =
  'pointerDown' | 'pointerUp' | 'pointerMove' | 'pointerCancel' | 'lostPointerCapture';

/** Melde einen Zeiger so, wie es der Browser tut. jsdom kennt die Angaben dazu nicht. */
export function pointer(
  name: PointerEventName,
  details: object = {},
  target: Element = document.body,
) {
  const event = createEvent[name](target);
  const all = { pointerId: 1, pointerType: 'touch', isPrimary: true, buttons: 0, ...details };
  for (const [key, value] of Object.entries(all)) Object.defineProperty(event, key, { value });
  fireEvent(target, event);
}
