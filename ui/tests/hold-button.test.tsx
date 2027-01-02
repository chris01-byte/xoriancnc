import { act, cleanup, createEvent, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { HoldButton } from '../src/components/hold-button';
import { pointer } from './pointer';

const onHeld = vi.fn();
const view = (disabled = false) => (
  <HoldButton disabled={disabled} onHeld={onHeld}>
    Weiter
  </HoldButton>
);
const button = () => screen.getByRole('button');
const pass = (milliseconds: number) => act(() => vi.advanceTimersByTime(milliseconds));
/** Der Knopf liegt bei 100 bis 300 und 100 bis 160. */
let top = 100;
const on = { buttons: 1, clientX: 110, clientY: 110 };
const beside = { buttons: 1, clientX: 110, clientY: 165 };
const press = (details: object = {}) => pointer('pointerDown', { ...on, ...details }, button());

beforeEach(() => {
  vi.useFakeTimers();
  onHeld.mockClear();
  top = 100;
  vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockImplementation(
    () => new DOMRect(100, top, 200, 60),
  );
});
afterEach(() => {
  fireEvent.blur(window); // Kein Finger bleibt liegen.
  cleanup();
  vi.useRealTimers();
  vi.restoreAllMocks();
});

describe('HoldButton', () => {
  it('SAFETY: wirkt nach einer Sekunde Halten, und zwar einmal', () => {
    render(view());

    press();
    pass(950);
    expect(onHeld).not.toHaveBeenCalled();
    pass(50);
    expect(onHeld).toHaveBeenCalledTimes(1);
    pass(5000);
    pointer('pointerUp', {}, button());
    expect(onHeld).toHaveBeenCalledTimes(1);
  });

  it('SAFETY: Esc beendet das Halten, eine andere Taste nicht', () => {
    // Kurz vor dem Ende gedrückt, ging „Fortsetzen“ gleich nach dem „Stopp“ hinaus.
    render(view());
    press();
    pass(930);
    fireEvent.keyDown(document.body, { key: 'Escape' });
    pass(5000);
    expect(onHeld).not.toHaveBeenCalled();
    pointer('pointerUp', {}, button());

    press();
    fireEvent.keyDown(document.body, { key: 'Shift' });
    pass(1000);
    expect(onHeld).toHaveBeenCalledTimes(1);
  });

  it('SAFETY: Antippen, Doppelklick und Hämmern bewirken nichts, auch nicht zusammen', () => {
    render(view());

    for (let taps = 0; taps < 10; taps += 1) {
      press();
      pass(800);
      pointer('pointerUp', {}, button());
      fireEvent.click(button(), { detail: 1 });
      pass(20);
    }
    expect(onHeld).not.toHaveBeenCalled();
  });

  it('SAFETY: keine Taste und keine Bedienhilfe löst es aus', () => {
    render(view());
    button().focus();

    for (const key of ['Enter', ' ']) {
      for (let repeats = 0; repeats < 40; repeats += 1) {
        fireEvent.keyDown(button(), { key, repeat: repeats > 0 });
        pass(50);
      }
      fireEvent.keyUp(button(), { key });
    }
    fireEvent.click(button(), { detail: 0 });
    pass(2000);
    expect(onHeld).not.toHaveBeenCalled();
  });

  it.each([
    ['der Finger rutscht hinunter', () => pointer('pointerMove', beside, button())],
    // So meldet es der Browser, wenn der Zeiger nicht an den Knopf gebunden ist.
    ['der Finger anderswo rutscht', () => pointer('pointerMove', beside)],
    ['jemand anderswo loslässt', () => pointer('pointerUp', beside)],
    ['der Browser den Finger verliert', () => pointer('pointerCancel', on)],
    ['der Zeiger woanders gebunden wird', () => pointer('lostPointerCapture', on)],
    [
      // Hält noch eine andere Maustaste, meldet der Browser das Loslassen nur als Bewegung.
      'die Maustaste losgelassen ist',
      () => pointer('pointerMove', { ...on, pointerType: 'mouse', buttons: 2 }, button()),
    ],
    ['das Fenster nicht mehr vorn ist', () => fireEvent.blur(window)],
    ['die Seite verlassen wird', () => fireEvent(window, new Event('pagehide'))],
    [
      'die Seite nicht mehr zu sehen ist',
      () => {
        vi.spyOn(document, 'visibilityState', 'get').mockReturnValue('hidden');
        fireEvent(document, new Event('visibilitychange'));
      },
    ],
    ['sich ein Menü öffnet', () => fireEvent.contextMenu(button())],
  ])('SAFETY: beginnt von vorn, wenn %s', (_case, interrupt) => {
    render(view());

    press();
    pass(900);
    interrupt();
    // Wieder auf dem Knopf, aber nicht neu gedrückt
    pointer('pointerMove', on, button());
    pass(5000);
    expect(onHeld).not.toHaveBeenCalled();

    press();
    pass(950);
    expect(onHeld).not.toHaveBeenCalled();
    pass(50);
    expect(onHeld).toHaveBeenCalledTimes(1);
  });

  it('kümmert sich nach dem Loslassen nicht mehr um andere Drücke', () => {
    render(view());
    press();
    pass(300);
    pointer('pointerUp', on, button());

    pointer('pointerDown', beside);
    expect(button()).toHaveTextContent('1 Sekunde halten');
  });

  it('SAFETY: zählt neu, auch wenn der Browser das Loslassen dazwischen verschluckt', () => {
    render(view());
    press();
    pass(600);
    press();
    pass(950);
    expect(onHeld).not.toHaveBeenCalled();
    pass(2000);
    expect(onHeld).toHaveBeenCalledTimes(1);
  });

  it('SAFETY: erfährt auch außerhalb des Fensters, dass jemand loslässt', () => {
    // Weggezogen und nach 0,2 s losgelassen: Ohne die Bindung lief die Uhr weiter und bestätigte.
    const capture = vi.fn();
    render(view());
    Object.defineProperty(button(), 'setPointerCapture', { value: capture });
    press({ pointerId: 7 });
    expect(capture.mock.calls).toEqual([[7]]);
  });

  it('SAFETY: ein Unterarm berührt den Bildschirm an mehreren Stellen und bewirkt nichts', () => {
    render(view());

    press();
    pass(500);
    pointer('pointerDown', { pointerId: 2, isPrimary: false });
    pass(3000);
    expect(onHeld).not.toHaveBeenCalled();
    expect(button()).toHaveAccessibleName('Weiter Nur mit einem Finger halten');

    // Der andere liegt noch auf. Dann beginnt auch kein neuer Druck.
    pointer('pointerUp', {}, button());
    press({ pointerId: 3, isPrimary: false });
    pass(3000);
    expect(onHeld).not.toHaveBeenCalled();

    pointer('pointerUp', { pointerId: 2, isPrimary: false });
    pointer('pointerUp', { pointerId: 3, isPrimary: false }, button());
    press();
    expect(button()).toHaveAccessibleName('Weiter 1 Sekunde halten');
    pass(1000);
    expect(onHeld).toHaveBeenCalledTimes(1);
  });

  it('hält durch, wenn der Finger auf dem Knopf wandert oder der Browser langes Halten meldet', () => {
    render(view());

    press();
    pass(500);
    pointer('pointerMove', { ...on, clientX: 290, clientY: 155 }, button());
    // Eine Maus, die nur vorbeikommt, zählt nicht als zweiter Finger.
    pointer('pointerMove', { pointerId: 9, pointerType: 'mouse' });
    // Mit der Maus wandert beim Drücken der Fokus vom Dialog auf den Knopf.
    fireEvent.blur(document.body);
    for (const pointerType of ['touch', 'pen']) {
      const menu = createEvent.contextMenu(button());
      Object.defineProperty(menu, 'pointerType', { value: pointerType });
      fireEvent(button(), menu);
      expect(menu.defaultPrevented).toBe(true);
    }
    pass(500);
    expect(onHeld).toHaveBeenCalledTimes(1);
  });

  it.each([
    ['einer anderen Maustaste', { pointerType: 'mouse', button: 2, buttons: 2 }],
    // Dann liegt schon etwas anderes auf dem Bildschirm, etwa ein Ärmel.
    ['einem weiteren Finger', { isPrimary: false, pointerId: 2 }],
  ])('SAFETY: beginnt gar nicht erst mit %s', (_case, details) => {
    render(view());
    press(details);
    pass(3000);
    expect(onHeld).not.toHaveBeenCalled();
  });

  it('SAFETY: beginnt nicht, während jemand anderswo eine Maustaste hält', () => {
    // Für den Browser ist der Finger dann trotzdem der erste seiner Art.
    render(view());
    pointer('pointerDown', { pointerId: 9, pointerType: 'mouse' });
    press();
    pass(3000);
    expect(onHeld).not.toHaveBeenCalled();
    expect(button()).toHaveAccessibleName('Weiter Nur mit einem Finger halten');
  });

  it('SAFETY: beginnt gar nicht, wenn der Browser den Finger schon nicht mehr kennt', () => {
    // Die Uhr lief dann schon, und niemand hörte mehr auf das Loslassen: Ein Antippen genügte.
    render(view());
    Object.defineProperty(button(), 'setPointerCapture', {
      value: () => {
        throw new DOMException('gone', 'NotFoundError');
      },
    });
    press();
    pass(5000);
    expect(onHeld).not.toHaveBeenCalled();
  });

  it('SAFETY: ein Druck zählt nur, solange der Knopf bedienbar ist', () => {
    // Einen Finger auf einem gesperrten Knopf meldet der Browser genauso.
    const rendered = render(view(true));
    press();
    pass(500);
    rendered.rerender(view());
    pass(3000);
    // Er merkt sonst nicht, warum nichts geschieht.
    expect(button()).toHaveAccessibleName('Weiter 1 Sekunde loslassen, dann neu halten');
    pointer('pointerUp', {}, button());

    press();
    expect(button()).toHaveAccessibleName('Weiter 1 Sekunde halten');
    pass(900);
    rendered.rerender(view(true));
    pass(3000);
    // Der Finger liegt noch auf, gedrückt hat aber niemand neu.
    rendered.rerender(view());
    pass(3000);
    expect(onHeld).not.toHaveBeenCalled();
  });

  it('nennt auch gesperrt den richtigen Grund, wenn noch etwas auf dem Bildschirm liegt', () => {
    // Solange es dort liegt, bleibt er gesperrt. Loslassen und neu halten hilft dann nicht.
    render(view(true));
    pointer('pointerDown', { pointerId: 7 });
    press({ isPrimary: false, pointerId: 2 });
    expect(button()).toHaveAccessibleName('Weiter Nur mit einem Finger halten');
  });

  it('SAFETY: eine Seite, die gerade hängt, zählt nicht weiter', () => {
    // Das Loslassen meldet der Browser erst danach, vielleicht nach dem nächsten Takt.
    render(view());
    press();
    pass(500);
    const now = performance.now();
    const clock = vi.spyOn(performance, 'now').mockReturnValue(now + 60_000);
    pass(50);
    clock.mockRestore();
    pointer('pointerUp', on, button());
    pass(3000);
    expect(onHeld).not.toHaveBeenCalled();
  });

  it('SAFETY: beginnt von vorn, wenn der Knopf unter dem Finger wegrutscht', () => {
    render(view());
    press();
    pass(500);
    top = 180;
    pass(5000);
    expect(onHeld).not.toHaveBeenCalled();
  });

  it('zeigt, wie lange noch, und sagt, was zu tun ist', () => {
    render(view());
    const fill = () => button().querySelector<HTMLElement>('.hold-button__fill')?.style.width;
    expect(button()).toHaveAccessibleName('Weiter 1 Sekunde halten');
    expect(fill()).toBe('0%');

    press();
    pass(500);
    expect(fill()).toBe('50%');
    pointer('pointerUp', {}, button());
    expect(fill()).toBe('0%');
  });

  it('lässt nach dem Verschwinden nichts zurück', () => {
    const rendered = render(view());
    press();
    rendered.unmount();
    pass(3000);
    expect(onHeld).not.toHaveBeenCalled();
    expect(vi.getTimerCount()).toBe(0);
  });
});
