import { de } from '../i18n/de';
import { serviceHttpBaseUrl } from './program-api';

/** HTTP-Client für `backup.schema.json` und `stick.schema.json` (ADR-0033). */
export type BackupArea = 'profiles' | 'zero_points' | 'tools' | 'programs';

/** Was sich in einem Bereich ändert. Danach steht dort genau das aus der Sicherung. */
export interface BackupChange {
  area: BackupArea;
  new: string[];
  changed: string[];
  gone: string[];
}

/** Eine geprüfte Sicherung. Geändert ist noch nichts. */
export interface RestorePlan {
  plan_id: string;
  created_at: string;
  release: string;
  machine: string;
  /** Ob sie von der Maschine stammt, die gerade gilt. */
  is_this_machine: boolean;
  active_profile: { before: string | null; after: string | null };
  changes: BackupChange[];
  proofs: 'kept' | 'taken_over' | 'missing';
  has_other_hal_lines: boolean;
}

export interface StickFile {
  path: string;
  size_bytes: number;
  modified_at: string;
}

export interface Stick {
  id: string;
  label: string;
  free_bytes: number;
  is_writable: boolean;
  files: StickFile[];
  /** `false`: Es sind zu viele, der Rest fehlt. */
  is_complete: boolean;
}

export interface StorageApi {
  /** Lädt eine Sicherung von allem, was auf dieser Maschine eingerichtet ist. */
  backup(): Promise<File>;
  /** Prüft eine und sagt, was sich ändern würde. */
  check(file: Blob): Promise<RestorePlan>;
  /** Führt genau diesen Plan aus und nennt die Sicherung mit dem Stand von eben. */
  restore(planId: string): Promise<string>;
  sticks(signal?: AbortSignal): Promise<Stick[]>;
  readFromStick(stick: string, path: string): Promise<File>;
  /** Kommt erst zurück, wenn der Stick heraus darf. */
  writeToStick(stick: string, file: File): Promise<void>;
}

export interface CreateStorageApiOptions {
  baseUrl?: string;
  fetchFn?: typeof fetch;
  accessToken?: () => string | null;
}

/** Erzeugt den Client. Fehler tragen einen deutschen Text, den die Ansicht direkt zeigt. */
export function createStorageApi(options: CreateStorageApiOptions = {}): StorageApi {
  const url = `${(options.baseUrl ?? serviceHttpBaseUrl()).replace(/\/$/, '')}/api/v1`;
  const fetchFn = options.fetchFn ?? fetch;

  const ask = async (path: string, request: RequestInit = {}): Promise<Response> => {
    const token = options.accessToken?.();
    let response: Response;
    try {
      response = await fetchFn(`${url}/${path}`, {
        ...request,
        headers: token ? { 'X-Xorian-Access': token } : undefined,
      });
    } catch (cause) {
      if (request.signal?.aborted) throw cause;
      throw new Error(de.localErrors.connectionLost, { cause });
    }
    if (!response.ok) {
      throw new Error((await errorMessage(response)) ?? de.localErrors.invalidServiceResponse);
    }
    return response;
  };
  const read = async <Value>(
    response: Response,
    isValue: (document: Record<string, unknown>) => Value | null,
  ): Promise<Value> => {
    const document: unknown = await response.json().catch(() => null);
    const value = isRecord(document) && document.v === 1 ? isValue(document) : null;
    if (value === null) throw new Error(de.localErrors.invalidServiceResponse);
    return value;
  };

  return {
    async backup() {
      const response = await ask('backup');
      const disposition = response.headers.get('Content-Disposition') ?? '';
      const name = /filename="([^"/\\]+)"/.exec(disposition)?.[1] ?? 'xoriancnc.tar.gz';
      return new File([await response.blob()], name);
    },
    async check(file) {
      return read(await ask('restore/check', { body: file, method: 'POST' }), (document) =>
        isPlan(document) ? document : null,
      );
    },
    async restore(planId) {
      const body = JSON.stringify({ v: 1, plan_id: planId });
      return read(await ask('restore', { body, method: 'POST' }), ({ kept_as }) =>
        typeof kept_as === 'string' ? kept_as : null,
      );
    },
    async sticks(signal) {
      return read(await ask('sticks', { signal }), ({ sticks }) =>
        Array.isArray(sticks) && sticks.every(isStick) ? sticks : null,
      );
    },
    async readFromStick(stick, path) {
      const response = await ask(placeOnStick(stick, path));
      return new File([await response.blob()], path.split('/').at(-1) ?? path);
    },
    async writeToStick(stick, file) {
      await ask(placeOnStick(stick, file.name), { body: file, method: 'PUT' });
    },
  };
}

function placeOnStick(stick: string, path: string): string {
  return `sticks/${stick}/files/${path.split('/').map(encodeURIComponent).join('/')}`;
}

async function errorMessage(response: Response): Promise<string | null> {
  const document: unknown = await response.json().catch(() => null);
  return isRecord(document) && typeof document.message === 'string' ? document.message : null;
}

const areas: readonly unknown[] = ['profiles', 'zero_points', 'tools', 'programs'];
const proofs: readonly unknown[] = ['kept', 'taken_over', 'missing'];

function isPlan(value: Record<string, unknown>): value is Record<string, unknown> & RestorePlan {
  const { active_profile: active, changes } = value;
  return (
    ['plan_id', 'created_at', 'release', 'machine'].every(
      (key) => typeof value[key] === 'string',
    ) &&
    typeof value.is_this_machine === 'boolean' &&
    typeof value.has_other_hal_lines === 'boolean' &&
    proofs.includes(value.proofs) &&
    isRecord(active) &&
    isNameOrNothing(active.before) &&
    isNameOrNothing(active.after) &&
    Array.isArray(changes) &&
    changes.every(
      (change) =>
        isRecord(change) &&
        areas.includes(change.area) &&
        [change.new, change.changed, change.gone].every(isNames),
    )
  );
}

function isStick(value: unknown): value is Stick {
  return (
    isRecord(value) &&
    typeof value.id === 'string' &&
    typeof value.label === 'string' &&
    typeof value.free_bytes === 'number' &&
    typeof value.is_writable === 'boolean' &&
    typeof value.is_complete === 'boolean' &&
    Array.isArray(value.files) &&
    value.files.every(
      (file) =>
        isRecord(file) &&
        typeof file.path === 'string' &&
        typeof file.size_bytes === 'number' &&
        typeof file.modified_at === 'string',
    )
  );
}

const isNameOrNothing = (value: unknown) => value === null || typeof value === 'string';

const isNames = (value: unknown) =>
  Array.isArray(value) && value.every((name) => typeof name === 'string');

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null;
}
