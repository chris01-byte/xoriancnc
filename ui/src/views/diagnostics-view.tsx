import { axes, type ApiEvent, type StatusData } from '../api/protocol';
import { de } from '../i18n/de';
import type { ConnectionState } from '../state/machine-store';

interface DiagnosticsViewProps {
  status: StatusData | null;
  events: readonly ApiEvent[];
  connection: ConnectionState;
}

/** Reine M6-Beobachtungsansicht: kein Schalter kann hier eine Maschine ändern. */
export function DiagnosticsView({ status, events, connection }: DiagnosticsViewProps) {
  if (status === null) {
    return (
      <section aria-labelledby="diagnostics-title" className="diagnostics-view">
        <h1 id="diagnostics-title">{de.diagnostics.title}</h1>
        <p className="view-status">
          {de.diagnostics.noStatus} ({de.connection[connection]})
        </p>
      </section>
    );
  }

  return (
    <section aria-labelledby="diagnostics-title" className="diagnostics-view">
      <div className="section-heading">
        <h1 id="diagnostics-title">{de.diagnostics.title}</h1>
        <span className="diagnostics-view__notice">{de.diagnostics.displayOnly}</span>
      </div>

      <div className="diagnostics-grid">
        <section aria-labelledby="diagnostics-io-title" className="diagnostics-card">
          <h2 id="diagnostics-io-title">{de.diagnostics.io}</h2>
          <div className="diagnostics-axis-grid">
            {axes.map((axis) => (
              <div className="diagnostics-axis" key={axis}>
                <strong>{de.axis[axis]}</strong>
                <SignalLight active={status.io.limits[axis].min} label={de.diagnostics.limitMin} />
                <SignalLight active={status.io.limits[axis].max} label={de.diagnostics.limitMax} />
                <SignalLight active={status.io.limits[axis].home} label={de.diagnostics.home} />
              </div>
            ))}
          </div>
          <div className="diagnostics-signals">
            <SignalLight active={status.io.probe} label={de.diagnostics.probe} />
            <SignalLight active={status.io.estop_feedback} label={de.diagnostics.estopFeedback} />
            <SignalLight active={status.io.spindle_enable} label={de.diagnostics.spindleEnable} />
          </div>
          {status.io.warnings.length > 0 ? (
            <ul aria-label={de.diagnostics.warnings} className="diagnostics-warnings">
              {status.io.warnings.map((warning) => (
                <li key={warning}>{warning}</li>
              ))}
            </ul>
          ) : null}
        </section>

        <section aria-labelledby="diagnostics-link-title" className="diagnostics-card">
          <h2 id="diagnostics-link-title">{de.diagnostics.links}</h2>
          <dl className="diagnostics-links">
            <LinkState label={de.diagnostics.service} value={status.link.service} />
            <LinkState label={de.diagnostics.linuxcnc} value={status.link.linuxcnc} />
            <LinkState label={de.diagnostics.hostmot2} value={status.link.hostmot2} />
            <LinkState label={de.diagnostics.modbus} value={status.link.modbus} />
          </dl>
        </section>
      </div>

      <section aria-labelledby="diagnostics-spindle-title" className="diagnostics-card">
        <div className="section-heading">
          <h2 id="diagnostics-spindle-title">{de.diagnostics.spindle}</h2>
          {status.spindle.stale ? (
            <strong className="diagnostics-spindle__stale">{de.diagnostics.stale}</strong>
          ) : null}
        </div>
        <dl className="diagnostics-telemetry">
          <TelemetryValue
            label={de.diagnostics.current}
            value={formatMeasurement(status.spindle.current_a, de.diagnostics.currentUnit)}
          />
          <TelemetryValue
            label={de.diagnostics.temperature}
            value={formatMeasurement(status.spindle.temp_c, de.diagnostics.temperatureUnit)}
          />
          <TelemetryValue label={de.diagnostics.driveFault} value={formatDriveFault(status)} />
        </dl>
      </section>

      <section aria-labelledby="diagnostics-log-title" className="diagnostics-card diagnostics-log">
        <h2 id="diagnostics-log-title">{de.diagnostics.log}</h2>
        {events.length === 0 ? <p>{de.diagnostics.noLog}</p> : null}
        <ol aria-label={de.diagnostics.log} className="diagnostics-log__entries">
          {events.map((event) => (
            <li
              className={`diagnostics-log__entry diagnostics-log__entry--${event.severity}`}
              key={event.event_id}
            >
              <time dateTime={event.timestamp}>{event.timestamp}</time>
              <span>{event.message}</span>
            </li>
          ))}
        </ol>
      </section>
    </section>
  );
}

function SignalLight({ active, label }: { active: boolean; label: string }) {
  return (
    <span
      aria-label={`${label}: ${active ? de.diagnostics.active : de.diagnostics.inactive}`}
      className="signal-light"
      data-active={active}
    >
      <span aria-hidden="true" className="signal-light__dot" />
      {label}
    </span>
  );
}

function LinkState({
  label,
  value,
}: {
  label: string;
  value: StatusData['link'][keyof StatusData['link']];
}) {
  return (
    <div>
      <dt>{label}</dt>
      <dd className={`diagnostics-link diagnostics-link--${value}`}>
        {de.diagnostics.linkState[value]}
      </dd>
    </div>
  );
}

function TelemetryValue({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <dt>{label}</dt>
      <dd>{value}</dd>
    </div>
  );
}

function formatMeasurement(value: number | null, unit: string): string {
  return value === null ? de.common.unknown : `${value.toLocaleString('de-DE')} ${unit}`;
}

function formatDriveFault(status: StatusData): string {
  const fault = status.spindle.drive_fault;
  if (fault.code === null || fault.text === null) {
    return de.common.unknown;
  }
  if (fault.code === 0) {
    return fault.text || de.diagnostics.noFault;
  }
  return `${fault.code}: ${fault.text}`;
}
