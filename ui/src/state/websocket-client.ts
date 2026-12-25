import {
  parseServerMessage,
  type AccessResponse,
  type AccessRole,
  type CommandAction,
  type CommandParams,
  type CommandRequest,
  type CommandResponse,
} from '../api/protocol';
import type { Freshness, MachineStore } from './machine-store';
import { lostAfterMs, staleAfterMs, StatusAge } from './status-age';
import { StopCourier, type StopAction } from './stop-courier';

const socketOpen = 1;
/** So oft sieht die Oberfläche nach, wie alt ihre Werte sind. */
const checkIntervalMs = 100;
/** Kam die Prüfung selbst so viel zu spät, stand die Seite. Dann warten noch ungelesene Werte. */
const pageStoodStillMs = 400;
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
  private readonly socketFactory: SocketFactory;
  private readonly reconnectDelayMs: number;
  private readonly idFactory: () => string;
  private readonly pending = new Map<string, Waiting<CommandResponse>>();
  private readonly pendingAccess = new Map<string, Waiting<AccessResponse>>();
  private age = new StatusAge();
  private readonly stops: StopCourier;
  private socket: WebSocketLike | null = null;
  private reconnectTimer: ReturnType<typeof setTimeout> | null = null;
  private checkTimer: ReturnType<typeof setInterval> | null = null;
  /** Seit wann es Werte geben sollte. */
  private startedAt = 0;
  private checkedAt = 0;
  private skippedCheck = false;
  /** Wann zuletzt etwas ankam oder ein Versuch begann. */
  private heardAt = 0;
  private seenAt: number | null = null;
  /** Wann diese Verbindung ihren ersten Status verlangt hat. */
  private askedAt = 0;
  private fallbackId = 0;
  private accessTokenValue: string | null = null;

  public constructor(options: MachineWebSocketClientOptions) {
    this.store = options.store;
    this.url = options.url;
    this.socketFactory = options.socketFactory ?? browserSocketFactory;
    this.reconnectDelayMs = options.reconnectDelayMs ?? 250;
    this.idFactory = options.idFactory ?? (() => this.nextFallbackId());
    this.stops = new StopCourier({
      createId: this.idFactory,
      deliver: (action, id, resent) => this.transmit(action, {}, id, resent),
      now: () => ({ steady: now(), wall: Date.now() }),
      onNotice: (notice) => this.store.showStopNotice(notice),
    });
  }

  public connect(): void {
    if (this.checkTimer !== null) {
      return;
    }
    this.startedAt = this.checkedAt = now();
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

  /** Meldet eine bewusst gewählte LAN-Rolle an, bevor Statusdaten eintreffen. */
  public authenticate(role: AccessRole, pin: string): Promise<AccessResponse> {
    const id = this.idFactory();
    this.heardAt = this.askedAt = now();
    return this.exchange(this.pendingAccess, id, {
      v: 1,
      type: 'access.authenticate',
      id,
      role,
      pin,
    });
  }

  /** SAFETY: Whatever the state of connection and values, a stop is never simply refused here. */
  private stop(action: StopAction): Promise<CommandResponse> {
    return this.stops.request(action);
  }

  private async transmit(
    action: CommandAction,
    params: CommandParams,
    id = this.idFactory(),
    resent = false,
  ): Promise<CommandResponse> {
    const request: CommandRequest = { v: 1, type: 'command', id, action, params };
    if (this.seenAt !== null) {
      request.seen_at = this.seenAt;
    }
    if (resent) {
      request.resent = true;
    }
    const askedAt = now();
    const response = await this.exchange(this.pending, id, request);
    this.age.answered(now() - askedAt);
    return response;
  }

  private exchange<Response>(
    waiting: Map<string, Waiting<Response>>,
    id: string,
    request: object,
  ): Promise<Response> {
    const { socket } = this;
    if (socket?.readyState !== socketOpen) {
      return Promise.reject(new ConnectionLostError());
    }
    return new Promise<Response>((resolve, reject) => {
      waiting.set(id, { resolve, reject });
      try {
        socket.send(JSON.stringify(request));
      } catch {
        waiting.delete(id);
        reject(new ConnectionLostError());
      }
    });
  }

  private openSocket(): void {
    const socket = this.socketFactory(this.url);
    this.socket = socket;
    this.heardAt = this.askedAt = now();
    socket.onopen = () => {
      if (this.socket === socket) this.heardAt = now();
    };
    socket.onmessage = (event) => {
      if (this.socket === socket) this.handleMessage(event.data);
    };
    socket.onerror = () => this.giveUp(socket);
    socket.onclose = () => this.giveUp(socket);
  }

  private handleMessage(raw: unknown): void {
    this.heardAt = now();
    const message = typeof raw === 'string' ? parseServerMessage(raw) : null;
    if (message === null) {
      this.giveUp(this.socket);
      return;
    }
    if (message.type === 'status') {
      const connects = this.store.getSnapshot().connection !== 'online';
      if (this.store.receiveStatus(message) === 'reconnect') {
        this.giveUp(this.socket);
        return;
      }
      if (message.full) {
        this.age.begin(message.sent_at, this.heardAt, this.heardAt - this.askedAt);
      } else {
        this.age.receive(message.sent_at, this.heardAt);
      }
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
      this.age = new StatusAge();
      this.store.markLoginRequired();
      return;
    }
    if (message.type === 'access.response') {
      if (message.status === 'accepted' && message.access_token !== undefined) {
        this.accessTokenValue = message.access_token;
      }
      settle(this.pendingAccess, message.id, message);
      return;
    }
    if (message.status === 'rejected' && this.pending.has(message.id)) {
      this.store.recordCommandRejection(message);
    }
    settle(this.pending, message.id, message);
  }

  /** Sieh nach, ob noch etwas kommt, wie alt die Werte sind und ob ein Stopp aussteht. */
  private check(): void {
    const lateMs = now() - this.checkedAt - checkIntervalMs;
    this.checkedAt = now();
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

  private nextFallbackId(): string {
    this.fallbackId += 1;
    return globalThis.crypto?.randomUUID?.() ?? `ui-command-${this.fallbackId}`;
  }
}

/** Uhr dieses Geräts in ms. Sie springt nicht, wenn jemand die Zeit stellt. */
function now(): number {
  return performance.now();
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

export function serviceWebSocketUrl(): string {
  const configuredUrl = import.meta.env.VITE_SERVICE_WS_URL;
  if (typeof configuredUrl === 'string' && configuredUrl.length > 0) {
    return configuredUrl;
  }
  const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
  return `${protocol}//${window.location.host}/ws`;
}
