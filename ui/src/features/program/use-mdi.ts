import { useCallback, useState, type KeyboardEvent } from 'react';

import type { CommandSender } from '../setup/use-continuous-jog';

/** Die MDI-Eingabe. Sie liegt außerhalb der Ansicht, sonst ginge sie bei jedem Wechsel verloren. */
export type Mdi = ReturnType<typeof useMdi>;

/** Verwaltet die MDI-Zeile, den Verlauf und was davon gerade unterwegs ist. */
export function useMdi(sendCommand: CommandSender) {
  const [entries, setEntries] = useState<readonly string[]>([]);
  const [cursor, setCursor] = useState<number | null>(null);
  const [draft, setDraft] = useState('');
  const [value, setValue] = useState('');
  /**
   * Ob eine Zeile unterwegs ist.
   *
   * SAFETY: The second press on a slow line meant the first one. It ran „G91 G0 X10“ twice.
   */
  const [isUnderway, setUnderway] = useState(false);
  /**
   * Die Zeile, auf die keine Antwort kam.
   *
   * SAFETY: The connection was lost, and the axis moved all the same. Afterwards the line stood there
   * as if nobody had sent it, and Enter moved her once more.
   */
  const [unclear, setUnclear] = useState<string | null>(null);
  const line = value.trim();

  const updateValue = useCallback((nextValue: string) => {
    setValue(nextValue);
    setDraft(nextValue);
    setCursor(null);
  }, []);

  const record = useCallback((done: string) => {
    setEntries((previous) => (previous.at(-1) === done ? previous : [...previous, done]));
    // Was jemand inzwischen getippt hat, bleibt stehen.
    const isDone = (text: string) => text.trim() === done;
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

  const execute = useCallback(() => {
    setUnderway(true);
    void sendCommand('mdi.execute', { line })
      .then((response) => {
        // Abgelehnt ist nur dieser Versuch. Ob der davor schon fuhr, weiß weiter niemand.
        if (response.status !== 'accepted') return;
        setUnclear(null);
        record(line);
      })
      .catch(() => setUnclear(line))
      .finally(() => setUnderway(false));
  }, [line, record, sendCommand]);

  return {
    canExecute: !isUnderway && line.length > 0,
    execute,
    isUnclear: unclear === line,
    onKeyDown,
    updateValue,
    value,
  };
}
