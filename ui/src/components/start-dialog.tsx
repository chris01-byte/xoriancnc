import { useEffect, useState } from 'react';

import {
  parseProgramCheck,
  type Finding,
  type ProgramCheck,
  type ProgramOrigin,
} from '../api/program-check';
import { axes, type RunMode, type StatusFields } from '../api/protocol';
import type { CommandSender } from '../features/setup/use-continuous-jog';
import { causeText, commandReasonText, de, interpolate } from '../i18n/de';
import { formatDuration, formatMillimetres, formatMoment } from '../i18n/format';
import { useSettled } from '../state/press-guard';
import { Choice } from './choice';
import { Dialog } from './dialog';
import { OtherParts, type Marks } from './other-parts';
import { SourceNotice } from './source-notice';
import { TouchButton } from './touch-button';

interface StartDialogProps {
  /** `false`, sobald ein Start laut Status gar nicht mehr möglich ist. */
  canStart: boolean;
  /** Ein Probelauf: Z bleibt oben gesperrt. */
  isDryRun?: boolean;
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
export function StartDialog({
  canStart,
  isDryRun = false,
  onClose,
  program,
  sendCommand,
}: StartDialogProps) {
  const [attempt, setAttempt] = useState(0);
  const [mode, setMode] = useState<RunMode>(isDryRun ? 'z_locked' : 'normal');
  const [check, setCheck] = useState<ProgramCheck | null>(null);
  /** Ob feststeht, wohin „Sicher anfahren“ führt. Danach bleibt die Wahl stehen. */
  const [canChoose, setCanChoose] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const [confirmed, setConfirmed] = useState<ReadonlySet<Finding>>(new Set());
  /** Welche früheren Teile noch dastehen. Das gilt für jede Prüfung, solange der Dialog offen ist. */
  const [marks, setMarks] = useState<Marks>(new Map());
  const [starting, setStarting] = useState(false);
  const isSettled = useSettled(check?.check_id ?? null);

  useEffect(() => {
    let abandoned = false;
    void sendCommand('program.check', { mode })
      .then((response) => {
        if (abandoned) return;
        if (response.status === 'rejected') {
          setProblem(response.message ?? commandReasonText(response.reason));
          return;
        }
        const answer = parseProgramCheck(response.data);
        // SAFETY: A check for another mode says nothing about this one.
        const result = answer?.mode === mode ? answer : null;
        setCheck(result);
        if (result?.first_cut != null) setCanChoose(true);
        setProblem(result === null ? de.localErrors.invalidServiceResponse : null);
      })
      .catch(() => {
        if (!abandoned) setProblem(de.localErrors.connectionLost);
      });
    return () => {
      abandoned = true;
    };
  }, [attempt, mode, sendCommand]);

  const checkAgain = (next: RunMode) => {
    setMode(next);
    setCheck(null);
    setProblem(null);
    setConfirmed(new Set());
    setAttempt((count) => count + 1);
  };

  /** Der Service vergisst sie, und danach prüft er noch einmal, ohne sie. */
  const forget = async ({ check_id }: ProgramCheck, parts: readonly number[]) => {
    setStarting(true);
    try {
      const response = await sendCommand('program.forget_parts', { check_id, parts });
      if (response.status === 'accepted') {
        checkAgain(mode);
        return;
      }
      setCheck(null);
      setProblem(response.message ?? commandReasonText(response.reason));
    } catch {
      setCheck(null);
      setProblem(de.localErrors.connectionLost);
    } finally {
      setStarting(false);
    }
  };

  const start = async ({ check_id, findings, mode: checkedMode }: ProgramCheck) => {
    setStarting(true);
    try {
      const codes = new Set(findings.filter(({ severity }) => severity === 'confirm').map(toCode));
      const response = await sendCommand('program.start', {
        check_id,
        mode: checkedMode,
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
  // Ein Probelauf hat am Teil nichts getan.
  const endedEarly =
    program?.mode !== 'z_locked' && (program?.state === 'aborted' || program?.state === 'failed');
  // Lädt inzwischen ein anderes Gerät etwas, gehören die Zahlen hier trotzdem zum geprüften.
  const name = check?.program ?? program?.name;
  const [title, titleOf] = isDryRun
    ? [de.start.dryRunTitle, de.start.dryRunTitleOf]
    : [de.start.title, de.start.titleOf];

  return (
    <Dialog
      className="start-dialog"
      content={attempt}
      onCancel={starting ? undefined : onClose}
      title={name == null ? title : interpolate(titleOf, { program: name })}
    >
      {isDryRun ? (
        <>
          <p>{de.start.dryRunText}</p>
          {/* SAFETY: Whoever reads „Probelauf“ believes that nothing can happen. */}
          <p className="note" data-tone="caution">
            {de.start.dryRunDanger}
          </p>
        </>
      ) : null}
      {endedEarly ? (
        <p className="note" data-tone="caution">
          {de.start.endedEarly}
        </p>
      ) : null}
      <SourceNotice program={program} />
      {!canChoose || mode === 'z_locked' ? null : (
        <Approach
          firstCut={check?.first_cut ?? null}
          isDisabled={starting || (check === null && problem === null)}
          mode={mode}
          onChoose={checkAgain}
        />
      )}
      {problem !== null ? (
        <p className="note" data-tone="danger" role="alert">
          {problem}
        </p>
      ) : check === null ? (
        <p role="status">{de.start.checking}</p>
      ) : (
        <>
          <Findings confirmed={confirmed} findings={check.findings} onToggle={toggle} />
          {check.other_parts.length === 0 ? null : (
            <OtherParts
              axes={check.axes}
              marks={marks}
              onMark={setMarks}
              isDisabled={starting || !isSettled}
              onGone={(parts) => void forget(check, parts)}
              parts={check.other_parts}
            />
          )}
          <CheckFacts check={check} />
        </>
      )}
      <div className="dialog__actions">
        {/* SAFETY: The start is already on its way. Whoever cancels now believes that nothing will move. */}
        <TouchButton disabled={starting} onClick={onClose}>
          {de.common.cancel}
        </TouchButton>
        {problem === null ? null : (
          <TouchButton onClick={() => checkAgain(mode)}>{de.start.checkAgain}</TouchButton>
        )}
        <TouchButton
          disabled={
            !canStart || starting || check === null || !isSettled || check.findings.some(isOpen)
          }
          onClick={() => check !== null && void start(check)}
          tone="primary"
        >
          {de.start.confirm[mode]}
        </TouchButton>
      </div>
    </Dialog>
  );
}

interface ApproachProps {
  firstCut: ProgramCheck['first_cut'];
  isDisabled: boolean;
  mode: 'normal' | 'safe_approach';
  onChoose: (mode: RunMode) => void;
}

/**
 * Von hier aus beginnen, oder erst ganz nach oben und über den ersten Schnitt?
 *
 * SAFETY: Each answer is checked on its own, and the sentence below says what moves first.
 */
function Approach({ firstCut, isDisabled, mode, onChoose }: ApproachProps) {
  const place =
    firstCut === null
      ? ''
      : interpolate(de.start.approachPlace, {
          x: formatMillimetres(firstCut.x_mm),
          y: formatMillimetres(firstCut.y_mm),
        });
  return (
    <div className="approach">
      <Choice
        disabled={isDisabled}
        label={de.start.approach}
        // Noch einmal dasselbe ändert nichts, und was schon bestätigt ist, bleibt es.
        onChoose={(one) => one !== mode && onChoose(one)}
        options={(['normal', 'safe_approach'] as const).map((one) => [
          one,
          de.start.approaches[one],
        ])}
        showsLabel
        value={mode}
      />
      <p>{interpolate(de.start.approachText[mode], { place })}</p>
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
        <p className="note" data-tone="running">
          {de.start.nothingFound}
        </p>
      )}
      {blocking.length === 0 ? null : (
        <section className="note" data-tone="danger" role="alert">
          <h3>{de.start.blocked}</h3>
          <ul>
            {blocking.map((finding, index) => (
              <li key={index}>{findingText(finding)}</li>
            ))}
          </ul>
        </section>
      )}
      {toConfirm.length === 0 ? null : (
        <fieldset className="note" data-tone="caution">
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
        <section className="note" data-tone="action">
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
        <table className="ranges">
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
                  <td>
                    {rangeText(range.min_mm, range.max_mm)}
                    {axis === 'z' && check.mode === 'z_locked' ? (
                      <small>{de.start.rangeHeld}</small>
                    ) : null}
                  </td>
                  <td>{rangeText(range.travel_min_mm, range.travel_max_mm)}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
      <dl className="facts">
        <div>
          <dt>{de.start.origin}</dt>
          <dd>{originText(check.origin)}</dd>
        </div>
        <div>
          <dt>{de.start.tools}</dt>
          <dd>{toolsText(check)}</dd>
        </div>
        {check.tool_changes ? (
          <div>
            <dt>{de.start.toolChanges}</dt>
            <dd>{interpolate(de.start.toolChangeCount, { count: check.tool_changes })}</dd>
          </div>
        ) : null}
        <div>
          <dt>{de.start.duration}</dt>
          <dd>{durationText(check)}</dd>
        </div>
      </dl>
    </>
  );
}

function durationText({ estimated_seconds, tool_changes }: ProgramCheck): string {
  if (estimated_seconds === null) return de.common.unknown;
  // Etwa eine Datei, in der gar kein Programm steht.
  if (estimated_seconds === 0) return de.start.nothingMoves;
  const duration = formatDuration(estimated_seconds);
  return tool_changes ? interpolate(de.start.durationWithoutChanges, { duration }) : duration;
}

function rangeText(from: number, to: number): string {
  return interpolate(de.start.range, { from: formatMillimetres(from), to: formatMillimetres(to) });
}

function originText({ wcs, position, rotation_deg, changed_at, changed_by }: ProgramOrigin) {
  const parts = [
    interpolate(de.start.originAt, {
      wcs: wcs.toUpperCase(),
      x: formatMillimetres(position.x),
      y: formatMillimetres(position.y),
      z: formatMillimetres(position.z),
    }),
    changed_at === null || changed_by === null
      ? de.start.originUnchanged
      : interpolate(de.start.originChanged, {
          moment: formatMoment(changed_at),
          cause: causeText(changed_by),
        }),
  ];
  if (rotation_deg !== 0) {
    parts.push(interpolate(de.start.originRotated, { angle: formatMillimetres(rotation_deg) }));
  }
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
