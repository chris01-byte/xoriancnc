import { useCallback, useEffect, useState } from 'react';

import { ProgramApiError, type ProgramApi, type ProgramPreview } from '../api/program-api';
import type { StatusData } from '../api/protocol';
import { ConfirmDialog } from '../components/confirm-dialog';
import { TouchButton } from '../components/touch-button';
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
  // Der Dialog hält fest, wofür er gefragt hat. Gesendet wird genau das.
  const [confirming, setConfirming] = useState<'normal' | 'dry_run' | null>(null);
  const [dryRunSelected, setDryRunSelected] = useState(false);
  const dryRunLocked = isFunctionUnavailable(status, 'dry_run');
  // Eine frühere Auswahl gilt nicht mehr, sobald der Service den Probelauf sperrt.
  const dryRun = dryRunSelected && !dryRunLocked;
  const preview = useProgramPreview(api, status, dryRun);
  const endedEarly = program?.state === 'aborted' || program?.state === 'failed';
  const sendWithoutWaiting = useCallback(
    (action: Parameters<CommandSender>[0], params: Parameters<CommandSender>[1]) => {
      void sendCommand(action, params).catch(() => undefined);
    },
    [sendCommand],
  );

  return (
    <section aria-label={de.execute.title} className="execute-view">
      <div className="section-heading">
        <h1>{de.execute.title}</h1>
        <ProgramFacts program={program} />
      </div>

      <section aria-label={de.execute.preview} className="execute-preview">
        <div className="execute-preview__heading">
          <h2>{de.execute.preview}</h2>
          <PreviewLegend />
        </div>
        {preview.loading ? <p className="view-status">{de.execute.previewLoading}</p> : null}
        {preview.error !== null ? <PreviewError error={preview.error} /> : null}
        {preview.data !== null ? (
          <PreviewCanvas currentLine={program?.line ?? null} preview={preview.data} />
        ) : null}
        {!preview.loading && preview.error === null && preview.data === null ? (
          <p className="view-status">{de.execute.previewUnavailable}</p>
        ) : null}
      </section>

      {readOnly ? (
        <p className="view-status">{de.access.observerHint}</p>
      ) : (
        <section aria-label={de.execute.program} className="execute-controls">
          <div className="execute-controls__buttons">
            <TouchButton
              disabled={!availability.start}
              onClick={() => setConfirming(dryRun ? 'dry_run' : 'normal')}
              tone="primary"
            >
              {de.execute.start}
            </TouchButton>
            <TouchButton
              disabled={!availability.pause}
              onClick={() => sendWithoutWaiting('program.pause', {})}
            >
              {de.execute.pause}
            </TouchButton>
            <TouchButton
              disabled={!availability.resume}
              onClick={() => sendWithoutWaiting('program.resume', {})}
            >
              {de.execute.resume}
            </TouchButton>
            <TouchButton
              disabled={!availability.stop}
              // SAFETY: Ein laufendes Programm wird ohne Bestätigungsdialog sofort gestoppt.
              onClick={() => sendWithoutWaiting('program.stop', {})}
              tone="danger"
            >
              {de.execute.stop}
            </TouchButton>
          </div>
          <label className="single-block-control">
            <input
              checked={program?.single_block ?? false}
              disabled={!availability.singleBlock}
              onChange={(event) =>
                sendWithoutWaiting('program.set_single_block', {
                  enabled: event.currentTarget.checked,
                })
              }
              type="checkbox"
            />
            <span>{de.execute.singleBlock}</span>
          </label>
          <label className="single-block-control">
            <input
              aria-describedby={dryRunLocked ? 'dry-run-locked' : undefined}
              checked={dryRun}
              disabled={!availability.start || dryRunLocked}
              onChange={(event) => setDryRunSelected(event.currentTarget.checked)}
              type="checkbox"
            />
            <span>{de.execute.dryRun}</span>
          </label>
          {dryRunLocked ? (
            <p className="function-locked" id="dry-run-locked">
              {de.execute.dryRunUnavailable}
            </p>
          ) : null}
        </section>
      )}
      {!readOnly && confirming !== null ? (
        <ConfirmDialog
          confirmLabel={de.execute.startConfirm}
          onCancel={() => setConfirming(null)}
          onConfirm={() => {
            // SAFETY: Ein bestätigter Probelauf wird nie zum echten Start. Ist er
            // inzwischen gesperrt, lehnt ihn der Service ab.
            sendWithoutWaiting('program.start', { dry_run: confirming === 'dry_run' });
            setConfirming(null);
            setDryRunSelected(false);
          }}
          text={
            confirming === 'dry_run'
              ? de.execute.dryRunConfirmationText
              : endedEarly
                ? de.execute.startAgainText
                : de.execute.startConfirmationText
          }
          title={
            confirming === 'dry_run'
              ? de.execute.dryRunConfirmationTitle
              : de.execute.startConfirmationTitle
          }
        />
      ) : null}
    </section>
  );
}

function ProgramFacts({ program }: { program: StatusData['program'] | null }) {
  const progress = program?.progress;
  const percent = progress === null || progress === undefined ? null : Math.round(progress * 100);
  return (
    <dl className="program-facts">
      <div>
        <dt>{de.execute.program}</dt>
        <dd>{program?.name ?? de.execute.noProgram}</dd>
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
          <progress aria-label={de.execute.progress} max={1} value={progress ?? 0} />
        </dd>
      </div>
    </dl>
  );
}

function formatRemaining(seconds: number | null, paused: boolean): string {
  if (seconds === null) return de.common.unknown;
  const minutes = Math.round(seconds / 60);
  const value = minutes < 1 ? '~1 min' : `~${minutes} min`;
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

function useProgramPreview(
  api: ProgramApi,
  status: StatusData | null,
  dryRun: boolean,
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
  const programName = status?.program.name ?? null;
  const revision = status?.preview_revision ?? null;
  const activeWcs = status?.active_wcs ?? null;
  const tool = status?.tool.number ?? null;
  const lengthOffsetMm = status?.tool.length_offset_mm ?? null;
  const key = `${programName ?? ''}:${revision ?? ''}:${activeWcs ?? ''}:${tool ?? ''}:${String(lengthOffsetMm)}:${String(dryRun)}`;

  useEffect(() => {
    if (programName === null) {
      return undefined;
    }
    const controller = new AbortController();
    void api
      .preview(programName, { dryRun, signal: controller.signal })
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
    // Der Service erhöht die Revision bei WCS-/Werkzeug-Kontext und program.load.
  }, [api, dryRun, key, programName]);

  const currentSnapshot = snapshot?.key === key ? snapshot : null;
  return {
    data: currentSnapshot?.data ?? null,
    error: currentSnapshot?.error ?? null,
    loading: programName !== null && currentSnapshot === null,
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
