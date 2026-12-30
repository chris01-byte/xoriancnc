import { describe, expect, it } from 'vitest';

import { MachineStore } from '../src/state/machine-store';
import {
  baseStatus,
  apiEvent,
  fullStatus,
  parsed,
  rejectedResponse,
  statusDelta,
} from './fixtures';

function connected(): MachineStore {
  const store = new MachineStore();
  store.receiveStatus(parsed(fullStatus()));
  return store;
}

const shown = (store: MachineStore) =>
  store.getSnapshot().messages.map(({ event }) => event.message);

describe('Status', () => {
  it('ersetzt mit einem Delta nur, was darin steht', () => {
    const store = connected();
    const position = { ...baseStatus.position, machine: { x: 12.5, y: 20, z: -5 } };

    expect(store.receiveStatus(parsed(statusDelta(1, { position })))).toBe('accepted');

    expect(store.getSnapshot()).toMatchObject({ connection: 'online', lastSeq: 1 });
    expect(store.getSnapshot().status).toEqual({ ...baseStatus, position });
  });

  it('SAFETY: zeigt ein unlesbares Feld nicht weiter mit seinem alten Wert', () => {
    const store = connected();
    const { position, ...others } = baseStatus;

    store.receiveStatus(parsed(statusDelta(1, { invalid: ['position'] })));
    expect(store.getSnapshot().status).toEqual(others);
    // Dass es weiter unlesbar ist, steht nicht in jeder Nachricht.
    store.receiveStatus(parsed(statusDelta(2, { feed_rate_set: 7 })));
    expect(store.getSnapshot().status).toEqual({ ...others, feed_rate_set: 7 });

    store.receiveStatus(parsed(statusDelta(3, { invalid: [], position, feed_rate_set: 500 })));
    expect(store.getSnapshot().status).toEqual(baseStatus);
  });

  it('verwirft nach einer Lücke alles und verlangt eine neue Verbindung', () => {
    const store = connected();

    expect(store.receiveStatus(parsed(statusDelta(2, { activity: 'moving' })))).toBe('reconnect');

    expect(store.getSnapshot()).toMatchObject({ connection: 'interrupted', status: null });
  });

  it('behält nach einer Unterbrechung die letzten Werte, bis neue da sind', () => {
    const store = connected();

    store.markInterrupted();
    expect(store.getSnapshot()).toMatchObject({ connection: 'interrupted', status: baseStatus });
    // Ein Delta gehört zur alten Verbindung. Nur ein vollständiger Status macht weiter.
    expect(store.receiveStatus(parsed(statusDelta(1)))).toBe('reconnect');
    store.receiveStatus(parsed(fullStatus({ ...baseStatus, active_wcs: 'g55' })));
    expect(store.getSnapshot()).toMatchObject({ connection: 'online', lastSeq: 0 });
    expect(store.getSnapshot().status?.active_wcs).toBe('g55');
  });

  it('zeigt vor einer Anmeldung nichts mehr aus der Zeit davor', () => {
    const store = connected();
    store.recordEvent(apiEvent(1));
    store.recordCommandRejection(rejectedResponse('x', 'busy'));

    store.markLoginRequired({
      method: 'access_key',
      refusal: null,
      lockedUntil: null,
      retries: false,
    });

    expect(store.getSnapshot()).toMatchObject({
      connection: 'login',
      status: null,
      messages: [],
      commandError: null,
    });
  });

  it('nimmt eine Ablehnung zurück, die nur am Ausfall lag', () => {
    const store = connected();
    const link = { ...baseStatus.link, linuxcnc: 'starting' as const };
    store.receiveStatus(parsed(statusDelta(1, { link })));
    store.recordCommandRejection(rejectedResponse('x', 'control_starting'));
    store.receiveStatus(parsed(statusDelta(2, { link: baseStatus.link })));
    expect(store.getSnapshot().commandError).toBeNull();

    store.recordCommandRejection(rejectedResponse('y', 'busy'));
    store.receiveStatus(parsed(statusDelta(3)));
    expect(store.getSnapshot().commandError?.reason).toBe('busy');
  });

  describe('zu einem Profil, das nicht aktiv geworden ist', () => {
    const activation = (name: string, state: 'starting' | 'ready' | 'rolled_back') => ({
      profile_activation: { name, state, message: null },
    });
    const failed = (store: MachineStore) => store.getSnapshot().commandError?.message;

    it.each(['starting', 'ready'] as const)(
      'SAFETY: verschwindet der Fehlschlag, sobald es doch gilt: %s',
      (state) => {
        // Beim zweiten Versuch ging es, und oben stand weiter „ist nicht aktiviert“ (B-256).
        const store = connected();
        store.recordFailure('Nicht aktiviert.', 'neu');
        store.receiveStatus(parsed(statusDelta(1)));
        expect(failed(store)).toBe('Nicht aktiviert.');
        store.receiveStatus(parsed(statusDelta(2, activation('neu', state))));
        expect(store.getSnapshot().commandError).toBeNull();
      },
    );

    it('SAFETY: bleibt er stehen, solange nur ein anderes gilt oder schon vorher dieses', () => {
      const store = connected();
      store.receiveStatus(parsed(statusDelta(1, activation('neu', 'ready'))));
      // Es gilt schon, und in der Ansicht steht ein anderer Text dazu.
      store.beginAttempt();
      store.recordFailure('Schreibgeschützt.', 'neu');
      store.receiveStatus(parsed(statusDelta(2, activation('neu', 'ready'))));
      expect(failed(store)).toBe('Schreibgeschützt.');
      store.receiveStatus(parsed(statusDelta(3, activation('anderes', 'ready'))));
      expect(failed(store)).toBe('Schreibgeschützt.');
    });

    it('SAFETY: bleibt er stehen, wenn die Aktivierung nur kurz nicht lesbar war', () => {
      const store = connected();
      store.receiveStatus(parsed(statusDelta(1, activation('neu', 'ready'))));
      store.receiveStatus(parsed(statusDelta(2, { invalid: ['profile_activation'] })));
      store.beginAttempt();
      store.recordFailure('Schreibgeschützt.', 'neu');
      store.receiveStatus(parsed(statusDelta(3, { invalid: [], ...activation('neu', 'ready') })));
      expect(failed(store)).toBe('Schreibgeschützt.');
    });

    it('SAFETY: glaubt er nach einem Abriss nicht, dass ein altes „aktiv“ neu ist', () => {
      const store = connected();
      store.receiveStatus(parsed(statusDelta(1, activation('neu', 'rolled_back'))));
      store.markInterrupted();
      store.receiveStatus(parsed(statusDelta(7)));
      store.beginAttempt();
      store.recordFailure('Ist offen.', 'neu');
      const again = (state: 'rolled_back' | 'ready') =>
        store.receiveStatus(parsed(fullStatus({ ...baseStatus, ...activation('neu', state) })));
      again('rolled_back');
      expect(failed(store)).toBe('Ist offen.');
      again('ready');
      expect(store.getSnapshot().commandError).toBeNull();
    });

    it('SAFETY: kommt eine Absage gar nicht erst an, wenn es inzwischen gilt', () => {
      // Der Status war schneller als die Antwort.
      const store = connected();
      store.beginAttempt();
      store.receiveStatus(parsed(statusDelta(1, activation('neu', 'ready'))));
      store.recordFailure('Ist offen.', 'neu');
      expect(store.getSnapshot().commandError).toBeNull();
    });

    it('räumt der nächste Versuch nur weg, was kein Profil betrifft', () => {
      const store = connected();
      store.recordFailure('Platte voll.');
      store.beginAttempt();
      expect(store.getSnapshot().commandError).toBeNull();
      store.recordFailure('Nicht aktiviert.', 'neu');
      store.beginAttempt();
      expect(failed(store)).toBe('Nicht aktiviert.');
      store.recordCommandRejection(rejectedResponse('x', 'busy'));
      store.beginAttempt();
      expect(store.getSnapshot().commandError?.reason).toBe('busy');
    });
  });

  it('merkt sich zu einer Ablehnung, wann sie kam und nach welcher Meldung', () => {
    const store = connected();
    const refuse = () => {
      store.recordCommandRejection(rejectedResponse('x', 'busy'));
      return store.getSnapshot().commandError;
    };
    expect(refuse()).toMatchObject({ after: null });
    store.recordEvent(apiEvent(1));
    store.recordEvent(apiEvent(2));
    const { after, at } = refuse()!;
    expect(after).toBe('event-2');
    expect(Math.abs(Date.now() - Date.parse(at))).toBeLessThan(5000);
  });
});

describe('Meldungen', () => {
  it('stehen mit der neuesten zuerst da, auch hundert', () => {
    const store = connected();
    for (let number = 1; number <= 100; number += 1) store.recordEvent(apiEvent(number));

    expect(shown(store)).toHaveLength(100);
    expect(shown(store).slice(0, 2)).toEqual(['Meldung 100', 'Meldung 99']);
  });

  it('füllen in einer langen Schicht nicht den Speicher', () => {
    const store = connected();
    for (let number = 1; number <= 300; number += 1) store.recordEvent(apiEvent(number));

    expect(shown(store)).toHaveLength(200);
    expect(shown(store)[0]).toBe('Meldung 300');
  });

  it('erscheinen nach dem Wiederverbinden nicht doppelt', () => {
    const store = connected();
    for (const number of [1, 2, 3]) store.recordEvent(apiEvent(number));
    for (const number of [2, 3, 4]) store.recordEvent(apiEvent(number));

    expect(shown(store)).toEqual(['Meldung 4', 'Meldung 3', 'Meldung 2', 'Meldung 1']);
    expect(store.getSnapshot().messages.some(({ afterGap }) => afterGap)).toBe(false);
  });

  it.each([
    ['alle seit dem Start des Service', [1, 2], [false, false]],
    ['mittendrin eine', [1, 2, 4], [false, false, true]],
    ['keine nach einem Neustart des Service', [1, 1, 2], [false, false, false]],
    ['nach einem Neustart, mehr als 50 später', [1, 11, 12], [false, true, false]],
    ['die ältesten, nachdem die Seite neu geladen wurde', [451, 452], [true, false]],
  ])('sagen, wo welche fehlen: %s', (_case, numbers, gaps) => {
    const store = connected();
    numbers.forEach((number, index) =>
      store.recordEvent(apiEvent(number, { event_id: `${index}` })),
    );

    const found = store.getSnapshot().messages.map(({ afterGap }) => afterGap);
    expect(found.reverse()).toEqual(gaps);
  });
});
