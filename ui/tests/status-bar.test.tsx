import { cleanup, render } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { StatusBar } from '../src/components/status-bar';
import { de } from '../src/i18n/de';
import type { SetupActionAvailability } from '../src/state/action-availability';
import type { MachineStoreState } from '../src/state/machine-store';
import { baseStatus } from './fixtures';

afterEach(cleanup);

const availability: SetupActionAvailability = {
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

describe('StatusBar spindle telemetry', () => {
  it('shows actual rpm beside target rpm and marks stale values visibly', () => {
    const state: MachineStoreState = {
      connection: 'online',
      status: {
        ...baseStatus,
        spindle: { ...baseStatus.spindle, stale: true },
      },
      lastSeq: 0,
      events: [],
      commandError: null,
    };

    const statusBar = render(
      <StatusBar
        availability={availability}
        onOverride={vi
          .fn()
          .mockResolvedValue({ v: 1, type: 'command.response', id: 'x', status: 'accepted' })}
        state={state}
      />,
    );

    expect(
      statusBar.getByText('Soll 12.000 U/min · Ist 11.980 U/min · veraltet'),
    ).toBeInTheDocument();
  });

  it.each([
    [{ x: true, y: true, z: true }, 'X Y Z'],
    [{ x: true, y: false, z: true }, 'X Z'],
    [{ x: false, y: false, z: false }, de.status.noAxisHomed],
  ])('nennt nur die referenzierten Achsen: %o', (homed, expected) => {
    const statusBar = render(
      <StatusBar
        availability={availability}
        onOverride={vi.fn()}
        state={{
          connection: 'online',
          status: { ...baseStatus, homed },
          lastSeq: 0,
          events: [],
          commandError: null,
        }}
      />,
    );

    expect(statusBar.getByText(de.machineState.homed).nextSibling).toHaveTextContent(expected);
  });

  it('shows the observer role and removes override controls', () => {
    const observerStatusBar = render(
      <StatusBar
        availability={availability}
        onOverride={vi
          .fn()
          .mockResolvedValue({ v: 1, type: 'command.response', id: 'x', status: 'accepted' })}
        readOnly
        state={{
          connection: 'online',
          status: { ...baseStatus, access: { role: 'observer', lan_enabled: true } },
          lastSeq: 0,
          events: [],
          commandError: null,
        }}
      />,
    );

    expect(observerStatusBar.getByText('Beobachten')).toBeInTheDocument();
    expect(
      observerStatusBar.queryByRole('heading', { name: /Overrides/i }),
    ).not.toBeInTheDocument();
  });
});
