import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { OverrideSlider } from '../src/components/override-slider';
import { pointer } from './pointer';

const onChange = vi.fn();
const slider = (props: Partial<Parameters<typeof OverrideSlider>[0]> = {}) => (
  <OverrideSlider
    disabled={false}
    label="Vorschub"
    maximum={200}
    onChange={onChange}
    value={100}
    {...props}
  />
);
const handle = () => document.querySelector('.slider__handle')!;
const part = () => document.querySelector<HTMLElement>('.slider')!.style.getPropertyValue('--part');

/** Der Regler ist 244 px breit, sein Griff 44. Ein Pixel ist also ein Prozent. */
beforeEach(() => {
  onChange.mockClear();
  vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockImplementation(function (
    this: HTMLElement,
  ) {
    return { width: this.classList.contains('slider__handle') ? 44 : 244 } as DOMRect;
  });
});
afterEach(cleanup);

const place = { clientX: 500, clientY: 300 };
const press = (details: object = {}) =>
  pointer('pointerDown', { button: 0, buttons: 1, ...place, ...details }, handle());
const pull = (clientX: number, details: object = {}) =>
  pointer('pointerMove', { buttons: 1, ...place, clientX, ...details }, handle());

describe('SAFETY: Regler', () => {
  it('folgt dem Griff, und zwar ohne Sprung', () => {
    render(slider());
    press();
    pull(530);
    pull(531);
    pull(531);
    // Die ersten zehn Pixel zählen nicht mit.
    expect(onChange.mock.calls).toEqual([[120], [121]]);
    pull(450);
    expect(onChange).toHaveBeenLastCalledWith(40);
    pointer('pointerUp', {}, handle());
    pull(600);
    expect(onChange).toHaveBeenCalledTimes(3);
  });

  it('kennt auch eine untere Grenze', () => {
    // 200 px für 50 bis 200 %, ein Pixel ist also ein Dreiviertelprozent.
    render(slider({ minimum: 50 }));
    expect(part()).toBe(`${50 / 150}`);
    expect(screen.getByRole('slider')).toHaveAttribute('min', '50');
    press();
    pull(550);
    expect(onChange).toHaveBeenLastCalledWith(130);
    pull(200);
    expect(onChange).toHaveBeenLastCalledWith(50);
    cleanup();
    render(slider({ minimum: 50, value: 20 }));
    expect(part()).toBe('0');
  });

  it('rührt sich nicht, wenn ihn jemand nur antippt oder dabei verrutscht', () => {
    render(slider());
    press();
    pull(509);
    pull(491);
    pointer('pointerUp', {}, handle());
    fireEvent.click(handle());
    expect(onChange).not.toHaveBeenCalled();
  });

  it.each([
    ['steil', 520, 246],
    ['schräg', 536, 264],
    ['fast zur Seite', 540, 322],
    ['langsam nach unten, dann zur Seite', 505, 311],
  ])('folgt keinem Wischen über die Seite: %s', (_how, clientX, clientY) => {
    // Schon die erste Bewegung war 40 px lang, und erst danach rollte die Seite: 100 wurde 84.
    render(slider());
    press();
    pull(clientX, { clientY });
    pull(600, { clientY });
    expect(onChange).not.toHaveBeenCalled();
    expect(part()).toBe('0.5');
  });

  it('folgt auch einer Hand, die nicht ganz waagerecht zieht', () => {
    render(slider());
    press();
    pull(540, { clientY: 318 });
    expect(onChange).toHaveBeenCalledExactlyOnceWith(130);
  });

  it('nimmt daneben gar keinen Druck an', () => {
    // Er sprang sonst dorthin. Wer „Stopp“ verfehlte, stellte den Vorschub auf 190 %.
    render(slider());
    const surface = document.querySelector('.slider')!;
    pointer('pointerDown', { button: 0, buttons: 1, clientX: 700 }, surface);
    pointer('pointerMove', { buttons: 1, clientX: 600 }, surface);
    fireEvent.click(surface, { clientX: 700 });
    expect(onChange).not.toHaveBeenCalled();
  });

  it('bleibt in seinen Grenzen', () => {
    render(slider());
    press();
    pull(5000);
    pull(-5000);
    expect(onChange.mock.calls).toEqual([[200], [0]]);
  });

  it.each([
    ['die rechte Maustaste', { button: 2, buttons: 2 }],
    // Kommt die linke dazu, meldet der Browser keinen neuen Druck, nur diese Bewegung.
    ['die rechte Maustaste und dann die linke', { button: 2, buttons: 3 }],
    ['ein weiterer Finger', { isPrimary: false }],
  ])('folgt nicht, wenn %s ihn trifft', (_what, details) => {
    render(slider());
    press(details);
    pull(560, details);
    expect(onChange).not.toHaveBeenCalled();
  });

  it('folgt nur dem Finger, der ihn genommen hat', () => {
    render(slider());
    press();
    pull(560, { pointerId: 2 });
    expect(onChange).not.toHaveBeenCalled();
    pull(560);
    expect(onChange).toHaveBeenCalledExactlyOnceWith(150);
  });

  it('geht zurück, wenn der Browser daraus doch ein Rollen macht, aber nie nach oben', () => {
    render(slider());
    press();
    pull(540);
    expect(onChange).toHaveBeenLastCalledWith(130);
    pointer('pointerCancel', {}, handle());
    expect(onChange).toHaveBeenLastCalledWith(100);

    // Wer gerade bremst, weil etwas nicht stimmt, soll nicht wieder schneller werden.
    onChange.mockClear();
    press();
    pull(460);
    pointer('pointerCancel', {}, handle());
    expect(onChange).toHaveBeenCalledExactlyOnceWith(70);
  });

  it('geht dann auch nicht nach oben, wenn inzwischen ein anderes Gerät gebremst hat', () => {
    const { rerender } = render(slider());
    press();
    pull(530);
    expect(onChange).toHaveBeenCalledExactlyOnceWith(120);
    rerender(slider({ value: 10 }));
    pointer('pointerCancel', {}, handle());
    expect(onChange).toHaveBeenCalledOnce();
  });

  it.each(['pointerCancel', 'lostPointerCapture'] as const)('lässt nach %s los', (name) => {
    // So meldet der Browser, dass der Finger die Seite rollt.
    render(slider());
    press();
    pointer(name, {}, handle());
    pull(560);
    expect(onChange).not.toHaveBeenCalled();
  });

  it('lässt los, wenn die Maustaste außerhalb des Fensters losging', () => {
    render(slider());
    press();
    pull(560, { buttons: 0 });
    pull(570);
    expect(onChange).not.toHaveBeenCalled();
  });

  it('zeigt beim Ziehen, wohin, und danach wieder, was gilt', () => {
    const { rerender } = render(slider());
    expect(part()).toBe('0.5');
    press();
    pull(560);
    expect(part()).toBe('0.75');
    pointer('pointerUp', {}, handle());
    expect(part()).toBe('0.5');
    rerender(slider({ value: 150 }));
    expect(part()).toBe('0.75');
  });

  it('gibt den Griff ab, sobald er sich nicht mehr verstellen lässt', () => {
    const { rerender } = render(slider());
    press();
    pull(560);
    rerender(slider({ disabled: true }));
    expect(part()).toBe('0.5');
    pull(580);
    rerender(slider());
    pull(590);
    expect(onChange).toHaveBeenCalledTimes(1);
    cleanup();

    const locked = render(slider({ disabled: true }));
    expect(screen.getByRole('slider')).toBeDisabled();
    press();
    // Wer ihn gefasst hat, als er gesperrt war, meint nicht, was danach geschieht.
    locked.rerender(slider());
    pull(560);
    expect(onChange).toHaveBeenCalledTimes(1);
  });

  it('gibt den Griff ab, sobald niemand mehr weiß, wo er steht', () => {
    // Danach stand er auf 25 % neben „100 %“, und Pfeil rechts schickte 26.
    const { rerender } = render(slider());
    press();
    pull(410);
    expect(part()).toBe('0.1');
    rerender(slider({ value: null }));
    rerender(slider());
    expect(part()).toBe('0.5');
    expect(screen.getByRole('slider')).toHaveValue('100');
    onChange.mockClear();
    pull(600);
    expect(onChange).not.toHaveBeenCalled();
  });

  it('hat keinen Griff, solange niemand weiß, wo er steht', () => {
    render(slider({ value: null }));
    expect(document.querySelector('.slider__handle')).toBeNull();
    expect(screen.getByRole('slider')).toBeDisabled();
  });

  it('nimmt Pfeiltasten an, aber keine, die gleich ans Ende springt', () => {
    render(slider());
    const input = screen.getByRole('slider');
    for (const key of ['Home', 'End', 'PageUp', 'PageDown']) {
      expect(fireEvent.keyDown(input, { key }), key).toBe(false);
    }
    for (const key of ['ArrowLeft', 'ArrowRight', 'Tab']) {
      expect(fireEvent.keyDown(input, { key }), key).toBe(true);
    }
    fireEvent.change(input, { target: { value: '101' } });
    expect(onChange).toHaveBeenCalledExactlyOnceWith(101);
  });
});
