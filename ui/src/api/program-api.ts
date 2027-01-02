import { de } from '../i18n/de';
import { answered as waitFor } from './answered';
import { wcsValues, type Wcs } from './protocol';
import { onlyThisVersion, versionOf, type StoredText } from './stored-text';

/**
 * HTTP-Client für die Programmablage und die serverseitig berechnete
 * Vorschau. Er behandelt ausschließlich Dokumente aus docs/api/ und wertet
 * keinen G-Code aus.
 */

export interface ProgramDescriptor {
  name: string;
  size_bytes: number;
  modified_at: string;
}

export interface PreviewPath {
  motion: 'rapid' | 'feed';
  line: number;
  tool: number;
  points: number[];
}

export interface ProgramPreview {
  v: 1;
  program: string;
  units: 'mm';
  generated_at: string;
  max_deviation_mm: number;
  bounds: {
    min: [number, number, number];
    max: [number, number, number];
  };
  stats: {
    length_feed_mm: number;
    length_rapid_mm: number;
    estimated_seconds?: number | null;
    path_count: number;
  };
  tools: Array<{ tool: number; first_line: number }>;
  first_cut: FirstCut | null;
  paths: PreviewPath[];
}

/** Hier schneidet ein Programm zum ersten Mal, so wie die Stelle in ihm steht. */
export interface FirstCut {
  line: number;
  wcs: Wcs;
  x_mm: number;
  y_mm: number;
}

export interface ProgramApi {
  list(signal?: AbortSignal): Promise<ProgramDescriptor[]>;
  /**
   * Speichert einen Text und nennt seine neue Fassung. `seen` ist die, die er ersetzen soll. Mit
   * `null` legt er nur an.
   */
  save(name: string, content: string, seen: string | null): Promise<string | null>;
  read(name: string, signal?: AbortSignal): Promise<StoredText>;
  /** Löscht genau die Fassung `seen`, mit `null` das, was auch immer dort steht. */
  remove(name: string, seen: string | null): Promise<void>;
  /**
   * Lässt einen Entwurf vom Interpreter lesen, ohne ihn zu speichern, und nennt seinen ersten
   * Schnitt. Fehler nennen die Zeile.
   */
  checkDraft(name: string, content: string): Promise<FirstCut | null>;
  /** Text der Laufkopie, auch wenn das Original inzwischen anders aussieht oder fehlt. */
  readLoaded(signal?: AbortSignal): Promise<string>;
  loadedPreview(signal?: AbortSignal): Promise<ProgramPreview>;
}

export class ProgramApiError extends Error {
  public readonly reason: string;
  public readonly line: number | null;
  public readonly status: number;
  /** Die Fassung, die jetzt dort steht, falls der Service sie nennt. */
  public readonly version: string | null;

  public constructor(options: {
    message: string;
    reason: string;
    line?: number | null;
    status: number;
    version?: string | null;
  }) {
    super(options.message);
    this.name = 'ProgramApiError';
    this.reason = options.reason;
    this.line = options.line ?? null;
    this.status = options.status;
    this.version = options.version ?? null;
  }
}

export interface CreateProgramApiOptions {
  baseUrl?: string;
  fetchFn?: typeof fetch;
  accessToken?: () => string | null;
}

const plainText = { 'content-type': 'text/plain; charset=utf-8' };

/** Erzeugt einen Client für `/api/v1` auf dem Machine-Service. */
export function createProgramApi(options: CreateProgramApiOptions = {}): ProgramApi {
  const baseUrl = (options.baseUrl ?? serviceHttpBaseUrl()).replace(/\/$/, '');
  const fetchFn = options.fetchFn ?? fetch;
  const accessToken = options.accessToken;
  const programsUrl = `${baseUrl}/api/v1/programs`;
  const loadedUrl = `${baseUrl}/api/v1/loaded-program`;

  return {
    list: (given) =>
      answered(async (signal) => {
        const response = await request(fetchFn, programsUrl, withAccess({ signal }, accessToken));
        const document = await jsonDocument(response);
        if (!isProgramList(document)) {
          throw invalidResponse(response.status);
        }
        return document.programs;
      }, given),
    save: (name, content, seen) =>
      answered(async (signal) => {
        const headers = { ...plainText, ...onlyThisVersion(seen) };
        const response = await request(
          fetchFn,
          programUrl(programsUrl, name),
          withAccess({ method: 'PUT', headers, body: content, signal }, accessToken),
        );
        const document = await jsonDocument(response);
        if (!isProgramUpload(document)) {
          throw invalidResponse(response.status);
        }
        return versionOf(response);
      }),
    read: (name, given) =>
      answered(async (signal) => {
        const response = await request(
          fetchFn,
          programUrl(programsUrl, name),
          withAccess({ signal }, accessToken),
        );
        return { text: await response.text(), version: versionOf(response) };
      }, given),
    remove: (name, seen) =>
      answered(async (signal) => {
        await request(
          fetchFn,
          programUrl(programsUrl, name),
          withAccess({ method: 'DELETE', headers: onlyThisVersion(seen), signal }, accessToken),
        );
      }),
    // Wie lange der Interpreter für ein großes Programm braucht, weiß vorher niemand.
    async checkDraft(name, content) {
      const response = await request(
        fetchFn,
        // Die Bahn selbst braucht der Editor nicht, und sie kann sehr groß sein.
        `${programUrl(programsUrl, name)}/preview?paths=false`,
        withAccess({ method: 'POST', headers: plainText, body: content }, accessToken),
      );
      const document = await jsonDocument(response);
      if (!isProgramPreview(document)) {
        throw invalidResponse(response.status);
      }
      return document.first_cut;
    },
    readLoaded: (given) =>
      answered(async (signal) => {
        const response = await request(fetchFn, loadedUrl, withAccess({ signal }, accessToken));
        return response.text();
      }, given),
    async loadedPreview(signal) {
      const response = await request(
        fetchFn,
        `${loadedUrl}/preview`,
        withAccess({ signal }, accessToken),
      );
      const document = await jsonDocument(response);
      if (!isProgramPreview(document)) {
        throw invalidResponse(response.status);
      }
      return document;
    },
  };
}

/** Ermittelt die Basisadresse, ohne die Serviceadresse in Komponenten zu verteilen. */
export function serviceHttpBaseUrl(): string {
  return window.location.origin;
}

function programUrl(programsUrl: string, name: string): string {
  return `${programsUrl}/${encodeURIComponent(name)}`;
}

function withAccess(
  init: RequestInit,
  accessToken: (() => string | null) | undefined,
): RequestInit {
  const token = accessToken?.();
  return token === null || token === undefined
    ? init
    : { ...init, headers: { ...init.headers, 'X-Xorian-Access': token } };
}

/** Wartet nicht ewig auf die Antwort. Sonst bliebe etwa „Speichern“ grau, und niemand erführe, warum. */
function answered<Answer>(
  ask: (signal: AbortSignal) => Promise<Answer>,
  given?: AbortSignal,
): Promise<Answer> {
  const [message, reason] = [de.localErrors.unanswered, 'internal_error'];
  return waitFor(ask, () => new ProgramApiError({ message, reason, status: 0 }), given);
}

async function request(fetchFn: typeof fetch, url: string, init: RequestInit): Promise<Response> {
  let response: Response;
  try {
    response = await fetchFn(url, init);
  } catch (error) {
    if (error instanceof DOMException && error.name === 'AbortError') {
      throw error;
    }
    throw new ProgramApiError({
      message: de.localErrors.connectionLost,
      reason: 'internal_error',
      status: 0,
    });
  }
  if (response.ok) {
    return response;
  }
  throw await responseError(response);
}

async function responseError(response: Response): Promise<ProgramApiError> {
  try {
    const document: unknown = await response.json();
    if (isHttpError(document)) {
      return new ProgramApiError({
        message: document.message,
        reason: document.reason,
        line: document.line,
        status: response.status,
        version: versionOf(response),
      });
    }
  } catch {
    // Der vertragliche Fehlerkörper ist nicht lesbar; die Statuszeile bleibt nutzbar.
  }
  return invalidResponse(response.status);
}

function invalidResponse(status: number): ProgramApiError {
  return new ProgramApiError({
    message: de.localErrors.invalidServiceResponse,
    reason: 'internal_error',
    status,
  });
}

async function jsonDocument(response: Response): Promise<unknown> {
  try {
    return (await response.json()) as unknown;
  } catch {
    throw invalidResponse(response.status);
  }
}

function isProgramList(value: unknown): value is { v: 1; programs: ProgramDescriptor[] } {
  return (
    isRecord(value) &&
    value.v === 1 &&
    Array.isArray(value.programs) &&
    value.programs.every(isDescriptor)
  );
}

function isProgramUpload(value: unknown): value is { v: 1; program: ProgramDescriptor } {
  return isRecord(value) && value.v === 1 && isDescriptor(value.program);
}

function isProgramPreview(value: unknown): value is ProgramPreview {
  if (
    !isRecord(value) ||
    value.v !== 1 ||
    typeof value.program !== 'string' ||
    value.units !== 'mm' ||
    typeof value.generated_at !== 'string' ||
    !isFiniteNumber(value.max_deviation_mm) ||
    !isBounds(value.bounds) ||
    !isPreviewStats(value.stats) ||
    !Array.isArray(value.tools) ||
    !value.tools.every(isPreviewTool) ||
    !(value.first_cut === null || isFirstCut(value.first_cut)) ||
    !Array.isArray(value.paths) ||
    !value.paths.every(isPreviewPath)
  ) {
    return false;
  }
  return true;
}

function isDescriptor(value: unknown): value is ProgramDescriptor {
  return (
    isRecord(value) &&
    typeof value.name === 'string' &&
    Number.isInteger(value.size_bytes) &&
    (value.size_bytes as number) >= 0 &&
    typeof value.modified_at === 'string'
  );
}

function isBounds(value: unknown): value is ProgramPreview['bounds'] {
  return isRecord(value) && isVec3(value.min) && isVec3(value.max);
}

function isPreviewStats(value: unknown): value is ProgramPreview['stats'] {
  return (
    isRecord(value) &&
    isFiniteNumber(value.length_feed_mm) &&
    isFiniteNumber(value.length_rapid_mm) &&
    Number.isInteger(value.path_count) &&
    (value.estimated_seconds === undefined ||
      value.estimated_seconds === null ||
      isFiniteNumber(value.estimated_seconds))
  );
}

function isFirstCut(value: unknown): value is FirstCut {
  return (
    isRecord(value) &&
    Number.isInteger(value.line) &&
    (value.line as number) >= 1 &&
    wcsValues.includes(value.wcs as Wcs) &&
    isFiniteNumber(value.x_mm) &&
    isFiniteNumber(value.y_mm)
  );
}

function isPreviewTool(value: unknown): value is { tool: number; first_line: number } {
  return (
    isRecord(value) &&
    Number.isInteger(value.tool) &&
    (value.tool as number) >= 0 &&
    Number.isInteger(value.first_line) &&
    (value.first_line as number) >= 1
  );
}

function isPreviewPath(value: unknown): value is PreviewPath {
  return (
    isRecord(value) &&
    (value.motion === 'rapid' || value.motion === 'feed') &&
    Number.isInteger(value.line) &&
    (value.line as number) >= 1 &&
    Number.isInteger(value.tool) &&
    (value.tool as number) >= 0 &&
    Array.isArray(value.points) &&
    value.points.length >= 6 &&
    value.points.length % 3 === 0 &&
    value.points.every(isFiniteNumber)
  );
}

function isHttpError(value: unknown): value is { reason: string; message: string; line?: number } {
  return (
    isRecord(value) &&
    typeof value.reason === 'string' &&
    typeof value.message === 'string' &&
    (value.line === undefined || (Number.isInteger(value.line) && (value.line as number) >= 1))
  );
}

function isVec3(value: unknown): value is [number, number, number] {
  return Array.isArray(value) && value.length === 3 && value.every(isFiniteNumber);
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function isFiniteNumber(value: unknown): value is number {
  return typeof value === 'number' && Number.isFinite(value);
}
