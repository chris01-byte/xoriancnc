import { describe, expect, it } from 'vitest';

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
