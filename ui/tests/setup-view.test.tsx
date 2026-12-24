import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import type { CommandSender } from '../src/features/setup/use-continuous-jog';
import { de } from '../src/i18n/de';
import type { SetupActionAvailability } from '../src/state/action-availability';
import { SetupView } from '../src/views/setup-view';
import { baseStatus } from './fixtures';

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

describe('SetupView keyboard jog', () => {
  afterEach(() => {
    cleanup();
  });

  it('routes a held direction key through the same continuous jog start and stop path', () => {
    const sendCommand = vi.fn<CommandSender>().mockImplementation(acceptedCommand);
    render(<SetupView availability={available} sendCommand={sendCommand} status={baseStatus} />);

    fireEvent.keyDown(window, { key: 'ArrowRight' });
    fireEvent.keyUp(window, { key: 'ArrowRight' });

    expect(sendCommand.mock.calls).toEqual([
      ['jog.start', { axis: 'x', direction: 'plus', velocity_mm_min: 500 }],
      ['jog.stop', { axis: 'x' }],
    ]);
  });

  it('hält an, wenn dieselbe Taste beim Loslassen anders heißt', () => {
    // SAFETY: NumLock macht aus „Pfeil rechts“ auf dem Ziffernblock beim Loslassen eine „6“.
    const sendCommand = vi.fn<CommandSender>().mockImplementation(acceptedCommand);
    render(<SetupView availability={available} sendCommand={sendCommand} status={baseStatus} />);

    fireEvent.keyDown(window, { code: 'Numpad6', key: 'ArrowRight' });
    fireEvent.keyUp(window, { code: 'Numpad6', key: '6' });

    expect(sendCommand.mock.calls.at(-1)).toEqual(['jog.stop', { axis: 'x' }]);
  });

  it('hält beim Loslassen auch an, wenn inzwischen ein Dialog offen ist', () => {
    const sendCommand = vi.fn<CommandSender>().mockImplementation(acceptedCommand);
    render(<SetupView availability={available} sendCommand={sendCommand} status={baseStatus} />);

    fireEvent.keyDown(window, { code: 'ArrowRight', key: 'ArrowRight' });
    const [zero] = screen.getAllByRole('button', { name: /null/i });
    fireEvent.click(zero!);
    expect(screen.getByRole('dialog')).toBeInTheDocument();
    fireEvent.keyUp(window, { code: 'ArrowRight', key: 'ArrowRight' });

    expect(sendCommand.mock.calls.at(-1)).toEqual(['jog.stop', { axis: 'x' }]);
  });

  it('sagt, warum ohne Referenz noch nichts fährt', () => {
    const waiting = { ...available, jog: false, step: false, wcs: false };
    const view = (availability: SetupActionAvailability) => (
      <SetupView
        availability={availability}
        sendCommand={vi.fn<CommandSender>()}
        status={baseStatus}
      />
    );
    const rendered = render(view(waiting));
    expect(rendered.getByText(de.setup.homeFirst)).toBeInTheDocument();

    rendered.rerender(view(available));
    expect(rendered.queryByText(de.setup.homeFirst)).not.toBeInTheDocument();
  });

  it('routes shift plus a direction key through one incremental jog', () => {
    const sendCommand = vi.fn<CommandSender>().mockImplementation(acceptedCommand);
    render(<SetupView availability={available} sendCommand={sendCommand} status={baseStatus} />);

    fireEvent.keyDown(window, { key: 'PageDown', shiftKey: true });

    expect(sendCommand.mock.calls).toEqual([
      ['jog.increment', { axis: 'z', direction: 'minus', distance_mm: 0.1, velocity_mm_min: 500 }],
    ]);
  });
});
