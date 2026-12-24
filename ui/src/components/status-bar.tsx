import { axes, type CommandResponse, type StatusFields } from '../api/protocol';
import { de } from '../i18n/de';
import type { MachineStoreState } from '../state/machine-store';
import {
  readyStatus,
  visibleStatus,
  type SetupActionAvailability,
} from '../state/action-availability';
import { OverrideControls } from './override-controls';

interface StatusBarProps {
  availability: SetupActionAvailability;
  state: MachineStoreState;
  onOverride: (target: 'feed' | 'rapid' | 'spindle', value: number) => Promise<CommandResponse>;
  readOnly?: boolean;
}

/** Dauerhafter Rahmen mit Service-Status und bedienbaren Override-Werten. */
export function StatusBar({ availability, state, onOverride, readOnly = false }: StatusBarProps) {
  const role = state.status?.access.role;
  // Ohne bereite Steuerung bleiben alle Werte leer, statt Platzhalter wie Messwerte zu zeigen.
  const status = readyStatus(visibleStatus(state));
  const outdated = state.connection === 'online' && state.freshness !== 'fresh';
  const connection = outdated ? 'outdated' : state.connection;

  return (
    <header className="status-bar">
      <div className={`connection-state connection-state--${connection}`} role="status">
        {de.connection[connection]}
      </div>
      {role === 'observer' ? (
        <strong className="status-bar__observer">{de.access.observer}</strong>
      ) : null}
      <div className="status-bar__facts">
        <StatusFact
          label={de.status.activity}
          value={status?.activity ? de.activity[status.activity] : de.common.unknown}
        />
        <StatusFact
          label={de.status.machine}
          value={status?.machine_state ? de.machineState[status.machine_state] : de.common.unknown}
        />
        <StatusFact
          label={de.status.mode}
          value={status?.mode ? de.mode[status.mode] : de.common.unknown}
        />
        <StatusFact
          label={de.status.wcs}
          value={status?.active_wcs?.toUpperCase() ?? de.common.unknown}
        />
        <StatusFact
          label={de.status.tool}
          value={status?.tool ? `T${status.tool.number}` : de.common.unknown}
        />
        <StatusFact
          label={de.status.toolCorrection}
          value={
            status?.tool
              ? `${status.tool.length_offset_mm.toLocaleString('de-DE')} mm`
              : de.common.unknown
          }
        />
        <StatusFact
          label={de.status.spindle}
          value={status?.spindle ? formatSpindleTelemetry(status.spindle) : de.common.unknown}
        />
        <StatusFact
          label={de.machineState.homed}
          value={status?.homed ? formatHomedAxes(status.homed) : de.common.unknown}
        />
      </div>
      {readOnly ? null : (
        <OverrideControls
          disabled={!availability.override}
          onSet={onOverride}
          overrides={status?.overrides ?? null}
        />
      )}
    </header>
  );
}

function formatSpindleTelemetry(spindle: StatusFields['spindle']): string {
  const target = formatRpm(spindle.rpm_set);
  const actual = spindle.rpm_actual === null ? de.common.unknown : formatRpm(spindle.rpm_actual);
  // SAFETY: Telemetry freshness is determined only by the service and must never be hidden or used as a release.
  const freshness = spindle.stale ? ` · ${de.status.stale}` : '';
  return `${de.status.spindleSet} ${target} · ${de.status.spindleActual} ${actual}${freshness}`;
}

function formatRpm(value: number): string {
  return `${value.toLocaleString('de-DE')} ${de.status.rpmUnit}`;
}

function formatHomedAxes(homed: StatusFields['homed']): string {
  const names = axes.filter((axis) => homed[axis]).map((axis) => de.axis[axis]);
  return names.length === 0 ? de.status.noAxisHomed : names.join(' ');
}

function StatusFact({ label, value }: { label: string; value: string }) {
  return (
    <dl className="status-fact">
      <dt>{label}</dt>
      <dd>{value}</dd>
    </dl>
  );
}
