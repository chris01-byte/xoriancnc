import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import type { ControlFailure, ControlState, StatusData } from '../src/api/protocol';
import { App } from '../src/app';
import { de } from '../src/i18n/de';
import { FakeWebSocket } from './fake-websocket';
import { baseStatus, fullStatus, rejectedResponse, statusDelta } from './fixtures';

const cause = 'milltask hat sich beendet.';
const output = ['Starting LinuxCNC...', 'task: Segmentation fault'];

/** Die ganze App an einem Service, dessen Steuerung startet, läuft oder ausgefallen ist. */
describe('Steuerung nicht bereit', () => {
  let sockets: FakeWebSocket[];

  beforeEach(() => {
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
    vi.unstubAllGlobals();
  });

  it('zeigt nach einem Ausfall Ursache und Not-Aus-Hinweis, aber keinen Maschinenwert', () => {
    const socket = open(baseStatus);
    expect(dro()).toEqual(['10.000', '20.000', '-5.000']);
    expect(screen.queryByText(de.control.failedTitle)).not.toBeInTheDocument();

    act(() => socket.receive(statusDelta(1, { link: link('failed'), machine_state: 'off' })));

    const banner = screen.getByRole('alert');
    expect(banner).toHaveTextContent(de.control.failedTitle);
    expect(banner).toHaveTextContent(cause);
    expect(banner).toHaveTextContent('Not-Aus');
    expect(banner).toHaveTextContent('task: Segmentation fault');
    // Die Platzhalter des Service sehen aus wie echte Werte. Keiner davon darf erscheinen.
    expect(dro()).toEqual([de.common.unknown, de.common.unknown, de.common.unknown]);
    expect(screen.queryByText(de.machineState.off)).not.toBeInTheDocument();
    expect(screen.queryByText(de.activity.idle)).not.toBeInTheDocument();
    expect(screen.queryByText(/\d %/)).not.toBeInTheDocument();
  });

  it('verspricht keine Freigabekette, wenn die Steuerung nie lief', () => {
    // Vielleicht fährt gerade ein fremdes LinuxCNC. Dann schaltet hier niemand etwas ab.
    open({ ...baseStatus, link: link('failed', 'start') });

    const banner = screen.getByRole('alert');
    expect(banner).toHaveTextContent(cause);
    expect(banner).toHaveTextContent('Not-Aus');
    expect(banner).not.toHaveTextContent('Freigabekette');
  });

  it('nimmt nach dem Neustart zurück, was nur zum Ausfall gehörte', () => {
    const socket = open(baseStatus);
    act(() => {
      socket.receive(event('release_lost', 'error', 'Das Lebenszeichen blieb aus.'));
      socket.receive(event('stopped', 'control_failed', cause));
      socket.receive(statusDelta(1, { link: link('failed') }));
    });
    fireEvent.click(screen.getByRole('button', { name: de.setup.disable }));
    const [command] = socket.sentDocuments() as { id: string }[];
    act(() => socket.receive(rejectedResponse(command?.id ?? '', 'control_failed')));
    const panel = screen.getByRole('complementary', { name: de.event.title });
    expect(within(panel).getByText(cause)).toBeInTheDocument();
    expect(within(panel).getByRole('alert')).toBeInTheDocument();

    act(() => socket.receive(statusDelta(2, { link: link('starting') })));
    act(() => socket.receive(statusDelta(3, { link: link('connected') })));

    expect(within(panel).queryByText(cause)).not.toBeInTheDocument();
    expect(within(panel).queryByRole('alert')).not.toBeInTheDocument();
    expect(within(panel).getByText('Das Lebenszeichen blieb aus.')).toBeInTheDocument();
  });

  it('schließt einen offenen Werkzeugwechsel, der die Steuerung überlebt hätte', () => {
    const socket = open(baseStatus);
    act(() =>
      socket.receive({
        ...event('wechsel', 'tool_change_request', 'Werkzeug T2 einsetzen.'),
        requires_ack: true,
        data: {
          tool: 2,
          pocket: 2,
          type: 'drill',
          length_mm: 30,
          diameter_mm: 4,
          comment: 'Bohrer 4 mm',
        },
      }),
    );
    expect(screen.getByRole('dialog')).toBeInTheDocument();

    act(() => socket.receive(statusDelta(1, { link: link('failed') })));
    // Sonst verdeckt er den Neustart, und keiner seiner Knöpfe hat noch eine Wirkung.
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    act(() => socket.receive(statusDelta(2, { link: link('connected') })));
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it('sperrt jede Bewegung, lässt aber Stopp und Ausschalten bedienbar', () => {
    const socket = open(baseStatus);
    act(() => socket.receive(statusDelta(1, { link: link('failed') })));

    expect(screen.getByRole('button', { name: de.setup.enable })).toBeDisabled();
    expect(screen.getByRole('button', { name: de.setup.homeAll })).toBeDisabled();
    expect(screen.getByRole('button', { name: de.setup.disable })).toBeEnabled();
    fireEvent.click(screen.getByRole('button', { name: de.navigation.execute }));
    expect(screen.getByRole('button', { name: de.execute.stop })).toBeEnabled();
  });

  it('startet die Steuerung erst auf Knopfdruck neu und zeigt den Start an', async () => {
    const socket = open({ ...baseStatus, link: link('failed') });
    expect(actions(socket)).not.toContain('control.restart');

    fireEvent.click(screen.getByRole('button', { name: de.control.restart }));
    expect(actions(socket)).toEqual(['control.restart']);

    act(() => socket.receive(statusDelta(1, { link: link('starting') })));
    expect(screen.getByText(de.control.startingTitle)).toBeInTheDocument();
    expect(screen.queryByText(cause)).not.toBeInTheDocument();
    expect(dro()).toEqual([de.common.unknown, de.common.unknown, de.common.unknown]);

    act(() => socket.receive(statusDelta(2, { link: link('connected') })));
    await waitFor(() => expect(dro()[0]).toBe('10.000'));
    expect(screen.queryByText(de.control.startingTitle)).not.toBeInTheDocument();
  });

  it('erklärt ein abgelehntes Kommando mit dem Ausfall', () => {
    const socket = open({ ...baseStatus, link: link('failed') });
    fireEvent.click(screen.getByRole('button', { name: de.setup.disable }));
    const [command] = socket.sentDocuments() as { id: string }[];
    act(() => socket.receive(rejectedResponse(command?.id ?? '', 'control_failed')));

    const events = screen.getByRole('complementary', { name: de.event.title });
    expect(within(events).getByRole('alert')).toHaveTextContent('Not-Aus drücken');
  });

  it('bietet Beobachtern keinen Neustart an', () => {
    open({
      ...baseStatus,
      link: link('failed'),
      access: { role: 'observer', lan_enabled: true },
    });

    expect(screen.getByText(cause)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: de.control.restart })).not.toBeInTheDocument();
  });

  it('hält einen unbekannten Zustand der Steuerung für eine ungültige Nachricht', () => {
    const socket = open(baseStatus);
    act(() =>
      socket.receive({
        ...statusDelta(1, {}),
        data: { link: { ...baseStatus.link, linuxcnc: 'disconnected' } },
      }),
    );

    expect(socket.readyState).toBe(3);
  });

  function open(status: StatusData): FakeWebSocket {
    render(<App />);
    const socket = sockets.at(-1);
    if (socket === undefined) throw new Error('Die App hat keine Verbindung geöffnet.');
    act(() => {
      socket.open();
      socket.receive(fullStatus(0, status));
    });
    return socket;
  }
});

function link(
  linuxcnc: ControlState,
  during: ControlFailure['during'] = 'operation',
): StatusData['link'] {
  return {
    ...baseStatus.link,
    linuxcnc,
    linuxcnc_failure: linuxcnc === 'failed' ? { cause, during, output } : null,
  };
}

function event(eventId: string, name: string, message: string) {
  return {
    v: 1,
    type: 'event',
    event_id: eventId,
    name,
    severity: 'error',
    message,
    requires_ack: false,
    data: null,
    timestamp: '2026-12-23T12:00:00Z',
  };
}

function dro(): (string | null)[] {
  const panel = screen.getByRole('region', { name: de.dro.title });
  return [...panel.querySelectorAll('output')].map((value) => value.textContent);
}

function actions(socket: FakeWebSocket): string[] {
  return (socket.sentDocuments() as { action: string }[]).map((command) => command.action);
}
