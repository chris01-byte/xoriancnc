import { useCallback, useEffect, useState } from 'react';

import { isToolEntry, type ToolEntry, type ToolTable } from '../api/protocol';
import type { CommandSender } from '../features/setup/use-continuous-jog';
import { commandReasonText, de } from '../i18n/de';

export interface ToolTableState {
  table: ToolTable | null;
  error: string | null;
  /** Ersetzt die ganze Tabelle. Zurück kommt, ob der Service sie angenommen hat. */
  replace: (tools: readonly ToolEntry[]) => Promise<boolean>;
}

/**
 * Hält die Werkzeugtabelle so, wie der Service sie führt.
 *
 * Eine andere `checksum` heißt: Ein anderes Gerät oder ein Profilwechsel hat sie ersetzt.
 */
export function useToolTable(
  sendCommand: CommandSender,
  { checksum, isOnline }: { checksum: string | null; isOnline: boolean },
): ToolTableState {
  const [table, setTable] = useState<ToolTable | null>(null);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    try {
      const response = await sendCommand('tool.table.get', {});
      if (response.status === 'accepted' && isToolTable(response.data)) {
        setTable(response.data);
        setError(null);
        return;
      }
      setError(
        response.status === 'rejected' ? commandReasonText(response.reason) : de.tools.loadError,
      );
    } catch {
      setError(de.tools.loadError);
    }
  }, [sendCommand]);

  useEffect(() => {
    // Ohne Verbindung käme nichts. Steht sie wieder, kann die Tabelle eine andere sein.
    if (!isOnline) return undefined;
    const timer = window.setTimeout(() => void refresh(), 0);
    return () => window.clearTimeout(timer);
  }, [refresh, checksum, isOnline]);

  const replace = useCallback(
    async (tools: readonly ToolEntry[]) => {
      try {
        const response = await sendCommand('tool.table.update', { tools });
        if (response.status === 'accepted' && isToolTable(response.data)) {
          setTable(response.data);
          setError(null);
          return true;
        }
        setError(
          response.status === 'rejected'
            ? commandReasonText(response.reason)
            : de.tools.updateError,
        );
      } catch {
        setError(de.tools.updateError);
      }
      return false;
    },
    [sendCommand],
  );

  return { table, error, replace };
}

function isToolTable(value: unknown): value is ToolTable {
  if (typeof value !== 'object' || value === null || Array.isArray(value)) return false;
  const document = value as Record<string, unknown>;
  return (
    Number.isInteger(document.revision) &&
    (document.revision as number) >= 0 &&
    Array.isArray(document.tools) &&
    document.tools.every(isToolEntry)
  );
}
