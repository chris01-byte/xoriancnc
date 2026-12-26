import { afterEach, beforeEach, describe, expect, it, onTestFinished, vi } from 'vitest';

import { MachineStore } from '../src/state/machine-store';
import type { SecretMemory } from '../src/state/secret-memory';
import { ConnectionLostError, MachineWebSocketClient } from '../src/state/websocket-client';
import {
  acceptedResponse,
  fullStatus,
  rejectedResponse,
  serviceTime,
  statusDelta,
} from './fixtures';
import { createFakeSocketFactory, type FakeWebSocket } from './fake-websocket';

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
});

/** Merkt sich das Geheimnis für die Dauer eines Tests. */
class Memory implements SecretMemory {
  public constructor(public secret: string | null = null) {}
  public read = () => this.secret;
  public keep = (secret: string) => {
    this.secret = secret;
  };
  public forget = () => {
    this.secret = null;
  };
}

describe('Anmeldung', () => {
  const demand = (method = 'access_key') => ({ v: 1, type: 'access.required', method });
  const answer = (id: string, more: object) => ({ v: 1, type: 'access.response', id, ...more });
  const token = 'a'.repeat(43);
  const accepted = { status: 'accepted', role: 'operator', access_token: token };
  const refused = { status: 'rejected', reason: 'invalid_secret' };
  const settled = () => new Promise((resolve) => setTimeout(resolve, 0));

  function start(memory: Memory) {
    const store = new MachineStore();
    const { factory, sockets } = createFakeSocketFactory();
    let count = 0;
    const client = new MachineWebSocketClient({
      store,
      memory,
      url: 'ws://test.invalid/ws',
      socketFactory: factory,
      reconnectDelayMs: 1,
      idFactory: () => `id-${(count += 1)}`,
    });
    client.connect();
    onTestFinished(() => client.close());
    return { client, sockets, store };
  }

  it('SAFETY: meldet sich von selbst an, vor allem anderen, auch nach einer Unterbrechung', async () => {
    const { client, sockets, store } = start(new Memory('Schlüssel'));
    sockets[0]!.open();
    const login = { v: 1, type: 'access.authenticate', id: 'id-1', secret: 'Schlüssel' };
    expect(sockets[0]!.sentDocuments()).toEqual([login]);
    // Der Service verlangt es trotzdem. Niemand soll deshalb etwas eintippen.
    sockets[0]!.receive(demand());
    expect(store.getSnapshot().connection).toBe('connecting');
    sockets[0]!.receive(answer('id-1', accepted));
    expect(client.accessToken).toBe(token);
    sockets[0]!.receive(fullStatus());
    expect(store.getSnapshot().connection).toBe('online');

    sockets[0]!.disconnect();
    await expect.poll(() => sockets.length).toBe(2);
    // Ein Stopp in genau diesem Augenblick geht erst nach der Anmeldung hinaus.
    sockets[1]!.open();
    void client.sendCommand('program.stop', {}).catch(() => undefined);
    expect(sockets[1]!.sentDocuments()).toMatchObject([
      { type: 'access.authenticate', secret: 'Schlüssel' },
      { type: 'command', action: 'program.stop' },
    ]);
  });

  it('fragt erst, wenn es kein Geheimnis gibt, und merkt sich eines, das gilt', async () => {
    const memory = new Memory();
    const { client, sockets, store } = start(memory);
    sockets[0]!.open();
    expect(sockets[0]!.sentDocuments()).toEqual([]);
    sockets[0]!.receive(demand('password'));
    expect(store.getSnapshot()).toMatchObject({
      connection: 'login',
      login: { method: 'password', refusal: null },
    });

    const login = client.authenticate('Kennwort');
    sockets[0]!.receive(answer('id-1', accepted));
    await expect(login).resolves.toMatchObject({ status: 'accepted' });
    expect(memory.secret).toBe('Kennwort');
  });

  it('vergisst eines, das nicht mehr gilt, und fragt dann', async () => {
    const memory = new Memory('von gestern');
    const { sockets, store } = start(memory);
    sockets[0]!.open();
    sockets[0]!.receive(demand());
    sockets[0]!.receive(answer('id-1', refused));
    await settled();
    expect(memory.secret).toBeNull();
    expect(store.getSnapshot()).toMatchObject({
      connection: 'login',
      login: { method: 'access_key', refusal: { reason: 'invalid_secret' } },
    });
    // Dieselbe Verbindung nimmt den nächsten Versuch an.
    expect(sockets).toHaveLength(1);
  });

  it('behält bei einer Sperre das Kennwort, denn es kann das richtige sein', async () => {
    const memory = new Memory('Kennwort');
    const { sockets, store } = start(memory);
    sockets[0]!.open();
    sockets[0]!.receive(demand('password'));
    sockets[0]!.receive(answer('id-1', { ...refused, reason: 'locked', locked_seconds: 60 }));
    await settled();
    expect(memory.secret).toBe('Kennwort');
    expect(store.getSnapshot().login.refusal).toMatchObject({ locked_seconds: 60 });
  });

  it('nimmt einen Schlüssel, den jemand in demselben Tab nachreicht, aber nur, wenn er fehlt', () => {
    const memory = new Memory();
    const { client, sockets } = start(memory);
    sockets[0]!.open();
    sockets[0]!.receive(demand());
    memory.keep('nachgereicht');
    client.takeNewSecret();
    expect(sockets[0]!.sentDocuments()).toMatchObject([{ secret: 'nachgereicht' }]);

    // Zweimal anmelden darf sich niemand, der Service trennt dann.
    sockets[0]!.receive(answer('id-1', accepted));
    sockets[0]!.receive(fullStatus());
    client.takeNewSecret();
    expect(sockets[0]!.sentDocuments()).toHaveLength(1);
  });
});

/** Eine Verbindung, deren Zeit der Test selbst ablaufen lässt. */
describe('Alter der Verbindung', () => {
  let sockets: FakeWebSocket[];
  let store: MachineStore;
  let client: MachineWebSocketClient;
  let sequence: number;
  /** So lange stand die Seite schon still. */
  let stalledMs: number;

  beforeEach(() => {
    vi.useFakeTimers();
    stalledMs = 0;
    const clock = performance.now.bind(performance);
    vi.spyOn(performance, 'now').mockImplementation(() => clock() + stalledMs);
    const factory = createFakeSocketFactory();
    sockets = factory.sockets;
    store = new MachineStore();
    client = new MachineWebSocketClient({
      store,
      url: 'ws://test.invalid/ws',
      socketFactory: factory.factory,
    });
    client.connect();
  });

  afterEach(() => {
    client.close();
    vi.restoreAllMocks();
  });

  const socket = (): FakeWebSocket => {
    const latest = sockets.at(-1);
    if (latest === undefined) throw new Error('Es gibt keine Verbindung.');
    return latest;
  };
  const connect = () => {
    socket().open();
    sequence = 0;
    socket().receive(fullStatus(undefined, serviceTime()));
  };
  /** Lass Zeit vergehen, in der alle 100 ms ein Status kommt. `lagMs` alt ist er bei der Ankunft. */
  const receiveFor = (durationMs: number, lagMs = 0) => {
    for (let passed = 0; passed < durationMs; passed += 100) {
      vi.advanceTimersByTime(100);
      sequence += 1;
      socket().receive(statusDelta(sequence, {}, serviceTime() - lagMs));
    }
  };
  const freshness = () => store.getSnapshot().freshness;
  const sent = () => sockets.flatMap((each) => each.sentDocuments()) as { action: string }[];

  it('macht Werte nach 0,5 s grau und nimmt sie nach 2 s weg', () => {
    connect();
    receiveFor(3000);
    expect(freshness()).toBe('fresh');

    vi.advanceTimersByTime(400);
    expect(freshness()).toBe('fresh');
    vi.advanceTimersByTime(200);
    expect(freshness()).toBe('stale');
    vi.advanceTimersByTime(1300);
    expect(freshness()).toBe('stale');
    vi.advanceTimersByTime(200);
    expect(freshness()).toBe('lost');

    receiveFor(100);
    expect(freshness()).toBe('fresh');
  });

  it('SAFETY: lässt sich von regelmäßigen, aber alten Werten nicht täuschen', () => {
    connect();
    receiveFor(1000);
    receiveFor(1000, 2500);

    expect(freshness()).toBe('lost');
  });

  it('SAFETY: schickt vor veralteten Werten nur noch, was anhält', async () => {
    connect();
    receiveFor(500);
    receiveFor(500, 2500);

    for (const action of [
      'jog.start',
      'jog.renew',
      'program.start',
      'tool_change.confirm',
    ] as const) {
      await expect(client.sendCommand(action, {})).rejects.toThrow(ConnectionLostError);
    }
    for (const action of ['program.stop', 'machine.disable', 'jog.stop', 'probe.abort'] as const) {
      void client.sendCommand(action, {}).catch(() => undefined);
    }
    expect(sent().map(({ action }) => action)).toEqual([
      'program.stop',
      'machine.disable',
      'jog.stop',
      'probe.abort',
    ]);
  });

  it('SAFETY: nennt mit jedem Kommando, von wann die Werte auf dem Schirm sind', () => {
    connect();
    receiveFor(300);
    const seen = serviceTime();
    vi.advanceTimersByTime(900);
    void client.sendCommand('jog.start', {}).catch(() => undefined);

    // Verbindlich prüft der Service. Dafür muss er das Alter kennen, nicht nur die Ankunft.
    expect(sent()).toEqual([expect.objectContaining({ action: 'jog.start', seen_at: seen })]);
  });

  it('SAFETY: holt einen Stopp nach, der ohne Verbindung gedrückt wurde', async () => {
    connect();
    socket().disconnect();
    void client.sendCommand('program.stop', {}).catch(() => undefined);
    await vi.advanceTimersByTimeAsync(0);
    expect(store.getSnapshot().stopNotice).toMatchObject({ state: 'undelivered', retrying: true });

    await vi.advanceTimersByTimeAsync(300);
    expect(sockets).toHaveLength(2);
    connect();
    const [command] = socket().sentDocuments() as { action: string; id: string }[];
    expect(command?.action).toBe('program.stop');
    socket().receive(acceptedResponse(command?.id ?? ''));
    await vi.advanceTimersByTimeAsync(0);
    expect(store.getSnapshot().stopNotice).toBeNull();
  });

  it('SAFETY: schickt ihn mit derselben Kennung noch einmal, wenn die Antwort ausblieb', async () => {
    connect();
    void client.sendCommand('program.stop', {}).catch(() => undefined);
    const [first] = socket().sentDocuments() as { id: string }[];
    socket().receive({ v: 1, type: 'command.received', id: first?.id });
    receiveFor(1500);
    // Er ist angekommen, die Achsen bremsen noch.
    expect(store.getSnapshot().stopNotice).toBeNull();

    socket().disconnect();
    await vi.advanceTimersByTimeAsync(300);
    connect();
    expect(socket().sentDocuments()).toEqual([
      expect.objectContaining({ id: first?.id, action: 'program.stop', resent: true }),
    ]);
    // Gerade erst geschickt, ist noch nichts überfällig.
    receiveFor(900);
    expect(store.getSnapshot().stopNotice).toBeNull();
  });

  it('fragt den Service jede Sekunde nach seiner Zeit', () => {
    socket().serviceClock = null;
    connect();
    expect(socket().clockQuestions).toHaveLength(1);
    receiveFor(900);
    expect(socket().clockQuestions).toHaveLength(1);
    receiveFor(3100);
    expect(socket().clockQuestions).toHaveLength(5);
    expect(freshness()).toBe('lost');

    // Auch wenn die Antworten zusammen kommen, gehört jede zu ihrer Frage.
    socket().answerClock(serviceTime());
    receiveFor(100);
    expect(freshness()).toBe('fresh');
    socket().receive({ v: 1, type: 'clock.response', id: 'fremd', now: 5 });
    receiveFor(100);
    expect(freshness()).toBe('fresh');
  });

  it('SAFETY: traut einer Verbindung erst, wenn sie die Zeit des Service kennt', () => {
    socket().serviceClock = null;
    vi.advanceTimersByTime(1200);
    connect();
    // Der Status ist jetzt da, kann aber 1,2 s unterwegs gewesen sein.
    expect(freshness()).toBe('stale');
    receiveFor(900);
    expect(freshness()).toBe('lost');

    socket().answerClock(serviceTime());
    receiveFor(100);
    expect(freshness()).toBe('stale');
    // Erst eine spätere Frage war so schnell beantwortet, dass nichts mehr unklar ist.
    receiveFor(1000);
    socket().answerClock(serviceTime());
    receiveFor(100);
    expect(freshness()).toBe('fresh');
  });

  it('SAFETY: gibt keinem Stopp eine Kennung, die ein anderes Gerät auch vergibt', () => {
    // Sonst gälte er als schon ausgeführt. Ohne HTTPS fehlt dem Browser `randomUUID`.
    const getRandomValues = crypto.getRandomValues.bind(crypto);
    vi.stubGlobal('crypto', { getRandomValues });
    const ids = Array.from({ length: 3 }, () => {
      sessionStorage.clear(); // Jedes Gerät hat seinen eigenen.
      const factory = createFakeSocketFactory();
      const device = new MachineWebSocketClient({
        store: new MachineStore(),
        url: 'ws://192.0.2.7/ws',
        socketFactory: factory.factory,
      });
      device.connect();
      factory.sockets[0]?.open();
      factory.sockets[0]?.receive(fullStatus());
      void device.sendCommand('program.stop', {}).catch(() => undefined);
      device.close();
      return (factory.sockets[0]?.sentDocuments() as { id: string }[])[0]?.id;
    });

    expect(new Set(ids).size).toBe(3);
    for (const id of ids) expect(id).toMatch(/^[0-9a-f]{32}$/);
    vi.unstubAllGlobals();
  });

  it('SAFETY: vergisst nach einem Abriss, was es über die Uhr des Service wusste', () => {
    // Danach zählt sie vielleicht von vorn. Und eine jetzt träge Leitung sähe sonst gut aus.
    connect();
    receiveFor(1000);
    socket().disconnect();
    vi.advanceTimersByTime(300);
    socket().serviceClock = null;
    socket().open();
    vi.advanceTimersByTime(800);
    sequence = 0;
    socket().receive(fullStatus(undefined, 1700));
    expect(freshness()).toBe('stale');

    socket().answerClock(1800);
    vi.advanceTimersByTime(100);
    expect(freshness()).toBe('fresh');
  });

  it('SAFETY: zeigt nach einem Standby nichts, bis neue Werte da sind', () => {
    // Auf Tablets steht die Uhr der Seite dabei. An ihr gemessen sind die Werte gerade erst da.
    connect();
    receiveFor(1000);
    vi.setSystemTime(Date.now() + 3600_000);
    vi.advanceTimersByTime(100);
    expect(freshness()).toBe('lost');
    expect(store.getSnapshot().connection).toBe('interrupted');

    vi.advanceTimersByTime(300);
    connect();
    expect(freshness()).toBe('fresh');
  });

  it('erschrickt nicht, wenn jemand die Uhr des Geräts zurückstellt oder NTP sie nachstellt', () => {
    connect();
    for (const shiftMs of [-3600_000, 900]) {
      vi.setSystemTime(Date.now() + shiftMs);
      receiveFor(200);
      expect(store.getSnapshot()).toMatchObject({ connection: 'online', freshness: 'fresh' });
    }
  });

  it('behält nach einem Abriss keinen Zugang, den der Service nicht mehr kennt', async () => {
    const login = client.authenticate('Schlüssel');
    socket().open();
    void login.catch(() => undefined);
    const again = client.authenticate('Schlüssel');
    const id = (socket().sentDocuments() as { id: string }[]).at(-1)?.id;
    const access_token = 'x'.repeat(43);
    socket().receive({
      v: 1,
      type: 'access.response',
      id,
      status: 'accepted',
      role: 'operator',
      access_token,
    });
    await again;
    expect(client.accessToken).toBe(access_token);

    socket().disconnect();
    expect(client.accessToken).toBeNull();
  });

  it('zeigt nur Ablehnungen eigener Kommandos', () => {
    connect();
    socket().receive(rejectedResponse('fremd', 'busy'));
    expect(store.getSnapshot().commandError).toBeNull();
  });

  it('schickt einen Stopp nur einmal, solange die Verbindung steht', () => {
    connect();
    void client.sendCommand('program.stop', {}).catch(() => undefined);
    receiveFor(1500);

    expect(sent().map(({ action }) => action)).toEqual(['program.stop']);
    expect(store.getSnapshot().stopNotice).toMatchObject({ state: 'undelivered' });
  });

  it('wiederholt sonst kein Kommando', async () => {
    connect();
    const step = client.sendCommand('jog.increment', {});
    const failed = expect(step).rejects.toThrow(ConnectionLostError);
    socket().disconnect();
    await failed;
    vi.advanceTimersByTime(300);
    connect();
    receiveFor(500);

    expect(socket().sentDocuments()).toEqual([]);
  });

  it('SAFETY: bewegt nichts, bevor die neue Verbindung Werte gebracht hat', async () => {
    connect();
    socket().disconnect();
    vi.advanceTimersByTime(300);
    socket().open();

    await expect(client.sendCommand('jog.start', {})).rejects.toThrow(ConnectionLostError);
    expect(socket().sentDocuments()).toEqual([]);
  });

  it('verbindet sich nach einer Lücke neu', () => {
    connect();
    socket().receive(statusDelta(2, { activity: 'moving' }, serviceTime()));
    expect(socket().readyState).toBe(3);
    expect(store.getSnapshot().status).toBeNull();

    vi.advanceTimersByTime(300);
    expect(sockets).toHaveLength(2);
    connect();
    expect(store.getSnapshot().connection).toBe('online');
  });

  it('verbindet sich neu, wenn eine Nachricht nicht zu verstehen ist', () => {
    connect();
    socket().receive({ v: 1, type: 'status', data: 'unsinn' });
    expect(store.getSnapshot().connection).toBe('interrupted');

    vi.advanceTimersByTime(300);
    expect(sockets).toHaveLength(2);
  });

  it('gibt eine stumme Verbindung auf, ohne auf den Browser zu warten', () => {
    connect();
    // Ohne Netz kommt das Ende der alten Verbindung nie an.
    const silent = socket();
    silent.close = () => undefined;
    vi.advanceTimersByTime(4800);
    expect(sockets).toHaveLength(1);
    vi.advanceTimersByTime(600);
    expect(sockets).toHaveLength(2);

    connect();
    // Was von der alten jetzt noch kommt, zählt nicht mehr.
    silent.receive(statusDelta(1, { activity: 'moving' }, serviceTime()));
    silent.onclose?.();
    expect(store.getSnapshot()).toMatchObject({ connection: 'online' });
    expect(store.getSnapshot().status?.activity).toBe('idle');
  });

  it('wartet nicht minutenlang auf eine Verbindung, die nicht zustande kommt', () => {
    vi.advanceTimersByTime(2900);
    expect(sockets).toHaveLength(1);
    vi.advanceTimersByTime(500);
    expect(sockets).toHaveLength(2);
    expect(freshness()).toBe('lost');
  });

  it('erschrickt nicht, wenn nur die Seite selbst kurz stand', () => {
    connect();
    receiveFor(500);
    // Der Browser holt danach zuerst den Zeitgeber nach, dann die wartenden Nachrichten.
    for (let stalls = 0; stalls < 2; stalls += 1) {
      stall(3000);
      expect(freshness()).toBe('fresh');
      receiveFor(300);
      expect(freshness()).toBe('fresh');
    }
  });

  it('SAFETY: sagt es trotzdem, wenn eine überlastete Seite nie hinterherkommt', () => {
    connect();
    stall(3000);
    stall(3000);
    expect(freshness()).toBe('lost');
  });

  it('verlangt vor der Anmeldung keine Werte und beginnt danach neu zu warten', () => {
    connect();
    receiveFor(500);
    socket().disconnect();
    vi.advanceTimersByTime(300);
    socket().open();
    socket().receive({ v: 1, type: 'access.required', method: 'access_key' });

    vi.advanceTimersByTime(60_000);
    expect(store.getSnapshot()).toMatchObject({ connection: 'login', freshness: 'fresh' });
    expect(sockets).toHaveLength(2);

    socket().disconnect();
    vi.advanceTimersByTime(300);
    expect(freshness()).toBe('fresh');
    vi.advanceTimersByTime(2000);
    expect(freshness()).toBe('lost');
  });

  it('SAFETY: schickt vor der Anmeldung nichts ab und holt einen Stopp danach nach', async () => {
    // Der Service trennte bei jedem Kommando, und was jemand getippt hat, wäre weg.
    connect();
    socket().disconnect();
    vi.advanceTimersByTime(300);
    socket().open();
    socket().receive({ v: 1, type: 'access.required', method: 'access_key' });
    const stop = client.sendCommand('program.stop', {});
    const release = client.sendCommand('jog.stop', { axis: 'x' });
    await expect(stop).rejects.toThrow();
    await expect(release).rejects.toThrow();
    expect(sent()).toEqual([]);
    expect(store.getSnapshot().stopNotice).toMatchObject({ state: 'undelivered', retrying: true });

    socket().receive(fullStatus(undefined, serviceTime()));
    expect(sent()).toMatchObject([{ action: 'program.stop', resent: true }]);
  });

  it('SAFETY: meldet sich auch nach langem Warten an und zeigt danach sofort Werte', () => {
    connect();
    socket().disconnect();
    vi.advanceTimersByTime(300);
    socket().open();
    socket().receive({ v: 1, type: 'access.required', method: 'access_key' });
    vi.advanceTimersByTime(60_000);

    void client.authenticate('Schlüssel').catch(() => undefined);
    vi.advanceTimersByTime(300);
    expect(sockets).toHaveLength(2);
    // Die Antwort auf die Frage nach der Zeit steht noch aus.
    socket().serviceClock = null;
    socket().receive(fullStatus(undefined, serviceTime()));
    expect(store.getSnapshot()).toMatchObject({ connection: 'online', freshness: 'fresh' });
  });

  it('lässt eine Anmeldung nicht ewig warten, wenn die Verbindung dabei abreißt', async () => {
    socket().open();
    socket().receive({ v: 1, type: 'access.required', method: 'access_key' });
    const answer = client.authenticate('Schlüssel');
    socket().disconnect();
    await expect(answer).rejects.toThrow();
  });

  /** Halte die Seite an: Die Zeit vergeht, aber kein Zeitgeber kommt dazwischen dran. */
  function stall(durationMs: number) {
    stalledMs += durationMs;
    vi.advanceTimersByTime(100);
  }
});
