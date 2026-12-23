import { useCallback, useEffect, useState } from 'react';

import type { LogApi, LogDocument, LogEntry } from '../api/log-api';
import { de, interpolate } from '../i18n/de';
import { TouchButton } from './touch-button';

interface LogPanelProps {
  api: LogApi;
  /** Ändert sich, sobald es vermutlich neue Einträge gibt. */
  refreshKey?: string;
}

/** Zeigt die neuesten Einträge des Protokolls und speichert einen Monat als Datei. */
export function LogPanel({ api, refreshKey = '' }: LogPanelProps) {
  const [month, setMonth] = useState<string | undefined>(undefined);
  const [log, setLog] = useState<LogDocument | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(
    async (signal?: AbortSignal) => {
      try {
        setLog(await api.read(month, signal));
        setError(null);
      } catch (cause) {
        if (!signal?.aborted) setError(messageFrom(cause));
      }
    },
    [api, month],
  );

  useEffect(() => {
    const controller = new AbortController();
    const timer = window.setTimeout(() => void load(controller.signal), 0);
    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [load, refreshKey]);

  const save = async (selected: string) => {
    try {
      const url = URL.createObjectURL(await api.download(selected));
      const link = document.createElement('a');
      link.href = url;
      link.download = `xoriancnc-${selected}.jsonl`;
      link.click();
      URL.revokeObjectURL(url);
    } catch (cause) {
      setError(messageFrom(cause));
    }
  };

  return (
    <section aria-labelledby="log-title" className="diagnostics-card diagnostics-log">
      <div className="section-heading">
        <h2 id="log-title">{de.diagnostics.log}</h2>
        <div className="diagnostics-log__actions">
          {log !== null && log.months.length > 1 ? (
            <label>
              {de.diagnostics.logMonth}
              <select onChange={(event) => setMonth(event.target.value)} value={log.month}>
                {log.months.map((entry) => (
                  <option key={entry} value={entry}>
                    {entry}
                  </option>
                ))}
              </select>
            </label>
          ) : null}
          <TouchButton onClick={() => void load()}>{de.diagnostics.logRefresh}</TouchButton>
          <TouchButton
            disabled={log === null || !log.months.includes(log.month)}
            onClick={() => log !== null && void save(log.month)}
          >
            {de.diagnostics.logSave}
          </TouchButton>
        </div>
      </div>
      <p>{de.diagnostics.logHint}</p>
      {error === null ? null : (
        <p role="alert">{interpolate(de.diagnostics.logError, { message: error })}</p>
      )}
      {log !== null && log.entries.length === 0 ? <p>{de.diagnostics.noLog}</p> : null}
      <ol aria-label={de.diagnostics.log} className="diagnostics-log__entries">
        {log?.entries.map((entry, index) => (
          <li
            className={`diagnostics-log__entry diagnostics-log__entry--${entry.severity}`}
            key={`${entry.time}-${index}`}
          >
            <time dateTime={entry.time}>{new Date(entry.time).toLocaleString('de-DE')}</time>
            <span>{entry.text}</span>
            <Details data={entry.data} />
          </li>
        ))}
      </ol>
    </section>
  );
}

/** Ausgabe von LinuxCNC oder Fehlerspur. Alles Übrige steht in der gespeicherten Datei. */
function Details({ data }: { data: LogEntry['data'] }) {
  const { output, trace } = data;
  const text = Array.isArray(output) ? output.join('\n') : trace;
  if (typeof text !== 'string' || text === '') {
    return null;
  }
  return (
    <details>
      <summary>{de.diagnostics.logDetails}</summary>
      <pre>{text}</pre>
    </details>
  );
}

function messageFrom(cause: unknown): string {
  return cause instanceof Error ? cause.message : de.localErrors.invalidServiceResponse;
}
