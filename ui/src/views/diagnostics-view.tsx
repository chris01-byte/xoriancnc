import type { ReactNode } from 'react';

import type { LogApi } from '../api/log-api';
import type { StorageApi } from '../api/storage-api';
import {
  axes,
  type ControlState,
  type FeelerState,
  type LinkState,
  type NetworkState,
  type ProbingState,
  readNetwork,
  type ReleaseChain,
  type StatusData,
  type StatusFields,
  type TerminalState,
} from '../api/protocol';
import { LogPanel } from '../components/log-panel';
import { Pane } from '../components/pane';
import { Signal, type SignalState } from '../components/signal';
import { UnreadableNotice } from '../components/unreadable-notice';
import { de, interpolate } from '../i18n/de';
import { readyStatus } from '../state/action-availability';
import type { ConnectionState, Message } from '../state/machine-store';

interface DiagnosticsViewProps {
  connection: ConnectionState;
  logApi: LogApi;
  messages: readonly Message[];
  /** Die Version, die auf der Maschine läuft. */
  release: string | null;
  status: StatusData | null;
  storage: StorageApi;
}

/** Zeigt, was der Service beobachtet. Nichts hier ändert etwas an der Maschine. */
export function DiagnosticsView({
  connection,
  logApi,
  messages,
  release,
  status,
  storage,
}: DiagnosticsViewProps) {
  // Nur Verbindungen, Umrichter und Protokoll gelten auch ohne bereite Steuerung.
  const machine = readyStatus(status);
  const missing = machine === null ? de.diagnostics.notReady : de.diagnostics.unreadable;

  return (
    <section aria-label={de.diagnostics.title} className="diagnostics-view">
      <UnreadableNotice status={status} />
      <div className="diagnostics-view__panes">
        <Pane title={de.diagnostics.io}>
          <Known missing={missing} value={machine?.io}>
            {(io) => (
              <IoSignals
                hasCard={machine?.link?.hostmot2 !== 'sim'}
                io={io}
                probing={machine?.probing}
              />
            )}
          </Known>
        </Pane>
        <Pane title={de.diagnostics.release}>
          <Known missing={missing} value={machine?.release}>
            {(release) => <ReleaseSignals release={release} />}
          </Known>
        </Pane>
        <Pane title={de.diagnostics.links}>
          <Known
            missing={status === null ? de.connection[connection] : de.diagnostics.unreadable}
            value={status?.link}
          >
            {(link) => (
              <dl className="signals">
                {links.map((name) => (
                  <Signal key={name} label={de.diagnostics[name]} state={linkState[link[name]]}>
                    {de.diagnostics.linkState[link[name]]}
                  </Signal>
                ))}
              </dl>
            )}
          </Known>
          {status === null ? null : <NetworkSignal network={readNetwork(status.access)} />}
          <dl className="signals">
            <Signal label={de.diagnostics.version} state={release === null ? 'unknown' : 'normal'}>
              {release ?? de.connection[connection]}
            </Signal>
          </dl>
        </Pane>
        <Pane title={de.diagnostics.spindle}>
          <SpindleSignals spindle={status?.spindle} />
        </Pane>
        {machine?.io?.terminals == null ? null : (
          <Pane className="diagnostics-view__wide" title={de.diagnostics.terminals}>
            <TerminalSignals terminals={machine.io.terminals} />
          </Pane>
        )}
      </div>
      <LogPanel
        api={logApi}
        storage={storage}
        refreshKey={`${messages[0]?.event.event_id ?? ''}/${status?.link?.linuxcnc}/${status?.machine_state}`}
      />
    </section>
  );
}

const links = ['service', 'linuxcnc', 'hostmot2', 'modbus'] as const;

/** Offen ist nichts Schlechtes, aber man soll es sehen. */
const networkState: Record<NetworkState['state'], SignalState> = {
  closed: 'normal',
  open: 'notable',
  failed: 'fault',
};

const linkState: Record<LinkState | ControlState, SignalState> = {
  connected: 'normal',
  sim: 'normal',
  starting: 'notable',
  disconnected: 'fault',
  error: 'fault',
  failed: 'fault',
  not_configured: 'unknown',
};

/** Ob andere Geräte zusehen können, unter welcher Adresse oder warum nicht (ADR-0028). */
function NetworkSignal({ network }: { network: NetworkState | null }) {
  if (network === null) {
    return (
      <dl className="signals">
        <Signal label={de.diagnostics.network} state="unknown">
          {de.diagnostics.networkUnknown}
        </Signal>
      </dl>
    );
  }
  const { address, cause, state } = network;
  return (
    <>
      <dl className="signals">
        <Signal label={de.diagnostics.network} state={networkState[state]}>
          {state === 'open' ? address : de.diagnostics.networkState[state]}
        </Signal>
      </dl>
      {cause === null ? null : (
        <p className="note" data-tone="caution">
          {cause}
        </p>
      )}
    </>
  );
}

/** SAFETY: What cannot be read is said so. It never looks like „frei“ or „in Ordnung“. */
function Known<Value>({
  children,
  missing,
  value,
}: {
  children: (value: Value) => ReactNode;
  missing: string;
  value: Value | undefined;
}) {
  return value === undefined ? <p className="hint">{missing}</p> : children(value);
}

/**
 * Jede Eingangsklemme der Karte, auch die freien: ob Strom fließt und was daran hängt.
 *
 * Sitzt ein Draht an der falschen, sieht man es nur hier (ADR-0042).
 */
export function TerminalSignals({ terminals }: { terminals: readonly TerminalState[] }) {
  const names: Readonly<Record<string, string>> = de.diagnostics.terminalUses;
  return (
    <ol className="terminals">
      {terminals.map(({ current, normally_closed: isClosed, uses }, number) => (
        <li
          data-current={current}
          data-state={isClosed === null || current === isClosed ? 'normal' : 'notable'}
          key={number}
        >
          <strong>{number}</strong>
          <span>
            {uses.length === 0
              ? de.diagnostics.terminalFree
              : uses.map((use) => names[use] ?? use).join(', ')}
          </span>
          <small>
            {current ? de.diagnostics.terminalCurrent : de.diagnostics.terminalNoCurrent}
          </small>
        </li>
      ))}
    </ol>
  );
}

interface IoSignalsProps {
  /** Im Simulator gibt es keine Karte, an der ein Antrieb etwas melden könnte. */
  hasCard: boolean;
  io: StatusFields['io'];
  probing: ProbingState | undefined;
}

function IoSignals({ hasCard, io, probing }: IoSignalsProps) {
  const { free, triggered } = de.diagnostics;
  const switches = ['min', 'max', 'home'] as const;
  return (
    <>
      <table className="switches">
        <thead>
          <tr>
            <th scope="col">{de.diagnostics.axis}</th>
            {switches.map((name) => (
              <th key={name} scope="col">
                {de.diagnostics.switches[name]}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {axes.map((axis) => (
            <tr key={axis}>
              <th scope="row">{de.axis[axis]}</th>
              {switches.map((name) => {
                const isActive = io.limits[axis][name];
                // Auf dem Referenzschalter zu stehen ist nichts Besonderes, auf dem Endschalter schon.
                const active = name === 'home' ? 'notable' : 'fault';
                return (
                  <td data-state={stateOf(isActive, active)} key={name}>
                    {isActive === null ? de.diagnostics.noSwitch : isActive ? triggered : free}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
      <dl className="signals">
        {probing === undefined
          ? null
          : (['probe', 'toolsetter'] as const).map((name) => (
              <Signal
                key={name}
                label={de.diagnostics[name]}
                state={stateOf(probing[name]?.tripped ?? null, 'notable')}
              >
                {feelerText(probing[name])}
              </Signal>
            ))}
        {/* Die Rückmeldung kommt an, solange Not-Aus nicht gedrückt ist. */}
        <Signal label={de.diagnostics.estop} state={io.estop_feedback ? 'normal' : 'fault'}>
          {io.estop_feedback ? free : triggered}
        </Signal>
        <Signal
          label={de.diagnostics.spindleEnable}
          state={io.spindle_enable ? 'notable' : 'normal'}
        >
          {io.spindle_enable ? de.common.on : de.common.off}
        </Signal>
        {hasCard ? (
          <>
            {axes.map((axis) => (
              <Signal
                key={axis}
                label={interpolate(de.diagnostics.drive, { axis: de.axis[axis] })}
                state={stateOf(io.drive_faults[axis], 'fault')}
              >
                {faultText(io.drive_faults[axis])}
              </Signal>
            ))}
            <Signal label={de.diagnostics.spindleDrive} state={stateOf(io.spindle_fault, 'fault')}>
              {faultText(io.spindle_fault)}
            </Signal>
            <Signal label={de.diagnostics.atSpeed} state={stateOf(io.spindle_at_speed, 'notable')}>
              {io.spindle_at_speed === null
                ? de.diagnostics.notConnected
                : io.spindle_at_speed
                  ? de.diagnostics.yes
                  : de.diagnostics.no}
            </Signal>
          </>
        ) : null}
      </dl>
      {io.warnings.map((warning) => (
        <p className="note" data-tone="caution" key={warning}>
          {warning}
        </p>
      ))}
    </>
  );
}

/** SAFETY: What is not connected must never look like „frei“ or „in Ordnung“. */
function stateOf(isActive: boolean | null, active: SignalState): SignalState {
  if (isActive === null) return 'unknown';
  return isActive ? active : 'normal';
}

/** SAFETY: Whether his plug is in nobody knows before somebody has tapped him. So it says so. */
function feelerText(feeler: FeelerState | null): string {
  if (feeler === null) return de.diagnostics.notConnected;
  const { proven, tripped } = feeler;
  if (tripped === null) return de.common.unknown;
  const state = tripped ? de.diagnostics.triggered : de.diagnostics.free;
  return proven ? state : interpolate(de.diagnostics.unproven, { state });
}

function faultText(isFaulty: boolean | null): string {
  if (isFaulty === null) return de.diagnostics.notConnected;
  return isFaulty ? de.diagnostics.faulty : de.diagnostics.fine;
}

const releaseParts = ['granted', 'heartbeat', 'estop_chain', 'card', 'drives'] as const;

function ReleaseSignals({ release }: { release: ReleaseChain }) {
  return (
    <dl className="signals">
      {releaseParts.map((part) => {
        const isGood = release[part];
        const texts = de.diagnostics.releaseParts[part];
        // SAFETY: „Wird nicht überwacht“ must never look like „in Ordnung“. Without a release a
        // machine that is switched off is no fault.
        const state =
          isGood === null
            ? 'unknown'
            : isGood
              ? 'normal'
              : part === 'granted'
                ? 'notable'
                : 'fault';
        return (
          <Signal key={part} label={texts.label} state={state}>
            {isGood === null ? de.diagnostics.notMonitored : isGood ? texts.good : texts.bad}
          </Signal>
        );
      })}
    </dl>
  );
}

function SpindleSignals({ spindle }: { spindle: StatusData['spindle'] }) {
  const isOld = spindle?.stale === true;
  const measured = (value: number | null | undefined, unit: string) =>
    value == null ? de.common.unknown : `${value.toLocaleString('de-DE')} ${unit}`;
  const measuredState = (value: unknown): SignalState =>
    value == null ? 'unknown' : isOld ? 'notable' : 'normal';
  const code = spindle?.drive_fault.code ?? null;
  const text = spindle?.drive_fault.text ?? null;
  return (
    <>
      <dl className="signals">
        <Signal label={de.diagnostics.current} state={measuredState(spindle?.current_a)}>
          {measured(spindle?.current_a, 'A')}
        </Signal>
        <Signal label={de.diagnostics.temperature} state={measuredState(spindle?.temp_c)}>
          {measured(spindle?.temp_c, '°C')}
        </Signal>
        <Signal
          label={de.diagnostics.driveFault}
          state={code !== null && code !== 0 ? 'fault' : measuredState(code)}
        >
          {code === null || text === null
            ? de.common.unknown
            : code === 0
              ? text || de.diagnostics.noFault
              : `${code}: ${text}`}
        </Signal>
      </dl>
      {isOld ? (
        <p className="note" data-tone="caution">
          {de.diagnostics.stale}
        </p>
      ) : null}
    </>
  );
}
