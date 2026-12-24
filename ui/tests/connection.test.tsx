import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { App } from '../src/app';
import type { StatusFields } from '../src/api/protocol';
import { de } from '../src/i18n/de';
import { FakeWebSocket } from './fake-websocket';
import {
  acceptedResponse,
  apiEvent,
  baseStatus,
  fullStatus,
  pendingToolChange,
  rejectedResponse,
  statusDelta,
} from './fixtures';

/** Die ganze App an einem Service, der verstummt, ausfällt oder nicht alles lesen kann. */
describe('Verbindung und Werte', () => {
  let sockets: FakeWebSocket[];

  beforeEach(() => {
    vi.useFakeTimers();
    sockets = [];
    vi.stubGlobal(
      'WebSocket',
      vi.fn(function open() {
        const socket = new FakeWebSocket();
        sockets.push(socket);
        return socket;
      }),
    );
    vi.stubGlobal('fetch', vi.fn().mockReturnValue(new Promise(() => undefined)));
  });

  afterEach(() => {
    cleanup();
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  const now = () => Math.round(performance.now()) + 9_000_000;
  const socket = (): FakeWebSocket => {
    const latest = sockets.at(-1);
    if (latest === undefined) throw new Error('Die App hat keine Verbindung geöffnet.');
    return latest;
  };
  const pass = (milliseconds: number) => act(() => vi.advanceTimersByTimeAsync(milliseconds));
  const receive = (document: object) => act(() => socket().receive(document));
  const connect = (status: StatusFields = baseStatus) => {
    act(() => {
      socket().open();
      socket().receive(fullStatus(status, now()));
    });
  };
  const open = (status: StatusFields = baseStatus) => {
    render(<App />);
    connect(status);
  };
  const lost = () => screen.queryByRole('alertdialog', { name: de.connectionLost.title });
  const dro = () => {
    const panel = screen.getByRole('region', { name: de.dro.title, hidden: true });
    return [...panel.querySelectorAll('output')].map((value) => value.textContent);
  };
  const actions = () =>
    sockets
      .flatMap((each) => each.sentDocuments() as { action: string }[])
      .map(({ action }) => action);
  const unknown = [de.common.unknown, de.common.unknown, de.common.unknown];

  it('SAFETY: zeigt Werte erst grau und nach zwei Sekunden gar nicht mehr', async () => {
    open();
    expect(dro()).toEqual(['10.000', '20.000', '-5.000']);
    expect(screen.getByRole('main')).toHaveAttribute('data-freshness', 'fresh');

    await pass(700);
    expect(screen.getByRole('main')).toHaveAttribute('data-freshness', 'stale');
    expect(screen.getByText(de.connection.outdated)).toBeInTheDocument();
    expect(dro()).toEqual(['10.000', '20.000', '-5.000']);
    expect(lost()).not.toBeInTheDocument();

    await pass(1500);
    expect(lost()).toHaveTextContent('Not-Aus');
    expect(lost()).toHaveTextContent('Seit 2 Sekunden');
    expect(dro()).toEqual(unknown);
    await pass(4000);
    expect(lost()).toHaveTextContent('Seit 6 Sekunden');
  });

  it('SAFETY: sperrt unter der Tafel alles außer Stopp und macht danach weiter', async () => {
    open();
    await pass(2200);

    const enable = screen.getByRole('button', { name: de.setup.enable, hidden: true });
    expect(enable.closest('[inert]')).not.toBeNull();
    expect(enable).toBeDisabled();
    fireEvent.keyDown(window, { key: 'ArrowRight', code: 'ArrowRight' });
    expect(actions()).toEqual([]);
    fireEvent.click(within(lost()!).getByRole('button', { name: de.execute.stop }));
    expect(actions()).toEqual(['program.stop']);

    receive(statusDelta(1, {}, now()));
    expect(lost()).not.toBeInTheDocument();
    expect(dro()).toEqual(['10.000', '20.000', '-5.000']);
    expect(screen.getByRole('button', { name: de.setup.homeAll })).toBeEnabled();
  });

  it('SAFETY: beendet einen gehaltenen Jog, wenn die Anzeige stehen bleibt', async () => {
    open();
    fireEvent.keyDown(window, { key: 'ArrowRight', code: 'ArrowRight' });
    await pass(1900);
    expect(actions().at(-1)).toBe('jog.renew');

    await pass(400);
    // Die Taste ist noch gedrückt. Weiter erneuert wird trotzdem nicht.
    const count = actions().length;
    expect(actions().at(-1)).toBe('jog.stop');
    await pass(1000);
    expect(actions()).toHaveLength(count);
  });

  it('SAFETY: sagt groß, dass ein Stopp nicht ankam, und holt ihn nach', async () => {
    open();
    fireEvent.click(screen.getByRole('button', { name: de.navigation.execute }));
    act(() => socket().disconnect());
    // Auch ohne Verbindung lässt sich Stopp drücken. Alles andere ist gesperrt.
    expect(screen.getByRole('button', { name: de.execute.start })).toBeDisabled();
    fireEvent.click(screen.getByRole('button', { name: de.execute.stop }));
    await pass(0);
    expect(screen.getByRole('alert')).toHaveTextContent('Stopp nicht zugestellt');
    expect(screen.getByRole('alert')).toHaveTextContent('Not-Aus benutzen');

    await pass(300);
    connect();
    const [stop] = socket().sentDocuments() as { action: string; id: string }[];
    expect(stop?.action).toBe('program.stop');
    receive(acceptedResponse(stop?.id ?? ''));
    await pass(0);
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('nennt den Grund, wenn der Service nicht anhalten konnte', async () => {
    open();
    fireEvent.click(screen.getByRole('button', { name: de.setup.disable }));
    const [command] = socket().sentDocuments() as { id: string }[];
    receive(rejectedResponse(command?.id ?? '', 'control_failed', 'milltask hat sich beendet.'));
    await pass(0);

    const notice = screen.getByText(de.stopNotice.refused['machine.disable']).closest('section');
    expect(notice).toHaveTextContent('milltask hat sich beendet.');
    fireEvent.click(
      within(notice as HTMLElement).getByRole('button', { name: de.stopNotice.dismiss }),
    );
    expect(screen.queryByText(de.stopNotice.refused['machine.disable'])).not.toBeInTheDocument();
  });

  it('flackert bei einer kurzen Unterbrechung nicht', async () => {
    open();
    act(() => socket().disconnect());
    expect(dro()).toEqual(['10.000', '20.000', '-5.000']);
    expect(screen.getByRole('button', { name: de.setup.homeAll })).toBeDisabled();
    await pass(300);
    connect();

    expect(lost()).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: de.setup.homeAll })).toBeEnabled();
  });

  it('SAFETY: nennt sofort, was nicht lesbar ist, und zeigt dort keinen alten Wert', () => {
    open();
    receive(statusDelta(1, { invalid: ['position', 'spindle'], feed_rate_set: 1 }, now()));

    const notice = screen.getByRole('alert');
    expect(notice).toHaveTextContent('Nicht lesbar: Position, Spindel');
    expect(notice).toHaveTextContent('Alle anderen Angaben stimmen');
    expect(dro()).toEqual(unknown);
    // Der Rest geht weiter, auch die Bedienung.
    expect(screen.getByText('T1')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: de.setup.homeAll })).toBeEnabled();

    const { position, spindle } = baseStatus;
    receive(statusDelta(2, { invalid: [], position, spindle }, now()));
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    expect(dro()).toEqual(['10.000', '20.000', '-5.000']);
  });

  it('zählt nicht alles einzeln auf, wenn gar nichts lesbar ist', () => {
    open();
    receive(statusDelta(1, { invalid: Object.keys(baseStatus) }, now()));

    expect(screen.getByRole('alert')).toHaveTextContent(de.unreadable.everything);
    expect(screen.getByRole('alert')).not.toHaveTextContent('WCS');
    expect(screen.getByRole('button', { name: de.setup.disable })).toBeEnabled();
  });

  it.each(['activity', 'link', 'homed'])('SAFETY: sperrt das Fahren ohne lesbares %s', (name) => {
    open();
    receive(statusDelta(1, { invalid: [name] }, now()));

    for (const button of screen.getAllByRole('button', { name: 'X plus' })) {
      expect(button).toBeDisabled();
    }
    expect(screen.getByRole('button', { name: de.setup.disable })).toBeEnabled();
    expect(screen.getByRole('alert')).toHaveTextContent(
      name === 'homed' ? de.unreadable.hint : de.unreadable.blind,
    );
  });

  it('SAFETY: der Werkzeugwechsel übersteht hundert Meldungen und ein Wiederverbinden', async () => {
    const waiting: StatusFields = {
      ...baseStatus,
      activity: 'tool_change',
      pending: [pendingToolChange],
    };
    open(waiting);
    for (let number = 1; number <= 100; number += 1) receive(apiEvent(number));
    expect(screen.getByRole('dialog', { name: de.toolChange.title })).toBeInTheDocument();

    act(() => socket().disconnect());
    await pass(300);
    connect(waiting);
    expect(screen.getByRole('dialog', { name: de.toolChange.title })).toBeInTheDocument();

    // Bestätigt hat ihn vielleicht ein anderes Gerät.
    receive(statusDelta(1, { activity: 'program', pending: [] }, now()));
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it('verlangt die Anmeldung, sobald der Service sie verlangt, und zeigt dabei keine Tafel', async () => {
    render(<App />);
    act(() => {
      socket().open();
      socket().receive({ v: 1, type: 'access.required' });
    });
    expect(screen.getByRole('dialog', { name: de.access.title })).toBeInTheDocument();

    await pass(10_000);
    expect(lost()).not.toBeInTheDocument();
  });

  it('SAFETY: gibt Beobachtern auch auf der Tafel keinen Stopp', async () => {
    open({ ...baseStatus, access: { role: 'observer', lan_enabled: true } });
    await pass(2200);

    expect(lost()).toBeInTheDocument();
    expect(within(lost()!).queryByRole('button')).not.toBeInTheDocument();
  });
});
