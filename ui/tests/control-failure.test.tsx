import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import type { ControlState, StatusData } from '../src/api/protocol';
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
    expect(screen.queryByText(de.status.idle)).not.toBeInTheDocument();
    expect(screen.queryByText(/\d %/)).not.toBeInTheDocument();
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

function link(linuxcnc: ControlState): StatusData['link'] {
  return {
    ...baseStatus.link,
    linuxcnc,
    linuxcnc_failure: linuxcnc === 'failed' ? { cause, output } : null,
  };
}

function dro(): (string | null)[] {
  const panel = screen.getByRole('region', { name: de.dro.title });
  return [...panel.querySelectorAll('output')].map((value) => value.textContent);
}

function actions(socket: FakeWebSocket): string[] {
  return (socket.sentDocuments() as { action: string }[]).map((command) => command.action);
}
