import { useMemo, useState } from 'react';

import type { Axis, ProbeParameters, StatusData, ToolEntry } from '../api/protocol';
import { axes } from '../api/protocol';
import { commandReasonText, de, interpolate } from '../i18n/de';
import type { CommandSender } from '../features/setup/use-continuous-jog';
import type { Message } from '../state/machine-store';
import { useSettled } from '../state/press-guard';
import { Dialog } from './dialog';
import { StopButton } from './stop-button';
import { TouchButton } from './touch-button';

export type ProbeDialogKind = 'edge' | 'corner' | 'bore' | 'tool_length';

interface ProbeDialogProps {
  kind: ProbeDialogKind;
  messages: readonly Message[];
  onClose: () => void;
  sendCommand: CommandSender;
  status: StatusData | null;
  tools?: readonly ToolEntry[];
}

interface ProbeResult {
  resultId: string;
  outcome: 'measured' | 'aborted' | 'no_contact' | 'limit';
  result: Record<string, number>;
}

/**
 * Geführter, nur statusgetriebener Antastdialog. Die UI zeigt Profilwerte an,
 * aber der Service bleibt alleiniger Besitzer von G38, Grenzen und Übernahme.
 */
export function ProbeDialog({
  kind,
  messages,
  onClose,
  sendCommand,
  status,
  tools = [],
}: ProbeDialogProps) {
  const [axis, setAxis] = useState<Axis>('x');
  const [direction, setDirection] = useState<'minus' | 'plus'>('minus');
  const [xDirection, setXDirection] = useState<'minus' | 'plus'>('minus');
  const [yDirection, setYDirection] = useState<'minus' | 'plus'>('minus');
  const [tool, setTool] = useState<number>(() => tools[0]?.tool ?? status?.tool?.number ?? 0);
  const [confirming, setConfirming] = useState(false);
  const [started, setStarted] = useState(false);
  const [knownEventIds, setKnownEventIds] = useState<ReadonlySet<string>>(() => new Set());
  const [feedback, setFeedback] = useState<string | null>(null);

  const prerequisite = probePrerequisite(status, kind, tool);
  const result = useMemo(
    () => (started ? findNewProbeResult(messages, knownEventIds, kind) : null),
    [kind, knownEventIds, messages, started],
  );
  const running = started && result === null;
  // SAFETY: The result appears by itself, where „Abbrechen“ was.
  const isSettled = useSettled(confirming ? 'start' : (result?.resultId ?? null), 'surpriseMs');
  const profileParameters = status?.io?.probe_parameters ?? null;

  const requestStart = () => {
    setFeedback(null);
    setConfirming(true);
  };

  const start = async () => {
    setConfirming(false);
    setKnownEventIds(new Set(messages.map(({ event }) => event.event_id)));
    const response = await sendCommand(
      actionFor(kind),
      parametersFor(kind, axis, direction, xDirection, yDirection, tool, status),
    );
    if (response.status === 'rejected') {
      setFeedback(response.message ?? commandReasonText(response.reason));
      return;
    }
    setFeedback(null);
    setStarted(true);
  };

  const abort = async () => {
    const response = await sendCommand('probe.abort', {});
    if (response.status === 'rejected') {
      setFeedback(response.message ?? commandReasonText(response.reason));
    }
  };

  const apply = async () => {
    if (result === null || result.outcome !== 'measured') return;
    const response = await sendCommand('probe.apply', { result_id: result.resultId });
    setFeedback(
      response.status === 'accepted'
        ? de.probe.applied
        : (response.message ?? commandReasonText(response.reason) ?? de.probe.applyFailed),
    );
  };

  return (
    <Dialog className="probe-dialog" label={dialogTitle(kind)}>
      <div className="section-heading">
        <h2>{interpolate(de.probe.title, { kind: dialogTitle(kind) })}</h2>
        <TouchButton aria-label={de.dialog.close} disabled={running} onClick={onClose}>
          {de.dialog.close}
        </TouchButton>
      </div>

      <ProbePrerequisite text={prerequisite} />
      <ProbeSignal status={status} />
      <ProbeParametersView parameters={profileParameters} />

      {!started ? (
        <ProbeSelection
          axis={axis}
          direction={direction}
          kind={kind}
          onAxis={setAxis}
          onDirection={setDirection}
          onTool={setTool}
          onXDirection={setXDirection}
          onYDirection={setYDirection}
          tool={tool}
          tools={tools}
          xDirection={xDirection}
          yDirection={yDirection}
        />
      ) : null}

      {running ? (
        <div className="probe-dialog__running" role="status">
          <p>{de.probe.running}</p>
          <StopButton className="probe-dialog__abort" onStop={() => void abort()}>
            {de.probe.abort}
          </StopButton>
        </div>
      ) : null}

      {result !== null ? <ProbeResultView kind={kind} result={result} /> : null}
      {feedback !== null ? <p className="view-status">{feedback}</p> : null}

      {result?.outcome === 'measured' ? (
        <TouchButton disabled={!isSettled} onClick={() => void apply()} tone="primary">
          {kind === 'tool_length' ? de.probe.applyTool : de.probe.applyWcs}
        </TouchButton>
      ) : null}

      {!started && !confirming ? (
        <TouchButton disabled={prerequisite !== null} onClick={requestStart} tone="primary">
          {de.probe.start}
        </TouchButton>
      ) : null}

      {confirming ? (
        <div className="probe-dialog__confirmation">
          <h3>{de.probe.startTitle}</h3>
          <p>{de.probe.startText}</p>
          <div className="confirm-dialog__actions">
            <TouchButton onClick={() => setConfirming(false)}>{de.setup.cancel}</TouchButton>
            <TouchButton disabled={!isSettled} onClick={() => void start()} tone="danger">
              {de.probe.startConfirm}
            </TouchButton>
          </div>
        </div>
      ) : null}
    </Dialog>
  );
}

function ProbePrerequisite({ text }: { text: string | null }) {
  return text === null ? null : <p className="view-error">{text}</p>;
}

function ProbeSignal({ status }: { status: StatusData | null }) {
  const active = status?.io?.probe ?? false;
  return (
    <p
      aria-label={`${de.probe.liveSignal}: ${active ? de.diagnostics.active : de.diagnostics.inactive}`}
    >
      {de.probe.liveSignal}:{' '}
      <strong>{active ? de.diagnostics.active : de.diagnostics.inactive}</strong>
    </p>
  );
}

function ProbeParametersView({ parameters }: { parameters: ProbeParameters | null }) {
  if (parameters === null) return null;
  const values: readonly [string, number][] = [
    [de.probe.tipDiameter, parameters.tip_diameter_mm],
    [de.probe.fastFeed, parameters.fast_feed_mm_min],
    [de.probe.fineFeed, parameters.fine_feed_mm_min],
    [de.probe.searchDistance, parameters.max_search_distance_mm],
    [de.probe.retractDistance, parameters.retract_distance_mm],
  ];
  return (
    <section aria-label={de.probe.profileValues} className="probe-dialog__parameters">
      <h3>{de.probe.profileValues}</h3>
      <dl>
        {values.map(([label, value]) => (
          <div key={label}>
            <dt>{label}</dt>
            <dd>{formatMillimeters(value)}</dd>
          </div>
        ))}
      </dl>
    </section>
  );
}

interface ProbeSelectionProps {
  axis: Axis;
  direction: 'minus' | 'plus';
  kind: ProbeDialogKind;
  onAxis: (axis: Axis) => void;
  onDirection: (direction: 'minus' | 'plus') => void;
  onTool: (tool: number) => void;
  onXDirection: (direction: 'minus' | 'plus') => void;
  onYDirection: (direction: 'minus' | 'plus') => void;
  tool: number;
  tools: readonly ToolEntry[];
  xDirection: 'minus' | 'plus';
  yDirection: 'minus' | 'plus';
}

function ProbeSelection({
  axis,
  direction,
  kind,
  onAxis,
  onDirection,
  onTool,
  onXDirection,
  onYDirection,
  tool,
  tools,
  xDirection,
  yDirection,
}: ProbeSelectionProps) {
  if (kind === 'bore') return null;
  if (kind === 'tool_length') {
    return (
      <label className="probe-dialog__field">
        <span>{de.probe.tool}</span>
        <select
          aria-label={de.probe.tool}
          onChange={(event) => onTool(Number(event.currentTarget.value))}
          value={tool}
        >
          {tools.map((entry) => (
            <option key={entry.tool} value={entry.tool}>
              T{entry.tool}
            </option>
          ))}
        </select>
      </label>
    );
  }
  if (kind === 'corner') {
    return (
      <div className="probe-dialog__selection">
        <DirectionSelect label={de.probe.xDirection} onChange={onXDirection} value={xDirection} />
        <DirectionSelect label={de.probe.yDirection} onChange={onYDirection} value={yDirection} />
      </div>
    );
  }
  return (
    <div className="probe-dialog__selection">
      <label className="probe-dialog__field">
        <span>{de.probe.axis}</span>
        <select
          aria-label={de.probe.axis}
          onChange={(event) => onAxis(event.currentTarget.value as Axis)}
          value={axis}
        >
          {axes.map((item) => (
            <option key={item} value={item}>
              {item.toUpperCase()}
            </option>
          ))}
        </select>
      </label>
      <DirectionSelect label={de.probe.direction} onChange={onDirection} value={direction} />
    </div>
  );
}

function DirectionSelect({
  label,
  onChange,
  value,
}: {
  label: string;
  onChange: (direction: 'minus' | 'plus') => void;
  value: 'minus' | 'plus';
}) {
  return (
    <label className="probe-dialog__field">
      <span>{label}</span>
      <select
        aria-label={label}
        onChange={(event) => onChange(event.currentTarget.value as 'minus' | 'plus')}
        value={value}
      >
        <option value="minus">{de.probe.minus}</option>
        <option value="plus">{de.probe.plus}</option>
      </select>
    </label>
  );
}

function ProbeResultView({ kind, result }: { kind: ProbeDialogKind; result: ProbeResult }) {
  return (
    <section aria-label={de.probe.result} className="probe-dialog__result">
      <h3>{de.probe.result}</h3>
      <p>{resultMessage(result.outcome)}</p>
      {result.outcome === 'measured' ? (
        <dl>
          {Object.entries(result.result).map(([axis, value]) => (
            <div key={axis}>
              <dt>{axis === 'length_mm' ? de.tools.length : axis.toUpperCase()}</dt>
              <dd>{formatMillimeters(value)}</dd>
            </div>
          ))}
        </dl>
      ) : null}
      {kind === 'tool_length' && result.outcome === 'measured' ? <p>{de.probe.applyTool}</p> : null}
    </section>
  );
}

function probePrerequisite(
  status: StatusData | null,
  kind: ProbeDialogKind,
  tool: number,
): string | null {
  if (status?.io === undefined || status.homed === undefined) return de.probe.waiting;
  if (!status.io.probe_configured) return de.probe.noInput;
  if (kind === 'tool_length' && !status.io.toolsetter_configured) return de.probe.noToolsetter;
  if (kind === 'tool_length' && tool < 1) return de.probe.unknownResult;
  if (status.machine_state !== 'on') return de.probe.notEnabled;
  if (!status.homed.x || !status.homed.y || !status.homed.z) return de.probe.notHomed;
  if (status.activity !== 'idle') return de.probe.busy;
  return null;
}

function findNewProbeResult(
  messages: readonly Message[],
  knownEventIds: ReadonlySet<string>,
  kind: ProbeDialogKind,
): ProbeResult | null {
  const found = messages.find(
    ({ event }) =>
      event.name === 'probe_result' &&
      !knownEventIds.has(event.event_id) &&
      event.data?.kind === kind,
  );
  return found === undefined ? null : toProbeResult(found.event.data);
}

function toProbeResult(data: Record<string, unknown> | undefined): ProbeResult | null {
  if (
    data === undefined ||
    typeof data.result_id !== 'string' ||
    !isOutcome(data.outcome) ||
    !isNumberRecord(data.result)
  ) {
    return null;
  }
  return { resultId: data.result_id, outcome: data.outcome, result: data.result };
}

function actionFor(kind: ProbeDialogKind) {
  return `probe.${kind}` as const;
}

function parametersFor(
  kind: ProbeDialogKind,
  axis: Axis,
  direction: 'minus' | 'plus',
  xDirection: 'minus' | 'plus',
  yDirection: 'minus' | 'plus',
  tool: number,
  status: StatusData | null,
): Record<string, unknown> {
  if (kind === 'edge') return { axis, direction, wcs: status?.active_wcs ?? 'g54' };
  if (kind === 'corner')
    return { x_direction: xDirection, y_direction: yDirection, wcs: status?.active_wcs ?? 'g54' };
  if (kind === 'bore') return { wcs: status?.active_wcs ?? 'g54' };
  return { tool };
}

function dialogTitle(kind: ProbeDialogKind): string {
  if (kind === 'edge') return de.probe.edge;
  if (kind === 'corner') return de.probe.corner;
  if (kind === 'bore') return de.probe.bore;
  return de.probe.toolLength;
}

function resultMessage(outcome: ProbeResult['outcome']): string {
  if (outcome === 'measured') return de.probe.resultMeasured;
  if (outcome === 'no_contact') return de.probe.resultNoContact;
  if (outcome === 'aborted') return de.probe.resultAborted;
  return de.probe.resultLimit;
}

function isOutcome(value: unknown): value is ProbeResult['outcome'] {
  return value === 'measured' || value === 'aborted' || value === 'no_contact' || value === 'limit';
}

function isNumberRecord(value: unknown): value is Record<string, number> {
  return (
    typeof value === 'object' &&
    value !== null &&
    !Array.isArray(value) &&
    Object.values(value).every((item) => typeof item === 'number' && Number.isFinite(item))
  );
}

function formatMillimeters(value: number): string {
  return `${new Intl.NumberFormat('de-DE', { maximumFractionDigits: 3 }).format(value)} mm`;
}
