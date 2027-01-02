import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type Dispatch,
  type SetStateAction,
} from 'react';

/** So lange nach dem letzten Anschlag kommt der Text in den Speicher. */
const restsForMs = 500;

/**
 * Ein Entwurf, der ein Neuladen der Seite übersteht (ADR-0044). Er liegt im Speicher dieses Fensters,
 * bis jemand ihn speichert oder verwirft.
 *
 * SAFETY: A broken page reloads itself so that „Stopp“ is back. Nobody is asked then, and an hour of
 * work was gone. Not with every key: Writing a megabyte holds the page, and „Stopp“ with it.
 */
export function useTabDraft<Draft>(
  name: string,
  isDraft: (value: unknown) => value is Draft,
): [Draft | null, Dispatch<SetStateAction<Draft | null>>] {
  const [draft, setDraft] = useState(() => {
    const kept = read(name);
    return isDraft(kept) ? kept : null;
  });
  const latest = useRef(draft);
  const write = useCallback(() => keep(name, latest.current), [name]);
  useEffect(() => {
    if (latest.current === draft) return undefined;
    latest.current = draft;
    const timer = window.setTimeout(write, restsForMs);
    return () => window.clearTimeout(timer);
  }, [draft, write]);
  useEffect(() => {
    window.addEventListener('pagehide', write);
    return () => {
      window.removeEventListener('pagehide', write);
      write(); // Auch wenn die Seite gerade zerbricht.
    };
  }, [write]);
  return [draft, setDraft];
}

function read(name: string): unknown {
  try {
    return JSON.parse(sessionStorage.getItem(name) ?? 'null') as unknown;
  } catch {
    return null; // Manche Browser erlauben keinen Speicher.
  }
}

function keep(name: string, draft: unknown): void {
  try {
    if (draft === null) sessionStorage.removeItem(name);
    else sessionStorage.setItem(name, JSON.stringify(draft));
  } catch {
    // Dann gilt er nur bis zum Neuladen.
  }
}
