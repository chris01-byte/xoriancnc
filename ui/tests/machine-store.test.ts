import { describe, expect, it } from 'vitest';

import type { ApiEvent } from '../src/api/protocol';
import { MachineStore } from '../src/state/machine-store';
import { baseStatus, fullStatus, statusDelta } from './fixtures';

describe('MachineStore', () => {
  it('merges a valid delta without inventing omitted status fields', () => {
    const store = new MachineStore();
    store.markSocketOpen();
    store.receiveStatus(fullStatus());

    const result = store.receiveStatus(
      statusDelta(1, {
        position: {
          ...baseStatus.position,
          machine: { x: 12.5, y: 20, z: -5 },
        },
      }),
    );

    expect(result).toBe('accepted');
    expect(store.getSnapshot()).toMatchObject({
      connection: 'online',
      lastSeq: 1,
      status: {
        position: { machine: { x: 12.5 } },
        active_wcs: 'g54',
        overrides: { feed: 100, rapid: 100, spindle: 100 },
      },
    });
  });

  it('nimmt einen Werkzeugwechsel zurück, den ein anderes Gerät erledigt hat', () => {
    const store = new MachineStore();
    const request = (id: string): ApiEvent => ({
      v: 1,
      type: 'event',
      event_id: id,
      name: 'tool_change_request',
      severity: 'info',
      message: id,
      requires_ack: true,
      timestamp: '2026-12-24T00:00:00Z',
    });
    const open = () => store.getSnapshot().events.map((event) => event.event_id);
    store.markSocketOpen();
    store.receiveStatus(fullStatus());

    // Das Ereignis ist schneller als der Status und muss trotzdem stehen bleiben.
    store.recordEvent(request('first'));
    store.receiveStatus(statusDelta(1, { activity: 'program' }));
    store.receiveStatus(statusDelta(2, { activity: 'tool_change' }));
    expect(open()).toEqual(['first']);
    store.receiveStatus(statusDelta(3, { activity: 'program' }));
    expect(open()).toEqual([]);

    // Zwei Wechsel so dicht hintereinander, dass der Status die Lücke nicht zeigt.
    store.recordEvent(request('second'));
    store.receiveStatus(statusDelta(4, { activity: 'tool_change' }));
    store.recordEvent(request('third'));
    expect(open()).toEqual(['third']);
  });

  it('discards its snapshot when a status sequence has a gap', () => {
    const store = new MachineStore();
    store.markSocketOpen();
    store.receiveStatus(fullStatus());

    const result = store.receiveStatus(statusDelta(2, { activity: 'moving' }));

    expect(result).toBe('reconnect');
    expect(store.getSnapshot()).toMatchObject({
      connection: 'reconnecting',
      status: null,
      lastSeq: null,
    });
  });
});
