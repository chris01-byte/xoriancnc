import { de } from '../i18n/de';
import { serviceHttpBaseUrl } from './program-api';

/** Werte aus common.schema.json#/$defs/mesa_board. */
export const mesaBoards = ['7i76e', '7i95', '7i96s'] as const;
export type MesaBoard = (typeof mesaBoards)[number];

/** HTTP-Client für den Vertrag `profile-management.schema.json`. */
export interface ProfileDescriptor {
  name: string;
  draft: boolean;
  active: boolean;
}

export interface ProfileValidationError {
  path: string;
  expected: string;
  found: string;
  message: string;
}

/** Erlaubt, aber mit Folgen, die der Bediener kennen muss. Jede ist einzeln zu bestätigen. */
export interface ProfileWarning {
  /** Ändert sich die Angabe, ist es eine andere. */
  id: string;
  path: string;
  message: string;
}

export interface ProfileValidation {
  name: string;
  valid: boolean;
  errors: ProfileValidationError[];
  warnings: ProfileWarning[];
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
  list(signal?: AbortSignal): Promise<ProfileDescriptor[]>;
  read(name: string, signal?: AbortSignal): Promise<string>;
  save(name: string, content: string, signal?: AbortSignal): Promise<ProfileDescriptor>;
  validate(name: string, signal?: AbortSignal): Promise<ProfileValidation>;
  /** `confirmed` nennt die Warnungen, die der Bediener bestätigt hat. */
  activate(
    name: string,
    confirmed: readonly string[],
    signal?: AbortSignal,
  ): Promise<ProfileActivation>;
  detect(name: string, signal?: AbortSignal): Promise<ControllerDetection>;
}

export class ProfileApiError extends Error {
  public readonly reason: string;
  public readonly status: number;

  public constructor(message: string, reason: string, status: number) {
    super(message);
    this.name = 'ProfileApiError';
    this.reason = reason;
    this.status = status;
  }
}

export interface CreateProfileApiOptions {
  baseUrl?: string;
  fetchFn?: typeof fetch;
  accessToken?: () => string | null;
}

/** Erzeugt einen Client, der TOML ausschließlich als Text überträgt. */
export function createProfileApi(options: CreateProfileApiOptions = {}): ProfileApi {
  const baseUrl = (options.baseUrl ?? serviceHttpBaseUrl()).replace(/\/$/, '');
  const fetchFn = options.fetchFn ?? fetch;
  const accessToken = options.accessToken;
  const profilesUrl = `${baseUrl}/api/v1/profiles`;

  return {
    async list(signal) {
      const document = await jsonDocument(
        await request(fetchFn, profilesUrl, withAccess({ signal }, accessToken)),
      );
      if (!isProfileList(document)) {
        throw invalidResponse(200);
      }
      return document.profiles;
    },
    async read(name, signal) {
      const response = await request(
        fetchFn,
        profileUrl(profilesUrl, name),
        withAccess({ signal }, accessToken),
      );
      return response.text();
    },
    async save(name, content, signal) {
      const document = await jsonDocument(
        await request(
          fetchFn,
          profileUrl(profilesUrl, name),
          withAccess(
            {
              method: 'PUT',
              headers: { 'content-type': 'text/plain; charset=utf-8' },
              body: content,
              signal,
            },
            accessToken,
          ),
        ),
      );
      if (!isProfilePut(document)) {
        throw invalidResponse(200);
      }
      return document.profile;
    },
    async validate(name, signal) {
      const document = await jsonDocument(
        await request(
          fetchFn,
          `${profileUrl(profilesUrl, name)}/validate`,
          withAccess(
            {
              method: 'POST',
              signal,
            },
            accessToken,
          ),
        ),
      );
      if (!isValidation(document)) {
        throw invalidResponse(200);
      }
      return document;
    },
    async activate(name, confirmed, signal) {
      const response = await requestAllowingActivationRejection(
        fetchFn,
        `${profileUrl(profilesUrl, name)}/activate`,
        withAccess(
          {
            method: 'POST',
            headers: { 'content-type': 'application/json' },
            body: JSON.stringify({ v: 1, confirmed }),
            signal,
          },
          accessToken,
        ),
      );
      const document = await jsonDocument(response);
      if (!isActivation(document)) {
        throw invalidResponse(response.status);
      }
      return document;
    },
    async detect(name, signal) {
      const document = await jsonDocument(
        await request(
          fetchFn,
          `${profileUrl(profilesUrl, name)}/detect`,
          withAccess(
            {
              method: 'POST',
              signal,
            },
            accessToken,
          ),
        ),
      );
      if (!isDetection(document)) {
        throw invalidResponse(200);
      }
      return document;
    },
  };
}

function profileUrl(profilesUrl: string, name: string): string {
  return `${profilesUrl}/${encodeURIComponent(name)}`;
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
  const response = await responseFromFetch(fetchFn, url, init);
  if (response.ok) {
    return response;
  }
  throw await responseError(response);
}

async function requestAllowingActivationRejection(
  fetchFn: typeof fetch,
  url: string,
  init: RequestInit,
): Promise<Response> {
  const response = await responseFromFetch(fetchFn, url, init);
  if (response.ok || response.status === 409) {
    return response;
  }
  throw await responseError(response);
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
  try {
    const document: unknown = await response.json();
    if (isError(document)) {
      return new ProfileApiError(document.message, document.reason, response.status);
    }
  } catch {
    // Der Fehlerkörper ist nicht vertragskonform lesbar.
  }
  return invalidResponse(response.status);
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
    typeof value.active === 'boolean'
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
    value.warnings.every(isWarning)
  );
}

function isWarning(value: unknown): value is ProfileWarning {
  return (
    isRecord(value) &&
    typeof value.id === 'string' &&
    typeof value.path === 'string' &&
    typeof value.message === 'string'
  );
}

function isValidationError(value: unknown): value is ProfileValidationError {
  return (
    isRecord(value) &&
    typeof value.path === 'string' &&
    typeof value.expected === 'string' &&
    typeof value.found === 'string' &&
    typeof value.message === 'string'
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
