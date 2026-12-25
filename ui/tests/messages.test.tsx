import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import type { ApiEvent, RejectedCommandResponse } from '../src/api/protocol';
import { MessageLine } from '../src/components/message-line';
import { MessageList } from '../src/components/message-list';
import { de } from '../src/i18n/de';
import type { Message } from '../src/state/machine-store';
import { readKey } from '../src/state/messages';
import { apiEvent, message, rejectedResponse, statusDelta } from './fixtures';
import { ServiceStub } from './service';

afterEach(cleanup);

const line = (
  events: readonly ApiEvent[],
  {
    error = null,
    readUntil = null,
  }: { error?: RejectedCommandResponse | null; readUntil?: string | null } = {},
) => (
  <MessageLine
    commandError={error}
    messages={events.map(message)}
    onOpen={vi.fn()}
    readUntil={readUntil}
  />
);
const button = () => screen.getByRole('button');

describe('Ablehnungen', () => {
  it.each([
    ['not_executed', 'LinuxCNC meldet: Bad character', 'LinuxCNC meldet: Bad character'],
    ['not_executed', undefined, de.commandReasons.not_executed],
    ['not_found', "Das Programm 'a.ngc' wurde nicht gefunden.", "Das Programm 'a.ngc' wurde"],
    ['busy', 'The machine is busy.', de.commandReasons.busy],
    ['jog_ended', undefined, de.commandReasons.jog_ended],
    ['something_new', undefined, de.commandReasons.unknown],
  ])('%s mit Meldung %s zeigt %s', (reason, text, expected) => {
    // Auch wenn es Meldungen gibt: Das hier ist die Antwort auf den letzten Druck.
    render(
      line([apiEvent(1, { severity: 'error' })], { error: rejectedResponse('x', reason, text) }),
    );
    expect(screen.getByRole('alert')).toHaveTextContent(expected);
    expect(button()).toHaveAttribute('data-severity', 'error');
  });
});

describe('Meldungszeile', () => {
  const info = apiEvent(1, { message: 'eins' });
  const warning = apiEvent(2, { message: 'zwei', severity: 'warning' });
  const error = apiEvent(3, { message: 'drei', severity: 'error' });
  const later = apiEvent(4, { message: 'vier' });

  it('zeigt ohne Meldung, dass es keine gibt', () => {
    render(line([]));
    expect(button()).toHaveTextContent(de.event.noEvents);
    expect(button()).toHaveAttribute('data-severity', 'info');
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it.each([
    ['nur Hinweise', [later, info], 'vier', 'info', '2 neue Meldungen'],
    ['eine Warnung darunter', [later, warning, info], 'zwei', 'warning', '3 neue Meldungen'],
    ['eine Störung darunter', [later, error, warning], 'drei', 'error', '3 neue Meldungen'],
    ['nur eine', [info], 'eins', 'info', de.event.oneUnread],
  ])(
    'SAFETY: zeigt bei „%s“ das Wichtigste, bis jemand es gelesen hat',
    (_case, events, text, severity, count) => {
      // Die nächste harmlose Meldung schöbe eine Warnung sonst sofort aus dem Bild.
      render(line(events));
      expect(button()).toHaveTextContent(text);
      expect(button()).toHaveAttribute('data-severity', severity);
      expect(button()).toHaveTextContent(count);
      expect(screen.queryAllByRole('alert')).toHaveLength(severity === 'error' ? 1 : 0);
    },
  );

  it('zeigt danach die neueste, ohne Farbe', () => {
    render(line([error, warning, info], { readUntil: error.event_id }));
    expect(button()).toHaveTextContent('drei');
    expect(button()).toHaveAttribute('data-severity', 'info');
    expect(button()).toHaveTextContent(de.event.title);
    cleanup();
    // Nur die Störung ist gelesen, die Warnung danach nicht.
    render(line([{ ...warning, event_id: 'neu' }, error, info], { readUntil: error.event_id }));
    expect(button()).toHaveTextContent(`zwei${de.event.oneUnread}`);
    expect(button()).toHaveAttribute('data-severity', 'warning');
  });

  it('hält alle für ungelesen, wenn es die letzte gelesene nicht mehr gibt', () => {
    // Ein neu gestarteter Service zählt von vorn.
    render(line([warning, info], { readUntil: 'von gestern' }));
    expect(button()).toHaveTextContent('2 neue Meldungen');
  });
});

describe('Meldungsliste', () => {
  it('nennt Schwere, Herkunft, Uhrzeit und Text, die neueste zuerst', () => {
    vi.useFakeTimers({ now: new Date('2026-12-24T12:00:00') });
    const at = (time: string) => new Date(`2026-12-${time}`).toISOString();
    const events = [
      apiEvent(3, { name: 'program_ended', message: 'Fertig.', timestamp: at('24T11:58:07') }),
      apiEvent(2, {
        sender: 'linuxcnc',
        severity: 'error',
        message: 'Schleppfehler: Achse X.',
        original: 'joint 0 following error',
        timestamp: at('23T17:05:00'),
      }),
      apiEvent(1, { severity: 'warning', timestamp: at('23T17:04:59') }),
    ];
    const messages: Message[] = events.map((event, index) => ({ event, afterGap: index === 1 }));
    render(<MessageList commandError={null} messages={messages} onClose={vi.fn()} />);
    vi.useRealTimers();

    expect(screen.getAllByRole('listitem').map((item) => item.textContent)).toEqual([
      `11:58:07${de.eventName.program_ended}Fertig.`,
      `23.12., 17:05:00Fehler von LinuxCNCSchleppfehler: Achse X.joint 0 following error${de.event.gap}`,
      `23.12., 17:04:59${de.severity.warning}Meldung 1`,
    ]);
  });

  it('nennt auch das letzte abgelehnte Kommando und sagt, wenn es keine Meldung gibt', () => {
    const error = rejectedResponse('x', 'busy');
    render(<MessageList commandError={error} messages={[]} onClose={vi.fn()} />);
    expect(screen.getByText(new RegExp(de.commandReasons.busy))).toBeInTheDocument();
    expect(screen.getByText(de.event.noEvents)).toBeInTheDocument();
  });
});

describe('Gelesen', () => {
  const service = new ServiceStub();
  beforeEach(() => service.install());
  afterEach(() => service.restore());
  const lineButton = () => screen.getByRole('button', { name: /Meldung/ });

  it('ist, was in der offenen Liste stand, auch nach einem Neuladen der Seite', () => {
    service.open();
    service.receive(apiEvent(1, { severity: 'warning', message: 'Kühlmittel fehlt.' }));
    expect(lineButton()).toHaveTextContent(de.event.oneUnread);
    fireEvent.click(lineButton());
    expect(screen.getByRole('dialog', { name: de.event.title })).toHaveTextContent('Kühlmittel');
    // Auch was erst erscheint, während sie offen ist.
    service.receive(apiEvent(2, { message: 'Nachzügler' }));
    fireEvent.click(screen.getByRole('button', { name: de.dialog.close }));
    expect(lineButton()).toHaveTextContent('Nachzügler');
    expect(lineButton()).not.toHaveTextContent('neue');
    expect(sessionStorage.getItem(readKey)).toBe('event-2');

    cleanup();
    service.open();
    for (const number of [1, 2]) service.receive(apiEvent(number, { severity: 'warning' }));
    expect(lineButton()).not.toHaveTextContent('neue');
    service.receive(apiEvent(3));
    expect(lineButton()).toHaveTextContent(de.event.oneUnread);
  });

  it('ist ein abgelehntes Kommando, sobald jemand die Liste schließt', async () => {
    service.open();
    fireEvent.click(screen.getByRole('button', { name: 'G55' }));
    const [command] = service.commands();
    service.receive(rejectedResponse(command!.id, 'busy'));
    expect(lineButton()).toHaveTextContent(de.commandReasons.busy);
    fireEvent.click(lineButton());
    fireEvent.click(screen.getByRole('button', { name: de.dialog.close }));
    expect(lineButton()).toHaveTextContent(de.event.noEvents);
    service.receive(statusDelta(1));
  });
});
