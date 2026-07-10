import type { SocketFactory, WebSocketLike } from '../src/state/websocket-client';

const connecting = 0;
const open = 1;
const closed = 3;

/** Deterministischer Browser-WebSocket-Ersatz für Status- und Kommando-Tests. */
export class FakeWebSocket implements WebSocketLike {
  public readyState = connecting;
  public onopen: (() => void) | null = null;
  public onmessage: ((event: { data: unknown }) => void) | null = null;
  public onclose: (() => void) | null = null;
  public onerror: (() => void) | null = null;
  public readonly sent: string[] = [];

  public send(data: string): void {
    if (this.readyState !== open) {
      throw new Error('Socket is not open.');
    }
    this.sent.push(data);
  }

  public close(): void {
    if (this.readyState === closed) {
      return;
    }
    this.readyState = closed;
    this.onclose?.();
  }

  public open(): void {
    this.readyState = open;
    this.onopen?.();
  }

  public receive(document: unknown): void {
    this.onmessage?.({ data: JSON.stringify(document) });
  }

  public receiveRaw(data: unknown): void {
    this.onmessage?.({ data });
  }

  public disconnect(): void {
    this.close();
  }

  public sentDocuments(): unknown[] {
    return this.sent.map((message) => JSON.parse(message));
  }
}

export interface FakeSocketFactory {
  factory: SocketFactory;
  sockets: FakeWebSocket[];
}

export function createFakeSocketFactory(): FakeSocketFactory {
  const sockets: FakeWebSocket[] = [];
  return {
    sockets,
    factory: () => {
      const socket = new FakeWebSocket();
      sockets.push(socket);
      return socket;
    },
  };
}
