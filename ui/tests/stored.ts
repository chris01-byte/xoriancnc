import { ProgramApiError } from '../src/api/program-api';
import { ProfileApiError } from '../src/api/profile-api';
import { isOutdated, type StoredText } from '../src/api/stored-text';

/** Die Fassung eines Textes. Der echte Service nennt seine Prüfsumme. */
export const versionOf = (text: string) => `"${text}"`;

/** So kommt ein Text aus der Ablage. */
export const stored = (text: string): StoredText => ({ text, version: versionOf(text) });

/**
 * Eine Ablage, die vergleicht wie der echte Service (ADR-0044): Ersetzt wird nur, was der Absender
 * nennt, und ohne Angabe wird nur angelegt. Derselbe Text ist kein Konflikt.
 */
export class Shelf {
  private readonly texts: Map<string, string>;

  public constructor(
    initial: Iterable<readonly [string, string]>,
    private readonly refuse: (version: string | null) => Error,
  ) {
    this.texts = new Map(initial);
  }

  public get names(): string[] {
    return [...this.texts.keys()];
  }

  public text(name: string): string | undefined {
    return this.texts.get(name);
  }

  /** Jemand anders speichert darunter etwas, oder löscht es. */
  public becomes(name: string, text: string | null): void {
    if (text === null) this.texts.delete(name);
    else this.texts.set(name, text);
  }

  public save(name: string, text: string, seen: string | null): string {
    const version = this.version(name);
    if (version !== versionOf(text) && version !== seen) throw this.refuse(version);
    this.texts.set(name, text);
    return versionOf(text);
  }

  public remove(name: string, seen: string | null): void {
    const version = this.version(name);
    if (version !== null && version !== seen) throw this.refuse(version);
    this.texts.delete(name);
  }

  public version(name: string): string | null {
    const present = this.texts.get(name);
    return present === undefined ? null : versionOf(present);
  }
}

const message = 'Dort steht inzwischen etwas anderes.';

export const refusedProgram = (version: string | null) =>
  new ProgramApiError({ message, reason: isOutdated, status: 412, version });

export const refusedProfile = (version: string | null) =>
  new ProfileApiError(message, isOutdated, 412, version);
