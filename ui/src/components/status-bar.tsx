import { axes, type CommandResponse, type StatusData } from '../api/protocol';
import { de, interpolate } from '../i18n/de';
import type { MachineStoreState } from '../state/machine-store';
import type { SetupActionAvailability } from '../state/action-availability';
import { OverrideControls } from './override-controls';

interface StatusBarProps {
  availability: SetupActionAvailability;
  state: MachineStoreState;
  onOverride: (target: 'feed' | 'rapid' | 'spindle', value: number) => Promise<CommandResponse>;
}

/** Dauerhafter Rahmen mit Service-Status und bedienbaren Override-Werten. */
export function StatusBar({ availability, state, onOverride }: StatusBarProps) {
  const { status } = state;
  const connectionText = de.connection[state.connection];
  const hasInterruptedConnection =
    state.connection === 'offline' || state.connection === 'reconnecting';

  return (
    <header className="status-bar">
      <div className={`connection-state connection-state--${state.connection}`} role="status">
        {connectionText}
      </div>
      {hasInterruptedConnection ? (
        <p className="connection-hint" role="alert">
          {de.connection.lostHint}
        </p>
      ) : null}
      <div className="status-bar__facts">
        <StatusFact
          label={de.status.machine}
          value={status ? de.machineState[status.machine_state] : de.common.unknown}
        />
        <StatusFact
          label={de.status.mode}
          value={status ? de.mode[status.mode] : de.common.unknown}
        />
        <StatusFact
          label={de.status.wcs}
          value={status?.active_wcs.toUpperCase() ?? de.common.unknown}
        />
        <StatusFact
          label={de.status.tool}
          value={status ? `T${status.tool.number}` : de.common.unknown}
        />
        <StatusFact
          label={de.status.toolCorrection}
          value={
            status
              ? `${status.tool.length_offset_mm.toLocaleString('de-DE')} mm`
              : de.common.unknown
          }
        />
        <StatusFact
          label={de.status.busy}
          value={status ? (status.busy ? de.status.busy : de.status.idle) : de.common.unknown}
        />
        <StatusFact
          label={de.machineState.homed}
          value={status ? formatHomedAxes(status.homed) : de.common.unknown}
        />
      </div>
      <OverrideControls
        disabled={!availability.override}
        onSet={onOverride}
        overrides={status?.overrides ?? null}
      />
    </header>
  );
}

function formatHomedAxes(homed: StatusData['homed']): string {
  return axes
    .map((axis) =>
      interpolate(homed[axis] ? de.status.homedAxis : de.status.unhomedAxis, {
        axis: de.axis[axis],
      }),
    )
    .join(' · ');
}

function StatusFact({ label, value }: { label: string; value: string }) {
  return (
    <dl className="status-fact">
      <dt>{label}</dt>
      <dd>{value}</dd>
    </dl>
  );
}
