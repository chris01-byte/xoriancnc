import { useCallback, useEffect, useState } from 'react';

import type { LogApi, LogDocument, LogEntry } from '../api/log-api';
import type { StorageApi } from '../api/storage-api';
import { useFileSaver } from '../features/files/use-file-saver';
import { de, interpolate } from '../i18n/de';
import { formatMoment } from '../i18n/format';
import { Pane } from './pane';
import { Softkey, Softkeys } from './softkeys';

interface LogPanelProps {
  api: LogApi;
  /** Ändert sich, sobald es vermutlich neue Einträge gibt. */
  refreshKey?: string;
  storage: StorageApi;
}

/** Zeigt die neuesten Einträge des Protokolls und speichert einen Monat als Datei. */
export function LogPanel({ api, refreshKey = '', storage }: LogPanelProps) {
  const [saveFile, stickDialog] = useFileSaver(storage);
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
      const content = await api.download(selected);
      saveFile(new File([content], `xoriancnc-${selected}.jsonl`));
    } catch (cause) {
      setError(messageFrom(cause));
    }
  };

  // Der neueste steht vorn.
  const index = log?.months.indexOf(log.month) ?? -1;
  const older = index < 0 ? undefined : log?.months[index + 1];
  const newer = log?.months[index - 1];

  return (
    <Pane
      aside={log === null ? null : <span>{log.month}</span>}
      className="log"
      title={de.diagnostics.log}
    >
      {error === null ? null : (
        <p className="note" data-tone="danger" role="alert">
          {interpolate(de.diagnostics.logError, { message: error })}
        </p>
      )}
      {log !== null && log.entries.length === 0 ? (
        <p className="hint">{de.diagnostics.noLog}</p>
      ) : null}
      <ol className="log__entries">
        {log?.entries.map((entry, index) => (
          <li data-severity={entry.severity} key={`${entry.time}-${index}`}>
            <time dateTime={entry.time}>{formatMoment(entry.time, undefined, true)}</time>
            <span>{entry.text}</span>
            <Details data={entry.data} />
          </li>
        ))}
      </ol>
      {stickDialog}
      <Softkeys>
        <Softkey onPress={() => void load()} slot={2}>
          {de.diagnostics.logRefresh}
        </Softkey>
        <Softkey
          disabled={log === null || !log.months.includes(log.month)}
          onPress={() => {
            if (log !== null) void save(log.month);
          }}
          slot={3}
        >
          {de.diagnostics.logSave}
        </Softkey>
        <Softkey disabled={older === undefined} onPress={() => setMonth(older)} slot={5}>
          {de.diagnostics.logOlder}
        </Softkey>
        <Softkey disabled={newer === undefined} onPress={() => setMonth(newer)} slot={6}>
          {de.diagnostics.logNewer}
        </Softkey>
      </Softkeys>
    </Pane>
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
