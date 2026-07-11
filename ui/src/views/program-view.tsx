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
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState('');
  const [saveName, setSaveName] = useState('');
  const [checkMessage, setCheckMessage] = useState<string | null>(null);
  const [checkLine, setCheckLine] = useState<number | null>(null);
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

  const beginEditing = useCallback(async () => {
    if (source === null) return;
    const name = source.name === status?.program.name ? workingCopyName(source.name) : source.name;
    try {
      if (name !== source.name) await api.upload(name, source.text);
      setSelectedName(name);
      setSource({ name, text: source.text });
      setSaveName(name);
      setDraft(source.text);
      setEditing(true);
      setCheckMessage(name === source.name ? null : de.program.workingCopy);
      setCheckLine(null);
    } catch (nextError) {
      setError(interpolate(de.program.uploadError, { message: errorMessage(nextError) }));
    }
  }, [api, source, status?.program.name]);

  const saveDraft = useCallback(
    async (name: string) => {
      try {
        await api.upload(name, draft);
        setSource({ name, text: draft });
        setSelectedName(name);
        setEditing(false);
        await refreshPrograms();
      } catch (nextError) {
        setError(interpolate(de.program.uploadError, { message: errorMessage(nextError) }));
      }
    },
    [api, draft, refreshPrograms],
  );

  const checkDraft = useCallback(async () => {
    try {
      await api.upload(saveName, draft);
      await api.preview(saveName);
      setCheckLine(null);
      setCheckMessage(de.program.checkValid);
    } catch (nextError) {
      setCheckLine(nextError instanceof ProgramApiError ? nextError.line : null);
      setCheckMessage(interpolate(de.program.checkError, { message: errorMessage(nextError) }));
    }
  }, [api, draft, saveName]);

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
          ) : editing ? (
            <ProgramEditor
              checkLine={checkLine}
              checkMessage={checkMessage}
              draft={draft}
              onCheck={() => void checkDraft()}
              onDraft={setDraft}
              onSave={() => void saveDraft(source.name)}
              onSaveAs={() => void saveDraft(saveName)}
              onSaveName={setSaveName}
              saveName={saveName}
            />
          ) : (
            <>
              <ProgramSource
                activeLine={
                  selectedProgramName === status?.program.name
                    ? (status?.program.line ?? null)
                    : null
                }
                source={source.text}
              />
              <TouchButton onClick={() => void beginEditing()}>{de.program.edit}</TouchButton>
            </>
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
            <code>
              <HighlightedGCode line={line || ' '} />
            </code>
          </li>
        );
      })}
    </ol>
  );
}

/**
 * Hebt ausschließlich bekannte Schreibweisen hervor. Diese Darstellung
 * bewertet keinen G-Code; die verbindliche Prüfung bleibt beim Service.
 */
function HighlightedGCode({ line }: { line: string }) {
  const parts = line.split(
    /(\([^)]*\)|;.*$|\b[GMN][+-]?\d+(?:\.\d+)?\b|\b[XYZABCUVWFIJKRSPTLHDOQ][+-]?\d*(?:\.\d+)?\b)/i,
  );
  return parts.map((part, index) => {
    if (/^(\([^)]*\)|;)/.test(part)) {
      return (
        <span className="gcode-token gcode-token--comment" key={index}>
          {part}
        </span>
      );
    }
    if (/^[GMN]/i.test(part)) {
      return (
        <span className="gcode-token gcode-token--command" key={index}>
          {part}
        </span>
      );
    }
    if (/^[XYZABCUVWFIJKRSPTLHDOQ]/i.test(part)) {
      return (
        <span className="gcode-token gcode-token--word" key={index}>
          {part}
        </span>
      );
    }
    return part;
  });
}

function errorMessage(error: unknown): string {
  if (error instanceof ProgramApiError) {
    return error.message;
  }
  return error instanceof Error ? error.message : de.common.unknown;
}

function ProgramEditor({
  checkLine,
  checkMessage,
  draft,
  onCheck,
  onDraft,
  onSave,
  onSaveAs,
  onSaveName,
  saveName,
}: {
  checkLine: number | null;
  checkMessage: string | null;
  draft: string;
  onCheck: () => void;
  onDraft: (value: string) => void;
  onSave: () => void;
  onSaveAs: () => void;
  onSaveName: (value: string) => void;
  saveName: string;
}) {
  const [search, setSearch] = useState('');
  const [replacement, setReplacement] = useState('');
  const lineCount = Math.max(1, draft.split(/\r?\n/).length);

  return (
    <div className="program-editor">
      <p>{de.program.unsaved}</p>
      <label>
        <span>{de.program.saveName}</span>
        <input onChange={(event) => onSaveName(event.currentTarget.value)} value={saveName} />
      </label>
      <div className="program-editor__find-replace">
        <label>
          <span>{de.program.search}</span>
          <input onChange={(event) => setSearch(event.currentTarget.value)} value={search} />
        </label>
        <label>
          <span>{de.program.replace}</span>
          <input
            onChange={(event) => setReplacement(event.currentTarget.value)}
            value={replacement}
          />
        </label>
        <TouchButton
          disabled={search.length === 0}
          onClick={() => onDraft(draft.split(search).join(replacement))}
        >
          {de.program.replaceAll}
        </TouchButton>
      </div>
      <div className="program-editor__code">
        <ol aria-hidden="true" className="program-editor__line-numbers">
          {Array.from({ length: lineCount }, (_, index) => (
            <li
              className={index + 1 === checkLine ? 'program-editor__line-number--error' : undefined}
              key={index}
            >
              {index + 1}
            </li>
          ))}
        </ol>
        <textarea
          aria-label={de.program.code}
          onChange={(event) => onDraft(event.currentTarget.value)}
          spellCheck={false}
          value={draft}
        />
      </div>
      <div className="program-editor__highlight" aria-label={de.program.syntaxPreview}>
        <ProgramSource activeLine={checkLine} source={draft} />
      </div>
      {checkMessage !== null ? (
        <p className={checkLine === null ? 'view-status' : 'view-error'}>
          {checkLine === null
            ? checkMessage
            : `${interpolate(de.program.errorLine, { line: checkLine })}: ${checkMessage}`}
        </p>
      ) : null}
      <div className="confirm-dialog__actions">
        <TouchButton onClick={onCheck}>{de.program.check}</TouchButton>
        <TouchButton onClick={onSave} tone="primary">
          {de.program.save}
        </TouchButton>
        <TouchButton onClick={onSaveAs}>{de.program.saveAs}</TouchButton>
      </div>
    </div>
  );
}

function workingCopyName(name: string): string {
  const dot = name.lastIndexOf('.');
  return dot > 0
    ? `${name.slice(0, dot)}-arbeitskopie${name.slice(dot)}`
    : `${name}-arbeitskopie.ngc`;
}
