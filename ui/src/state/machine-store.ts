import type { ApiEvent, RejectedCommandResponse, StatusData, StatusMessage } from '../api/protocol';

export type ConnectionState =
  'connecting' | 'synchronizing' | 'online' | 'reconnecting' | 'offline';

export interface MachineStoreState {
  connection: ConnectionState;
  status: StatusData | null;
  lastSeq: number | null;
  events: readonly ApiEvent[];
  commandError: RejectedCommandResponse | null;
}

export type StatusHandling = 'accepted' | 'reconnect';

type Listener = () => void;

const initialState: MachineStoreState = {
  connection: 'connecting',
  status: null,
  lastSeq: null,
  events: [],
  commandError: null,
};

const controlReasons = new Set<string | undefined>(['control_failed', 'control_starting']);

const toolChange = 'tool_change_request';

/** Nimm Meldungen zurück, die zur jetzigen Lage der Maschine nicht mehr passen. */
function stillApplies(event: ApiEvent, before: StatusData | null, now: StatusData): boolean {
  if (event.name === 'control_failed') {
    return !hasRecovered(before, now);
  }
  if (event.name !== toolChange) {
    return true;
  }
  // Bestätigt oder gestoppt hat vielleicht ein anderes Gerät. Das Ereignis kommt manchmal vor dem
  // Status, deshalb zählt erst das Ende des Wartens.
  const waited = before?.activity === 'tool_change';
  return now.link.linuxcnc === 'connected' && (!waited || now.activity === 'tool_change');
}

function hasRecovered(before: StatusData | null, now: StatusData): boolean {
  return now.link.linuxcnc === 'connected' && before?.link.linuxcnc !== 'connected';
}

/**
 * Hält nur Nachrichten aus dem API-Vertrag. Status-Deltas werden flach auf
 * Top-Level-Teilbäume gemergt; der Service liefert diese Teilbäume vollständig.
 */
export class MachineStore {
  private state: MachineStoreState = initialState;
  private readonly listeners = new Set<Listener>();

  public subscribe = (listener: Listener): (() => void) => {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  };

  public getSnapshot = (): MachineStoreState => this.state;

  public markConnecting(reconnecting = false): void {
    this.setState({
      ...this.state,
      connection: reconnecting ? 'reconnecting' : 'connecting',
      status: null,
      lastSeq: null,
    });
  }

  public markSocketOpen(): void {
    this.setState({ ...this.state, connection: 'synchronizing', status: null, lastSeq: null });
  }

  public markSocketClosed(): void {
    this.setState({ ...this.state, connection: 'offline', status: null, lastSeq: null });
  }

  public receiveStatus(message: StatusMessage): StatusHandling {
    if (message.full) {
      this.showStatus(message.data as StatusData, message.seq);
      return 'accepted';
    }

    const expectedSeq = this.state.lastSeq === null ? null : this.state.lastSeq + 1;
    if (this.state.status === null || expectedSeq !== message.seq) {
      this.setState({
        ...this.state,
        connection: 'reconnecting',
        status: null,
        lastSeq: null,
      });
      return 'reconnect';
    }

    this.showStatus({ ...this.state.status, ...message.data }, message.seq);
    return 'accepted';
  }

  public recordEvent(event: ApiEvent): void {
    if (this.state.events.some((knownEvent) => knownEvent.event_id === event.event_id)) {
      return;
    }
    // Auf einen neuen Werkzeugwechsel wartet LinuxCNC erst, wenn der vorige vorbei ist.
    const earlier = this.state.events.filter(
      (known) => event.name !== toolChange || known.name !== toolChange,
    );
    this.setState({ ...this.state, events: [event, ...earlier].slice(0, 5) });
  }

  public dismissEvent(eventId: string): void {
    this.setState({
      ...this.state,
      events: this.state.events.filter((event) => event.event_id !== eventId),
    });
  }

  public recordCommandRejection(response: RejectedCommandResponse): void {
    this.setState({ ...this.state, commandError: response });
  }

  public clearCommandError(): void {
    this.setState({ ...this.state, commandError: null });
  }

  private showStatus(status: StatusData, lastSeq: number): void {
    const before = this.state.status;
    this.setState({
      connection: 'online',
      status,
      lastSeq,
      events: this.state.events.filter((event) => stillApplies(event, before, status)),
      commandError:
        hasRecovered(before, status) && controlReasons.has(this.state.commandError?.reason)
          ? null
          : this.state.commandError,
    });
  }

  private setState(nextState: MachineStoreState): void {
    this.state = nextState;
    for (const listener of this.listeners) {
      listener();
    }
  }
}
