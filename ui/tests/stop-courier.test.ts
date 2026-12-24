import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import type { CommandResponse } from '../src/api/protocol';
import {
  confirmationMs,
  retryMs,
  StopCourier,
  type StopAction,
  type StopNotice,
} from '../src/state/stop-courier';
import { acceptedResponse, rejectedResponse } from './fixtures';

interface Attempt {
  action: StopAction;
  answer: (response: CommandResponse) => void;
  lose: () => void;
}

let attempts: Attempt[];
let notices: (StopNotice | null)[];
let now: number;
let courier: StopCourier;

beforeEach(() => {
  attempts = [];
  notices = [];
  now = 0;
  courier = new StopCourier(
    (action) =>
      new Promise((resolve, reject) => {
        attempts.push({ action, answer: resolve, lose: () => reject(new Error('weg')) });
      }),
    (notice) => notices.push(notice),
    () => now,
  );
});

afterEach(() => vi.useRealTimers());

const settle = () => new Promise((resolve) => setTimeout(resolve, 0));
const request = (action: StopAction) => void courier.request(action).catch(() => undefined);

describe('Stopp zustellen', () => {
  it('sagt nichts, wenn er bestätigt wird', async () => {
    request('program.stop');
    now = confirmationMs - 1;
    courier.check();
    attempts[0]?.answer(acceptedResponse('a'));
    await settle();
    now = 10 * confirmationMs;
    courier.check();
    courier.connected();

    expect(notices).toEqual([]);
    expect(attempts).toHaveLength(1);
  });

  it('SAFETY: meldet nach einer Sekunde ohne Bestätigung, dass er nicht ankam', async () => {
    request('program.stop');
    now = confirmationMs;
    courier.check();
    courier.check();

    expect(notices).toEqual([
      { action: 'program.stop', state: 'undelivered', retrying: true, reason: null },
    ]);
    // Kommt sie doch noch, ist alles gut.
    attempts[0]?.answer(acceptedResponse('a'));
    await settle();
    expect(notices.at(-1)).toBeNull();
  });

  it('SAFETY: holt ihn nach, sobald die Verbindung wieder steht', async () => {
    request('machine.disable');
    attempts[0]?.lose();
    await settle();
    expect(notices.at(-1)).toMatchObject({ action: 'machine.disable', state: 'undelivered' });

    now = retryMs - 1;
    courier.connected();
    expect(attempts.map(({ action }) => action)).toEqual(['machine.disable', 'machine.disable']);
    attempts[1]?.answer(acceptedResponse('b'));
    await settle();
    expect(notices.at(-1)).toBeNull();
  });

  it('SAFETY: bricht später keine fremde Arbeit mehr ab, sagt aber weiter, dass er fehlte', async () => {
    request('program.stop');
    attempts[0]?.lose();
    await settle();

    now = retryMs;
    courier.check();
    courier.connected();
    expect(attempts).toHaveLength(1);
    expect(notices.at(-1)).toMatchObject({ state: 'undelivered', retrying: false });

    courier.dismiss();
    courier.check();
    expect(notices.at(-1)).toBeNull();
  });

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
    request('machine.disable');
    attempts[0]?.lose();
    await settle();
    request('program.stop');
    attempts[1]?.lose();
    await settle();
    courier.connected();

    expect(attempts.at(-1)?.action).toBe('machine.disable');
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

  it('SAFETY: die Antwort auf einen alten Versuch erledigt keinen neuen', async () => {
    request('program.stop');
    now = 5000;
    request('program.stop');
    attempts[0]?.answer(acceptedResponse('alt'));
    await settle();
    now = 5000 + confirmationMs;
    courier.check();

    expect(notices.at(-1)).toMatchObject({ state: 'undelivered' });
  });
});
