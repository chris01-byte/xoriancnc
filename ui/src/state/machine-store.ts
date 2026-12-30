import {
  statusFieldNames,
  type AccessMethod,
  type AccessResponse,
  type ApiEvent,
  type ProfileActivationStatus,
  type RejectedCommandResponse,
  type StatusData,
  type StatusMessage,
} from '../api/protocol';
import type { StopNotice } from './stop-courier';

/** `login`: Der Service verlangt eine Anmeldung. */
export type ConnectionState = 'connecting' | 'online' | 'interrupted' | 'login';

/** Wie alt die Werte sind: aktuell, seit einer halben Sekunde nicht mehr, oder zu alt zum Zeigen. */
export type Freshness = 'fresh' | 'stale' | 'lost';

/** Das letzte abgelehnte Kommando, oder was sonst nicht ging. */
export interface Rejection extends RejectedCommandResponse {
  /** Wann es kam, nach der Uhr dieses Geräts. */
  at: string;
  /** Die neueste Meldung von damals, `null`, wenn es noch keine gab. */
  after: string | null;
  /** Nur, wenn es kein Kommando war. */
  failure?: {
    /** Dieses Profil ist nicht aktiv geworden. */
    profile?: string;
    /** Welche Aktivierung der Status zeigte, als der Bediener es verlangte. */
    before: string;
  };
}

/** Was der Service zur Anmeldung verlangt und woran die letzte scheiterte. */
export interface LoginState {
  method: AccessMethod;
  refusal: AccessResponse | null;
  /** Bis dahin nimmt der Service keine Anmeldung an, gemessen wie `performance.now()`. */
  lockedUntil: number | null;
  /** Danach versucht es dieses Gerät von selbst noch einmal. */
  retries: boolean;
}

/** Eine Meldung in der Liste. */
export interface Message {
  event: ApiEvent;
  /** Direkt vor ihr fehlen Meldungen, die dieses Gerät nie bekommen hat. */
  afterGap: boolean;
}

export interface MachineStoreState {
  connection: ConnectionState;
  /** Nur bei `connection: 'login'` von Bedeutung. */
  login: LoginState;
  /**
   * Was der Service zuletzt sagte, auch nach einer Unterbrechung. Zeigen darf man davon nur, was
   * `visibleStatus` in `action-availability.ts` herausgibt.
   */
  status: StatusData | null;
  /** Ob dieses Gerät schon einmal angemeldet war. Das bleibt auch nach einer Unterbrechung so. */
  wasLoggedIn: boolean;
  freshness: Freshness;
  /** Wann die Werte gemessen wurden, nach der Uhr dieses Geräts. */
  measuredAt: number | null;
  lastSeq: number | null;
  /** Die neueste zuerst. */
  messages: readonly Message[];
  commandError: Rejection | null;
  stopNotice: StopNotice | null;
  /** Ein Stopp ist verlangt, und noch weiß niemand, was daraus wurde. */
  isStopUnderway: boolean;
}

export type StatusHandling = 'accepted' | 'reconnect';

type Listener = () => void;

/** Mehr liest niemand. Alle stehen im Protokoll. */
const keptMessages = 200;

export const initialState: MachineStoreState = {
  connection: 'connecting',
  login: { method: 'access_key', refusal: null, lockedUntil: null, retries: false },
  status: null,
  wasLoggedIn: false,
  freshness: 'fresh',
  measuredAt: null,
  lastSeq: null,
  messages: [],
  commandError: null,
  stopNotice: null,
  isStopUnderway: false,
};

const controlReasons = new Set<string | undefined>(['control_failed', 'control_starting']);

export function activationText(activation: ProfileActivationStatus | null): string {
  return activation === null ? '' : `${activation.name} ${activation.state} ${activation.message}`;
}

/**
 * Ob dieses Profil doch noch gilt oder gerade startet, und das nicht schon, als der Bediener es
 * verlangte.
 *
 * SAFETY: „ist nicht aktiviert“ stood there after the second attempt had worked, and also when the
 * service had only been slow. The machine then has other steps than the operator thinks (B-256).
 */
export function isActivatedAfterAll(
  profile: string | undefined,
  before: string,
  now: ProfileActivationStatus | null,
): boolean {
  return (
    now !== null &&
    now.name === profile &&
    (now.state === 'starting' || now.state === 'ready') &&
    activationText(now) !== before
  );
}

/**
 * Hält nur Nachrichten aus dem API-Vertrag. Ein Delta ersetzt ganze Felder; der Service liefert
 * jedes geänderte vollständig.
 */
export class MachineStore {
  private state: MachineStoreState = initialState;
  /** Die letzte Aktivierung aus dem Status. Sie übersteht auch einen Abriss der Verbindung. */
  private activation: ProfileActivationStatus | null = null;
  private activationAtLastAttempt = '';
  private readonly listeners = new Set<Listener>();

  public subscribe = (listener: Listener): (() => void) => {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  };

  public getSnapshot = (): MachineStoreState => this.state;

  /** Die Verbindung ist weg. Die letzten Werte bleiben stehen und altern. */
  public markInterrupted(): void {
    this.setState({ connection: 'interrupted', lastSeq: null });
  }

  /** Ohne Anmeldung gibt es weder Status noch Meldungen, auch keine alten. */
  public markLoginRequired(login: LoginState): void {
    this.setState({ connection: 'login', login, status: null, messages: [], commandError: null });
  }

  public showAge(freshness: Freshness, measuredAt: number | null): void {
    if (freshness !== this.state.freshness || measuredAt !== this.state.measuredAt) {
      this.setState({ freshness, measuredAt });
    }
  }

  public showStopNotice(stopNotice: StopNotice | null): void {
    this.setState({ stopNotice });
  }

  public showStopUnderway(isStopUnderway: boolean): void {
    if (isStopUnderway !== this.state.isStopUnderway) this.setState({ isStopUnderway });
  }

  public receiveStatus({ data, full, seq, unreadable }: StatusMessage): StatusHandling {
    const { lastSeq, status: before } = this.state;
    let status: StatusData;
    if (full) {
      status = data as StatusData;
    } else if (before !== null && lastSeq !== null && seq === lastSeq + 1) {
      status = { ...before, ...data };
    } else {
      // Was dazwischen geschah, ist unbekannt. Auch als alter Wert taugt der letzte nicht mehr.
      this.setState({ connection: 'interrupted', status: null, lastSeq: null });
      return 'reconnect';
    }
    for (const name of statusFieldNames) {
      if (name !== 'access' && unreadable.includes(name)) delete status[name];
    }
    const recovered =
      status.link?.linuxcnc === 'connected' && before?.link?.linuxcnc !== 'connected';
    const { commandError, stopNotice } = this.state;
    this.activation = status.profile_activation ?? this.activation;
    const { profile, before: asked = '' } = commandError?.failure ?? {};
    const outdated =
      (recovered && controlReasons.has(commandError?.reason)) ||
      isActivatedAfterAll(profile, asked, this.activation);
    // Nach dem Neustart steht die Maschine im Not-Aus. Anzuhalten gibt es nichts mehr.
    this.setState({
      connection: 'online',
      status,
      wasLoggedIn: true,
      lastSeq: seq,
      commandError: outdated ? null : commandError,
      stopNotice: recovered && stopNotice?.state === 'refused' ? null : stopNotice,
    });
    return 'accepted';
  }

  /** Nimm eine Meldung auf. Nach dem Verbinden schickt der Service auch bekannte noch einmal. */
  public recordEvent(event: ApiEvent): void {
    const { messages } = this.state;
    if (messages.some((known) => known.event.event_id === event.event_id)) {
      return;
    }
    const latest = messages[0]?.event.number ?? 0;
    // Ist die Nummer nicht größer, zählt ein neu gestarteter Service wieder von vorn.
    const afterGap = event.number > (event.number > latest ? latest : 0) + 1;
    this.setState({ messages: [{ event, afterGap }, ...messages].slice(0, keptMessages) });
  }

  public recordCommandRejection(
    response: RejectedCommandResponse & Pick<Rejection, 'failure'>,
  ): void {
    const after = this.state.messages[0]?.event.event_id ?? null;
    this.setState({ commandError: { ...response, at: new Date().toISOString(), after } });
  }

  /**
   * Etwas Verlangtes ging nicht, das kein Kommando ist. Es steht trotzdem in der Meldungszeile.
   * `profile` nennt das Profil, das dabei nicht aktiv geworden ist.
   */
  public recordFailure(message: string, profile?: string): void {
    const before = this.activationAtLastAttempt;
    if (isActivatedAfterAll(profile, before, this.activation)) return; // Nur die Antwort fehlte.
    this.recordCommandRejection({
      v: 1,
      type: 'command.response',
      id: '',
      status: 'rejected',
      reason: 'not_executed',
      message,
      failure: { profile, before },
    });
  }

  /**
   * Der Bediener verlangt wieder etwas. Was davor nicht ging, ist überholt.
   *
   * SAFETY: That a profile is not in force stays until it is. Whoever saves a draft first and has
   * not read it yet would take it for active.
   */
  public beginAttempt(): void {
    this.activationAtLastAttempt = activationText(this.activation);
    const failure = this.state.commandError?.failure;
    if (failure !== undefined && failure.profile === undefined) this.clearCommandError();
  }

  public clearCommandError(): void {
    this.setState({ commandError: null });
  }

  private setState(change: Partial<MachineStoreState>): void {
    this.state = { ...this.state, ...change };
    for (const listener of this.listeners) {
      listener();
    }
  }
}
