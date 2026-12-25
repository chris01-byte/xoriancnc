import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import type { CommandResponse } from '../src/api/protocol';
import {
  receiptMs,
  retryMs,
  settlingMs,
  StopCourier,
  type StopAction,
  type StopNotice,
} from '../src/state/stop-courier';
import { acceptedResponse, rejectedResponse } from './fixtures';

interface Attempt {
  action: StopAction;
  id: string;
  resent: boolean;
  answer: (response: CommandResponse) => void;
  lose: () => void;
}

let attempts: Attempt[];
let notices: (StopNotice | null)[];
let now: number;
/** So viel ist auf der Uhr an der Wand vergangen, während die andere stand. */
let asleepMs: number;
let courier: StopCourier;

beforeEach(() => {
  attempts = [];
  notices = [];
  now = asleepMs = 0;
  let count = 0;
  courier = new StopCourier({
    createId: () => `stop-${++count}`,
    deliver: (action, id, resent) =>
      new Promise((resolve, reject) => {
        const lose = () => reject(new Error('weg'));
        attempts.push({ action, id, resent, answer: resolve, lose });
      }),
    now: () => ({ steady: now, wall: now + asleepMs }),
    onNotice: (notice) => notices.push(notice),
  });
});

afterEach(() => vi.useRealTimers());

const settle = () => new Promise((resolve) => setTimeout(resolve, 0));
const request = (action: StopAction) => void courier.request(action).catch(() => undefined);
const undelivered = { state: 'undelivered', retrying: true, reason: null };

describe('Stopp zustellen', () => {
  it('sagt nichts, wenn er bestätigt wird', async () => {
    request('program.stop');
    now = receiptMs - 1;
    courier.check();
    attempts[0]?.answer(acceptedResponse('a'));
    await settle();
    now = 10 * settlingMs;
    courier.check();
    courier.connected();

    expect(notices).toEqual([]);
    expect(attempts).toHaveLength(1);
  });

  it('SAFETY: meldet nach einer Sekunde, dass der Service ihn nicht hat', async () => {
    request('program.stop');
    now = receiptMs;
    courier.check();
    courier.check();

    expect(notices).toEqual([{ action: 'program.stop', ...undelivered }]);
    // Kommt die Bestätigung doch noch, ist alles gut.
    courier.received('stop-1');
    expect(notices.at(-1)).toBeNull();
  });

  it('schreckt nicht auf, solange die Achsen nur lange bremsen', async () => {
    // Bei 50 mm/s² dauert das aus 3000 mm/min 1,4 s.
    request('program.stop');
    courier.received('stop-1');
    now = settlingMs - 1;
    courier.check();
    attempts[0]?.answer(acceptedResponse('stop-1'));
    await settle();

    expect(notices).toEqual([]);
  });

  it('SAFETY: sagt es aber, wenn danach nie ein Stillstand gemeldet wird', () => {
    request('program.stop');
    courier.received('stop-1');
    now = settlingMs;
    courier.check();

    expect(notices).toEqual([
      { action: 'program.stop', state: 'unconfirmed', retrying: false, reason: null },
    ]);
  });

  it('SAFETY: holt ihn nach, sobald die Verbindung wieder steht', async () => {
    request('machine.disable');
    attempts[0]?.lose();
    await settle();
    expect(notices.at(-1)).toEqual({ action: 'machine.disable', ...undelivered });

    now = retryMs - 1;
    courier.connected();
    // An derselben Kennung erkennt der Service, dass es derselbe ist.
    expect(attempts.map(({ action, id, resent }) => [action, id, resent])).toEqual([
      ['machine.disable', 'stop-1', false],
      ['machine.disable', 'stop-1', true],
    ]);
    courier.check();
    now += receiptMs - 1;
    courier.check();
    expect(notices).toHaveLength(1);
    attempts[1]?.answer(acceptedResponse('b'));
    await settle();
    expect(notices.at(-1)).toBeNull();
  });

  it('fragt nach, was aus ihm wurde, wenn nur die Antwort verloren ging', async () => {
    request('program.stop');
    courier.received('stop-1');
    attempts[0]?.lose();
    await settle();
    // Er wirkt auch ohne Verbindung. „Nicht zugestellt“ wäre falsch.
    expect(notices).toEqual([]);

    courier.connected();
    expect(attempts[1]).toMatchObject({ id: 'stop-1', resent: true });
  });

  it.each([
    ['nach einer Minute', () => (now = retryMs)],
    ['nach einem Standby, in dem die Uhr stand', () => (asleepMs = retryMs)],
    [
      'nach einer Minute, in der jemand die Uhr zurückstellte',
      () => {
        now = retryMs;
        asleepMs = -3_600_000;
      },
    ],
  ])(
    'SAFETY: bricht %s keine fremde Arbeit mehr ab, sagt aber, dass er fehlte',
    async (_c, wait) => {
      request('program.stop');
      attempts[0]?.lose();
      await settle();

      wait();
      now += receiptMs;
      courier.check();
      courier.connected();
      expect(attempts).toHaveLength(1);
      expect(notices.at(-1)).toMatchObject({ state: 'undelivered', retrying: false });

      courier.dismiss();
      courier.check();
      expect(notices.at(-1)).toBeNull();
    },
  );

  it('nennt den Grund, wenn der Service ihn nicht ausführen konnte', async () => {
    request('program.stop');
    attempts[0]?.answer(rejectedResponse('a', 'control_failed', 'milltask hat sich beendet.'));
    await settle();

    expect(notices).toEqual([
      {
        action: 'program.stop',
        state: 'refused',
        retrying: false,
        reason: 'milltask hat sich beendet.',
      },
    ]);
  });

  it('macht aus einem ausstehenden Ausschalten keinen bloßen Stopp', async () => {
    request('program.stop');
    attempts[0]?.lose();
    await settle();
    request('machine.disable');
    attempts[1]?.lose();
    await settle();
    expect(notices.at(-1)).toMatchObject({ action: 'machine.disable' });
    request('program.stop');
    attempts[2]?.lose();
    await settle();
    courier.connected();

    expect(attempts.at(-1)?.action).toBe('machine.disable');
  });

  it('macht aus einem Stopp kein Ausschalten, das längst verfallen ist', async () => {
    request('machine.disable');
    attempts[0]?.lose();
    await settle();
    now += retryMs;
    request('program.stop');

    expect(attempts.at(-1)?.action).toBe('program.stop');
  });

  it('schreckt nicht auf, wenn nur ein alter Versuch scheitert und ein neuer ankam', async () => {
    request('program.stop');
    request('program.stop');
    attempts[1]?.answer(acceptedResponse('neu'));
    await settle();
    attempts[0]?.lose();
    await settle();

    expect(notices).toEqual([]);
  });

  it('SAFETY: was zu einem alten Druck gehört, erledigt keinen neuen', async () => {
    request('program.stop');
    now = 5000;
    request('program.stop');
    courier.received('stop-1');
    attempts[0]?.answer(acceptedResponse('alt'));
    await settle();
    now = 5000 + receiptMs;
    courier.check();

    expect(notices.at(-1)).toMatchObject({ state: 'undelivered' });
  });
});
