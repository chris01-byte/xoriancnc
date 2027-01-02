import { useCallback, useEffect, useState } from 'react';

import { isZeroHistory, type ZeroHistory } from '../api/zero-history';
import type { CommandSender } from '../features/setup/use-continuous-jog';
import { de, rejectionText } from '../i18n/de';

/** Hält den Verlauf der Nullpunkte so, wie der Service ihn führt. */
export function useZeroHistory(sendCommand: CommandSender, checksum: string | null | undefined) {
  const [history, setHistory] = useState<ZeroHistory | null>(null);
  /** Warum er sich nicht lesen ließ. */
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    try {
      const response = await sendCommand('wcs.history.get', {});
      if (response.status === 'rejected') return setError(rejectionText(response));
      if (!isZeroHistory(response.data)) return setError(de.localErrors.invalidServiceResponse);
      setHistory(response.data);
      setError(null);
    } catch {
      setError(de.localErrors.connectionLost);
    }
  }, [sendCommand]);

  useEffect(() => {
    const timer = window.setTimeout(() => void refresh(), 0);
    return () => window.clearTimeout(timer);
  }, [refresh, checksum]);

  return { history, error };
}
