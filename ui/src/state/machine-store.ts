import type {
  ApiEvent,
  ControlState,
  RejectedCommandResponse,
  StatusData,
  StatusMessage,
} from '../api/protocol';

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

/** Nimm Meldungen zurück, die zur jetzigen Lage der Steuerung nicht mehr passen. */
function stillApplies(event: ApiEvent, control: ControlState, recovered: boolean): boolean {
  if (event.name === 'control_failed') {
    return !recovered;
  }
  // Ein Werkzeugwechsel endet mit der Steuerung, die auf ihn gewartet hat.
  return event.name !== 'tool_change_request' || control === 'connected';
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
    this.setState({ ...this.state, events: [event, ...this.state.events].slice(0, 5) });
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
    const control = status.link.linuxcnc;
    const recovered = control === 'connected' && this.state.status?.link.linuxcnc !== 'connected';
    this.setState({
      connection: 'online',
      status,
      lastSeq,
      events: this.state.events.filter((event) => stillApplies(event, control, recovered)),
      commandError:
        recovered && controlReasons.has(this.state.commandError?.reason)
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
