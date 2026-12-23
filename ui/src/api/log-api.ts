import { de } from '../i18n/de';
import { serviceHttpBaseUrl } from './program-api';

/** HTTP-Client für den Vertrag `log.schema.json`. */
export interface LogEntry {
  time: string;
  kind: string;
  severity: 'info' | 'warning' | 'error';
  text: string;
  data: Record<string, unknown>;
}

export interface LogDocument {
  months: string[];
  month: string;
  entries: LogEntry[];
}

export interface LogApi {
  read(month?: string, signal?: AbortSignal): Promise<LogDocument>;
  download(month: string): Promise<Blob>;
}

export interface CreateLogApiOptions {
  baseUrl?: string;
  fetchFn?: typeof fetch;
  accessToken?: () => string | null;
}

/** Erzeugt den Client. Fehler tragen einen deutschen Text, den die Ansicht direkt zeigt. */
export function createLogApi(options: CreateLogApiOptions = {}): LogApi {
  const url = `${(options.baseUrl ?? serviceHttpBaseUrl()).replace(/\/$/, '')}/api/v1/log`;
  const fetchFn = options.fetchFn ?? fetch;

  const get = async (address: string, signal?: AbortSignal): Promise<Response> => {
    const token = options.accessToken?.();
    let response: Response;
    try {
      response = await fetchFn(address, {
        signal,
        headers: token ? { 'X-Xorian-Access': token } : undefined,
      });
    } catch (cause) {
      if (signal?.aborted) throw cause;
      throw new Error(de.localErrors.connectionLost, { cause });
    }
    if (!response.ok) {
      throw new Error((await errorMessage(response)) ?? de.localErrors.invalidServiceResponse);
    }
    return response;
  };

  return {
    async read(month, signal) {
      const query = month === undefined ? '' : `?month=${encodeURIComponent(month)}`;
      const document: unknown = await (await get(`${url}${query}`, signal)).json();
      if (!isLogDocument(document)) {
        throw new Error(de.localErrors.invalidServiceResponse);
      }
      return document;
    },
    async download(month) {
      return (await get(`${url}/${encodeURIComponent(month)}`)).blob();
    },
  };
}

async function errorMessage(response: Response): Promise<string | null> {
  try {
    const document: unknown = await response.json();
    return isRecord(document) && typeof document.message === 'string' ? document.message : null;
  } catch {
    return null;
  }
}

function isLogDocument(value: unknown): value is LogDocument {
  return (
    isRecord(value) &&
    value.v === 1 &&
    typeof value.month === 'string' &&
    Array.isArray(value.months) &&
    value.months.every((month) => typeof month === 'string') &&
    Array.isArray(value.entries) &&
    value.entries.every(isLogEntry)
  );
}

function isLogEntry(value: unknown): value is LogEntry {
  return (
    isRecord(value) &&
    typeof value.time === 'string' &&
    typeof value.kind === 'string' &&
    typeof value.text === 'string' &&
    isRecord(value.data) &&
    (value.severity === 'info' || value.severity === 'warning' || value.severity === 'error')
  );
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null;
}
