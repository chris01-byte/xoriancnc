/**
 * Ein Text aus der Ablage des Service und die Fassung, in der er dort steht (ADR-0044).
 *
 * SAFETY: Whoever replaces or deletes one names the version he has seen. If there is another one by
 * now, the service refuses and somebody is asked first.
 */
export interface StoredText {
  text: string;
  /** So, wie der Service sie nennt. `null`, wenn dort nichts steht. */
  version: string | null;
}

/** Die Fassung, die eine Antwort nennt. */
export function versionOf(response: Response): string | null {
  return response.headers.get('etag');
}

/** Ersetze oder lösche genau diese Fassung. Ohne sie legt der Service nur an. */
export function onlyThisVersion(seen: string | null): Record<string, string> {
  return seen === null ? {} : { 'if-match': seen };
}

/** Unter diesem Namen steht etwas anderes, als der Bediener gesehen hat. */
export const isOutdated = 'text_outdated';

/** Die Fassung, die jetzt dort steht, falls der Service deshalb ablehnt. */
export function unseenVersion(cause: unknown): string | null {
  if (!(cause instanceof Error) || !('reason' in cause) || !('version' in cause)) return null;
  const { reason, version } = cause;
  return reason === isOutdated && typeof version === 'string' ? version : null;
}

/** Unter diesem Namen gibt es nichts mehr. */
export function isMissing(cause: unknown): boolean {
  return cause instanceof Error && 'reason' in cause && cause.reason === 'not_found';
}
