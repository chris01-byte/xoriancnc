import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import type { ApiEvent, StatusFields } from '../src/api/protocol';
import { MessageLine } from '../src/components/message-line';
import { MessageList } from '../src/components/message-list';
import { de } from '../src/i18n/de';
import type { Message, Rejection } from '../src/state/machine-store';
import { readKey, rejectionsOf } from '../src/state/messages';
import { apiEvent, baseStatus, message, rejectedResponse, statusDelta } from './fixtures';
import { ServiceStub } from './service';

afterEach(cleanup);

const line = (
  events: readonly ApiEvent[],
  {
    activationError = null,
    error = null,
    readUntil = null,
  }: {
    activationError?: Rejection | null;
    error?: Rejection | null;
    readUntil?: string | null;
  } = {},
) => (
  <MessageLine
    messages={events.map(message)}
    onOpen={vi.fn()}
    readUntil={readUntil}
    rejections={rejectionsOf({ activationError, commandError: error })}
  />
);
const button = () => screen.getByRole('button');
/** Eine Ablehnung, die nach dieser Meldung kam. */
const rejected = (after: string | null, reason = 'busy', text?: string): Rejection => ({
  ...rejectedResponse('x', reason, text),
  at: '2026-12-24T09:15:00',
  after,
});

describe('Ablehnungen', () => {
  it.each([
    ['not_executed', 'LinuxCNC meldet: Bad character', 'LinuxCNC meldet: Bad character'],
    ['not_executed', undefined, de.commandReasons.not_executed],
    ['not_found', "Das Programm 'a.ngc' wurde nicht gefunden.", "Das Programm 'a.ngc' wurde"],
    ['busy', 'Es sind schon zu viele Kommandos offen.', 'zu viele Kommandos offen'],
    ['busy', undefined, de.commandReasons.busy],
    // SAFETY: Dort stand, die Funktion sei in dieser Version gesperrt (B-286).
    ['not_available', 'S12.000 sind für LinuxCNC 12 U/min', 'S12.000 sind für LinuxCNC 12 U/min'],
    // SAFETY: Hinter einer langen Ursache wäre „Not-Aus drücken“ abgeschnitten.
    ['control_failed', 'Die Karte antwortet nicht mehr.', de.commandReasons.control_failed],
    ['jog_ended', undefined, de.commandReasons.jog_ended],
    ['something_new', undefined, de.commandReasons.unknown],
    [
      'invalid_params',
      'Werkzeugnummern dürfen nur einmal vorkommen.',
      'Werkzeugnummern dürfen nur einmal vorkommen.',
    ],
    [
      'confirmation_required',
      'Der Referenzschalter der Achse Z',
      'Der Referenzschalter der Achse Z',
    ],
  ])('%s mit Meldung %s zeigt %s', (reason, text, expected) => {
    // Auch wenn es Meldungen gibt: Das hier ist die Antwort auf den letzten Druck.
    const before = apiEvent(1, { severity: 'warning' });
    render(line([before], { error: rejected(before.event_id, reason, text) }));
    expect(screen.getByRole('alert')).toHaveTextContent(expected);
    expect(screen.getByRole('alert')).toHaveTextContent('09:15:00');
    expect(button()).toHaveAttribute('data-severity', 'error');
  });

  it('SAFETY: verdecken nichts, was danach kam und noch niemand gelesen hat', () => {
    // Nach einem abgelehnten Jog blieb „Umrichterfehler“ unsichtbar.
    const old = apiEvent(1);
    const fault = apiEvent(2, { message: 'Umrichterfehler 12', severity: 'error' });
    const hint = apiEvent(3);
    const error = rejected(old.event_id);
    const { rerender } = render(line([hint, fault, old], { error }));
    expect(button()).toHaveTextContent('Umrichterfehler 12');
    expect(button()).toHaveAttribute('data-severity', 'error');

    rerender(line([hint, fault, old], { error, readUntil: hint.event_id }));
    expect(button()).toHaveTextContent(de.commandReasons.busy);
    // Ein Hinweis allein verdrängt sie nicht.
    rerender(line([hint, old], { error }));
    expect(button()).toHaveTextContent(de.commandReasons.busy);
    // Vor der ersten Meldung abgelehnt.
    rerender(line([fault], { error: rejected(null) }));
    expect(button()).toHaveTextContent('Umrichterfehler 12');
  });

  it('SAFETY: verdrängen keine Störung, die noch niemand gelesen hat', () => {
    // Die Störung beendet einen gehaltenen Jog, und dessen nächste Erneuerung lehnt der Service ab.
    const fault = apiEvent(1, { message: 'Der Antrieb der Achse X', severity: 'error' });
    const warning = apiEvent(2, { message: 'Achse X angehalten', severity: 'warning' });
    const error = rejected(warning.event_id, 'jog_ended');
    const { rerender } = render(line([warning, fault], { error }));
    expect(button()).toHaveTextContent('Der Antrieb der Achse X');
    rerender(line([warning, fault], { error, readUntil: fault.event_id }));
    expect(button()).toHaveTextContent(de.commandReasons.jog_ended);
  });
});

describe('Ein Fehlschlag, der kein Kommando ist', () => {
  const fault = apiEvent(1, {
    message: 'Unter 10.0.0.5 antwortet keine Karte.',
    severity: 'error',
  });
  const failure = (about: Rejection['about'], after: string | null = fault.event_id) => ({
    ...rejected(after, 'not_executed', 'Profil „neu“ ist nicht aktiviert.'),
    about,
  });

  it('SAFETY: steht beim Aktivieren vor jeder älteren Störung', () => {
    // Sie verdeckte ihn, und wer sie schon kannte, hielt das neue Profil für aktiv (B-257).
    const activationError = failure('activation');
    const { rerender } = render(line([fault], { activationError }));
    expect(button()).toHaveTextContent('09:15:00Profil „neu“ ist nicht aktiviert.');
    expect(button()).toHaveAttribute('data-severity', 'error');
    // Eine neuere geht auch hier vor.
    const later = apiEvent(2, { message: 'Der Antrieb der Achse X', severity: 'error' });
    rerender(line([later, fault], { activationError }));
    expect(button()).toHaveTextContent('Der Antrieb der Achse X');
    // Und vor allem anderen bleibt die ältere stehen.
    rerender(line([fault], { error: failure('other') }));
    expect(button()).toHaveTextContent('antwortet keine Karte');
  });

  it('SAFETY: steht wieder da, sobald eine neuere Ablehnung erledigt ist', () => {
    const activationError = failure('activation', null);
    const error = { ...rejected(null), at: '2026-12-24T09:16:00' };
    const { rerender } = render(line([], { activationError, error }));
    expect(button()).toHaveTextContent(de.commandReasons.busy);
    rerender(line([], { activationError }));
    expect(button()).toHaveTextContent('Profil „neu“ ist nicht aktiviert.');
    // Eine ältere geht ihr nicht vor.
    rerender(line([], { activationError, error: { ...error, at: '2026-12-24T09:14:00' } }));
    expect(button()).toHaveTextContent('Profil „neu“ ist nicht aktiviert.');
    // Und verdeckt eine Störung die neuere, bleibt sie trotzdem zu sehen.
    const newer = { ...error, after: fault.event_id };
    rerender(line([fault], { activationError: failure('activation'), error: newer }));
    expect(button()).toHaveTextContent('Profil „neu“ ist nicht aktiviert.');
  });

  it('heißt auch in der Liste nicht „Kommando abgelehnt“', () => {
    const rejections = [rejected(null), failure('activation')];
    const { rerender } = render(
      <MessageList messages={[]} onClose={vi.fn()} rejections={rejections} />,
    );
    // Dort stehen alle.
    expect(screen.getByText(/„neu“ ist nicht aktiviert/)).not.toHaveTextContent('abgelehnt');
    expect(screen.getByText(new RegExp(de.commandReasons.busy))).toHaveTextContent('abgelehnt');
    rerender(<MessageList messages={[]} onClose={vi.fn()} rejections={[failure('other')]} />);
    expect(screen.queryByText(/abgelehnt/)).not.toBeInTheDocument();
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
    render(<MessageList messages={messages} onClose={vi.fn()} rejections={[]} />);
    vi.useRealTimers();
    expect(screen.queryByText(de.event.gapFromAfar)).not.toBeInTheDocument();

    expect(screen.getAllByRole('listitem').map((item) => item.textContent)).toEqual([
      `11:58:07${de.eventName.program_ended}Fertig.`,
      `23.12., 17:05:00Fehler von LinuxCNCSchleppfehler: Achse X.joint 0 following error${de.event.gap}`,
      `23.12., 17:04:59${de.severity.warning}Meldung 1`,
    ]);
  });

  it('schickt niemanden, der nur zusieht, nach „Diagnose“', () => {
    const messages: Message[] = [{ event: apiEvent(1), afterGap: true }];
    render(<MessageList messages={messages} onClose={vi.fn()} readOnly rejections={[]} />);
    expect(screen.getByRole('listitem')).toHaveTextContent('im Protokoll an der Maschine');
    expect(screen.getByRole('listitem')).not.toHaveTextContent('Diagnose');
  });

  it('nennt auch das letzte abgelehnte Kommando und sagt, wenn es keine Meldung gibt', () => {
    render(<MessageList messages={[]} onClose={vi.fn()} rejections={[rejected(null)]} />);
    expect(screen.getByText(new RegExp(de.commandReasons.busy))).toHaveTextContent('09:15:00');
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

  const failed: Partial<StatusFields> = {
    link: {
      ...baseStatus.link,
      linuxcnc: 'failed',
      linuxcnc_failure: { cause: 'Die Karte antwortet nicht.', during: 'operation', output: [] },
    },
  };
  it.each([
    ['nur der Ausfall', [], false],
    ['davor ein Programmende', [apiEvent(1, { name: 'program_ended' })], false],
    ['davor eine Störung', [apiEvent(1, { severity: 'error', message: 'Antrieb X.' })], true],
    ['davor eine Warnung', [apiEvent(1, { severity: 'warning', message: 'Nachzügler' })], true],
  ])('SAFETY: ist der Ausfall, sobald jemand die Steuerung neu startet: %s', (_, before, stays) => {
    // Auf der ersten Seite der Inbetriebnahme ist er Absicht. Ungelesen verdeckte er danach jede
    // Ablehnung (B-422). Was sonst noch niemand gelesen hat, bleibt stehen.
    service.open();
    for (const event of before) service.receive(event);
    const cause = { name: 'control_failed', severity: 'error', message: 'Ausgefallen.' } as const;
    service.receive(apiEvent(2, cause));
    service.receive(statusDelta(1, failed));
    expect(lineButton()).toHaveTextContent('neue');
    fireEvent.click(screen.getByRole('button', { name: de.control.restart }));
    expect(lineButton().textContent?.includes('neue')).toBe(stays);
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
