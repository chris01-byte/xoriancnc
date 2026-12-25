import { useCallback, useState, type KeyboardEvent } from 'react';

/** Verwaltet ausschließlich die lokale Eingabe-Historie der MDI-Zeile. */
export function useMdiHistory() {
  const [entries, setEntries] = useState<readonly string[]>([]);
  const [cursor, setCursor] = useState<number | null>(null);
  const [draft, setDraft] = useState('');
  const [value, setValue] = useState('');

  const updateValue = useCallback((nextValue: string) => {
    setValue(nextValue);
    setDraft(nextValue);
    setCursor(null);
  }, []);

  const record = useCallback((line: string) => {
    const normalized = line.trim();
    if (normalized.length === 0) {
      return;
    }
    setEntries((previous) =>
      previous.at(-1) === normalized ? previous : [...previous, normalized],
    );
    // Was jemand inzwischen getippt hat, bleibt stehen.
    const isDone = (text: string) => text.trim() === normalized;
    setCursor(null);
    setDraft((current) => (isDone(current) ? '' : current));
    setValue((current) => (isDone(current) ? '' : current));
  }, []);

  const onKeyDown = useCallback(
    (event: KeyboardEvent<HTMLInputElement>) => {
      if (event.key === 'ArrowUp') {
        if (entries.length === 0) return;
        event.preventDefault();
        setCursor((previous) => {
          const next = previous === null ? entries.length - 1 : Math.max(previous - 1, 0);
          setValue(entries[next] ?? '');
          return next;
        });
      }
      if (event.key === 'ArrowDown') {
        if (cursor === null) return;
        event.preventDefault();
        const next = cursor + 1;
        if (next >= entries.length) {
          setCursor(null);
          setValue(draft);
          return;
        }
        setCursor(next);
        setValue(entries[next] ?? '');
      }
    },
    [cursor, draft, entries],
  );

  return { entries, onKeyDown, record, updateValue, value };
}
