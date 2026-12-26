import { useCallback, useEffect, useState } from 'react';

import { ProgramApiError, type ProgramApi } from '../api/program-api';
import type { StatusData, StatusFields } from '../api/protocol';
import { BlockDisplay } from '../components/block-display';
import { LockedDialog } from '../components/locked-dialog';
import { Pane } from '../components/pane';
import { Softkey, Softkeys } from '../components/softkeys';
import { SourceNotice } from '../components/source-notice';
import { StartDialog } from '../components/start-dialog';
import type { CommandSender } from '../features/setup/use-continuous-jog';
import { de, interpolate } from '../i18n/de';
import {
  isFunctionUnavailable,
  type ProgramActionAvailability,
} from '../state/action-availability';
import { PreviewCanvas } from '../viz/preview-canvas';

interface ExecuteViewProps {
  api: ProgramApi;
  availability: ProgramActionAvailability;
  /** Zur Ansicht, in der sich ein Programm auswählen lässt. */
  onChooseProgram: () => void;
  readOnly?: boolean;
  sendCommand: CommandSender;
  status: StatusData | null;
}

/** Bahnvorschau, Satzanzeige und alles, was den Programmlauf steuert. */
export function ExecuteView({
  api,
  availability,
  onChooseProgram,
  readOnly = false,
  sendCommand,
  status,
}: ExecuteViewProps) {
  const program = status?.program ?? null;
  const [starting, setStarting] = useState(false);
  const [showsLocked, setShowsLocked] = useState(false);
  const [isResuming, setResuming] = useState(false);
  // Gestartet haben kann es auch ein anderes Gerät oder ein Kommando, dessen Antwort mit der
  // Verbindung verloren ging. Der Dialog hat dann nichts mehr zu fragen.
  if (starting && program?.state === 'active') setStarting(false);
  const checksum = program?.checksum ?? null;
  const preview = useLoaded(
    api.loadedPreview,
    checksum === null ? null : `${checksum}:${status?.preview_revision ?? ''}`,
  );
  const source = useLoaded(api.readLoaded, checksum);
  const send = useCallback(
    (...command: Parameters<CommandSender>) => void sendCommand(...command).catch(() => undefined),
    [sendCommand],
  );

  // SAFETY: One at a time, and it says so. On a slow line nothing seemed to happen, the second one
  // came through later, and the program went on past the next M0.
  const resume = async () => {
    setResuming(true);
    try {
      await sendCommand('program.resume', {});
    } catch {
      // Eine unterbrochene Verbindung zeigt schon das Zustandsfeld.
    } finally {
      setResuming(false);
    }
  };

  return (
    <section aria-label={de.execute.title} className="execute-view">
      <Pane aside={<PreviewLegend />} className="preview" title={de.execute.preview}>
        {preview.loading ? <p className="hint">{de.execute.previewLoading}</p> : null}
        {preview.error === null ? null : <PreviewError error={preview.error} />}
        {preview.data === null ? null : (
          <PreviewCanvas pathIndex={program?.path_index ?? null} preview={preview.data} />
        )}
        {program !== null && checksum === null ? (
          <p className="hint">{de.execute.noProgram}</p>
        ) : null}
      </Pane>
      <Pane
        aside={<span>{program?.name}</span>}
        className="current-blocks"
        title={de.execute.blocks}
      >
        <SourceNotice program={program} />
        {source.data === null ? null : (
          <BlockDisplay activeLine={program?.line ?? null} source={source.data} />
        )}
      </Pane>

      {readOnly ? null : (
        <Softkeys>
          <Softkey
            disabled={!availability.pause}
            onStop={() => send('program.pause', {})}
            shape="pause"
            slot={1}
          >
            {de.execute.pause}
          </Softkey>
          <SingleBlockKey
            canChange={availability.singleBlock}
            onChange={(enabled) => send('program.set_single_block', { enabled })}
            program={program}
          />
          <Softkey onPress={onChooseProgram} slot={3}>
            {de.execute.choose}
          </Softkey>
          <Softkey
            disabled={!availability.load || program?.source !== 'changed'}
            onPress={() => send('program.load', { name: program?.name })}
            slot={4}
          >
            {de.execute.reload}
          </Softkey>
          {isFunctionUnavailable(status, 'dry_run') ? (
            <Softkey detail={de.locked.short} onPress={() => setShowsLocked(true)} slot={5}>
              {de.execute.dryRun}
            </Softkey>
          ) : null}
          {/* SAFETY: Axes and spindle go on at once, without a question before. A tap was enough. */}
          <Softkey
            detail={isResuming ? de.execute.resuming : undefined}
            disabled={!availability.resume || isResuming}
            onHeld={() => void resume()}
            slot={7}
          >
            {de.execute.resume}
          </Softkey>
          <Softkey
            disabled={!availability.start}
            onPress={() => setStarting(true)}
            shape="play"
            slot={8}
          >
            {de.execute.start}
          </Softkey>
        </Softkeys>
      )}

      {starting ? (
        <StartDialog
          canStart={availability.start}
          onClose={() => setStarting(false)}
          program={program}
          sendCommand={sendCommand}
        />
      ) : null}
      {showsLocked ? (
        <LockedDialog
          onClose={() => setShowsLocked(false)}
          reason={de.execute.dryRunUnavailable}
          title={de.execute.dryRun}
        />
      ) : null}
    </section>
  );
}

interface SingleBlockKeyProps {
  canChange: boolean;
  onChange: (enabled: boolean) => void;
  program: StatusFields['program'] | null;
}

/**
 * SAFETY: What cannot be read is shown as neither on nor off, and nobody can change it.
 */
function SingleBlockKey({ canChange, onChange, program }: SingleBlockKeyProps) {
  const isOn = program?.single_block;
  return (
    <Softkey
      aria-pressed={isOn}
      detail={isOn === undefined ? de.common.unknown : isOn ? de.common.on : de.common.off}
      disabled={!canChange || isOn === undefined}
      onPress={() => onChange(isOn !== true)}
      slot={2}
    >
      {de.execute.singleBlock}
    </Softkey>
  );
}

function PreviewLegend() {
  return (
    <ul aria-label={de.execute.legend} className="legend">
      <li data-path="done">{de.execute.completedPath}</li>
      <li data-path="active">{de.execute.currentPath}</li>
      <li data-path="feed">{de.execute.remainingPath}</li>
      <li data-path="rapid">{de.execute.rapidPath}</li>
    </ul>
  );
}

function PreviewError({ error: { line, message } }: { error: ProgramApiError }) {
  return (
    <p className="note" data-tone="danger" role="alert">
      <strong>{de.execute.previewError}</strong>
      <br />
      {line === null ? message : interpolate(de.execute.previewErrorLine, { line, message })}
    </p>
  );
}

interface Loaded<Data> {
  data: Data | null;
  error: ProgramApiError | null;
  loading: boolean;
}

/** Holt etwas zur Laufkopie, und noch einmal, sobald `key` sich ändert. Ohne `key` gibt es nichts. */
function useLoaded<Data>(
  read: (signal?: AbortSignal) => Promise<Data>,
  key: string | null,
): Loaded<Data> {
  const [result, setResult] = useState<{ key: string } & Omit<Loaded<Data>, 'loading'>>();
  useEffect(() => {
    if (key === null) return undefined;
    const controller = new AbortController();
    const show = (data: Data | null, error: ProgramApiError | null) => {
      if (!controller.signal.aborted) setResult({ key, data, error });
    };
    read(controller.signal).then(
      (data) => show(data, null),
      (error: unknown) => show(null, toProgramApiError(error)),
    );
    return () => controller.abort();
  }, [key, read]);
  const current = result !== undefined && result.key === key ? result : null;
  return {
    data: current?.data ?? null,
    error: current?.error ?? null,
    loading: key !== null && current === null,
  };
}

function toProgramApiError(error: unknown): ProgramApiError {
  if (error instanceof ProgramApiError) return error;
  return new ProgramApiError({
    message: error instanceof Error ? error.message : de.execute.previewUnavailable,
    reason: 'internal_error',
    status: 0,
  });
}
