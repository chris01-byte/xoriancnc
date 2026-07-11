import {
  parseServerMessage,
  type AccessResponse,
  type AccessRole,
  type CommandAction,
  type CommandParams,
  type CommandRequest,
  type CommandResponse,
} from '../api/protocol';
import { type MachineStore, type StatusHandling } from './machine-store';

const socketOpen = 1;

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

/**
 * Besitzt den WebSocket-Lebenszyklus und korreliert Kommandos ausschließlich
 * über deren API-id. Nie werden Kommandos nach einem Reconnect wiederholt.
 */
export class MachineWebSocketClient {
  private readonly store: MachineStore;
  private readonly url: string;
  private readonly socketFactory: SocketFactory;
  private readonly reconnectDelayMs: number;
  private readonly idFactory: () => string;
  private readonly pending = new Map<
    string,
    { resolve: (response: CommandResponse) => void; reject: (error: ConnectionLostError) => void }
  >();
  private readonly pendingAccess = new Map<
    string,
    { resolve: (response: AccessResponse) => void; reject: (error: ConnectionLostError) => void }
  >();
  private socket: WebSocketLike | null = null;
  private reconnectTimer: ReturnType<typeof setTimeout> | null = null;
  private shouldReconnect = false;
  private fallbackId = 0;
  private accessTokenValue: string | null = null;

  public constructor(options: MachineWebSocketClientOptions) {
    this.store = options.store;
    this.url = options.url;
    this.socketFactory = options.socketFactory ?? browserSocketFactory;
    this.reconnectDelayMs = options.reconnectDelayMs ?? 250;
    this.idFactory = options.idFactory ?? (() => this.nextFallbackId());
  }

  public connect(): void {
    this.shouldReconnect = true;
    if (this.socket !== null || this.reconnectTimer !== null) {
      return;
    }
    this.openSocket(false);
  }

  public close(): void {
    this.shouldReconnect = false;
    this.clearReconnectTimer();
    this.rejectPending();
    this.accessTokenValue = null;
    if (this.socket === null) {
      this.store.markSocketClosed();
      return;
    }
    this.socket.close();
  }

  public sendCommand(action: CommandAction, params: CommandParams): Promise<CommandResponse> {
    if (
      this.socket?.readyState !== socketOpen ||
      this.store.getSnapshot().connection !== 'online'
    ) {
      return Promise.reject(new ConnectionLostError());
    }
    const request: CommandRequest = {
      v: 1,
      type: 'command',
      id: this.idFactory(),
      action,
      params,
    };
    return new Promise<CommandResponse>((resolve, reject) => {
      this.pending.set(request.id, { resolve, reject });
      try {
        this.socket?.send(JSON.stringify(request));
      } catch {
        this.pending.delete(request.id);
        reject(new ConnectionLostError());
      }
    });
  }

  public get accessToken(): string | null {
    return this.accessTokenValue;
  }

  /** Meldet eine bewusst gewählte LAN-Rolle an, bevor Statusdaten eintreffen. */
  public authenticate(role: AccessRole, pin: string): Promise<AccessResponse> {
    if (this.socket?.readyState !== socketOpen) {
      return Promise.reject(new ConnectionLostError());
    }
    const request = {
      v: 1 as const,
      type: 'access.authenticate' as const,
      id: this.idFactory(),
      role,
      pin,
    };
    return new Promise<AccessResponse>((resolve, reject) => {
      this.pendingAccess.set(request.id, { resolve, reject });
      try {
        this.socket?.send(JSON.stringify(request));
      } catch {
        this.pendingAccess.delete(request.id);
        reject(new ConnectionLostError());
      }
    });
  }

  private openSocket(reconnecting: boolean): void {
    this.store.markConnecting(reconnecting);
    const socket = this.socketFactory(this.url);
    this.socket = socket;
    socket.onopen = () => {
      if (this.socket !== socket) return;
      this.store.markSocketOpen();
    };
    socket.onmessage = (event) => this.handleMessage(socket, event.data);
    socket.onerror = () => socket.close();
    socket.onclose = () => this.handleClose(socket);
  }

  private handleMessage(socket: WebSocketLike, raw: unknown): void {
    if (this.socket !== socket || typeof raw !== 'string') {
      this.forceReconnect();
      return;
    }
    const message = parseServerMessage(raw);
    if (message === null) {
      this.forceReconnect();
      return;
    }
    if (message.type === 'status') {
      const handling: StatusHandling = this.store.receiveStatus(message);
      if (handling === 'reconnect') {
        this.forceReconnect();
      }
      return;
    }
    if (message.type === 'event') {
      this.store.recordEvent(message);
      return;
    }
    if (message.type === 'access.response') {
      const pending = this.pendingAccess.get(message.id);
      if (pending === undefined) return;
      this.pendingAccess.delete(message.id);
      if (message.status === 'accepted' && message.access_token !== undefined) {
        this.accessTokenValue = message.access_token;
      }
      pending.resolve(message);
      return;
    }
    const pending = this.pending.get(message.id);
    if (pending === undefined) {
      return;
    }
    this.pending.delete(message.id);
    if (message.status === 'rejected') {
      this.store.recordCommandRejection(message);
    }
    pending.resolve(message);
  }

  private forceReconnect(): void {
    if (this.socket === null) {
      this.scheduleReconnect();
      return;
    }
    this.socket.close();
  }

  private handleClose(socket: WebSocketLike): void {
    if (this.socket !== socket) {
      return;
    }
    this.socket = null;
    this.rejectPending();
    this.accessTokenValue = null;
    this.store.markSocketClosed();
    if (this.shouldReconnect) {
      this.scheduleReconnect();
    }
  }

  private scheduleReconnect(): void {
    if (!this.shouldReconnect || this.reconnectTimer !== null) {
      return;
    }
    this.reconnectTimer = setTimeout(() => {
      this.reconnectTimer = null;
      this.openSocket(true);
    }, this.reconnectDelayMs);
  }

  private clearReconnectTimer(): void {
    if (this.reconnectTimer !== null) {
      clearTimeout(this.reconnectTimer);
      this.reconnectTimer = null;
    }
  }

  private rejectPending(): void {
    for (const pending of this.pending.values()) {
      pending.reject(new ConnectionLostError());
    }
    this.pending.clear();
    for (const pending of this.pendingAccess.values()) {
      pending.reject(new ConnectionLostError());
    }
    this.pendingAccess.clear();
  }

  private nextFallbackId(): string {
    this.fallbackId += 1;
    return globalThis.crypto?.randomUUID?.() ?? `ui-command-${this.fallbackId}`;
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
