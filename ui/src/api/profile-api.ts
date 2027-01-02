import { de } from '../i18n/de';
import { isCount, wcsValues, type Wcs } from './protocol';
import { serviceHttpBaseUrl } from './program-api';
import { onlyThisVersion, versionOf, type StoredText } from './stored-text';

/** Werte aus common.schema.json#/$defs/mesa_board. */
export const mesaBoards = ['7i76e', '7i95', '7i96s'] as const;
export type MesaBoard = (typeof mesaBoards)[number];

/** HTTP-Client für den Vertrag `profile-management.schema.json`. */
export interface ProfileDescriptor {
  name: string;
  draft: boolean;
  active: boolean;
  /** Die Datei des aktiven Profils lautet anders als das, womit die Maschine arbeitet. */
  changed_by_hand: boolean;
  /** Seine Datei gibt es nicht mehr. Die Maschine arbeitet weiter damit, bis sie neu startet. */
  file_missing: boolean;
  /** Fassung seiner Datei. Gelöscht wird nur, was in der Liste stand (ADR-0044). */
  version: string | null;
}

export interface ProfileValidationError {
  path: string;
  expected: string;
  found: string;
  message: string;
  /** Die Zeile im Text, falls es eine einzelne ist. */
  line: number | null;
}

/** Erlaubt, aber mit Folgen, die der Bediener kennen muss. Jede ist einzeln zu bestätigen. */
export interface ProfileWarning {
  /** Ändert sich die Angabe, ist es eine andere. */
  id: string;
  path: string;
  message: string;
  /** Genau diese ist für das geltende Profil derselben Maschine schon bestätigt. */
  confirmed: boolean;
  /** Der Bediener muss sagen, ob es dieselbe Maschine unter einem neuen Namen ist (ADR-0030). */
  asks_for_identity?: true;
}

/** Was in einem Profil steht, nach `profile.schema.json`. Was noch fehlt, fehlt auch hier. */
export type ProfileValues = Readonly<Record<string, unknown>>;
export type ProfileValue =
  number | boolean | string | Readonly<Record<string, number | string | boolean>>;

/** Eine neue Angabe an einer Stelle, etwa `axes.x.travel_max_mm`. `null` entfernt sie. */
export interface ProfileChange {
  path: string;
  value: ProfileValue | null;
}

/** Ein Profiltext nach einer Änderung (ADR-0042). Gespeichert ist er damit nicht. */
export interface ProfileEdit {
  content: string;
  values: ProfileValues;
  /** Warum sich die Werte nicht lesen lassen. Dann hilft nur der Expertenmodus. */
  unreadable: string | null;
  /** Was noch fehlt oder nicht zusammenpasst. */
  errors: ProfileValidationError[];
}

/** Was an einer Maschine schon eingerichtet ist. Es gehört zu ihr und nicht zum Profil. */
export interface MachineFacts {
  name: string;
  /** Noch hat niemand etwas eingerichtet. */
  new: boolean;
  /** `null`, wenn die Werkzeugtabelle nicht zu lesen ist. */
  tools: number | null;
  systems: Wcs[];
  /** So viele Nachweise der Inbetriebnahme gibt es schon. */
  proofs: number;
}

export interface ProfileValidation {
  name: string;
  valid: boolean;
  errors: ProfileValidationError[];
  warnings: ProfileWarning[];
  /** Deren Nullpunkte und Werkzeuge nach dem Aktivieren gelten, `null` bei Fehlern. */
  machine: MachineFacts | null;
}

/** Antwort auf den Auftrag. Verlauf und Ergebnis stehen im Status, `profile_activation`. */
export interface ProfileActivation {
  name: string;
  status: 'accepted' | 'rejected';
  reason?: string;
  message?: string;
}

export interface ControllerDetection {
  name: string;
  controller: {
    type: 'sim' | 'mesa';
    board: MesaBoard | null;
    /** So meldet sich die Karte, `null`, wenn keine antwortet oder niemand sie gefragt hat. */
    card: string | null;
    matches: boolean | null;
    message: string;
  };
}

export interface ProfileApi {
  list(): Promise<ProfileDescriptor[]>;
  read(name: string): Promise<StoredText>;
  /** Der Text, mit dem das aktive Profil aktiviert ist, `null`, wenn ihn niemand mehr weiß. */
  readActivated(name: string): Promise<string | null>;
  /** Speichert einen Entwurf. `seen` ist die Fassung, die er ersetzen soll. */
  save(name: string, content: string, seen: string | null): Promise<ProfileDescriptor>;
  /** Löscht genau die Fassung `seen` eines Entwurfs, auch wenn er sich nicht mehr öffnen lässt. */
  remove(name: string, seen: string | null): Promise<void>;
  validate(name: string): Promise<ProfileValidation>;
  /**
   * Rechnet aus, wie ein Profiltext mit diesen Änderungen lautet. `null` beginnt mit einem leeren
   * Profil. Gespeichert wird nichts.
   */
  edit(content: string | null, changes: readonly ProfileChange[]): Promise<ProfileEdit>;
  /**
   * `content` ist der Text, den der Bediener geprüft hat, `confirmed` nennt die Warnungen, die er
   * dazu bestätigt hat. `sameMachine` ist seine Antwort auf die Warnung mit `asks_for_identity`.
   */
  activate(
    name: string,
    content: string,
    confirmed: readonly string[],
    sameMachine?: boolean,
  ): Promise<ProfileActivation>;
  detect(name: string): Promise<ControllerDetection>;
}

export class ProfileApiError extends Error {
  public readonly reason: string;
  public readonly status: number;
  /** Die Fassung, die jetzt dort steht, falls der Service sie nennt. */
  public readonly version: string | null;

  public constructor(
    message: string,
    reason: string,
    status: number,
    version: string | null = null,
  ) {
    super(message);
    this.name = 'ProfileApiError';
    this.reason = reason;
    this.status = status;
    this.version = version;
  }
}

export interface CreateProfileApiOptions {
  baseUrl?: string;
  fetchFn?: typeof fetch;
  accessToken?: () => string | null;
}

/** So lange darf der Service für eine Antwort brauchen. Eine Karte zu fragen dauert Sekunden. */
const answersWithinMs = 15_000;

/** Erzeugt einen Client, der TOML ausschließlich als Text überträgt. */
export function createProfileApi(options: CreateProfileApiOptions = {}): ProfileApi {
  const baseUrl = (options.baseUrl ?? serviceHttpBaseUrl()).replace(/\/$/, '');
  const fetchFn = options.fetchFn ?? fetch;
  const accessToken = options.accessToken;
  const profilesUrl = `${baseUrl}/api/v1/profiles`;

  const send = (path: string, init: RequestInit): Promise<Response> =>
    responseFromFetch(fetchFn, `${profilesUrl}${path}`, withAccess(init, accessToken));
  const ask = async (path: string, init: RequestInit): Promise<Response> => {
    const response = await send(path, init);
    if (!response.ok) throw await responseError(response);
    return response;
  };

  return {
    list: () =>
      answered(async (signal) => {
        const document = await jsonDocument(await ask('', { signal }));
        if (!isProfileList(document)) throw invalidResponse(200);
        return document.profiles;
      }),
    read: (name) =>
      answered(async (signal) => {
        const response = await ask(pathOf(name), { signal });
        return { text: await response.text(), version: versionOf(response) };
      }),
    readActivated: (name) =>
      answered(async (signal) => {
        const response = await send(`${pathOf(name)}/activated`, { signal });
        if (response.status === 404) return null;
        if (!response.ok) throw await responseError(response);
        return response.text();
      }),
    save: (name, content, seen) =>
      answered(async (signal) => {
        const init = {
          method: 'PUT',
          headers: { 'content-type': 'text/plain; charset=utf-8', ...onlyThisVersion(seen) },
          body: content,
          signal,
        };
        const document = await jsonDocument(await ask(pathOf(name), init));
        if (!isProfilePut(document)) throw invalidResponse(200);
        return document.profile;
      }),
    remove: (name, seen) =>
      answered(async (signal) => {
        await ask(pathOf(name), { method: 'DELETE', headers: onlyThisVersion(seen), signal });
      }),
    validate: (name) =>
      answered(async (signal) => {
        const answer = await ask(`${pathOf(name)}/validate`, { method: 'POST', signal });
        const document = await jsonDocument(answer);
        if (!isValidation(document)) throw invalidResponse(200);
        return document;
      }),
    edit: (content, changes) =>
      answered(async (signal) => {
        const init = withAccess(
          {
            method: 'POST',
            headers: { 'content-type': 'application/json' },
            body: JSON.stringify({ v: 1, content, changes }),
            signal,
          },
          accessToken,
        );
        const response = await responseFromFetch(fetchFn, `${baseUrl}/api/v1/profile-edit`, init);
        if (!response.ok) throw await responseError(response);
        const document = await jsonDocument(response);
        if (!isEdit(document)) throw invalidResponse(200);
        return document;
      }),
    activate: (name, content, confirmed, sameMachine) =>
      answered(async (signal) => {
        const answer = sameMachine === undefined ? {} : { same_machine: sameMachine };
        const response = await send(`${pathOf(name)}/activate`, {
          method: 'POST',
          headers: { 'content-type': 'application/json' },
          body: JSON.stringify({ v: 1, content, confirmed, ...answer }),
          signal,
        });
        const document = await jsonDocument(response);
        // Eine Ablehnung kommt mit 409 und in derselben Form.
        if (!isActivation(document)) throw errorFrom(document, response.status);
        return document;
      }),
    detect: (name) =>
      answered(async (signal) => {
        const answer = await ask(`${pathOf(name)}/detect`, { method: 'POST', signal });
        const document = await jsonDocument(answer);
        if (!isDetection(document)) throw invalidResponse(200);
        return document;
      }),
  };
}

/**
 * Wartet auf die ganze Antwort, aber nicht ewig. Klemmt die Platte des Service, kommt gar keine, und
 * niemand erführe, worauf die Seite wartet.
 */
async function answered<Answer>(ask: (signal: AbortSignal) => Promise<Answer>): Promise<Answer> {
  const patience = new AbortController();
  let timer: ReturnType<typeof setTimeout> | undefined;
  const tooLate = new Promise<never>((_, reject) => {
    timer = setTimeout(() => {
      reject(new ProfileApiError(de.localErrors.unanswered, 'internal_error', 0));
      patience.abort();
    }, answersWithinMs);
  });
  try {
    return await Promise.race([ask(patience.signal), tooLate]);
  } finally {
    clearTimeout(timer);
  }
}

function pathOf(name: string): string {
  return `/${encodeURIComponent(name)}`;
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

async function responseFromFetch(
  fetchFn: typeof fetch,
  url: string,
  init: RequestInit,
): Promise<Response> {
  try {
    return await fetchFn(url, init);
  } catch (error) {
    if (error instanceof DOMException && error.name === 'AbortError') {
      throw error;
    }
    throw new ProfileApiError(de.localErrors.connectionLost, 'internal_error', 0);
  }
}

async function responseError(response: Response): Promise<ProfileApiError> {
  return errorFrom(await jsonDocument(response), response.status, versionOf(response));
}

function errorFrom(
  document: unknown,
  status: number,
  version: string | null = null,
): ProfileApiError {
  return isError(document)
    ? new ProfileApiError(document.message, document.reason, status, version)
    : invalidResponse(status);
}

function invalidResponse(status: number): ProfileApiError {
  return new ProfileApiError(de.localErrors.invalidServiceResponse, 'internal_error', status);
}

async function jsonDocument(response: Response): Promise<unknown> {
  try {
    return (await response.json()) as unknown;
  } catch {
    throw invalidResponse(response.status);
  }
}

function isProfileList(value: unknown): value is { v: 1; profiles: ProfileDescriptor[] } {
  return (
    isRecord(value) &&
    value.v === 1 &&
    Array.isArray(value.profiles) &&
    value.profiles.every(isProfile)
  );
}

function isProfilePut(value: unknown): value is { v: 1; profile: ProfileDescriptor } {
  return isRecord(value) && value.v === 1 && isProfile(value.profile);
}

function isProfile(value: unknown): value is ProfileDescriptor {
  return (
    isRecord(value) &&
    typeof value.name === 'string' &&
    typeof value.draft === 'boolean' &&
    typeof value.active === 'boolean' &&
    typeof value.changed_by_hand === 'boolean' &&
    typeof value.file_missing === 'boolean' &&
    (value.version === null || typeof value.version === 'string')
  );
}

function isValidation(value: unknown): value is ProfileValidation {
  return (
    isRecord(value) &&
    value.v === 1 &&
    typeof value.name === 'string' &&
    typeof value.valid === 'boolean' &&
    Array.isArray(value.errors) &&
    value.errors.every(isValidationError) &&
    Array.isArray(value.warnings) &&
    value.warnings.every(isWarning) &&
    (value.machine === null || isMachineFacts(value.machine))
  );
}

function isMachineFacts(value: unknown): value is MachineFacts {
  return (
    isRecord(value) &&
    typeof value.name === 'string' &&
    typeof value.new === 'boolean' &&
    (value.tools === null || isCount(value.tools)) &&
    Array.isArray(value.systems) &&
    value.systems.every((system) => wcsValues.includes(system as Wcs)) &&
    isCount(value.proofs)
  );
}

function isEdit(value: unknown): value is ProfileEdit {
  return (
    isRecord(value) &&
    value.v === 1 &&
    typeof value.content === 'string' &&
    isRecord(value.values) &&
    (value.unreadable === null || typeof value.unreadable === 'string') &&
    Array.isArray(value.errors) &&
    value.errors.every(isValidationError)
  );
}

function isWarning(value: unknown): value is ProfileWarning {
  return (
    isRecord(value) &&
    typeof value.id === 'string' &&
    typeof value.path === 'string' &&
    typeof value.message === 'string' &&
    typeof value.confirmed === 'boolean'
  );
}

function isValidationError(value: unknown): value is ProfileValidationError {
  return (
    isRecord(value) &&
    typeof value.path === 'string' &&
    typeof value.expected === 'string' &&
    typeof value.found === 'string' &&
    typeof value.message === 'string' &&
    (value.line === null || isCount(value.line))
  );
}

function isActivation(value: unknown): value is ProfileActivation {
  return (
    isRecord(value) &&
    value.v === 1 &&
    typeof value.name === 'string' &&
    (value.status === 'accepted' || value.status === 'rejected') &&
    (value.reason === undefined || typeof value.reason === 'string') &&
    (value.message === undefined || typeof value.message === 'string')
  );
}

function isDetection(value: unknown): value is ControllerDetection {
  if (
    !isRecord(value) ||
    value.v !== 1 ||
    typeof value.name !== 'string' ||
    !isRecord(value.controller)
  ) {
    return false;
  }
  const controller = value.controller;
  return (
    (controller.type === 'sim' || controller.type === 'mesa') &&
    (controller.board === null || mesaBoards.some((board) => board === controller.board)) &&
    (controller.card === null || typeof controller.card === 'string') &&
    (controller.matches === null || typeof controller.matches === 'boolean') &&
    typeof controller.message === 'string'
  );
}

function isError(value: unknown): value is { reason: string; message: string } {
  return isRecord(value) && typeof value.reason === 'string' && typeof value.message === 'string';
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null;
}
