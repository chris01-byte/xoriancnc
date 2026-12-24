import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { EventPanel } from '../src/components/event-panel';
import { de } from '../src/i18n/de';
import { apiEvent, rejectedResponse, storeState } from './fixtures';

afterEach(cleanup);

describe('Ablehnungen', () => {
  it.each([
    ['not_executed', 'LinuxCNC meldet: Bad character', 'LinuxCNC meldet: Bad character'],
    ['not_executed', undefined, de.commandReasons.not_executed],
    ['not_found', "Das Programm 'a.ngc' wurde nicht gefunden.", "Das Programm 'a.ngc' wurde"],
    ['busy', 'The machine is busy.', de.commandReasons.busy],
    ['jog_ended', undefined, de.commandReasons.jog_ended],
    ['something_new', undefined, de.commandReasons.unknown],
  ])('%s mit Meldung %s zeigt %s', (reason, message, expected) => {
    render(
      <EventPanel
        onDismissCommandError={vi.fn()}
        state={storeState({ commandError: rejectedResponse('test', reason, message) })}
      />,
    );

    expect(screen.getByRole('alert')).toHaveTextContent(expected);
  });
});

describe('Meldungen', () => {
  it('nennt Schwere, Herkunft, Uhrzeit und Text', () => {
    vi.useFakeTimers({ now: new Date('2026-12-24T12:00:00') });
    const at = (time: string) => new Date(`2026-12-${time}`).toISOString();
    const events = [
      apiEvent(3, { name: 'program_ended', message: 'Fertig.', timestamp: at('24T11:58:07') }),
      apiEvent(2, {
        sender: 'linuxcnc',
        severity: 'error',
        message: 'joint 0 following error',
        timestamp: at('23T17:05:00'),
      }),
      apiEvent(1, { severity: 'warning', timestamp: at('23T17:04:59') }),
    ];
    render(
      <EventPanel
        onDismissCommandError={vi.fn()}
        state={storeState({
          messages: events.map((event, index) => ({ event, afterGap: index === 1 })),
        })}
      />,
    );
    vi.useRealTimers();

    const texts = screen.getAllByRole('listitem').map((item) => item.textContent);
    expect(texts).toEqual([
      `${de.eventName.program_ended}11:58:07Fertig.`,
      `Fehler von LinuxCNC23.12., 17:05:00joint 0 following error${de.event.gap}`,
      `${de.severity.warning}23.12., 17:04:59Meldung 1`,
    ]);
  });

  it('sagt, wenn es keine gibt', () => {
    render(<EventPanel onDismissCommandError={vi.fn()} state={storeState()} />);

    expect(screen.getByText(de.event.noEvents)).toBeInTheDocument();
  });
});
