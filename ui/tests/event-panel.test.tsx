import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { EventPanel } from '../src/components/event-panel';
import { de } from '../src/i18n/de';
import { baseStatus, rejectedResponse } from './fixtures';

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
        state={{
          connection: 'online',
          status: baseStatus,
          lastSeq: 0,
          events: [],
          commandError: rejectedResponse('test', reason, message),
        }}
      />,
    );

    expect(screen.getByRole('alert')).toHaveTextContent(expected);
  });
});
