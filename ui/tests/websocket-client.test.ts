import { afterEach, describe, expect, it, vi } from 'vitest';

import { MachineStore } from '../src/state/machine-store';
import { MachineWebSocketClient } from '../src/state/websocket-client';
import {
  acceptedResponse,
  baseStatus,
  fullStatus,
  rejectedResponse,
  statusDelta,
} from './fixtures';
import { createFakeSocketFactory } from './fake-websocket';

describe('MachineWebSocketClient', () => {
  afterEach(() => {
    vi.useRealTimers();
  });

  it('correlates out-of-order command responses and records a translated rejection reason', async () => {
    const store = new MachineStore();
    const sockets = createFakeSocketFactory();
    const client = new MachineWebSocketClient({
      store,
      url: 'ws://test.invalid/ws',
      socketFactory: sockets.factory,
      idFactory: (() => {
        let nextId = 0;
        return () => `command-${++nextId}`;
      })(),
    });

    client.connect();
    const socket = sockets.sockets[0];
    expect(socket).toBeDefined();
    socket?.open();
    socket?.receive(fullStatus());

    const enable = client.sendCommand('machine.enable', {});
    const home = client.sendCommand('axis.home', { axis: 'all' });
    expect(socket?.sentDocuments()).toEqual([
      expect.objectContaining({ id: 'command-1', action: 'machine.enable' }),
      expect.objectContaining({ id: 'command-2', action: 'axis.home' }),
    ]);

    socket?.receive(acceptedResponse('command-2'));
    socket?.receive(rejectedResponse('command-1', 'not_homed'));

    await expect(home).resolves.toMatchObject({ id: 'command-2', status: 'accepted' });
    await expect(enable).resolves.toMatchObject({
      id: 'command-1',
      status: 'rejected',
      reason: 'not_homed',
    });
    expect(store.getSnapshot().commandError?.reason).toBe('not_homed');

    client.close();
  });

  it('reconnects after a sequence gap and accepts only a fresh full status', () => {
    vi.useFakeTimers();
    const store = new MachineStore();
    const sockets = createFakeSocketFactory();
    const client = new MachineWebSocketClient({
      store,
      url: 'ws://test.invalid/ws',
      socketFactory: sockets.factory,
      reconnectDelayMs: 25,
    });

    client.connect();
    const firstSocket = sockets.sockets[0];
    firstSocket?.open();
    firstSocket?.receive(fullStatus());
    firstSocket?.receive(statusDelta(2, { activity: 'moving' }));

    expect(firstSocket?.readyState).toBe(3);
    expect(store.getSnapshot().status).toBeNull();
    vi.advanceTimersByTime(25);

    const secondSocket = sockets.sockets[1];
    expect(secondSocket).toBeDefined();
    secondSocket?.open();
    secondSocket?.receive(
      fullStatus(0, {
        ...baseStatus,
        active_wcs: 'g55',
        position: { ...baseStatus.position, machine: { x: 42, y: 20, z: -5 } },
      }),
    );

    expect(store.getSnapshot()).toMatchObject({
      connection: 'online',
      lastSeq: 0,
      status: { active_wcs: 'g55', position: { machine: { x: 42 } } },
    });

    client.close();
  });

  it('keeps the LAN token only after a correlated successful authentication', async () => {
    const store = new MachineStore();
    const sockets = createFakeSocketFactory();
    const client = new MachineWebSocketClient({
      store,
      url: 'ws://test.invalid/ws',
      socketFactory: sockets.factory,
      idFactory: () => 'access-1',
    });

    client.connect();
    const socket = sockets.sockets[0];
    socket?.open();
    const authentication = client.authenticate('observer', '1234');

    expect(socket?.sentDocuments()).toEqual([
      {
        v: 1,
        type: 'access.authenticate',
        id: 'access-1',
        role: 'observer',
        pin: '1234',
      },
    ]);
    socket?.receive({
      v: 1,
      type: 'access.response',
      id: 'access-1',
      status: 'accepted',
      role: 'observer',
      access_token: 'a'.repeat(32),
    });

    await expect(authentication).resolves.toMatchObject({ status: 'accepted', role: 'observer' });
    expect(client.accessToken).toBe('a'.repeat(32));
    client.close();
  });
});
