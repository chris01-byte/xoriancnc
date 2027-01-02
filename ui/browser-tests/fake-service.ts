import { createHash } from 'node:crypto';

import type { Page, Route, WebSocketRoute } from '@playwright/test';

import type { AccessMethod, CommandAction, StatusFields, StatusPatch } from '../src/api/protocol';
import {
  acceptedResponse,
  apiEvent,
  baseStatus,
  fullStatus,
  preview,
  programCheck,
  serviceTime,
  statusDelta,
  toolTable,
} from '../tests/status-fixtures';

/** Ein Kommando, wie die Oberfläche es geschickt hat. */
export interface SentCommand {
  action: CommandAction;
  params: Record<string, unknown>;
}

type Answer = (command: SentCommand & { id: string }) => object | null;

/** So oft schickt der echte Service seinen Status. */
const statusEveryMs = 100;
/** Die Fassung eines Textes, so wie der echte Service sie nennt. */
export const versionOf = (text: string) => `"${createHash('sha256').update(text).digest('hex')}"`;

const program = ['G21 G90 G17', 'T1 M6', 'S12000 M3', 'G0 X12 Y12', 'G1 X148 F1800', 'M2'];

/**
 * Spielt den Service nach, soweit die Oberfläche ihn braucht. Was die Maschine tut, legt der Test
 * fest. Ob der echte Service sich so verhält, prüfen `machine.spec.ts` und seine eigenen Tests.
 */
export class FakeService {
  /** Alles, was die Oberfläche verlangt hat, außer Fragen ohne Wirkung. */
  public readonly sent: SentCommand[] = [];
  /** Eigene Antworten je Kommando. `null` heißt: Der Service bleibt stumm. */
  public readonly answers: Partial<Record<CommandAction, Answer>> = {
    'tool.table.get': ({ id }) => ({ ...acceptedResponse(id), data: toolTable }),
    'program.check': ({ id, params: { mode } }) => ({
      ...acceptedResponse(id),
      data: { ...programCheck, mode },
    }),
  };
  /** Der Text jedes gespeicherten Programms. */
  public readonly programs: Record<string, string> = { 'halterung.ngc': program.join('\n') };
  /** Was er zu einem Entwurf sagt, den jemand prüft. */
  public draftPreview: object = preview;
  public loadedProgram = program.join('\n');
  public log: object[] = [
    {
      time: '2026-12-25T11:59:00Z',
      kind: 'state',
      severity: 'info',
      text: 'Maschine: aus → ein',
      data: {},
    },
  ];
  public preview: object = preview;
  /** Was er zur Anmeldung verlangt. Ohne das ist jeder schon angemeldet. */
  public login: { method: AccessMethod; secret: string } | null = null;

  /** Die jüngste Verbindung, auch vor der Anmeldung. */
  private connection: WebSocketRoute | null = null;
  /** Die Verbindung, die Status bekommt. */
  private socket: WebSocketRoute | null = null;
  private seq = 0;
  private events = 0;
  private isReachable = true;
  private timer: NodeJS.Timeout | null = null;

  private constructor(private status: StatusFields) {}

  /** Lege ihn unter die Seite und öffne sie. */
  public static async open(
    page: Page,
    status: StatusFields = baseStatus,
    login: FakeService['login'] = null,
    address = '/',
  ): Promise<FakeService> {
    const service = new FakeService(structuredClone(status));
    service.login = login;
    await service.attach(page);
    await page.goto(address);
    return service;
  }

  /** Ändere, was die Maschine tut. */
  public show(change: StatusPatch): void {
    this.status = { ...this.status, ...change };
    this.push(change);
  }

  /** Gib der Seite diese Werkzeugtabelle. Hat sie schon eine andere gelesen, liest sie neu. */
  public useTable(data: object): void {
    this.answers['tool.table.get'] = ({ id }) => ({ ...acceptedResponse(id), data });
    this.show({ tool_table_checksum: 'f'.repeat(64) });
  }

  /** Sage, dass sich dieses Feld nicht mehr lesen lässt. */
  public hide(field: keyof StatusFields): void {
    this.push({ invalid: [field] });
  }

  /** Schicke eine Meldung. */
  public report(message: string, severity: 'info' | 'warning' | 'error' = 'info'): void {
    this.events += 1;
    const event = apiEvent(this.events, { message, severity, timestamp: new Date().toISOString() });
    this.socket?.send(JSON.stringify(event));
  }

  /** Trenne die Verbindung und nimm keine neue an. */
  public async disconnect(): Promise<void> {
    this.isReachable = false;
    await this.connection?.close();
  }

  /** Nimm wieder Verbindungen an. */
  public reconnect(): void {
    this.isReachable = true;
  }

  /** Nenne die Kommandos seit dem letzten Aufruf. */
  public takeSent(): SentCommand[] {
    return this.sent.splice(0);
  }

  private async attach(page: Page): Promise<void> {
    await page.routeWebSocket(/\/ws$/, (socket) => {
      if (!this.isReachable) {
        void socket.close();
        return;
      }
      this.connection = socket;
      socket.onMessage((text) => this.receive(socket, JSON.parse(String(text))));
      if (this.login === null) this.serve(socket);
      else {
        const { method } = this.login;
        socket.send(JSON.stringify({ v: 1, type: 'access.required', method }));
      }
    });
    await page.route('**/api/v1/**', async (route) => {
      const { pathname } = new URL(route.request().url());
      const name = decodeURIComponent(pathname.split('/').at(-1) ?? '');
      if (pathname.endsWith('/loaded-program/preview')) {
        await route.fulfill({ json: this.preview });
      } else if (pathname.endsWith('/loaded-program')) {
        await route.fulfill({ body: this.loadedProgram, contentType: 'text/plain' });
      } else if (pathname.endsWith('/programs')) {
        const programs = Object.entries(this.programs).map(([file, text]) => ({
          name: file,
          size_bytes: text.length,
          modified_at: '2026-12-25T12:00:00Z',
        }));
        await route.fulfill({ json: { v: 1, programs } });
      } else if (pathname.includes('/programs/')) {
        if (name === 'preview') await route.fulfill({ json: this.draftPreview });
        else await this.keepProgram(route, name);
      } else if (pathname.endsWith('/log')) {
        await route.fulfill({
          json: { v: 1, months: ['2026-12'], month: '2026-12', entries: this.log },
        });
      } else if (pathname.endsWith('/profiles')) {
        await route.fulfill({ json: { v: 1, profiles: [] } });
      } else {
        await route.fulfill({ status: 404, json: { reason: 'not_found', message: 'Fehlt.' } });
      }
    });
    this.timer = setInterval(() => this.push({}), statusEveryMs);
    page.once('close', () => {
      if (this.timer !== null) clearInterval(this.timer);
    });
  }

  /** Liest, speichert und löscht wie der echte: nur, was der Absender gesehen hat (ADR-0044). */
  private async keepProgram(route: Route, name: string): Promise<void> {
    const request = route.request();
    const method = request.method();
    const seen = request.headers()['if-match'];
    const present = this.programs[name];
    const text = request.postData() ?? '';
    const etag = (stored: string | undefined) =>
      stored === undefined ? {} : { headers: { etag: versionOf(stored) } };
    const isSeen = seen === (present === undefined ? undefined : versionOf(present));
    const changes =
      method === 'PUT' ? present !== text : method === 'DELETE' && present !== undefined;
    if (changes && !isSeen) {
      const message = 'Dort steht inzwischen etwas anderes.';
      const json = { error: 'text_outdated', reason: 'text_outdated', message };
      await route.fulfill({ status: seen === undefined ? 428 : 412, json, ...etag(present) });
    } else if (method === 'PUT') {
      this.programs[name] = text;
      const saved = { name, size_bytes: text.length, modified_at: '2026-12-25T12:00:00Z' };
      await route.fulfill({ status: 201, json: { v: 1, program: saved }, ...etag(text) });
    } else if (present === undefined) {
      await route.fulfill({ status: 404, json: { reason: 'not_found', message: 'Fehlt.' } });
    } else if (method === 'DELETE') {
      delete this.programs[name];
      await route.fulfill({ status: 204 });
    } else {
      await route.fulfill({ body: present, contentType: 'text/plain', ...etag(present) });
    }
  }

  private serve(socket: WebSocketRoute): void {
    this.socket = socket;
    this.seq = 0;
    socket.send(JSON.stringify(fullStatus(this.status)));
  }

  private push(change: StatusPatch & { invalid?: string[] }): void {
    if (this.socket === null || !this.isReachable) return;
    this.seq += 1;
    this.socket.send(JSON.stringify(statusDelta(this.seq, change)));
  }

  private receive(socket: WebSocketRoute, request: { type: string; id: string } & SentCommand) {
    const { action, id, params, type } = request;
    if (type === 'clock.request') {
      socket.send(JSON.stringify({ v: 1, type: 'clock.response', id, now: serviceTime() }));
      return;
    }
    if (type === 'access.authenticate') {
      const answer = { v: 1, type: 'access.response', id };
      const { role } = this.status.access;
      if ((request as { secret?: string }).secret !== this.login?.secret) {
        const refused = { ...answer, status: 'rejected', reason: 'invalid_secret' };
        socket.send(JSON.stringify(refused));
        return;
      }
      const access_token = 'x'.repeat(43);
      const release = '0.15.0';
      socket.send(JSON.stringify({ ...answer, status: 'accepted', role, access_token, release }));
      this.serve(socket);
      return;
    }
    if (type !== 'command') return;
    if (action !== 'tool.table.get') this.sent.push({ action, params });
    const answer = this.answers[action] ?? (({ id: same }) => acceptedResponse(same));
    const response = answer({ action, id, params });
    if (response !== null) socket.send(JSON.stringify(response));
  }
}
