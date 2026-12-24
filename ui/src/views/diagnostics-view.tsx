import type { LogApi } from '../api/log-api';
import { axes, type ReleaseChain, type StatusData, type StatusFields } from '../api/protocol';
import { LogPanel } from '../components/log-panel';
import { de } from '../i18n/de';
import { readyStatus } from '../state/action-availability';
import type { ConnectionState, Message } from '../state/machine-store';

interface DiagnosticsViewProps {
  status: StatusData | null;
  messages: readonly Message[];
  connection: ConnectionState;
  logApi: LogApi;
}

/** Reine M6-Beobachtungsansicht: kein Schalter kann hier eine Maschine ändern. */
export function DiagnosticsView({ status, messages, connection, logApi }: DiagnosticsViewProps) {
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

  // Nur Verbindungen und Protokoll gelten auch ohne bereite Steuerung.
  const machine = readyStatus(status);
  const { link, spindle } = status;

  return (
    <section aria-labelledby="diagnostics-title" className="diagnostics-view">
      <div className="section-heading">
        <h1 id="diagnostics-title">{de.diagnostics.title}</h1>
        <span className="diagnostics-view__notice">{de.diagnostics.displayOnly}</span>
      </div>

      <div className="diagnostics-grid">
        <section aria-labelledby="diagnostics-io-title" className="diagnostics-card">
          <h2 id="diagnostics-io-title">{de.diagnostics.io}</h2>
          {machine === null ? (
            <p>{de.diagnostics.notReady}</p>
          ) : machine.io === undefined ? (
            <p>{de.diagnostics.unreadable}</p>
          ) : (
            <IoSignals io={machine.io} />
          )}
        </section>

        <section aria-labelledby="diagnostics-link-title" className="diagnostics-card">
          <h2 id="diagnostics-link-title">{de.diagnostics.links}</h2>
          {link === undefined ? (
            <p>{de.diagnostics.unreadable}</p>
          ) : (
            <dl className="diagnostics-links">
              <LinkState label={de.diagnostics.service} value={link.service} />
              <LinkState label={de.diagnostics.linuxcnc} value={link.linuxcnc} />
              <LinkState label={de.diagnostics.hostmot2} value={link.hostmot2} />
              <LinkState label={de.diagnostics.modbus} value={link.modbus} />
            </dl>
          )}
        </section>

        <section aria-labelledby="diagnostics-release-title" className="diagnostics-card">
          <h2 id="diagnostics-release-title">{de.diagnostics.release}</h2>
          <p>{de.diagnostics.releaseHint}</p>
          {machine === null ? (
            <p>{de.diagnostics.notReady}</p>
          ) : machine.release === undefined ? (
            <p>{de.diagnostics.unreadable}</p>
          ) : (
            <ReleaseSignals release={machine.release} />
          )}
        </section>
      </div>

      {/* Die Umrichterwerte kommen über Modbus, also auch ohne LinuxCNC. */}
      <section aria-labelledby="diagnostics-spindle-title" className="diagnostics-card">
        <div className="section-heading">
          <h2 id="diagnostics-spindle-title">{de.diagnostics.spindle}</h2>
          {spindle?.stale === true ? (
            <strong className="diagnostics-spindle__stale">{de.diagnostics.stale}</strong>
          ) : null}
        </div>
        <dl className="diagnostics-telemetry">
          <TelemetryValue
            label={de.diagnostics.current}
            value={formatMeasurement(spindle?.current_a, de.diagnostics.currentUnit)}
          />
          <TelemetryValue
            label={de.diagnostics.temperature}
            value={formatMeasurement(spindle?.temp_c, de.diagnostics.temperatureUnit)}
          />
          <TelemetryValue label={de.diagnostics.driveFault} value={formatDriveFault(spindle)} />
        </dl>
      </section>

      <LogPanel
        api={logApi}
        refreshKey={`${messages[0]?.event.event_id ?? ''}/${link?.linuxcnc}/${status.machine_state}`}
      />
    </section>
  );
}

function IoSignals({ io }: { io: StatusFields['io'] }) {
  return (
    <>
      <div className="diagnostics-axis-grid">
        {axes.map((axis) => (
          <div className="diagnostics-axis" key={axis}>
            <strong>{de.axis[axis]}</strong>
            <SignalLight active={io.limits[axis].min} label={de.diagnostics.limitMin} />
            <SignalLight active={io.limits[axis].max} label={de.diagnostics.limitMax} />
            <SignalLight active={io.limits[axis].home} label={de.diagnostics.home} />
          </div>
        ))}
      </div>
      <div className="diagnostics-signals">
        <SignalLight active={io.probe} label={de.diagnostics.probe} />
        <SignalLight active={io.estop_feedback} label={de.diagnostics.estopFeedback} />
        <SignalLight active={io.spindle_enable} label={de.diagnostics.spindleEnable} />
      </div>
      {io.warnings.length > 0 ? (
        <ul aria-label={de.diagnostics.warnings} className="diagnostics-warnings">
          {io.warnings.map((warning) => (
            <li key={warning}>{warning}</li>
          ))}
        </ul>
      ) : null}
    </>
  );
}

function ReleaseSignals({ release }: { release: ReleaseChain }) {
  const text = de.diagnostics.releaseState;
  return (
    <dl className="diagnostics-links">
      <ReleaseSignal
        good={release.granted}
        label={de.diagnostics.releaseGranted}
        otherwise="not_configured"
        texts={[text.granted, text.notGranted]}
      />
      <ReleaseSignal
        good={release.heartbeat}
        label={de.diagnostics.releaseHeartbeat}
        texts={[text.present, text.missing]}
      />
      <ReleaseSignal
        good={release.estop_chain}
        label={de.diagnostics.releaseEstopChain}
        texts={[text.closed, text.open]}
      />
      <ReleaseSignal
        good={release.card}
        label={de.diagnostics.releaseCard}
        texts={[text.healthy, text.faulty]}
      />
      <ReleaseSignal
        good={release.drives}
        label={de.diagnostics.releaseDrives}
        texts={[text.healthy, text.faulty]}
      />
    </dl>
  );
}

function ReleaseSignal({
  good,
  label,
  otherwise = 'failed',
  texts,
}: {
  good: boolean | null;
  label: string;
  /** Eine ausgeschaltete Maschine hat keine Freigabe. Das ist keine Störung. */
  otherwise?: 'failed' | 'not_configured';
  texts: readonly [string, string];
}) {
  // SAFETY: „Wird nicht überwacht" darf nie wie „in Ordnung" aussehen.
  const state = good === null ? 'not_configured' : good ? 'connected' : otherwise;
  return (
    <div>
      <dt>{label}</dt>
      <dd className={`diagnostics-link diagnostics-link--${state}`}>
        {good === null ? de.diagnostics.releaseState.notMonitored : good ? texts[0] : texts[1]}
      </dd>
    </div>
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
  value: keyof typeof de.diagnostics.linkState;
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

function formatMeasurement(value: number | null | undefined, unit: string): string {
  return value == null ? de.common.unknown : `${value.toLocaleString('de-DE')} ${unit}`;
}

function formatDriveFault(spindle: StatusFields['spindle'] | undefined): string {
  const fault = spindle?.drive_fault;
  if (fault === undefined || fault.code === null || fault.text === null) {
    return de.common.unknown;
  }
  if (fault.code === 0) {
    return fault.text || de.diagnostics.noFault;
  }
  return `${fault.code}: ${fault.text}`;
}
