import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import type { StatusFields } from '../src/api/protocol';
import type { CommandSender } from '../src/features/setup/use-continuous-jog';
import { de } from '../src/i18n/de';
import type { SetupActionAvailability } from '../src/state/action-availability';
import { SetupView } from '../src/views/setup-view';
import { baseStatus, rejectedResponse } from './fixtures';

const available: SetupActionAvailability = {
  connected: true,
  enable: true,
  disable: true,
  home: true,
  jog: true,
  step: true,
  jogStop: true,
  wcs: true,
  override: true,
};

function acceptedCommand() {
  return Promise.resolve({
    v: 1 as const,
    type: 'command.response' as const,
    id: 'test',
    status: 'accepted' as const,
  });
}

const sendCommand = vi.fn<CommandSender>();
const view = (availability = available, status: StatusFields | null = baseStatus) => (
  <SetupView availability={availability} sendCommand={sendCommand} status={status} />
);
const keySwitch = (isOn: boolean) =>
  screen.getByRole('button', { name: isOn ? de.setup.keyJogOn : de.setup.keyJogOff });
const right = { code: 'ArrowRight', key: 'ArrowRight' };
const down = { code: 'PageDown', key: 'PageDown', shiftKey: true };
/** Drücke eine Taste dort, wo der Fokus ist. */
const press = (key: object) => fireEvent.keyDown(document.activeElement ?? document.body, key);

beforeEach(() => {
  sendCommand.mockReset().mockImplementation(acceptedCommand);
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

describe('Fahren mit Tasten', () => {
  const switchOn = () => {
    fireEvent.click(keySwitch(false));
    expect(keySwitch(true)).toHaveFocus();
  };

  it('SAFETY: bewegt nichts, solange es nicht eingeschaltet ist', () => {
    // Pfeil ab in der Auswahl des Koordinatensystems fuhr sonst mit dem zweiten Druck eine Achse.
    render(view());
    for (const target of [document.body, screen.getByRole('combobox'), keySwitch(false)]) {
      fireEvent.keyDown(target, right);
      fireEvent.keyDown(target, down);
      fireEvent.keyUp(target, right);
    }
    expect(sendCommand).not.toHaveBeenCalled();
  });

  it('fährt, solange die Taste gehalten wird', () => {
    render(view());
    switchOn();
    press(right);
    press({ ...right, repeat: true });
    fireEvent.keyUp(window, right);

    expect(sendCommand.mock.calls).toEqual([
      ['jog.start', { axis: 'x', direction: 'plus', velocity_mm_min: 500 }],
      ['jog.stop', { axis: 'x' }],
    ]);
  });

  it('SAFETY: fährt nach dem Totmann erst wieder, wenn jemand neu drückt', async () => {
    // Der Browser meldet eine gehaltene Taste immer wieder.
    vi.useFakeTimers();
    sendCommand.mockImplementation((action) =>
      action === 'jog.renew'
        ? Promise.resolve(rejectedResponse('test', 'jog_ended'))
        : acceptedCommand(),
    );
    render(view());
    switchOn();
    press(right);
    await act(() => vi.advanceTimersByTimeAsync(200));
    press({ ...right, repeat: true });
    expect(sendCommand.mock.calls.map(([action]) => action)).toEqual(['jog.start', 'jog.renew']);
    press(right);
    expect(sendCommand).toHaveBeenLastCalledWith('jog.start', expect.anything());
  });

  it('fährt mit Umschalt einen Schritt, auch wenn die Taste gehalten wird', () => {
    render(view());
    switchOn();
    press(down);
    press({ ...down, repeat: true });

    expect(sendCommand.mock.calls).toEqual([
      ['jog.increment', { axis: 'z', direction: 'minus', distance_mm: 0.1, velocity_mm_min: 500 }],
    ]);
  });

  it('SAFETY: hält an, auch wenn dieselbe Taste beim Loslassen anders heißt', () => {
    // NumLock macht aus „Pfeil rechts“ auf dem Ziffernblock beim Loslassen eine „6“.
    render(view());
    switchOn();
    press({ code: 'Numpad6', key: 'ArrowRight' });
    fireEvent.keyUp(window, { code: 'Numpad6', key: '6' });

    expect(sendCommand.mock.calls.at(-1)).toEqual(['jog.stop', { axis: 'x' }]);
  });

  it('SAFETY: ist aus, sobald etwas anderes bedient wird, und hält trotzdem beim Loslassen an', () => {
    render(view());
    switchOn();
    press(right);
    const [zero] = screen.getAllByRole('button', { name: /null/i });
    act(() => zero!.focus());
    expect(keySwitch(false)).toBeInTheDocument();
    fireEvent.click(zero!);
    expect(screen.getByRole('dialog')).toHaveFocus();
    press({ ...right, code: 'ArrowLeft', key: 'ArrowLeft' });
    fireEvent.keyUp(window, right);

    expect(sendCommand.mock.calls.map(([action]) => action)).toEqual(['jog.start', 'jog.stop']);
  });

  it('SAFETY: schaltet sich nach einer Minute ohne Taste ab, vorher nicht', () => {
    vi.useFakeTimers();
    render(view());
    switchOn();
    act(() => vi.advanceTimersByTime(50_000));
    press(down);
    act(() => vi.advanceTimersByTime(50_000));
    fireEvent.keyUp(window, down);
    press(right);
    act(() => vi.advanceTimersByTime(50_000));
    fireEvent.keyUp(window, right);
    act(() => vi.advanceTimersByTime(50_000));
    expect(keySwitch(true)).toBeInTheDocument();

    act(() => vi.advanceTimersByTime(11_000));
    expect(keySwitch(false)).toHaveFocus();
    sendCommand.mockClear();
    press(right);
    expect(sendCommand).not.toHaveBeenCalled();
  });

  it('SAFETY: ist nach einer Unterbrechung aus', () => {
    const rendered = render(view());
    switchOn();
    rendered.rerender(view(available, null));
    rendered.rerender(view());
    expect(keySwitch(false)).toBeInTheDocument();
  });

  it('fährt nichts, was gerade gesperrt ist', () => {
    render(view({ ...available, jog: false, step: false }));
    switchOn();
    press(right);
    press(down);
    expect(sendCommand).not.toHaveBeenCalled();
  });
});

describe('Einrichten', () => {
  it('sagt, warum ohne Referenz noch nichts fährt', () => {
    const rendered = render(view({ ...available, jog: false, step: false, wcs: false }));
    expect(rendered.getByText(de.setup.homeFirst)).toBeInTheDocument();

    rendered.rerender(view());
    expect(rendered.queryByText(de.setup.homeFirst)).not.toBeInTheDocument();
  });
});
