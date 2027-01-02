import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type Dispatch,
  type SetStateAction,
} from 'react';

import {
  type FirstCut,
  type ProgramApi,
  ProgramApiError,
  type ProgramDescriptor,
} from '../api/program-api';
import type { StatusData } from '../api/protocol';
import { isMissing, isOutdated, unseenVersion, type StoredText } from '../api/stored-text';
import { ConfirmDialog } from '../components/confirm-dialog';
import { LockedDialog } from '../components/locked-dialog';
import { Pane } from '../components/pane';
import { ProgramEditor } from '../components/program-editor';
import { ProgramSource } from '../components/program-source';
import { Softkey, Softkeys } from '../components/softkeys';
import { SourceNotice } from '../components/source-notice';
import { TouchButton } from '../components/touch-button';
import type { ProgramDraft } from '../features/program/draft';
import { isEditable, mostEditableLines } from '../features/program/editable';
import { MdiPanel } from '../features/program/mdi-panel';
import { toProgramName } from '../features/program/program-name';
import { SaveAsDialog } from '../features/program/save-as-dialog';
import type { Mdi } from '../features/program/use-mdi';
import type { CommandSender } from '../features/setup/use-continuous-jog';
import { de, interpolate } from '../i18n/de';
import { formatMillimetres } from '../i18n/format';
import type { ProgramActionAvailability } from '../state/action-availability';

interface ProgramViewProps {
  api: ProgramApi;
  availability: ProgramActionAvailability;
  /** Liegt außerhalb der Ansicht, sonst ginge er verloren, sobald jemand sie wechselt. */
  draft: ProgramDraft | null;
  mdi: Mdi;
  onDraft: Dispatch<SetStateAction<ProgramDraft | null>>;
  /** Etwas Verlangtes ging nicht, und der Bediener sieht schon eine andere Ansicht. */
  onFailure(message: string): void;
  sendCommand: CommandSender;
  status: StatusData | null;
}

interface CheckResult {
  /** Der Text, der geprüft wurde. Für jeden anderen gilt es nicht. */
  checked: string;
  firstCut: FirstCut | null;
  isValid: boolean;
  line: number | null;
  message: string;
}

/** Ein Text unterwegs in die Ablage. */
interface Upload {
  name: string;
  text: string;
}

/** Was es unter diesem Namen schon gibt und was niemand gesehen hat, bevor er danach gefragt ist. */
interface Unseen {
  name: string;
  version: string;
}

/** Programme ablegen, ansehen, bearbeiten und laden, dazu die MDI-Eingabe. */
export function ProgramView({
  api,
  availability,
  draft,
  mdi,
  onDraft,
  onFailure,
  sendCommand,
  status,
}: ProgramViewProps) {
  const [programs, setPrograms] = useState<readonly ProgramDescriptor[]>([]);
  const [selectedName, setSelectedName] = useState<string | null>(null);
  /** Zählt Anlässe, den Text neu zu lesen. Unter demselben Namen kann ein anderer stehen. */
  const [readings, setReadings] = useState(0);
  const [source, setSource] = useState<({ name: string } & StoredText) | null>(null);
  /** Dieses kann der Service nicht lesen. Zu löschen ist es trotzdem, in genau dieser Fassung. */
  const [unreadable, setUnreadable] = useState<
    (Omit<StoredText, 'text'> & { name: string }) | null
  >(null);
  /** Was der Bediener zuletzt verlangt hat und nicht ging. Es gilt, bis er das Nächste verlangt. */
  const [error, setError] = useState<string | null>(null);
  // Jedes für sich: Kam danach die Liste oder ein später Text, verschwand sonst auch, warum nichts
  // gespeichert ist.
  const [readError, setReadError] = useState<string | null>(null);
  const [listError, setListError] = useState<string | null>(null);
  const problem = error ?? readError ?? listError;
  const [uploading, setUploading] = useState(false);
  /** Der Entwurf ist unterwegs. Ein zweites Mal gälte das erste als fremde Änderung. */
  const [saving, setSaving] = useState(false);
  /** Was von diesem Entwurf schon unterwegs war, ohne dass eine Antwort kam. Vielleicht steht es da. */
  const unanswered = useRef<readonly Upload[]>([]);
  const [asking, setAsking] = useState<'discard' | 'saveAs' | 'tooLarge' | null>(null);
  /** Hier stünde danach der Entwurf oder, mit `file`, die hochgeladene Datei. */
  const [overwriting, setOverwriting] = useState<(Unseen & { file?: Upload }) | null>(null);
  /** Was gelöscht werden soll. `isNew`: Erst beim Löschen kam heraus, dass es sich geändert hat. */
  const [doomed, setDoomed] = useState<{
    name: string;
    version: string | null;
    isNew?: true;
  } | null>(null);
  /** Eine Datei, deren Name hier nicht geht. */
  const [nameless, setNameless] = useState<Upload | null>(null);
  const [latestCheck, setCheck] = useState<CheckResult | null>(null);
  // SAFETY: „Keine Interpreterfehler gefunden“ stood above a line that had been changed since.
  const check = latestCheck !== null && latestCheck.checked === draft?.text ? latestCheck : null;
  const [showsSearch, setShowsSearch] = useState(false);
  const [jump, setJump] = useState<{ line: number } | null>(null);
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
  /** Ob der Bediener diese Ansicht noch vor sich hat. */
  const isShown = useRef(true);
  useEffect(() => {
    isShown.current = true;
    return () => {
      isShown.current = false;
    };
  }, []);

  /**
   * Meldet, was nach dem Wechsel der Ansicht nicht mehr zu sehen wäre.
   *
   * SAFETY: The file had a name that was taken, and nobody learned that the service refused it.
   * „Neu laden“ then loaded the old program.
   */
  const tellElsewhere = (told: string, unseen: string, name: string, cause: unknown): boolean => {
    if (isShown.current) return false;
    const message = unseenVersion(cause) === null ? errorMessage(cause) : unseen;
    onFailure(interpolate(told, { message, name }));
    return true;
  };

  const select = useCallback((next: string) => {
    setSelectedName(next);
    setReadings((count) => count + 1);
    setError(null);
  }, []);

  const fail = (template: string, cause: unknown) => setError(failure(template, cause));

  const refreshPrograms = useCallback(
    async (signal?: AbortSignal) => {
      try {
        const next = await api.list(signal);
        if (signal?.aborted === true) return;
        setPrograms(next);
        setListError(null);
      } catch (cause) {
        if (signal?.aborted !== true) setListError(failure(de.program.listError, cause));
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
    // Von der Laufkopie ist nichts gespeichert. Wer sie speichert, legt das Programm neu an.
    const reading = showsLoaded
      ? api.readLoaded(signal).then((text) => ({ text, version: null }))
      : api.read(name, signal);
    reading.then(
      (stored) => {
        if (signal.aborted) return;
        setSource({ name, ...stored });
        setUnreadable(null);
        setReadError(null);
      },
      (cause: unknown) => {
        if (signal.aborted) return;
        setSource(null);
        // Ohne Antwort weiß niemand, was dort steht.
        const isAnswered = cause instanceof ProgramApiError && cause.status > 0;
        setUnreadable(isAnswered ? { name, version: cause.version } : null);
        setReadError(failure(de.program.readError, cause));
      },
    );
    return () => controller.abort();
  }, [api, loadedVersion, name, readings, showsLoaded]);

  const choose = async (file: File | null) => {
    if (file === null) return;
    try {
      const chosen = { name: file.name, text: await file.text() };
      if (toProgramName(file.name) === file.name) await upload(chosen, null);
      else setNameless(chosen);
    } catch (cause) {
      fail(de.program.uploadError, cause);
    }
  };

  /** Legt eine Datei ab. Gibt es den Namen schon, fragt die Ansicht zuerst (B-40). */
  const upload = async (file: Upload, seen: string | null) => {
    setNameless(null);
    setOverwriting(null);
    setError(null);
    setUploading(true);
    try {
      await saveText(api, file, seen);
      const { current } = present;
      const isSame = current.draft === null && current.name === name;
      if (isSame || current.name === file.name) select(file.name);
      void refreshPrograms();
    } catch (cause) {
      if (tellElsewhere(de.program.notStored, de.program.takenThere, file.name, cause)) return;
      const [version, line] = [unseenVersion(cause), lineOf(cause)];
      if (version !== null) setOverwriting({ name: file.name, version, file });
      else if (line === null) fail(de.program.uploadError, cause);
      else {
        const message = interpolate(de.program.inLine, { line, message: errorMessage(cause) });
        setError(interpolate(de.program.uploadError, { message }));
      }
    } finally {
      setUploading(false);
    }
  };

  const remove = async ({ name: removed, version }: { name: string; version: string | null }) => {
    setDoomed(null);
    setError(null);
    try {
      await api.remove(removed, version);
    } catch (cause) {
      const present = unseenVersion(cause);
      const { changedThere, notDeleted } = de.program;
      if (!isMissing(cause) && tellElsewhere(notDeleted, changedThere, removed, cause)) return;
      if (present !== null) {
        // Wer jetzt abbricht, sieht, was inzwischen dort steht.
        setReadings((count) => count + 1);
        setDoomed({ name: removed, version: present, isNew: true });
        return;
      }
      // Hat es jemand anderes schon gelöscht, ist es auch weg.
      if (!isMissing(cause)) {
        fail(de.program.deleteError, cause);
        return;
      }
    }
    // Nur wenn inzwischen niemand ein anderes gewählt hat.
    setSelectedName((current) => (current === removed ? null : current));
    await refreshPrograms();
  };

  const load = () => {
    setError(null);
    void sendCommand('program.load', { name }).catch(() => setError(de.program.loadError));
  };

  const edit = (next: ProgramDraft | null) => {
    unanswered.current = [];
    setError(null);
    setCheck(null);
    setShowsSearch(false);
    onDraft(next);
  };

  /** Speichert den Entwurf. `seen` ist die Fassung, die er ersetzt. */
  const save = async (target: string, seen: string | null) => {
    if (draft === null) return;
    setAsking(null);
    setOverwriting(null);
    setError(null);
    setSaving(true);
    const { text: saved } = draft;
    const next = { name: target, text: saved };
    try {
      const version = await saveDraft(api, next, seen, unanswered.current);
      unanswered.current = [];
      const { current } = present;
      if (current.draft?.name === draft.name) setSource({ name: target, text: saved, version });
      if (current.draft?.name === draft.name || current.name === target) select(target);
      // SAFETY: What counts is the draft of this moment. Whoever leaves this view and comes back has a
      // new one before him, and `present` belongs to the old one.
      onDraft((latest) => {
        if (latest?.name !== draft.name) return latest;
        // Was jemand inzwischen getippt hat, ist noch nicht gespeichert.
        const rest = { name: target, original: saved, text: latest.text, version };
        return latest.text === saved ? null : rest;
      });
      void refreshPrograms();
    } catch (cause) {
      if (cause instanceof ProgramApiError && cause.status === 0) {
        unanswered.current = [...unanswered.current, next];
      }
      if (tellElsewhere(de.program.notStored, de.program.takenThere, target, cause)) return;
      const version = unseenVersion(cause);
      if (version === null) {
        if (lineOf(cause) === null) fail(de.program.uploadError, cause);
        else setCheck(refusal(saved, cause));
      } else if (present.current.draft?.name === draft.name) {
        setOverwriting({ name: target, version });
      }
    } finally {
      setSaving(false);
    }
  };

  const checkDraft = async ({ name: checkedName, text }: ProgramDraft) => {
    try {
      const firstCut = await api.checkDraft(checkedName, text);
      const message = `${de.program.checkValid} ${firstCutText(firstCut)}`;
      setCheck({ checked: text, firstCut, isValid: true, line: null, message });
    } catch (cause) {
      setCheck(refusal(text, cause));
    }
  };

  return (
    <section aria-label={de.program.title} className="program-view">
      {problem === null ? null : (
        <p className="note" data-tone="danger" role="alert">
          {problem}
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
            {draft === null || draft.text === draft.original
              ? name
              : interpolate(de.program.unsaved, { name: draft.name })}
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
          <div
            className="note code-check"
            data-tone={check.isValid ? 'running' : 'danger'}
            role={check.isValid ? 'status' : 'alert'}
          >
            <p>{check.message}</p>
            {check.firstCut === null ? null : (
              <ShowLine line={check.firstCut.line} onShow={setJump} />
            )}
          </div>
        )}
        {draft !== null ? (
          <ProgramEditor
            faultyLine={check?.line ?? null}
            jump={jump}
            label={de.program.code}
            markedLine={check?.firstCut?.line ?? null}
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
          void choose(event.currentTarget.files?.item(0) ?? null);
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
              disabled={
                !programs.some((program) => program.name === name) ||
                // Erst ansehen: Gelöscht wird nur, was hier steht, außer es lässt sich nicht lesen.
                (shown === null && unreadable?.name !== name)
              }
              onPress={() => {
                if (name !== null)
                  setDoomed({ name, version: (shown ?? unreadable)?.version ?? null });
              }}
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
            <Softkey disabled={saving} onPress={() => setAsking('saveAs')} slot={6}>
              {de.program.saveAs}
            </Softkey>
            <Softkey
              disabled={saving}
              onPress={() => void save(draft.name, draft.version)}
              slot={7}
            >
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

      {doomed === null ? null : (
        <ConfirmDialog
          confirmLabel={de.program.deleteConfirm}
          onCancel={() => setDoomed(null)}
          onConfirm={() => void remove(doomed)}
          text={interpolate(
            doomed.isNew === true ? de.program.deleteChanged : de.program.deleteText,
            { name: doomed.name },
          )}
          title={de.program.deleteTitle}
        />
      )}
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
          onSave={(target) => void save(target, target === draft.name ? draft.version : null)}
        />
      ) : null}
      {nameless === null ? null : (
        <SaveAsDialog
          hint={interpolate(de.program.nameRefused, { name: nameless.name })}
          name={toProgramName(nameless.name)}
          onCancel={() => setNameless(null)}
          onSave={(target) => void upload({ ...nameless, name: target }, null)}
        />
      )}
      {overwriting === null ? null : (
        <ConfirmDialog
          confirmLabel={de.program.overwriteConfirm}
          onCancel={() => setOverwriting(null)}
          onConfirm={() => {
            // Genau das, wonach gefragt war. Kam schon wieder etwas dazwischen, kommt die Frage neu.
            const { file, name: target, version } = overwriting;
            void (file === undefined ? save(target, version) : upload(file, version));
          }}
          text={interpolate(
            overwriting.file === undefined && overwriting.name === draft?.name
              ? de.program.changedMeanwhile
              : de.program.nameTaken,
            { name: overwriting.name },
          )}
          title={de.program.overwriteTitle}
        />
      )}
    </section>
  );
}

function ShowLine({ line, onShow }: { line: number; onShow: (jump: { line: number }) => void }) {
  return (
    <TouchButton onClick={() => onShow({ line })}>
      {interpolate(de.program.showLine, { line })}
    </TouchButton>
  );
}

const failure = (template: string, cause: unknown) =>
  interpolate(template, { message: errorMessage(cause) });

/**
 * Speichert einen Text und nennt seine neue Fassung. Hat inzwischen jemand gelöscht, was er ersetzen
 * soll, legt er ihn neu an: Verloren geht dabei nichts.
 */
async function saveText(
  api: ProgramApi,
  { name, text }: Upload,
  seen: string | null,
): Promise<string | null> {
  try {
    return await api.save(name, text, seen);
  } catch (cause) {
    const isGone =
      cause instanceof ProgramApiError && cause.reason === isOutdated && cause.version === null;
    if (!isGone || seen === null) throw cause;
    return api.save(name, text, null);
  }
}

/**
 * Speichert den Entwurf. Steht dort, was er vorhin selbst geschickt hat, ging nur die Antwort verloren,
 * und niemand anderes hat etwas geändert.
 */
async function saveDraft(
  api: ProgramApi,
  next: Upload,
  seen: string | null,
  unanswered: readonly Upload[],
): Promise<string | null> {
  try {
    return await saveText(api, next, seen);
  } catch (cause) {
    const own = unanswered.filter(({ name }) => name === next.name);
    if (unseenVersion(cause) === null || own.length === 0) throw cause;
    const there = await api.read(next.name);
    if (!own.some(({ text }) => text === there.text)) throw cause;
    return api.save(next.name, next.text, there.version);
  }
}

/** Was an einem Text nicht stimmt, und in welcher Zeile. */
function refusal(checked: string, cause: unknown): CheckResult {
  const [line, message] = [lineOf(cause), errorMessage(cause)];
  return {
    checked,
    firstCut: null,
    isValid: false,
    line,
    message:
      line === null
        ? interpolate(de.program.checkError, { message })
        : interpolate(de.program.errorLine, { line, message }),
  };
}

function lineOf(cause: unknown): number | null {
  return cause instanceof ProgramApiError ? cause.line : null;
}

function firstCutText(place: FirstCut | null): string {
  if (place === null) return de.program.noCut;
  return interpolate(de.program.firstCut, {
    line: place.line,
    wcs: place.wcs.toUpperCase(),
    x: formatMillimetres(place.x_mm),
    y: formatMillimetres(place.y_mm),
  });
}

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : de.common.unknown;
}
