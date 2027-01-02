import { useCallback, useRef } from 'react';

import type {
  CommandResponse,
  StatusData,
  StatusFields,
  ToolEntry,
  ZDoubt,
  ZLock,
} from '../api/protocol';
import { de, interpolate } from '../i18n/de';
import { formatMillimetres, formatPosition, formatWhole } from '../i18n/format';
import { OverrideSlider } from './override-slider';
import { Pane } from './pane';

type OverrideTarget = keyof StatusFields['overrides'];
type OverrideSender = (target: OverrideTarget, value: number) => Promise<CommandResponse>;

interface TechnologyPanelProps {
  /** Ob sich die Overrides gerade verstellen lassen. */
  canOverride: boolean;
  onOverride: OverrideSender;
  /** Beobachter sehen die Werte, aber keinen Regler. */
  readOnly?: boolean;
  status: StatusData | null;
  tools: readonly ToolEntry[] | null;
}

/** Werkzeug, Vorschub und Spindel, wie an Steuerungen üblich unter T, F und S. */
export function TechnologyPanel({
  canOverride,
  onOverride,
  readOnly = false,
  status,
  tools,
}: TechnologyPanelProps) {
  const setLatest = useLatestValue(onOverride);
  const overrides = status?.overrides ?? null;
  const slider = (target: OverrideTarget) => (
    <Override
      isDisabled={!canOverride}
      onSet={(value) => setLatest(target, value)}
      readOnly={readOnly}
      target={target}
      value={overrides?.[target] ?? null}
    />
  );
  return (
    <Pane className="technology" title={de.technology.title}>
      <div className="technology__row">
        <abbr title={de.technology.tool}>T</abbr>
        <ToolFacts
          doubt={status?.position?.z_doubt ?? null}
          lock={status?.z_lock ?? null}
          tool={status?.tool}
          tools={tools}
        />
      </div>
      <div className="technology__row">
        <abbr title={de.technology.feed}>F</abbr>
        <p>
          <output aria-label={de.technology.feed}>
            {status?.feed_rate_set === undefined
              ? de.common.unknown
              : formatWhole(status.feed_rate_set)}
          </output>{' '}
          {de.technology.feedUnit}
        </p>
        {slider('feed')}
      </div>
      <div className="technology__row">
        <abbr title={de.technology.spindle}>S</abbr>
        <SpindleFacts isHeldBack={status?.z_lock != null} spindle={status?.spindle} />
        {slider('spindle')}
      </div>
      <div className="technology__row">
        <abbr title={de.technology.rapid}>G0</abbr>
        <p>{de.technology.rapid}</p>
        {slider('rapid')}
      </div>
    </Pane>
  );
}

function ToolFacts({
  doubt,
  lock,
  tool,
  tools,
}: {
  doubt: ZDoubt | null;
  lock: ZLock | null;
  tool: StatusData['tool'];
  tools: readonly ToolEntry[] | null;
}) {
  if (tool === undefined) return <p>{de.common.unknown}</p>;
  const entry = tools?.find(({ tool: number }) => number === tool.number);
  const doubtful = tool.doubtful_numbers.map((number) =>
    number === 0 ? de.technology.empty : `T${number}`,
  );
  const length = tool.length_offset_active
    ? interpolate(de.technology.length, { length: formatPosition(tool.length_offset_mm) })
    : de.technology.noLength;
  return (
    <p className="technology__tool">
      <output aria-label={de.technology.tool}>{tool.number}</output>{' '}
      {/* SAFETY: LinuxCNC calculates with the old tool, but another one may be in the spindle. */}
      {doubtful.length === 0 ? null : (
        <mark>{interpolate(de.technology.maybe, { tools: doubtful.join(de.technology.or) })}</mark>
      )}{' '}
      {/* SAFETY: LinuxCNC begins with an empty spindle, whatever is in it. */}
      {tool.last_number ? (
        <mark>{interpolate(de.technology.before, { tool: tool.last_number })}</mark>
      ) : null}{' '}
      {tool.number === 0
        ? de.technology.noTool
        : entry === undefined
          ? null
          : interpolate(de.tools.short, {
              type: de.tools.types[entry.type],
              diameter: formatMillimetres(entry.diameter_mm),
            })}
      <small>
        {/* SAFETY: In a dry run the length in force belongs to the tool of the program, not to the
            one in the spindle above. */}
        {lock === null || lock.program_tool === tool.number ? (
          length
        ) : (
          <mark>{interpolate(de.technology.ofTheProgram, { tool: nameOf(lock), length })}</mark>
        )}
        {doubt?.tool === tool.number ? (
          <>
            {' '}
            <mark>
              {interpolate(de.technology.zeroedWith, {
                length: formatPosition(doubt.zeroed_length_mm),
              })}
            </mark>
          </>
        ) : null}
      </small>
    </p>
  );
}

function nameOf({ program_tool: number }: ZLock): string {
  return number === 0 ? de.technology.noTool : `T${number}`;
}

function SpindleFacts({
  isHeldBack,
  spindle,
}: {
  isHeldBack: boolean;
  spindle: StatusData['spindle'];
}) {
  if (spindle === undefined) return <p>{de.common.unknown}</p>;
  const { rpm_actual, rpm_set, stale } = spindle;
  return (
    <p>
      {/* SAFETY: Telemetry freshness is determined only by the service and must never be hidden or
          used as a release. It comes first, the end of a line may be cut off. */}
      {stale ? <mark>{de.technology.stale}</mark> : null}{' '}
      {/* Das Programm schaltet sie ein, und sie bleibt aus. */}
      {isHeldBack ? <mark>{de.technology.heldBack}</mark> : null}{' '}
      <output aria-label={de.technology.spindle}>
        {rpm_actual === null ? de.common.unknown : formatWhole(rpm_actual)}
      </output>{' '}
      {interpolate(de.technology.spindleSet, { set: formatWhole(rpm_set) })}
    </p>
  );
}

interface OverrideProps {
  isDisabled: boolean;
  onSet: (value: number) => void;
  readOnly: boolean;
  target: OverrideTarget;
  /** `null`, solange er nicht zu lesen ist. */
  value: number | null;
}

/** Anteil in Prozent, darunter der Regler. */
function Override({ isDisabled, onSet, readOnly, target, value }: OverrideProps) {
  const label = interpolate(de.technology.override, { name: de.technology[target] });
  return (
    <>
      <output aria-label={label} className="technology__percent">
        {value === null ? de.common.unknown : `${value.toFixed(0)} %`}
      </output>
      {readOnly ? null : (
        <OverrideSlider
          disabled={isDisabled}
          label={label}
          // SAFETY: At 0 % the spindle would stand in the middle of a cut, and the feed would go on.
          minimum={target === 'spindle' ? 50 : 0}
          maximum={target === 'rapid' ? 100 : 200}
          onChange={onSet}
          value={value}
        />
      )}
    </>
  );
}

/**
 * Ein gezogener Regler liefert Dutzende Werte je Sekunde, LinuxCNC braucht für jeden 20 ms. Je
 * Regler ist deshalb höchstens ein Kommando unterwegs. Danach folgt der Wert, bei dem er dann steht.
 */
function useLatestValue(onSet: OverrideSender): (target: OverrideTarget, value: number) => void {
  const underway = useRef(new Map<OverrideTarget, number | null>());
  return useCallback(
    (target, value) => {
      const send = async (next: number) => {
        underway.current.set(target, null);
        try {
          await onSet(target, next);
        } catch {
          // Eine unterbrochene Verbindung zeigt schon das Zustandsfeld.
        }
        const later = underway.current.get(target) ?? null;
        underway.current.delete(target);
        if (later !== null) {
          await send(later);
        }
      };
      if (underway.current.has(target)) {
        underway.current.set(target, value);
      } else {
        void send(value);
      }
    },
    [onSet],
  );
}
