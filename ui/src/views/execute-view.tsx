import { useCallback, useEffect, useState } from 'react';

import { ProgramApiError, type ProgramApi, type ProgramPreview } from '../api/program-api';
import type { StatusData, StatusFields } from '../api/protocol';
import { SourceNotice } from '../components/source-notice';
import { StartDialog } from '../components/start-dialog';
import { StopButton } from '../components/stop-button';
import { TouchButton } from '../components/touch-button';
import type { CommandSender } from '../features/setup/use-continuous-jog';
import { de, interpolate } from '../i18n/de';
import { formatDuration } from '../i18n/format';
import {
  isFunctionUnavailable,
  type ProgramActionAvailability,
} from '../state/action-availability';
import { PreviewCanvas } from '../viz/preview-canvas';

interface ExecuteViewProps {
  api: ProgramApi;
  availability: ProgramActionAvailability;
  sendCommand: CommandSender;
  status: StatusData | null;
  readOnly?: boolean;
}

/** Zeigt die Service-Vorschau und die Programmlauf-Bedienelemente. */
export function ExecuteView({
  api,
  availability,
  sendCommand,
  status,
  readOnly = false,
}: ExecuteViewProps) {
  const program = status?.program ?? null;
  const [starting, setStarting] = useState(false);
  // SAFETY: Läuft das Programm, muss „Stopp“ zu sehen sein. Gestartet haben kann es auch ein anderes
  // Gerät oder ein Kommando, dessen Antwort mit der Verbindung verloren ging.
  if (starting && program?.state === 'active') setStarting(false);
  const preview = useLoadedPreview(api, status);
  const sendWithoutWaiting = useCallback(
    (action: Parameters<CommandSender>[0], params: Parameters<CommandSender>[1]) => {
      void sendCommand(action, params).catch(() => undefined);
    },
    [sendCommand],
  );

  return (
    <section aria-label={de.execute.title} className="execute-view">
      <h1>{de.execute.title}</h1>
      {/* SAFETY: Über „Stopp“ steht nichts, was erscheint, verschwindet oder seine Größe ändert. Sonst
          läge der Knopf beim Zudrücken woanders, und das ausgerechnet beim Start. */}
      {readOnly ? (
        <p className="view-status">{de.access.observerHint}</p>
      ) : (
        <section aria-label={de.execute.program} className="execute-controls">
          <div className="execute-controls__buttons">
            <TouchButton
              disabled={!availability.start}
              onClick={() => setStarting(true)}
              tone="primary"
            >
              {de.execute.start}
            </TouchButton>
            <StopButton
              disabled={!availability.pause}
              onStop={() => sendWithoutWaiting('program.pause', {})}
              tone="default"
            >
              {de.execute.pause}
            </StopButton>
            <TouchButton
              disabled={!availability.resume}
              onClick={() => sendWithoutWaiting('program.resume', {})}
            >
              {de.execute.resume}
            </TouchButton>
            <StopButton
              disabled={!availability.stop}
              // SAFETY: Ein laufendes Programm wird ohne Bestätigungsdialog sofort gestoppt.
              onStop={() => sendWithoutWaiting('program.stop', {})}
            >
              {de.execute.stop}
            </StopButton>
          </div>
          <label className="single-block-control">
            <input
              checked={program?.single_block ?? false}
              // SAFETY: What cannot be read is shown as neither on nor off, and nobody can change it.
              disabled={!availability.singleBlock || program === null}
              onChange={(event) =>
                sendWithoutWaiting('program.set_single_block', {
                  enabled: event.currentTarget.checked,
                })
              }
              ref={(input) => {
                if (input !== null) input.indeterminate = program === null;
              }}
              type="checkbox"
            />
            <span>{de.execute.singleBlock}</span>
          </label>
          {isFunctionUnavailable(status, 'dry_run') ? (
            <p className="function-locked">{de.execute.dryRunUnavailable}</p>
          ) : null}
        </section>
      )}
      <SourceNotice
        canLoad={availability.load && !readOnly}
        program={program}
        sendCommand={sendCommand}
      />
      <ProgramFacts program={program} />

      <section aria-label={de.execute.preview} className="execute-preview">
        <div className="execute-preview__heading">
          <h2>{de.execute.preview}</h2>
          <PreviewLegend />
        </div>
        {preview.loading ? <p className="view-status">{de.execute.previewLoading}</p> : null}
        {preview.error !== null ? <PreviewError error={preview.error} /> : null}
        {preview.data !== null ? (
          <PreviewCanvas pathIndex={program?.path_index ?? null} preview={preview.data} />
        ) : null}
        {!preview.loading && preview.error === null && preview.data === null ? (
          <p className="view-status">{de.execute.previewUnavailable}</p>
        ) : null}
      </section>

      {!readOnly && starting ? (
        <StartDialog
          canStart={availability.start}
          onClose={() => setStarting(false)}
          program={program}
          sendCommand={sendCommand}
        />
      ) : null}
    </section>
  );
}

function ProgramFacts({ program }: { program: StatusFields['program'] | null }) {
  const progress = program?.progress;
  const percent = progress === null || progress === undefined ? null : Math.round(progress * 100);
  return (
    <dl className="program-facts">
      <div>
        <dt>{de.execute.program}</dt>
        <dd>{program === null ? de.common.unknown : (program.name ?? de.execute.noProgram)}</dd>
      </div>
      <div>
        <dt>{de.execute.state}</dt>
        <dd>{program === null ? de.common.unknown : de.programState[program.state]}</dd>
      </div>
      <div>
        <dt>{de.execute.remaining}</dt>
        <dd>
          {formatRemaining(program?.remaining_seconds ?? null, program?.remaining_paused ?? false)}
        </dd>
      </div>
      <div>
        <dt>{de.execute.line}</dt>
        <dd>{formatLine(program?.line ?? null, program?.total_lines ?? null)}</dd>
      </div>
      <div>
        <dt>{de.execute.progress}</dt>
        <dd>
          {percent === null ? de.common.unknown : `${percent} %`}
          <progress
            aria-label={de.execute.progress}
            hidden={percent === null}
            max={1}
            value={progress ?? 0}
          />
        </dd>
      </div>
    </dl>
  );
}

function formatRemaining(seconds: number | null, paused: boolean): string {
  if (seconds === null) return de.common.unknown;
  const value = formatDuration(seconds);
  return paused ? `${value} · ${de.execute.remainingPaused}` : value;
}

function PreviewLegend() {
  return (
    <ul aria-label={de.execute.preview} className="preview-legend">
      <li className="preview-legend__item preview-legend__item--completed">
        {de.execute.completedPath}
      </li>
      <li className="preview-legend__item preview-legend__item--active">
        {de.execute.currentPath}
      </li>
      <li className="preview-legend__item preview-legend__item--remaining">
        {de.execute.remainingPath}
      </li>
      <li className="preview-legend__item preview-legend__item--feed">{de.execute.feedPath}</li>
      <li className="preview-legend__item preview-legend__item--rapid">{de.execute.rapidPath}</li>
    </ul>
  );
}

function PreviewError({ error }: { error: ProgramApiError }) {
  const text =
    error.line === null
      ? interpolate(de.execute.previewErrorText, { message: error.message })
      : interpolate(de.execute.previewErrorLine, { line: error.line, message: error.message });
  return (
    <p className="view-error" role="alert">
      <strong>{de.execute.previewError}</strong> {text}
    </p>
  );
}

function formatLine(line: number | null, totalLines: number | null): string {
  if (line === null || totalLines === null) {
    return de.common.unknown;
  }
  return `${line} / ${totalLines}`;
}

/** Lädt die Vorschau der Laufkopie neu, sobald der Service eine andere Nummer nennt. */
function useLoadedPreview(
  api: ProgramApi,
  status: StatusData | null,
): {
  data: ProgramPreview | null;
  error: ProgramApiError | null;
  loading: boolean;
} {
  const [snapshot, setSnapshot] = useState<{
    key: string;
    data: ProgramPreview | null;
    error: ProgramApiError | null;
  } | null>(null);
  const checksum = status?.program?.checksum ?? null;
  const key = `${checksum ?? ''}:${status?.preview_revision ?? ''}`;

  useEffect(() => {
    if (checksum === null) {
      return undefined;
    }
    const controller = new AbortController();
    void api
      .loadedPreview(controller.signal)
      .then((nextPreview) => {
        if (!controller.signal.aborted) {
          setSnapshot({ key, data: nextPreview, error: null });
        }
      })
      .catch((nextError: unknown) => {
        if (!controller.signal.aborted) {
          setSnapshot({ key, data: null, error: toProgramApiError(nextError) });
        }
      });
    return () => controller.abort();
  }, [api, checksum, key]);

  const currentSnapshot = snapshot?.key === key ? snapshot : null;
  return {
    data: currentSnapshot?.data ?? null,
    error: currentSnapshot?.error ?? null,
    loading: checksum !== null && currentSnapshot === null,
  };
}

function toProgramApiError(error: unknown): ProgramApiError {
  if (isProgramApiError(error)) {
    return error;
  }
  return new ProgramApiError({
    message: error instanceof Error ? error.message : de.execute.previewUnavailable,
    reason: 'internal_error',
    status: 0,
  });
}

function isProgramApiError(error: unknown): error is ProgramApiError {
  return error instanceof Error && error.name === 'ProgramApiError';
}
