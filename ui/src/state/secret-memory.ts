/** Unter diesem Namen merkt sich der Tab, womit er sich angemeldet hat. */
const storageName = 'xorian.secret';

/** Womit sich die Oberfläche nach jeder Unterbrechung von selbst wieder anmeldet. */
export interface SecretMemory {
  read: () => string | null;
  keep: (secret: string) => void;
  forget: () => void;
}

/**
 * Merkt sich das Geheimnis, bis der Tab zugeht. So übersteht es ein Neuladen, aber kein anderer Tab
 * bekommt es.
 *
 * SAFETY: With it the screen of the machine is back by itself after an interruption, and „Stopp“
 * with it.
 */
export const tabMemory: SecretMemory = {
  read: () => {
    takeFromAddress();
    return quietly(() => sessionStorage.getItem(storageName)) ?? null;
  },
  keep: (secret) => quietly(() => sessionStorage.setItem(storageName, secret)),
  forget: () => quietly(() => sessionStorage.removeItem(storageName)),
};

/**
 * Nimm den Zugangsschlüssel, mit dem die Startseite diesen Tab geöffnet hat (ADR-0028). Aus der
 * Adresszeile verschwindet er sofort, dort könnte ihn jemand ablesen oder mitkopieren.
 */
function takeFromAddress(): void {
  const key = new URLSearchParams(window.location.hash.slice(1)).get('key');
  if (key === null) return;
  window.history.replaceState(null, '', window.location.pathname + window.location.search);
  if (key !== '') tabMemory.keep(key);
}

/** Sperrt der Browser den Speicher, meldet man sich nach dem Neuladen eben wieder selbst an. */
function quietly<Value>(work: () => Value): Value | undefined {
  try {
    return work();
  } catch {
    return undefined;
  }
}
