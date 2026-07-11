import { useCallback, useEffect, useState, type FormEvent } from 'react';

import { type ProgramApi, ProgramApiError, type ProgramDescriptor } from '../api/program-api';
import type { StatusData } from '../api/protocol';
import { ConfirmDialog } from '../components/confirm-dialog';
import { TouchButton } from '../components/touch-button';
import { useMdiHistory } from '../features/program/use-mdi-history';
import type { CommandSender } from '../features/setup/use-continuous-jog';
import { de, interpolate } from '../i18n/de';
import type { ProgramActionAvailability } from '../state/action-availability';

interface ProgramViewProps {
  api: ProgramApi;
  availability: ProgramActionAvailability;
  sendCommand: CommandSender;
  status: StatusData | null;
}

/** Programmablage, reine G-Code-Anzeige und MDI-Eingabe. */
export function ProgramView({ api, availability, sendCommand, status }: ProgramViewProps) {
  const [programs, setPrograms] = useState<readonly ProgramDescriptor[]>([]);
  const [selectedName, setSelectedName] = useState<string | null>(null);
  const [source, setSource] = useState<{ name: string; text: string } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [pendingDelete, setPendingDelete] = useState<string | null>(null);
  const [uploading, setUploading] = useState(false);
  const mdi = useMdiHistory();
  const selectedProgramName = selectedName ?? status?.program.name ?? null;

  const refreshPrograms = useCallback(async () => {
    try {
      const nextPrograms = await api.list();
      setPrograms(nextPrograms);
      setError(null);
    } catch (nextError) {
      setError(interpolate(de.program.listError, { message: errorMessage(nextError) }));
    }
  }, [api]);

  useEffect(() => {
    const controller = new AbortController();
    void api
      .list(controller.signal)
      .then((nextPrograms) => {
        if (!controller.signal.aborted) {
          setPrograms(nextPrograms);
          setError(null);
        }
      })
      .catch((nextError: unknown) => {
        if (!controller.signal.aborted) {
          setError(interpolate(de.program.listError, { message: errorMessage(nextError) }));
        }
      });
    return () => controller.abort();
  }, [api]);

  useEffect(() => {
    if (selectedProgramName === null) {
      return undefined;
    }
    const controller = new AbortController();
    void api
      .read(selectedProgramName, controller.signal)
      .then((nextSource) => {
        if (!controller.signal.aborted) {
          setSource({ name: selectedProgramName, text: nextSource });
          setError(null);
        }
      })
      .catch((nextError: unknown) => {
        if (!controller.signal.aborted) {
          setError(interpolate(de.program.readError, { message: errorMessage(nextError) }));
        }
      });
    return () => controller.abort();
  }, [api, selectedProgramName]);

  const upload = useCallback(
    async (file: File | null) => {
      if (file === null) return;
      setUploading(true);
      try {
        const descriptor = await api.upload(file.name, await file.text());
        setSelectedName(descriptor.name);
        setError(null);
        await refreshPrograms();
      } catch (nextError) {
        setError(interpolate(de.program.uploadError, { message: errorMessage(nextError) }));
      } finally {
        setUploading(false);
      }
    },
    [api, refreshPrograms],
  );

  const deleteProgram = useCallback(async () => {
    if (pendingDelete === null) return;
    try {
      await api.remove(pendingDelete);
      if (selectedProgramName === pendingDelete) {
        setSelectedName(null);
      }
      setPendingDelete(null);
      setError(null);
      await refreshPrograms();
    } catch (nextError) {
      setPendingDelete(null);
      setError(interpolate(de.program.deleteError, { message: errorMessage(nextError) }));
    }
  }, [api, pendingDelete, refreshPrograms, selectedProgramName]);

  const loadSelected = useCallback(() => {
    if (selectedProgramName === null) return;
    void sendCommand('program.load', { name: selectedProgramName }).catch(() => {
      setError(de.program.loadError);
    });
  }, [selectedProgramName, sendCommand]);

  const submitMdi = useCallback(
    (event: FormEvent<HTMLFormElement>) => {
      event.preventDefault();
      const line = mdi.value.trim();
      if (line.length === 0) return;
      void sendCommand('mdi.execute', { line })
        .then((response) => {
          if (response.status === 'accepted') {
            mdi.record(line);
          }
        })
        .catch(() => undefined);
    },
    [mdi, sendCommand],
  );

  return (
    <section aria-label={de.program.title} className="program-view">
      <div className="section-heading">
        <h1>{de.program.title}</h1>
        <label className="file-upload">
          <span>{de.program.uploadHint}</span>
          <input
            accept=".gcode,.nc,.ngc,text/plain"
            aria-label={de.program.upload}
            disabled={uploading}
            onChange={(event) => {
              void upload(event.currentTarget.files?.item(0) ?? null);
              event.currentTarget.value = '';
            }}
            type="file"
          />
        </label>
      </div>

      {error === null ? null : (
        <p className="view-error" role="alert">
          {error}
        </p>
      )}

      <div className="program-view__workspace">
        <section aria-label={de.program.files} className="program-file-list">
          <h2>{de.program.files}</h2>
          {programs.length === 0 ? <p>{de.program.empty}</p> : null}
          <ul>
            {programs.map((program) => (
              <li key={program.name}>
                <TouchButton
                  aria-pressed={program.name === selectedProgramName}
                  className="program-file-list__name"
                  onClick={() => setSelectedName(program.name)}
                >
                  {program.name}
                </TouchButton>
                <TouchButton
                  aria-label={`${de.program.delete}: ${program.name}`}
                  onClick={() => setPendingDelete(program.name)}
                  tone="danger"
                >
                  {de.program.delete}
                </TouchButton>
              </li>
            ))}
          </ul>
          <TouchButton
            disabled={selectedProgramName === null || !availability.load}
            onClick={loadSelected}
            tone="primary"
          >
            {de.program.load}
          </TouchButton>
        </section>

        <section aria-label={de.program.code} className="program-source">
          <h2>{de.program.code}</h2>
          {source === null || source.name !== selectedProgramName ? (
            <p>{de.program.noSelection}</p>
          ) : (
            <ProgramSource
              activeLine={
                selectedProgramName === status?.program.name ? (status?.program.line ?? null) : null
              }
              source={source.text}
            />
          )}
        </section>
      </div>

      <section aria-label={de.program.mdi} className="mdi-panel">
        <h2>{de.program.mdi}</h2>
        <form onSubmit={submitMdi}>
          <label>
            <span>{de.program.mdiLabel}</span>
            <input
              aria-label={de.program.mdiLabel}
              maxLength={254}
              onChange={(event) => mdi.updateValue(event.currentTarget.value)}
              onKeyDown={mdi.onKeyDown}
              placeholder={de.program.mdiPlaceholder}
              value={mdi.value}
            />
          </label>
          <TouchButton
            disabled={!availability.mdi || mdi.value.trim().length === 0}
            tone="primary"
            type="submit"
          >
            {de.program.mdiExecute}
          </TouchButton>
        </form>
        <p>{de.program.mdiHistoryHint}</p>
      </section>

      {pendingDelete === null ? null : (
        <ConfirmDialog
          confirmLabel={de.program.deleteConfirm}
          onCancel={() => setPendingDelete(null)}
          onConfirm={() => void deleteProgram()}
          text={interpolate(de.program.deleteText, { name: pendingDelete })}
          title={de.program.deleteTitle}
        />
      )}
    </section>
  );
}

/** Rendert den unveränderten Text mit seinen physischen Zeilennummern. */
export function ProgramSource({
  activeLine,
  source,
}: {
  activeLine: number | null;
  source: string;
}) {
  return (
    <ol className="program-source__lines">
      {source.split(/\r?\n/).map((line, index) => {
        const lineNumber = index + 1;
        return (
          <li
            className={lineNumber === activeLine ? 'program-source__line--active' : undefined}
            key={lineNumber}
          >
            <code>{line || ' '}</code>
          </li>
        );
      })}
    </ol>
  );
}

function errorMessage(error: unknown): string {
  if (error instanceof ProgramApiError) {
    return error.message;
  }
  return error instanceof Error ? error.message : de.common.unknown;
}
