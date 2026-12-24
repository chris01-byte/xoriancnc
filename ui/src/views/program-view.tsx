import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react';

import { type ProgramApi, ProgramApiError, type ProgramDescriptor } from '../api/program-api';
import type { StatusData } from '../api/protocol';
import { ConfirmDialog } from '../components/confirm-dialog';
import { ProgramSource } from '../components/program-source';
import { SourceNotice } from '../components/source-notice';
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

/** Womit das Bearbeiten begann. */
interface EditedProgram {
  name: string;
  original: string;
}

/** Programmablage, reine G-Code-Anzeige und MDI-Eingabe. */
export function ProgramView({ api, availability, sendCommand, status }: ProgramViewProps) {
  const [programs, setPrograms] = useState<readonly ProgramDescriptor[]>([]);
  const [selectedName, setSelectedName] = useState<string | null>(null);
  /** Zählt Anlässe, den Text neu zu lesen. Unter demselben Namen kann ein anderer stehen. */
  const [readings, setReadings] = useState(0);
  const [source, setSource] = useState<{ name: string; text: string } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [pendingDelete, setPendingDelete] = useState<string | null>(null);
  const [uploading, setUploading] = useState(false);
  const [editing, setEditing] = useState<EditedProgram | null>(null);
  const [overwriting, setOverwriting] = useState<string | null>(null);
  const [draft, setDraft] = useState('');
  const [saveName, setSaveName] = useState('');
  const [checkMessage, setCheckMessage] = useState<string | null>(null);
  const [checkLine, setCheckLine] = useState<number | null>(null);
  const mdi = useMdiHistory();
  const loaded = status?.program ?? null;
  // Ein Entwurf gehört fest zu seinem Programm, was auch immer inzwischen geladen wird.
  const selectedProgramName = editing?.name ?? selectedName ?? loaded?.name ?? null;
  const isLoaded = selectedProgramName !== null && selectedProgramName === loaded?.name;
  // Von einem gelöschten Original gibt es noch die Laufkopie.
  const showsLoaded = isLoaded && loaded?.source === 'deleted';
  // SAFETY: Hervorgehoben wird die Zeile, die gerade fährt. Der Text muss also der geladene sein.
  const loadedVersion = isLoaded ? `${loaded?.checksum}:${loaded?.source}` : null;

  const select = useCallback((name: string) => {
    setSelectedName(name);
    setReadings((count) => count + 1);
  }, []);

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
    const reading = showsLoaded
      ? api.readLoaded(controller.signal)
      : api.read(selectedProgramName, controller.signal);
    void reading
      .then((nextSource) => {
        if (!controller.signal.aborted) {
          setSource({ name: selectedProgramName, text: nextSource });
          setError(null);
        }
      })
      .catch((nextError: unknown) => {
        if (!controller.signal.aborted) {
          setSource(null);
          setError(interpolate(de.program.readError, { message: errorMessage(nextError) }));
        }
      });
    return () => controller.abort();
  }, [api, loadedVersion, readings, selectedProgramName, showsLoaded]);

  const upload = useCallback(
    async (file: File | null) => {
      if (file === null) return;
      setUploading(true);
      try {
        const descriptor = await api.upload(file.name, await file.text());
        select(descriptor.name);
        setError(null);
        await refreshPrograms();
      } catch (nextError) {
        setError(interpolate(de.program.uploadError, { message: errorMessage(nextError) }));
      } finally {
        setUploading(false);
      }
    },
    [api, refreshPrograms, select],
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

  const beginEditing = useCallback(() => {
    if (source === null) return;
    setSaveName(source.name);
    setDraft(source.text);
    setCheckMessage(null);
    setCheckLine(null);
    setEditing({ name: source.name, original: source.text });
  }, [source]);

  const saveDraft = useCallback(
    async (name: string, overwrite = false) => {
      if (editing === null) return;
      setOverwriting(null);
      try {
        if (!overwrite) {
          // Ein anderes Gerät oder ein Upload kann die Datei inzwischen ersetzt haben.
          const stored = await storedText(api, name);
          const expected = name === editing.name ? editing.original : null;
          if (stored !== null && stored !== expected && stored !== draft) {
            setOverwriting(name);
            return;
          }
        }
        await api.upload(name, draft);
        setSource({ name, text: draft });
        select(name);
        setEditing(null);
        await refreshPrograms();
      } catch (nextError) {
        setError(interpolate(de.program.uploadError, { message: errorMessage(nextError) }));
      }
    },
    [api, draft, editing, refreshPrograms, select],
  );

  const checkDraft = useCallback(async () => {
    try {
      await api.checkDraft(saveName, draft);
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
      <SourceNotice canLoad={availability.load} program={loaded} sendCommand={sendCommand} />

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
                  disabled={editing !== null}
                  onClick={() => select(program.name)}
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
            disabled={selectedProgramName === null || editing !== null || !availability.load}
            onClick={loadSelected}
            tone="primary"
          >
            {de.program.load}
          </TouchButton>
          {editing === null ? null : <p>{de.program.finishEditing}</p>}
        </section>

        <section aria-label={de.program.code} className="program-source">
          <h2>{de.program.code}</h2>
          {editing !== null ? (
            <ProgramEditor
              checkLine={checkLine}
              checkMessage={checkMessage}
              draft={draft}
              isLoaded={isLoaded}
              onCheck={() => void checkDraft()}
              onDiscard={() => setEditing(null)}
              onDraft={setDraft}
              onSave={() => void saveDraft(editing.name)}
              onSaveAs={() => void saveDraft(saveName)}
              onSaveName={setSaveName}
              saveName={saveName}
            />
          ) : source === null || source.name !== selectedProgramName ? (
            <p>{de.program.noSelection}</p>
          ) : (
            <>
              {showsLoaded ? <p>{de.program.showsLoaded}</p> : null}
              <ProgramSource
                activeLine={
                  // In einem geänderten Original steht unter dieser Nummer etwas anderes.
                  isLoaded && loaded?.source !== 'changed' ? (loaded?.line ?? null) : null
                }
                source={source.text}
              />
              <TouchButton onClick={beginEditing}>{de.program.edit}</TouchButton>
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
        <ActiveModes gcodes={status?.active_gcodes} />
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
      {overwriting === null ? null : (
        <ConfirmDialog
          confirmLabel={de.program.overwriteConfirm}
          onCancel={() => setOverwriting(null)}
          onConfirm={() => void saveDraft(overwriting, true)}
          text={interpolate(
            overwriting === editing?.name ? de.program.changedMeanwhile : de.program.nameTaken,
            { name: overwriting },
          )}
          title={de.program.overwriteTitle}
        />
      )}
    </section>
  );
}

/**
 * Sagt, wie LinuxCNC die nächste Zeile versteht. In Zoll oder relativ fährt dieselbe Zeile
 * woandershin.
 */
function ActiveModes({ gcodes }: { gcodes: readonly string[] | undefined }) {
  return (
    <div className="mdi-panel__modes">
      <span>
        {de.program.modes}: <output>{gcodes?.join(' ') || de.common.unknown}</output>
      </span>
      {gcodes?.includes('G20') === true ? <strong>{de.program.inches}</strong> : null}
      {gcodes?.includes('G91') === true ? <strong>{de.program.relative}</strong> : null}
    </div>
  );
}

/** Was jetzt unter diesem Namen gespeichert ist, `null`, wenn es ihn nicht gibt. */
async function storedText(api: ProgramApi, name: string): Promise<string | null> {
  try {
    return await api.read(name);
  } catch (error) {
    if (error instanceof ProgramApiError && error.reason === 'not_found') return null;
    throw error;
  }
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
  isLoaded,
  onCheck,
  onDiscard,
  onDraft,
  onSave,
  onSaveAs,
  onSaveName,
  saveName,
}: {
  checkLine: number | null;
  checkMessage: string | null;
  draft: string;
  isLoaded: boolean;
  onCheck: () => void;
  onDiscard: () => void;
  onDraft: (value: string) => void;
  onSave: () => void;
  onSaveAs: () => void;
  onSaveName: (value: string) => void;
  saveName: string;
}) {
  const [search, setSearch] = useState('');
  const [replacement, setReplacement] = useState('');
  const lineCount = Math.max(1, draft.split(/\r?\n/).length);
  const numbersRef = useRef<HTMLPreElement>(null);

  return (
    <div className="program-editor">
      <p>{de.program.unsaved}</p>
      {isLoaded ? <p>{de.program.editingLoaded}</p> : null}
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
        <pre aria-hidden="true" className="program-editor__line-numbers" ref={numbersRef}>
          {checkLine === null || checkLine > lineCount ? (
            lineNumbers(1, lineCount)
          ) : (
            <>
              {lineNumbers(1, checkLine - 1)}
              <span className="program-editor__line-number--error">{`${checkLine}\n`}</span>
              {lineNumbers(checkLine + 1, lineCount)}
            </>
          )}
        </pre>
        <textarea
          aria-label={de.program.code}
          onChange={(event) => onDraft(event.currentTarget.value)}
          onScroll={({ currentTarget }) => {
            if (numbersRef.current !== null) numbersRef.current.scrollTop = currentTarget.scrollTop;
          }}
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
        <TouchButton onClick={onDiscard}>{de.program.discard}</TouchButton>
      </div>
    </div>
  );
}

/** Ein einziger Text statt eines Elements je Zeile, sonst hinge die Seite bei großen Programmen. */
function lineNumbers(from: number, to: number): string {
  let text = '';
  for (let number = from; number <= to; number += 1) text += `${number}\n`;
  return text;
}
