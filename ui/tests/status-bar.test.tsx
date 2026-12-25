import { cleanup, render } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { StatusBar } from '../src/components/status-bar';
import { de } from '../src/i18n/de';
import type { SetupActionAvailability } from '../src/state/action-availability';
import { baseStatus, storeState } from './fixtures';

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
    const spindle = { ...baseStatus.spindle, stale: true };
    const state = storeState({ status: { ...baseStatus, spindle } });

    const statusBar = render(
      <StatusBar
        availability={availability}
        onOverride={vi
          .fn()
          .mockResolvedValue({ v: 1, type: 'command.response', id: 'x', status: 'accepted' })}
        state={state}
      />,
    );

    const spindleFact = statusBar.getByText('veraltet · Ist 11.980 · Soll 12.000 U/min');
    // In einer Spalte stand davon nur „veraltet“ da.
    expect(spindleFact.closest('dl')).toHaveClass('status-fact--columns-3');
    const activityFact = statusBar.getByText(de.activity.idle).closest('dl');
    expect(activityFact).toHaveClass('status-fact--columns-2');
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
        state={storeState({ status: { ...baseStatus, homed } })}
      />,
    );

    expect(statusBar.getByText(de.status.homed).nextSibling).toHaveTextContent(expected);
  });

  it('shows the observer role and removes override controls', () => {
    const observerStatusBar = render(
      <StatusBar
        availability={availability}
        onOverride={vi
          .fn()
          .mockResolvedValue({ v: 1, type: 'command.response', id: 'x', status: 'accepted' })}
        readOnly
        state={storeState({
          status: { ...baseStatus, access: { role: 'observer', lan_enabled: true } },
        })}
      />,
    );

    expect(observerStatusBar.getByText('Beobachten')).toBeInTheDocument();
    expect(
      observerStatusBar.queryByRole('heading', { name: /Overrides/i }),
    ).not.toBeInTheDocument();
  });
});
