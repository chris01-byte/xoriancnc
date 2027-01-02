/** Unter diesen Namen merkt sich der Tab, was galt und was noch niemand geprüft hat. */
const acceptedName = 'xorian.secret';
const offeredName = 'xorian.offered';

/** Womit sich die Oberfläche nach jeder Unterbrechung von selbst wieder anmeldet. */
export interface SecretMemory {
  /** Womit es sich zu versuchen lohnt: mit dem, was zuletzt galt, danach mit dem neuesten. */
  read: () => string | null;
  /** Merk dir eines, das noch niemand geprüft hat. */
  offer: (secret: string) => void;
  /** Es gilt. */
  keep: (secret: string) => void;
  /** Es gilt nicht. */
  forget: (secret: string) => void;
  /** Nimm den Schlüssel, mit dem die Startseite diesen Tab geöffnet hat (ADR-0028). */
  takeFromAddress: () => void;
}

/**
 * Merkt sich das Geheimnis, bis der Tab zugeht. So übersteht es ein Neuladen, aber kein anderer Tab
 * bekommt es.
 *
 * SAFETY: With it the screen of the machine is back by itself after an interruption, and „Stopp“
 * with it. So nothing replaces the secret that worked before the service has accepted the new one:
 * An old link opened in the same tab took „Stopp“ away at the next interruption.
 */
export function createTabMemory(): SecretMemory {
  const accepted = new Note(acceptedName);
  const offered = new Note(offeredName);
  const offer = (secret: string) => {
    if (secret !== accepted.value) offered.write(secret);
  };
  return {
    read: () => accepted.value ?? offered.value,
    offer,
    keep: (secret) => {
      accepted.write(secret);
      offered.write(null);
    },
    forget: (secret) => {
      for (const note of [accepted, offered]) if (note.value === secret) note.write(null);
    },
    takeFromAddress: () => {
      const key = new URLSearchParams(window.location.hash.slice(1)).get('key');
      if (key === null) return;
      // Sofort aus der Adresszeile, dort könnte ihn jemand ablesen oder mitkopieren.
      window.history.replaceState(null, '', window.location.pathname + window.location.search);
      if (key !== '') offer(key);
    },
  };
}

/**
 * Ein Eintrag im Speicher des Tabs.
 *
 * SAFETY: The value stands here as well. A browser that locks its storage, or has none left, would
 * otherwise forget it at once, and „Stopp“ would be gone after every interruption.
 */
class Note {
  public value: string | null;

  public constructor(private readonly name: string) {
    this.value = quietly(() => sessionStorage.getItem(name)) ?? null;
  }

  public write(value: string | null): void {
    this.value = value;
    quietly(() =>
      value === null
        ? sessionStorage.removeItem(this.name)
        : sessionStorage.setItem(this.name, value),
    );
  }
}

function quietly<Value>(work: () => Value): Value | undefined {
  try {
    return work();
  } catch {
    return undefined;
  }
}
