import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type Dispatch,
  type SetStateAction,
} from 'react';

import { type ProgramApi, ProgramApiError, type ProgramDescriptor } from '../api/program-api';
import type { StatusData } from '../api/protocol';
import { ConfirmDialog } from '../components/confirm-dialog';
import { LockedDialog } from '../components/locked-dialog';
import { Pane } from '../components/pane';
import { ProgramEditor } from '../components/program-editor';
import { ProgramSource } from '../components/program-source';
import { Softkey, Softkeys } from '../components/softkeys';
import { SourceNotice } from '../components/source-notice';
import { TouchButton } from '../components/touch-button';
import { isEditable, mostEditableLines } from '../features/program/editable';
import { MdiPanel } from '../features/program/mdi-panel';
import { SaveAsDialog } from '../features/program/save-as-dialog';
import type { Mdi } from '../features/program/use-mdi';
import type { CommandSender } from '../features/setup/use-continuous-jog';
import { de, interpolate } from '../i18n/de';
import type { ProgramActionAvailability } from '../state/action-availability';

/** Ein Programm, das gerade jemand bearbeitet. */
export interface ProgramDraft {
  name: string;
  /** Womit das Bearbeiten begann. */
  original: string;
  text: string;
}

interface ProgramViewProps {
  api: ProgramApi;
  availability: ProgramActionAvailability;
  /** Liegt außerhalb der Ansicht, sonst ginge er verloren, sobald jemand sie wechselt. */
  draft: ProgramDraft | null;
  mdi: Mdi;
  onDraft: Dispatch<SetStateAction<ProgramDraft | null>>;
  sendCommand: CommandSender;
  status: StatusData | null;
}

interface CheckResult {
  /** Der Text, der geprüft wurde. Für jeden anderen gilt es nicht. */
  checked: string;
  isValid: boolean;
  line: number | null;
  message: string;
}

/** Programme ablegen, ansehen, bearbeiten und laden, dazu die MDI-Eingabe. */
export function ProgramView({
  api,
  availability,
  draft,
  mdi,
  onDraft,
  sendCommand,
  status,
}: ProgramViewProps) {
  const [programs, setPrograms] = useState<readonly ProgramDescriptor[]>([]);
  const [selectedName, setSelectedName] = useState<string | null>(null);
  /** Zählt Anlässe, den Text neu zu lesen. Unter demselben Namen kann ein anderer stehen. */
  const [readings, setReadings] = useState(0);
  const [source, setSource] = useState<{ name: string; text: string } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [uploading, setUploading] = useState(false);
  const [asking, setAsking] = useState<'delete' | 'discard' | 'saveAs' | 'tooLarge' | null>(null);
  const [overwriting, setOverwriting] = useState<string | null>(null);
  const [latestCheck, setCheck] = useState<CheckResult | null>(null);
  // SAFETY: „Keine Interpreterfehler gefunden“ stood above a line that had been changed since.
  const check = latestCheck !== null && latestCheck.checked === draft?.text ? latestCheck : null;
  const [showsSearch, setShowsSearch] = useState(false);
  const fileInput = useRef<HTMLInputElement>(null);
  const loaded = status?.program ?? null;
  // Ein Entwurf gehört fest zu seinem Programm, was auch immer inzwischen geladen wird.
  const name = draft?.name ?? selectedName ?? loaded?.name ?? null;
  const isLoaded = name !== null && name === loaded?.name;
  // Von einem gelöschten Original gibt es noch die Laufkopie.
  const showsLoaded = isLoaded && loaded?.source === 'deleted';
  // SAFETY: Hervorgehoben wird die Zeile, die gerade fährt. Der Text muss also der geladene sein.
  const loadedVersion = isLoaded ? `${loaded?.checksum}:${loaded?.source}` : null;
  const shown = source !== null && source.name === name ? source : null;
  /**
   * Was jetzt vor dem Bediener liegt, für alles, was erst nach einer Weile fertig wird.
   *
   * SAFETY: On a slow line another program had long been selected when an older upload came back. It
   * took its place, and „In Maschine laden“ loaded the wrong one.
   */
  const present = useRef({ draft, name });
  useEffect(() => {
    present.current = { draft, name };
  }, [draft, name]);

  const select = useCallback((next: string) => {
    setSelectedName(next);
    setReadings((count) => count + 1);
  }, []);

  const fail = (template: string, cause: unknown) =>
    setError(interpolate(template, { message: errorMessage(cause) }));

  const refreshPrograms = useCallback(
    async (signal?: AbortSignal) => {
      try {
        const next = await api.list(signal);
        if (signal?.aborted === true) return;
        setPrograms(next);
        setError(null);
      } catch (cause) {
        if (signal?.aborted !== true) fail(de.program.listError, cause);
      }
    },
    [api],
  );

  useEffect(() => {
    const controller = new AbortController();
    const timer = window.setTimeout(() => void refreshPrograms(controller.signal), 0);
    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [refreshPrograms]);

  useEffect(() => {
    if (name === null) return undefined;
    const controller = new AbortController();
    const { signal } = controller;
    const reading = showsLoaded ? api.readLoaded(signal) : api.read(name, signal);
    reading.then(
      (text) => {
        if (signal.aborted) return;
        setSource({ name, text });
        setError(null);
      },
      (cause: unknown) => {
        if (signal.aborted) return;
        setSource(null);
        fail(de.program.readError, cause);
      },
    );
    return () => controller.abort();
  }, [api, loadedVersion, name, readings, showsLoaded]);

  const upload = async (file: File | null) => {
    if (file === null) return;
    setUploading(true);
    try {
      const descriptor = await api.upload(file.name, await file.text());
      const { current } = present;
      const isSame = current.draft === null && current.name === name;
      if (isSame || current.name === descriptor.name) select(descriptor.name);
      setError(null);
      await refreshPrograms();
    } catch (cause) {
      fail(de.program.uploadError, cause);
    } finally {
      setUploading(false);
    }
  };

  const remove = async (doomed: string) => {
    setAsking(null);
    try {
      await api.remove(doomed);
      setSelectedName(null);
      setError(null);
      await refreshPrograms();
    } catch (cause) {
      fail(de.program.deleteError, cause);
    }
  };

  const load = () => {
    void sendCommand('program.load', { name }).catch(() => setError(de.program.loadError));
  };

  const edit = (next: ProgramDraft | null) => {
    setCheck(null);
    setShowsSearch(false);
    onDraft(next);
  };

  const save = async (target: string, overwrite = false) => {
    if (draft === null) return;
    setAsking(null);
    setOverwriting(null);
    try {
      if (!overwrite) {
        // Ein anderes Gerät oder ein Upload kann die Datei inzwischen ersetzt haben.
        const stored = await storedText(api, target);
        const expected = target === draft.name ? draft.original : null;
        if (stored !== null && stored !== expected && stored !== draft.text) {
          if (present.current.draft?.name === draft.name) setOverwriting(target);
          return;
        }
      }
      const { text: saved } = draft;
      await api.upload(target, saved);
      const { current } = present;
      if (current.draft?.name === draft.name) setSource({ name: target, text: saved });
      if (current.draft?.name === draft.name || current.name === target) select(target);
      // SAFETY: What counts is the draft of this moment. Whoever leaves this view and comes back has a
      // new one before him, and `present` belongs to the old one.
      onDraft((latest) => {
        if (latest?.name !== draft.name) return latest;
        // Was jemand inzwischen getippt hat, ist noch nicht gespeichert.
        return latest.text === saved ? null : { name: target, original: saved, text: latest.text };
      });
      await refreshPrograms();
    } catch (cause) {
      fail(de.program.uploadError, cause);
    }
  };

  const checkDraft = async ({ name: checkedName, text }: ProgramDraft) => {
    try {
      await api.checkDraft(checkedName, text);
      setCheck({ checked: text, isValid: true, line: null, message: de.program.checkValid });
    } catch (cause) {
      const line = cause instanceof ProgramApiError ? cause.line : null;
      const message = errorMessage(cause);
      setCheck({
        checked: text,
        isValid: false,
        line,
        message:
          line === null
            ? interpolate(de.program.checkError, { message })
            : interpolate(de.program.errorLine, { line, message }),
      });
    }
  };

  return (
    <section aria-label={de.program.title} className="program-view">
      {error === null ? null : (
        <p className="note" data-tone="danger" role="alert">
          {error}
        </p>
      )}
      <Pane className="files" title={de.program.files}>
        <ul>
          {programs.map((program) => (
            <li key={program.name}>
              <TouchButton
                aria-pressed={program.name === name}
                disabled={draft !== null}
                onClick={() => select(program.name)}
              >
                {program.name}
              </TouchButton>
            </li>
          ))}
        </ul>
        {programs.length === 0 ? <p className="hint">{de.program.empty}</p> : null}
        {draft === null ? null : <p className="hint">{de.program.finishEditing}</p>}
      </Pane>

      <Pane
        aside={
          <span>
            {draft === null ? name : interpolate(de.program.unsaved, { name: draft.name })}
          </span>
        }
        className="code"
        title={de.program.code}
      >
        {draft === null ? <SourceNotice program={isLoaded ? loaded : null} /> : null}
        {draft === null && showsLoaded ? (
          <p className="note" data-tone="action">
            {de.program.showsLoaded}
          </p>
        ) : null}
        {draft !== null && isLoaded ? (
          <p className="note" data-tone="action">
            {de.program.editingLoaded}
          </p>
        ) : null}
        {check === null ? null : (
          <p
            className="note"
            data-tone={check.isValid ? 'running' : 'danger'}
            role={check.isValid ? 'status' : 'alert'}
          >
            {check.message}
          </p>
        )}
        {draft !== null ? (
          <ProgramEditor
            faultyLine={check?.line ?? null}
            onChange={(text) => onDraft((latest) => latest && { ...latest, text })}
            showsSearch={showsSearch}
            text={draft.text}
          />
        ) : shown === null ? (
          <p className="hint">{de.program.noSelection}</p>
        ) : (
          <ProgramSource
            // In einem geänderten Original steht unter dieser Nummer etwas anderes.
            activeLine={isLoaded && loaded?.source !== 'changed' ? (loaded?.line ?? null) : null}
            source={shown.text}
          />
        )}
      </Pane>

      <MdiPanel canExecute={availability.mdi} gcodes={status?.active_gcodes} mdi={mdi} />

      <input
        accept=".gcode,.nc,.ngc,text/plain"
        aria-label={de.program.upload}
        hidden
        onChange={(event) => {
          void upload(event.currentTarget.files?.item(0) ?? null);
          event.currentTarget.value = '';
        }}
        ref={fileInput}
        type="file"
      />

      <Softkeys>
        {draft === null ? (
          <>
            <Softkey disabled={uploading} onPress={() => fileInput.current?.click()} slot={2}>
              {de.program.upload}
            </Softkey>
            <Softkey
              disabled={shown === null}
              onPress={() => {
                if (shown === null) return;
                if (isEditable(shown.text)) edit({ ...shown, original: shown.text });
                else setAsking('tooLarge');
              }}
              slot={3}
            >
              {de.program.edit}
            </Softkey>
            <Softkey
              disabled={!programs.some((program) => program.name === name)}
              onPress={() => setAsking('delete')}
              slot={4}
            >
              {de.program.delete}
            </Softkey>
          </>
        ) : (
          <>
            <Softkey onPress={() => void checkDraft(draft)} slot={2}>
              {de.program.check}
            </Softkey>
            <Softkey
              aria-pressed={showsSearch}
              onPress={() => setShowsSearch(!showsSearch)}
              slot={3}
            >
              {de.program.searchAndReplace}
            </Softkey>
            <Softkey
              onPress={() => {
                if (draft.text === draft.original) edit(null);
                else setAsking('discard');
              }}
              slot={5}
            >
              {de.program.discard}
            </Softkey>
            <Softkey onPress={() => setAsking('saveAs')} slot={6}>
              {de.program.saveAs}
            </Softkey>
            <Softkey onPress={() => void save(draft.name)} slot={7}>
              {de.program.save}
            </Softkey>
          </>
        )}
        <Softkey
          detail={draft === null ? undefined : de.program.saveFirst}
          disabled={name === null || draft !== null || !availability.load}
          onPress={load}
          slot={8}
        >
          {de.program.load}
        </Softkey>
      </Softkeys>

      {asking === 'delete' && name !== null ? (
        <ConfirmDialog
          confirmLabel={de.program.deleteConfirm}
          onCancel={() => setAsking(null)}
          onConfirm={() => void remove(name)}
          text={interpolate(de.program.deleteText, { name })}
          title={de.program.deleteTitle}
        />
      ) : null}
      {asking === 'tooLarge' ? (
        <LockedDialog
          onClose={() => setAsking(null)}
          reason={interpolate(de.program.tooLarge, { lines: mostEditableLines })}
          title={de.program.edit}
        />
      ) : null}
      {asking === 'discard' && draft !== null ? (
        <ConfirmDialog
          confirmLabel={de.program.discardConfirm}
          onCancel={() => setAsking(null)}
          onConfirm={() => {
            setAsking(null);
            edit(null);
          }}
          text={interpolate(de.program.discardText, { name: draft.name })}
          title={de.program.discardTitle}
        />
      ) : null}
      {asking === 'saveAs' && draft !== null ? (
        <SaveAsDialog
          name={draft.name}
          onCancel={() => setAsking(null)}
          onSave={(target) => void save(target)}
        />
      ) : null}
      {overwriting === null ? null : (
        <ConfirmDialog
          confirmLabel={de.program.overwriteConfirm}
          onCancel={() => setOverwriting(null)}
          onConfirm={() => void save(overwriting, true)}
          text={interpolate(
            overwriting === draft?.name ? de.program.changedMeanwhile : de.program.nameTaken,
            { name: overwriting },
          )}
          title={de.program.overwriteTitle}
        />
      )}
    </section>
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
  return error instanceof Error ? error.message : de.common.unknown;
}
