import { de } from '../i18n/de';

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
  paths: PreviewPath[];
}

export interface ProgramApi {
  list(signal?: AbortSignal): Promise<ProgramDescriptor[]>;
  upload(name: string, content: string, signal?: AbortSignal): Promise<ProgramDescriptor>;
  read(name: string, signal?: AbortSignal): Promise<string>;
  remove(name: string, signal?: AbortSignal): Promise<void>;
  preview(
    name: string,
    options?: { dryRun?: boolean; maxDeviationMm?: number; signal?: AbortSignal },
  ): Promise<ProgramPreview>;
}

export class ProgramApiError extends Error {
  public readonly reason: string;
  public readonly line: number | null;
  public readonly status: number;

  public constructor(options: {
    message: string;
    reason: string;
    line?: number | null;
    status: number;
  }) {
    super(options.message);
    this.name = 'ProgramApiError';
    this.reason = options.reason;
    this.line = options.line ?? null;
    this.status = options.status;
  }
}

export interface CreateProgramApiOptions {
  baseUrl?: string;
  fetchFn?: typeof fetch;
  accessToken?: () => string | null;
}

/** Erzeugt einen Client für `/api/v1` auf dem Machine-Service. */
export function createProgramApi(options: CreateProgramApiOptions = {}): ProgramApi {
  const baseUrl = (options.baseUrl ?? serviceHttpBaseUrl()).replace(/\/$/, '');
  const fetchFn = options.fetchFn ?? fetch;
  const accessToken = options.accessToken;
  const programsUrl = `${baseUrl}/api/v1/programs`;

  return {
    async list(signal) {
      const response = await request(fetchFn, programsUrl, withAccess({ signal }, accessToken));
      const document = await jsonDocument(response);
      if (!isProgramList(document)) {
        throw invalidResponse(response.status);
      }
      return document.programs;
    },
    async upload(name, content, signal) {
      const response = await request(
        fetchFn,
        programUrl(programsUrl, name),
        withAccess(
          {
            method: 'PUT',
            headers: { 'content-type': 'text/plain; charset=utf-8' },
            body: content,
            signal,
          },
          accessToken,
        ),
      );
      const document = await jsonDocument(response);
      if (!isProgramUpload(document)) {
        throw invalidResponse(response.status);
      }
      return document.program;
    },
    async read(name, signal) {
      const response = await request(
        fetchFn,
        programUrl(programsUrl, name),
        withAccess({ signal }, accessToken),
      );
      return response.text();
    },
    async remove(name, signal) {
      await request(
        fetchFn,
        programUrl(programsUrl, name),
        withAccess({ method: 'DELETE', signal }, accessToken),
      );
    },
    async preview(name, previewOptions = {}) {
      const url = new URL(`${programUrl(programsUrl, name)}/preview`, window.location.origin);
      if (previewOptions.maxDeviationMm !== undefined) {
        url.searchParams.set('max_deviation_mm', String(previewOptions.maxDeviationMm));
      }
      if (previewOptions.dryRun === true) {
        url.searchParams.set('dry_run', 'true');
      }
      const response = await request(
        fetchFn,
        relativeOrAbsoluteUrl(url, programsUrl),
        withAccess(
          {
            signal: previewOptions.signal,
          },
          accessToken,
        ),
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
  const configuredUrl = import.meta.env.VITE_SERVICE_HTTP_URL;
  if (typeof configuredUrl === 'string' && configuredUrl.length > 0) {
    return configuredUrl;
  }
  return window.location.origin;
}

function programUrl(programsUrl: string, name: string): string {
  return `${programsUrl}/${encodeURIComponent(name)}`;
}

function relativeOrAbsoluteUrl(url: URL, programsUrl: string): string {
  return programsUrl.startsWith('/') ? `${url.pathname}${url.search}` : url.toString();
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
