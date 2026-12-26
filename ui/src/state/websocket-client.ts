import {
  parseServerMessage,
  type AccessMethod,
  type AccessResponse,
  type CommandAction,
  type CommandParams,
  type CommandRequest,
  type CommandResponse,
} from '../api/protocol';
import type { Freshness, MachineStore } from './machine-store';
import { tabMemory, type SecretMemory } from './secret-memory';
import { lostAfterMs, staleAfterMs, StatusAge } from './status-age';
import { StopCourier, type Moment, type StopAction } from './stop-courier';

const socketOpen = 1;
/** So oft sieht die Oberfläche nach, wie alt ihre Werte sind. */
const checkIntervalMs = 100;
/** Kam die Prüfung selbst so viel zu spät, stand die Seite. Dann warten noch ungelesene Werte. */
const pageStoodStillMs = 400;
/** Blieb die eine Uhr so weit hinter der anderen zurück, war das Gerät im Standby. */
const asleepMs = 1000;
/** So oft fragt die Oberfläche nach der Zeit des Service. */
const clockIntervalMs = 1000;
/** Ohne Netz meldet der Browser eine Verbindung erst nach Minuten als gescheitert. */
const openingMs = 3000;
/** Der Service schickt zehnmal je Sekunde etwas. Schweigt er so lange, gibt es ihn dort nicht mehr. */
const silenceMs = 5000;

/** Das alles hält an. SAFETY: Es geht auch dann hinaus, wenn die Werte veraltet sind. */
const stoppingActions: ReadonlySet<CommandAction> = new Set<CommandAction>([
  'program.stop',
  'machine.disable',
  'jog.stop',
  'probe.abort',
]);

export interface WebSocketLike {
  readonly readyState: number;
  onopen: (() => void) | null;
  onmessage: ((event: { data: unknown }) => void) | null;
  onclose: (() => void) | null;
  onerror: (() => void) | null;
  send(data: string): void;
  close(): void;
}

export type SocketFactory = (url: string) => WebSocketLike;

export interface MachineWebSocketClientOptions {
  url: string;
  store: MachineStore;
  memory?: SecretMemory;
  socketFactory?: SocketFactory;
  reconnectDelayMs?: number;
  idFactory?: () => string;
}

export class ConnectionLostError extends Error {
  public constructor() {
    super('Machine service connection is unavailable.');
    this.name = 'ConnectionLostError';
  }
}

interface Waiting<Response> {
  resolve: (response: Response) => void;
  reject: (error: ConnectionLostError) => void;
}

/**
 * Besitzt den WebSocket, ordnet Antworten ihren Kommandos zu und misst das Alter der Werte.
 *
 * Nach einer Unterbrechung wiederholt er kein Kommando, außer Stopp und Ausschalten.
 */
export class MachineWebSocketClient {
  private readonly store: MachineStore;
  private readonly url: string;
  private readonly memory: SecretMemory;
  private readonly socketFactory: SocketFactory;
  private readonly reconnectDelayMs: number;
  private readonly idFactory: () => string;
  private readonly pending = new Map<string, Waiting<CommandResponse>>();
  private readonly pendingAccess = new Map<string, Waiting<AccessResponse>>();
  /** Wann welche Frage nach der Zeit des Service hinausging. */
  private readonly clockQuestions = new Map<string, number>();
  private age = new StatusAge(0);
  private readonly stops: StopCourier;
  private socket: WebSocketLike | null = null;
  private reconnectTimer: ReturnType<typeof setTimeout> | null = null;
  private checkTimer: ReturnType<typeof setInterval> | null = null;
  /** Seit wann es Werte geben sollte. */
  private startedAt = 0;
  private checkedAt: Moment = { steady: 0, wall: 0 };
  private skippedCheck = false;
  /** Wann zuletzt etwas ankam oder ein Versuch begann. */
  private heardAt = 0;
  private seenAt: number | null = null;
  /** Wann diese Verbindung ihren ersten Status verlangt hat. */
  private askedAt = 0;
  private clockAskedAt = 0;
  private clockCount = 0;
  private accessTokenValue: string | null = null;
  /** Was diese Verbindung zur Anmeldung verlangt. */
  private accessMethod: AccessMethod = 'access_key';

  public constructor(options: MachineWebSocketClientOptions) {
    this.store = options.store;
    this.url = options.url;
    this.memory = options.memory ?? tabMemory;
    this.socketFactory = options.socketFactory ?? browserSocketFactory;
    this.reconnectDelayMs = options.reconnectDelayMs ?? 250;
    this.idFactory = options.idFactory ?? createId;
    this.stops = new StopCourier({
      createId: this.idFactory,
      deliver: (action, id, resent) => this.transmit(action, {}, id, resent),
      now: moment,
      onNotice: (notice) => this.store.showStopNotice(notice),
      onUnderway: (isUnderway) => this.store.showStopUnderway(isUnderway),
    });
  }

  public connect(): void {
    if (this.checkTimer !== null) {
      return;
    }
    this.checkedAt = moment();
    this.startedAt = this.checkedAt.steady;
    this.checkTimer = setInterval(() => this.check(), checkIntervalMs);
    this.openSocket();
  }

  public close(): void {
    if (this.checkTimer !== null) {
      clearInterval(this.checkTimer);
      this.checkTimer = null;
    }
    if (this.reconnectTimer !== null) {
      clearTimeout(this.reconnectTimer);
      this.reconnectTimer = null;
    }
    this.dropSocket();
  }

  public sendCommand(action: CommandAction, params: CommandParams): Promise<CommandResponse> {
    if (action === 'program.stop' || action === 'machine.disable') {
      return this.stop(action);
    }
    const { connection, freshness } = this.store.getSnapshot();
    if (!stoppingActions.has(action) && (connection !== 'online' || freshness === 'lost')) {
      return Promise.reject(new ConnectionLostError());
    }
    return this.transmit(action, params);
  }

  /** Nimm den Hinweis auf einen nicht zugestellten Stopp weg. */
  public dismissStopNotice(): void {
    this.stops.dismiss();
  }

  public get accessToken(): string | null {
    return this.accessTokenValue;
  }

  /** Melde diese Verbindung an. Was gilt, merkt sich der Tab für die nächste. */
  public async authenticate(secret: string): Promise<AccessResponse> {
    const id = this.idFactory();
    this.heardAt = this.askedAt = now();
    const response = await this.exchange(this.pendingAccess, id, {
      v: 1,
      type: 'access.authenticate',
      id,
      secret,
    });
    if (response.status === 'accepted') this.memory.keep(secret);
    // Bei einer Sperre kann es trotzdem das richtige sein.
    else if (response.reason === 'invalid_secret') this.memory.forget();
    return response;
  }

  /** Jemand hat in diesem Tab eine Adresse mit Schlüssel geöffnet. Neu geladen wird dabei nichts. */
  public takeNewSecret(): void {
    if (this.store.getSnapshot().connection === 'login') this.logInFromMemory();
  }

  /** SAFETY: Whatever the state of connection and values, a stop is never simply refused here. */
  private stop(action: StopAction): Promise<CommandResponse> {
    return this.stops.request(action);
  }

  private transmit(
    action: CommandAction,
    params: CommandParams,
    id = this.idFactory(),
    resent = false,
  ): Promise<CommandResponse> {
    if (this.store.getSnapshot().connection === 'login') {
      // Der Service nimmt noch nichts an und trennte sofort. Die getippte PIN wäre weg.
      return Promise.reject(new ConnectionLostError());
    }
    const request: CommandRequest = { v: 1, type: 'command', id, action, params };
    if (this.seenAt !== null) {
      request.seen_at = this.seenAt;
    }
    if (resent) {
      request.resent = true;
    }
    return this.exchange(this.pending, id, request);
  }

  /** Miss, wie weit die Uhr des Service der eigenen voraus ist. */
  private askClock(): void {
    this.clockCount += 1;
    const id = `clock-${this.clockCount}`;
    this.clockAskedAt = now();
    this.clockQuestions.set(id, this.clockAskedAt);
    this.send({ v: 1, type: 'clock.request', id });
  }

  private exchange<Response>(
    waiting: Map<string, Waiting<Response>>,
    id: string,
    request: object,
  ): Promise<Response> {
    return new Promise<Response>((resolve, reject) => {
      waiting.set(id, { resolve, reject });
      if (!this.send(request)) {
        waiting.delete(id);
        reject(new ConnectionLostError());
      }
    });
  }

  /** Schicke etwas ab. `false` heißt: Gerade gibt es keine Verbindung. */
  private send(request: object): boolean {
    if (this.socket?.readyState !== socketOpen) return false;
    try {
      this.socket.send(JSON.stringify(request));
      return true;
    } catch {
      return false;
    }
  }

  private openSocket(): void {
    const socket = this.socketFactory(this.url);
    this.socket = socket;
    this.heardAt = this.askedAt = now();
    socket.onopen = () => {
      if (this.socket !== socket) return;
      this.heardAt = now();
      this.logInFromMemory();
    };
    socket.onmessage = (event) => {
      if (this.socket === socket) this.handleMessage(event.data);
    };
    socket.onerror = () => this.giveUp(socket);
    socket.onclose = () => this.giveUp(socket);
  }

  private handleMessage(raw: unknown): void {
    const message = typeof raw === 'string' ? parseServerMessage(raw) : null;
    if (message === null) {
      this.giveUp(this.socket);
      return;
    }
    if (message.type === 'clock.response') {
      // Zählt nicht als Lebenszeichen: Ohne neue Werte nützt eine Verbindung nichts.
      const askedAt = this.clockQuestions.get(message.id);
      this.clockQuestions.delete(message.id);
      if (askedAt !== undefined) this.age.synchronise(askedAt, message.now);
      return;
    }
    this.heardAt = now();
    if (message.type === 'status') {
      const connects = this.store.getSnapshot().connection !== 'online';
      if (this.store.receiveStatus(message) === 'reconnect') {
        this.giveUp(this.socket);
        return;
      }
      if (message.full) {
        this.age = new StatusAge(this.askedAt);
        this.clockQuestions.clear();
        this.askClock();
      }
      this.age.receive(message.sent_at, this.heardAt);
      this.seenAt = message.sent_at;
      this.showAge();
      if (connects) {
        this.stops.connected();
      }
      return;
    }
    if (message.type === 'event') {
      this.store.recordEvent(message);
      return;
    }
    if (message.type === 'command.received') {
      this.stops.received(message.id);
      return;
    }
    if (message.type === 'access.required') {
      this.accessMethod = message.method;
      // Ist die Anmeldung schon unterwegs, braucht niemand etwas zu tun.
      if (this.pendingAccess.size === 0) this.demandLogin(null);
      return;
    }
    if (message.type === 'access.response') {
      if (message.status === 'accepted' && message.access_token !== undefined) {
        this.accessTokenValue = message.access_token;
      } else {
        this.demandLogin(message);
      }
      settle(this.pendingAccess, message.id, message);
      return;
    }
    if (message.status === 'rejected' && this.pending.has(message.id)) {
      this.store.recordCommandRejection(message);
    }
    settle(this.pending, message.id, message);
  }

  /**
   * SAFETY: Before anything else goes out. The service hangs up on everybody who begins with
   * another message, and a stop that is delivered late would be lost with it.
   */
  private logInFromMemory(): void {
    const secret = this.memory.read();
    if (secret !== null) void this.authenticate(secret).catch(() => undefined);
  }

  private demandLogin(refusal: AccessResponse | null): void {
    this.age = new StatusAge(0);
    this.store.markLoginRequired({ method: this.accessMethod, refusal });
  }

  /** Sieh nach, ob noch etwas kommt, wie alt die Werte sind und ob ein Stopp aussteht. */
  private check(): void {
    const { steady, wall } = moment();
    const passedMs = steady - this.checkedAt.steady;
    const sleptMs = wall - this.checkedAt.wall - passedMs;
    this.checkedAt = { steady, wall };
    if (sleptMs > asleepMs) {
      // SAFETY: The clock that tells the age stood still meanwhile. Nothing on the page counts.
      this.age = new StatusAge(0);
      this.startedAt = Number.NEGATIVE_INFINITY;
      this.giveUp(this.socket);
    }
    const lateMs = passedMs - checkIntervalMs;
    if (lateMs > pageStoodStillMs && !this.skippedCheck) {
      // Was inzwischen ankam, liest der Browser gleich danach. Zweimal hintereinander gilt das
      // nicht: Eine überlastete Seite sagte sonst nie, dass ihre Werte alt sind.
      this.skippedCheck = true;
      return;
    }
    this.skippedCheck = false;
    if (this.socket !== null && this.isSilent()) {
      this.giveUp(this.socket);
    }
    const isOnline = this.store.getSnapshot().connection === 'online';
    if (isOnline && steady - this.clockAskedAt >= clockIntervalMs) {
      this.askClock();
    }
    this.showAge();
    this.stops.check();
  }

  private isSilent(): boolean {
    const silentMs = now() - this.heardAt;
    if (this.socket?.readyState !== socketOpen) {
      return silentMs >= openingMs;
    }
    // Vor der Anmeldung hat der Service nichts zu sagen, außer auf eine Frage.
    const expectsNothing =
      this.store.getSnapshot().connection === 'login' && this.pendingAccess.size === 0;
    return !expectsNothing && silentMs >= silenceMs;
  }

  private showAge(): void {
    const measuredAt = this.age.lastMeasurement;
    this.store.showAge(this.freshness(measuredAt), measuredAt);
  }

  private freshness(measuredAt: number | null): Freshness {
    if (this.store.getSnapshot().connection === 'login') {
      // Wer sich noch anmelden muss, wartet nicht auf Werte. Danach beginnt das Warten neu.
      this.startedAt = now();
    }
    const ageMs = now() - (measuredAt ?? this.startedAt);
    if (ageMs >= lostAfterMs) return 'lost';
    return ageMs >= staleAfterMs && measuredAt !== null ? 'stale' : 'fresh';
  }

  /** Gib eine Verbindung auf und versuche es gleich noch einmal. */
  private giveUp(socket: WebSocketLike | null): void {
    if (socket === null || this.socket !== socket) {
      return;
    }
    this.dropSocket();
    if (this.checkTimer !== null && this.reconnectTimer === null) {
      this.reconnectTimer = setTimeout(() => {
        this.reconnectTimer = null;
        this.openSocket();
      }, this.reconnectDelayMs);
    }
  }

  private dropSocket(): void {
    const { socket } = this;
    // Zuerst vergessen: Ohne Netz meldet der Browser das Ende erst viel später.
    this.socket = null;
    socket?.close();
    this.accessTokenValue = null;
    this.store.markInterrupted();
    rejectAll(this.pending);
    rejectAll(this.pendingAccess);
  }
}

/**
 * Eine Kennung, die es kein zweites Mal gibt, auf keinem Gerät und nach keinem Neuladen.
 *
 * SAFETY: By its id the service recognises a stop that comes again. If two stops had the same id,
 * the second would count as done and stop nothing. `randomUUID` is missing without HTTPS.
 */
function createId(): string {
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  return Array.from(bytes, (byte) => byte.toString(16).padStart(2, '0')).join('');
}

/** Uhr dieses Geräts in ms. Sie springt nicht, wenn jemand die Zeit stellt. */
function now(): number {
  return performance.now();
}

function moment(): Moment {
  return { steady: now(), wall: Date.now() };
}

function settle<Response>(
  waiting: Map<string, Waiting<Response>>,
  id: string,
  response: Response,
): void {
  const found = waiting.get(id);
  waiting.delete(id);
  found?.resolve(response);
}

function rejectAll<Response>(waiting: Map<string, Waiting<Response>>): void {
  const rejected = [...waiting.values()];
  waiting.clear();
  for (const { reject } of rejected) {
    reject(new ConnectionLostError());
  }
}

function browserSocketFactory(url: string): WebSocketLike {
  return new WebSocket(url) as unknown as WebSocketLike;
}

/** Der Service liefert die Oberfläche selbst aus. Von einer anderen Adresse nimmt er nichts an. */
export function serviceWebSocketUrl(): string {
  const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
  return `${protocol}//${window.location.host}/ws`;
}
