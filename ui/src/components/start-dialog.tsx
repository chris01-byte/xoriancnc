import { useEffect, useRef, useState } from 'react';

import {
  parseProgramCheck,
  type Finding,
  type ProgramCheck,
  type ProgramOrigin,
} from '../api/program-check';
import { axes, type StatusFields } from '../api/protocol';
import type { CommandSender } from '../features/setup/use-continuous-jog';
import { commandReasonText, de, interpolate } from '../i18n/de';
import { formatDuration, formatMillimetres, formatMoment } from '../i18n/format';
import { useCover, useSettled } from '../state/press-guard';
import { TouchButton } from './touch-button';

interface StartDialogProps {
  /** `false`, sobald ein Start laut Status gar nicht mehr möglich ist. */
  canStart: boolean;
  onClose: () => void;
  program: StatusFields['program'] | null;
  sendCommand: CommandSender;
}

/**
 * Prüft das geladene Programm und startet es, wenn der Bediener die Befunde gesehen hat.
 *
 * SAFETY: The greyed-out button is mere comfort, the service refuses such a start itself. No key
 * confirms anything: Whoever held Enter on „Start“ would otherwise start unseen.
 */
export function StartDialog({ canStart, onClose, program, sendCommand }: StartDialogProps) {
  const [attempt, setAttempt] = useState(0);
  const [check, setCheck] = useState<ProgramCheck | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [confirmed, setConfirmed] = useState<ReadonlySet<Finding>>(new Set());
  const [starting, setStarting] = useState(false);
  const dialogRef = useRef<HTMLDivElement>(null);
  const isSettled = useSettled(check?.check_id ?? null);
  useCover();

  useEffect(() => {
    // Sonst bekäme noch der Startknopf darunter die Tasten.
    dialogRef.current?.focus();
  }, [attempt]);

  useEffect(() => {
    // Nicht am Dialog selbst: Lag die Tafel „Keine Verbindung“ darüber, hat er den Fokus verloren.
    const closeWithEscape = ({ key }: KeyboardEvent) => {
      if (key === 'Escape' && !starting) onClose();
    };
    document.addEventListener('keydown', closeWithEscape);
    return () => document.removeEventListener('keydown', closeWithEscape);
  }, [onClose, starting]);

  useEffect(() => {
    let abandoned = false;
    void sendCommand('program.check', {})
      .then((response) => {
        if (abandoned) return;
        if (response.status === 'rejected') {
          setProblem(response.message ?? commandReasonText(response.reason));
          return;
        }
        const result = parseProgramCheck(response.data);
        setCheck(result);
        setProblem(result === null ? de.localErrors.invalidServiceResponse : null);
      })
      .catch(() => {
        if (!abandoned) setProblem(de.localErrors.connectionLost);
      });
    return () => {
      abandoned = true;
    };
  }, [attempt, sendCommand]);

  const checkAgain = () => {
    setCheck(null);
    setProblem(null);
    setConfirmed(new Set());
    setAttempt((count) => count + 1);
  };

  const start = async ({ check_id, findings }: ProgramCheck) => {
    setStarting(true);
    try {
      const codes = new Set(findings.filter(({ severity }) => severity === 'confirm').map(toCode));
      const response = await sendCommand('program.start', {
        check_id,
        mode: 'normal',
        confirmed: [...codes],
      });
      if (response.status === 'accepted') {
        onClose();
        return;
      }
      setCheck(null);
      setProblem(response.message ?? commandReasonText(response.reason));
    } catch {
      // SAFETY: Das Kommando kann noch angekommen sein. Läuft das Programm, schließt sich der
      // Dialog mit dem nächsten Status, siehe `ExecuteView`.
      setCheck(null);
      setProblem(de.start.unclear);
    } finally {
      setStarting(false);
    }
  };

  const toggle = (finding: Finding) => {
    const next = new Set(confirmed);
    if (!next.delete(finding)) next.add(finding);
    setConfirmed(next);
  };
  const isOpen = (finding: Finding) =>
    finding.severity === 'block' || (finding.severity === 'confirm' && !confirmed.has(finding));
  const endedEarly = program?.state === 'aborted' || program?.state === 'failed';
  // Lädt inzwischen ein anderes Gerät etwas, gehören die Zahlen hier trotzdem zum geprüften.
  const name = check?.program ?? program?.name;

  return (
    <div
      aria-label={de.start.title}
      aria-modal="true"
      className="dialog-backdrop"
      ref={dialogRef}
      role="dialog"
      tabIndex={-1}
    >
      <section className="confirm-dialog start-dialog">
        <h2>{name == null ? de.start.title : interpolate(de.start.titleOf, { program: name })}</h2>
        {endedEarly ? <p className="start-dialog__notice">{de.start.endedEarly}</p> : null}
        {program?.loaded_at != null && program.source !== 'unchanged' ? (
          <p className="start-dialog__notice">
            {interpolate(program.source === 'deleted' ? de.source.deleted : de.source.changed, {
              moment: formatMoment(program.loaded_at),
            })}
          </p>
        ) : null}
        {problem !== null ? (
          <p className="view-error" role="alert">
            {problem}
          </p>
        ) : check === null ? (
          <p className="view-status" role="status">
            {de.start.checking}
          </p>
        ) : (
          <>
            <Findings confirmed={confirmed} findings={check.findings} onToggle={toggle} />
            <CheckFacts check={check} />
          </>
        )}
        <div className="confirm-dialog__actions start-dialog__actions">
          <TouchButton onClick={onClose}>{de.setup.cancel}</TouchButton>
          {problem === null ? null : (
            <TouchButton onClick={checkAgain}>{de.start.checkAgain}</TouchButton>
          )}
          <TouchButton
            disabled={
              !canStart || starting || check === null || !isSettled || check.findings.some(isOpen)
            }
            onClick={() => check !== null && void start(check)}
            tone="primary"
          >
            {de.start.confirm}
          </TouchButton>
        </div>
      </section>
    </div>
  );
}

function toCode({ code }: Finding): string {
  return code;
}

function Findings({
  confirmed,
  findings,
  onToggle,
}: {
  confirmed: ReadonlySet<Finding>;
  findings: readonly Finding[];
  onToggle: (finding: Finding) => void;
}) {
  const blocking = findings.filter(({ severity }) => severity === 'block');
  const toConfirm = findings.filter(({ severity }) => severity === 'confirm');
  const notes = findings.filter(({ severity }) => severity === 'note');
  return (
    <>
      {blocking.length + toConfirm.length > 0 ? null : (
        <p className="start-dialog__clean">{de.start.nothingFound}</p>
      )}
      {blocking.length === 0 ? null : (
        <section className="start-dialog__blocking" role="alert">
          <h3>{de.start.blocked}</h3>
          <ul>
            {blocking.map((finding, index) => (
              <li key={index}>{findingText(finding)}</li>
            ))}
          </ul>
        </section>
      )}
      {toConfirm.length === 0 ? null : (
        <fieldset className="start-dialog__confirm">
          <legend>{de.start.toConfirm}</legend>
          {toConfirm.map((finding, index) => (
            <label key={index}>
              <input
                checked={confirmed.has(finding)}
                onChange={() => onToggle(finding)}
                type="checkbox"
              />
              <span>{findingText(finding)}</span>
            </label>
          ))}
        </fieldset>
      )}
      {notes.length === 0 ? null : (
        <section className="start-dialog__notes">
          <h3>{de.start.notes}</h3>
          <ul>
            {notes.map((finding, index) => (
              <li key={index}>{findingText(finding)}</li>
            ))}
          </ul>
        </section>
      )}
    </>
  );
}

function findingText({ line, message }: Finding): string {
  return line === null ? message : interpolate(de.start.findingInLine, { line, message });
}

/** Zahlen, mit denen der Bediener selbst nachsehen kann, ob alles stimmt. */
function CheckFacts({ check }: { check: ProgramCheck }) {
  return (
    <>
      {check.axes === null ? null : (
        <table className="start-dialog__ranges">
          <caption>{de.start.ranges}</caption>
          <thead>
            <tr>
              <th scope="col">{de.start.axis}</th>
              <th scope="col">{de.start.program}</th>
              <th scope="col">{de.start.allowed}</th>
            </tr>
          </thead>
          <tbody>
            {axes.map((axis) => {
              const range = check.axes?.[axis];
              return range === undefined ? null : (
                <tr key={axis}>
                  <th scope="row">{de.axis[axis]}</th>
                  <td>{rangeText(range.min_mm, range.max_mm)}</td>
                  <td>{rangeText(range.travel_min_mm, range.travel_max_mm)}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
      <dl className="start-dialog__facts">
        <div>
          <dt>{de.start.origin}</dt>
          <dd>{originText(check.origin)}</dd>
        </div>
        <div>
          <dt>{de.start.tools}</dt>
          <dd>{toolsText(check)}</dd>
        </div>
        <div>
          <dt>{de.start.duration}</dt>
          <dd>{durationText(check.estimated_seconds)}</dd>
        </div>
      </dl>
    </>
  );
}

function durationText(seconds: number | null): string {
  if (seconds === null) return de.common.unknown;
  // Etwa eine Datei, in der gar kein Programm steht.
  return seconds === 0 ? de.start.nothingMoves : formatDuration(seconds);
}

function rangeText(from: number, to: number): string {
  return interpolate(de.start.range, { from: formatMillimetres(from), to: formatMillimetres(to) });
}

function originText({ wcs, position, rotation_deg, g92_active, changed_at }: ProgramOrigin) {
  const parts = [
    interpolate(de.start.originAt, {
      wcs: wcs.toUpperCase(),
      x: formatMillimetres(position.x),
      y: formatMillimetres(position.y),
      z: formatMillimetres(position.z),
    }),
    changed_at === null
      ? de.start.originUnchanged
      : interpolate(de.start.originChanged, { moment: formatMoment(changed_at) }),
  ];
  if (rotation_deg !== 0) {
    parts.push(interpolate(de.start.originRotated, { angle: formatMillimetres(rotation_deg) }));
  }
  if (g92_active) parts.push(de.start.originShifted);
  return parts.join(', ');
}

function toolsText({ axes: ranges, tools }: ProgramCheck): string {
  if (tools.length === 0) {
    return ranges === null ? de.common.unknown : de.start.noTools;
  }
  return tools
    .map(({ tool, length_mm }) =>
      length_mm === null
        ? interpolate(de.start.missingTool, { tool })
        : interpolate(de.start.tool, { tool, length: formatMillimetres(length_mm) }),
    )
    .join(', ');
}
