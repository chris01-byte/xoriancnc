import { act, render, screen } from '@testing-library/react';
import { createElement } from 'react';
import { vi } from 'vitest';

import { App } from '../src/app';
import type { AccessMethod, StatusFields } from '../src/api/protocol';
import { de } from '../src/i18n/de';
import { FakeWebSocket } from './fake-websocket';
import { baseStatus, fullStatus } from './fixtures';

/** Die ganze App an einem nachgestellten Service, mit gestellter Uhr. */
export class ServiceStub {
  private sockets: FakeWebSocket[] = [];

  /** Ersetze Uhr, Leitung und HTTP. `restore` macht es rückgängig. */
  public install(): void {
    vi.useFakeTimers();
    sessionStorage.clear();
    this.sockets = [];
    const { sockets } = this;
    vi.stubGlobal(
      'WebSocket',
      vi.fn(function open() {
        const socket = new FakeWebSocket();
        sockets.push(socket);
        return socket;
      }),
    );
    vi.stubGlobal('fetch', vi.fn().mockReturnValue(new Promise(() => undefined)));
  }

  public restore(): void {
    vi.useRealTimers();
    vi.unstubAllGlobals();
  }

  public get socket(): FakeWebSocket {
    const latest = this.sockets.at(-1);
    if (latest === undefined) throw new Error('Die App hat keine Verbindung geöffnet.');
    return latest;
  }

  public receive(document: object): void {
    act(() => this.socket.receive(document));
  }

  public connect(status: StatusFields = baseStatus): void {
    act(() => {
      this.socket.open();
      this.socket.receive(fullStatus(status));
    });
  }

  /** Der Service verlangt eine Anmeldung. */
  public demandLogin(method: AccessMethod = 'access_key'): void {
    act(() => {
      this.socket.open();
      this.socket.receive({ v: 1, type: 'access.required', method });
    });
  }

  public disconnect(): void {
    act(() => this.socket.disconnect());
  }

  /** Öffne die App und verbinde sie. */
  public open(status: StatusFields = baseStatus): void {
    render(createElement(App));
    this.connect(status);
  }

  /** Nenne, was die Oberfläche seit dem Start verlangt hat, ohne Fragen, die nichts bewirken. */
  public actions(): string[] {
    return this.sockets
      .flatMap((each) => each.sentDocuments() as { action: string }[])
      .map(({ action }) => action)
      .filter((action) => action !== 'tool.table.get');
  }

  public commands(): { action: string; id: string; resent?: true }[] {
    return (this.socket.sentDocuments() as { action: string; id: string }[]).filter(
      ({ action }) => action !== 'tool.table.get',
    );
  }
}

export const pass = (milliseconds: number) => act(() => vi.advanceTimersByTimeAsync(milliseconds));
export const stop = () => screen.getByRole('button', { name: de.stop.label });
export const openView = (name: keyof typeof de.navigation) =>
  act(() => screen.getByRole('button', { name: de.navigation[name] }).click());
