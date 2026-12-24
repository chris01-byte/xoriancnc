import { cleanup, fireEvent, render } from '@testing-library/react';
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
