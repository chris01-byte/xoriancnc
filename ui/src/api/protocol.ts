/**
 * Typisierte Darstellung des allein verbindlichen Vertrags aus docs/api/.
 * Die UI sendet oder interpretiert keine maschinenspezifischen Details.
 */

export const axes = ['x', 'y', 'z'] as const;
export const wcsValues = [
  'g54',
  'g55',
  'g56',
  'g57',
  'g58',
  'g59',
  'g59.1',
  'g59.2',
  'g59.3',
] as const;
/** Was die Maschine gerade tut. Immer genau ein Wert, siehe docs/service/zustandsmaschine.md. */
export const activities = [
  'starting',
  'failed',
  'estop',
  'off',
  'tool_change',
  'homing',
  'probing',
  'jogging',
  'setup',
  'program_paused',
  'program',
  'moving',
  'idle',
] as const;
/** Das geladene Programm und was aus seinem letzten Lauf geworden ist. */
export const programStates = ['none', 'loaded', 'active', 'finished', 'aborted', 'failed'] as const;
/** Laufart eines Programms (ADR-0032): von hier aus, als Probelauf oder mit „Sicher anfahren“. */
export const runModes = ['normal', 'z_locked', 'safe_approach'] as const;
/** Was seit dem Laden aus der gespeicherten Datei geworden ist. */
export const sourceStates = ['unchanged', 'changed', 'deleted'] as const;
export const toolTypes = ['end_mill', 'drill', 'face_mill', 'probe', 'other'] as const;
/** Antastabläufe (ADR-0031), siehe probe.schema.json. */
export const probingKinds = [
  'edge',
  'surface',
  'corner_outside',
  'corner_inside',
  'bore',
  'tool_length',
  'calibrate_length',
  'calibrate_tip',
  'calibrate_toolsetter',
] as const;

export type Axis = (typeof axes)[number];
export type Wcs = (typeof wcsValues)[number];
export type MachinePowerState = 'estop' | 'off' | 'on';
export type MachineMode = 'manual' | 'auto' | 'mdi';
export type Activity = (typeof activities)[number];
export type ProgramState = (typeof programStates)[number];
export type RunMode = (typeof runModes)[number];
export type SourceState = (typeof sourceStates)[number];
export type DroMode = 'machine' | 'work' | 'dtg';
export type ToolType = (typeof toolTypes)[number];
export type ProbingKind = (typeof probingKinds)[number];
export type Direction = 'plus' | 'minus';
/** Wo ein Werkzeug am tiefsten hängt, das breiter ist als die Tastfläche. */
export type LowestPoint = 'center' | 'edge';
export type LinkState = 'connected' | 'disconnected' | 'error' | 'sim' | 'not_configured';
export type AccessRole = 'observer' | 'operator';
/** LinuxCNC samt Maschinenprozess. Der Service selbst läuft auch ohne sie. */
export type ControlState = 'starting' | 'connected' | 'failed';
export type ProfileActivationState = 'starting' | 'ready' | 'rolled_back' | 'failed';

/** Die Seiten der Inbetriebnahme, in ihrer Reihenfolge (ADR-0042). */
export const commissioningPages = [
  'card',
  'estop',
  'switches',
  'drives',
  'direction',
  'scale',
  'homing',
  'spindle',
  'probes',
] as const;
export type CommissioningPage = (typeof commissioningPages)[number];

/** Worauf der Service bei einem Nachweis gerade wartet. */
export const commissioningSteps = [
  'unplug',
  'release_estop',
  'wait',
  'trip',
  'already',
  'clear',
  'pull_wire',
  'reconnect',
  'pull_wires',
  'compare',
  'switch_on',
  'drive',
  'home',
  'run',
  'answer',
  'measure',
  'done',
  'abandoned',
] as const;
export type CommissioningStep = (typeof commissioningSteps)[number];

/** Was der Service gerade beobachtet. */
export interface RunningProof {
  page: CommissioningPage;
  /** `null`, wenn er auf alle Drähte zugleich achtet oder hier nichts mehr geht (`done`). */
  proof: string | null;
  by: string;
  step: CommissioningStep;
  /** Ob sich der verlangte Eingang gerade meldet, `null`, wenn es um keinen geht. */
  tripped: boolean | null;
  /** Gemeldet hat sich statt des verlangten genau dieser Eingang. */
  other_terminal: number | null;
  /**
   * So weit ist die Achse gefahren, beim Maßstab seit dem Beginn, sonst nur im letzten Schritt.
   * `null`, wenn es um keine geht.
   */
  moved_mm: number | null;
  /** Was im Weg steht. */
  hint: string | null;
}

/** Stand der Inbetriebnahme. Die Nachweise selbst liefert `commissioning.get`. */
export interface CommissioningStatus {
  /** Steigt mit jeder Änderung an den Nachweisen. */
  revision: number;
  /** `absent`: Dort gibt es an dieser Maschine nichts zu prüfen. */
  pages: Record<CommissioningPage, 'open' | 'done' | 'absent'>;
  /** Die erste offene, `null`, wenn alles nachgewiesen ist. */
  next: CommissioningPage | null;
  running: RunningProof | null;
  /** `false` im Simulator: Dort ist es zum Üben, und nichts hängt daran. */
  required: boolean;
  /** Von diesen Achsen ist nicht nachgewiesen, wohin sie fahren und wo ihre Endschalter sitzen. */
  unproven_axes: Axis[];
}

/** Eine Eingangsklemme der Karte. */
export interface TerminalState {
  /** Ob gerade Strom fließt. */
  current: boolean;
  /** Was laut Profil daran hängt, etwa `x-min`. */
  uses: string[];
  /** Öffner oder Schließer, `null`, wenn nichts daran hängt. */
  normally_closed: boolean | null;
}

/** Der Einrichtbetrieb (ADR-0041): eine Achse, ein Schritt, auch ohne Referenz. */
export interface SetupModeState {
  /** Diese Achse fährt gerade ihren Schritt. */
  moving: Axis | null;
  /** So weit ist jede Achse gefahren, seit er eingeschaltet ist. */
  moved_mm: Position;
}

/** Wohin „Parken und ausschalten“ fährt (ADR-0043), in Maschinenkoordinaten. */
export interface ParkingPlace {
  /** `null` zusammen mit `y_mm`: X und Y bleiben, wo sie sind. */
  x_mm: number | null;
  y_mm: number | null;
  z_mm: number;
  /** So lang darf ein Werkzeug dabei sein. */
  max_tool_mm: number;
}

/** Was das aktive Profil über eine Achse festlegt. */
export interface AxisSetup {
  travel_min_mm: number;
  travel_max_mm: number;
  max_velocity_mm_min: number;
  homing: {
    /** `manual`: Sie hat keinen Referenzschalter und gilt als referenziert, wo sie gerade steht. */
    method: 'switch' | 'manual';
    /** Die kleinste Nummer fährt zuerst, gleiche fahren zusammen. */
    sequence: number;
    /** `null` bei `manual`, denn dabei bewegt sich nichts. */
    direction: 'plus' | 'minus' | null;
  };
  /** Nur bei Z: ob sie ohne Strom stehen bleibt, `null`, wenn das niemand weiß. */
  holds_without_power: boolean | null;
}

/** Ursache in einem Satz und die letzten Zeilen, die LinuxCNC ausgegeben hat. */
export interface ControlFailure {
  cause: string;
  /** Nur nach `operation` hatte die Freigabekette etwas abzuschalten. */
  during: 'start' | 'operation';
  output: string[];
}

/** Freigabekette im Echtzeitteil, reine Anzeige. `null` heißt: wird nicht überwacht. */
export interface ReleaseChain {
  granted: boolean;
  heartbeat: boolean;
  card: boolean | null;
  drives: boolean | null;
  estop_chain: boolean;
}

/** Offene Bestätigung eines Werkzeugwechsels. Steht nur die Nummer 0 da, soll die Spindel leer werden. */
export interface PendingToolChange {
  event_id: string;
  kind: 'tool_change';
  tool: ToolEntry | { tool: number };
  since: string;
  /** Gemessen, nicht verlangt. `null` heißt: Niemand weiß es. */
  spindle_at_rest: boolean | null;
}

/** Stand der letzten Profilaktivierung seit dem Start des Service. */
export interface ProfileActivationStatus {
  name: string;
  state: ProfileActivationState;
  message: string | null;
}

/** `true` heißt ausgelöst, `null`: laut Profil nicht angeschlossen. */
export interface AxisLimitState {
  min: boolean | null;
  max: boolean | null;
  home: boolean | null;
}

/** Was ein Taster gerade meldet. */
export interface FeelerState {
  /** `null`: Niemand weiß es. */
  tripped: boolean | null;
  /** Sein Signal ist seit dem Einschalten einmal gekommen und wieder gegangen. */
  proven: boolean;
}

/** Der Taster, der wie ein Werkzeug in der Spindel steckt. */
export interface ProbeState extends FeelerState {
  /** Unter dieser Nummer steht er in der Werkzeugtabelle. */
  tool: number;
  /** Weiter sucht er nicht. */
  max_search_distance_mm: number;
}

/** Der feste Messtaster auf dem Tisch. */
export interface ToolsetterState extends FeelerState {
  plate_diameter_mm: number;
  /** Dorthin in X muss bei einem breiteren Werkzeug vorher eine Schneide zeigen. */
  tooth_direction: Direction;
  /** Womit seine Höhe gemerkt ist, `null`, solange er nicht eingerichtet ist. */
  reference: LengthReference | null;
}

/** Was ein Antastablauf ergeben hat, solange es gilt. */
export interface ProbingResult {
  result_id: string;
  kind: ProbingKind;
  measured_at: string;
  expires_at: string;
  /** Warum es keines gibt. Dann sind alle Werte `null`. */
  failure: string | null;
  /** Die gemessene Stelle in Maschinenkoordinaten, je gemessener Achse. */
  spot: Partial<Position> | null;
  diameter_mm: number | null;
  tool: number | null;
  length_mm: number | null;
  shift_mm: number | null;
}

/** Der Taster in der Spindel oder der Messtaster auf dem Tisch. */
export type Feeler = (typeof feelers)[number];
export const feelers = ['probe', 'toolsetter'] as const;

/** Warum `work.z` vielleicht nicht stimmt: Beim Nullen war dieses Werkzeug anders lang. */
export interface ZDoubt {
  tool: number;
  zeroed_length_mm: number;
  length_mm: number;
}

/** Alles zum Antasten (ADR-0031). `probe` und `toolsetter` sind `null`, wenn es sie nicht gibt. */
export interface ProbingState {
  running: ProbingKind | null;
  /** Dorthin sucht der laufende Ablauf, oder dorthin zeigt die Schneide, an der er misst. */
  directions: { x?: Direction; y?: Direction };
  /** Schneller joggt gerade keine Achse, weil der Taster steckt oder stecken kann. */
  jog_limit_mm_min: number | null;
  /** Dieser berührt etwas, und jemand muss zuerst wegfahren. */
  touching: Feeler | null;
  result: ProbingResult | null;
  probe: ProbeState | null;
  toolsetter: ToolsetterState | null;
}

export interface ToolEntry {
  tool: number;
  pocket: number;
  type: ToolType;
  length_mm: number;
  diameter_mm: number;
  comment: string;
}

/** Damit rechnet LinuxCNC. Einen Versatz zur Seite kennt die Werkzeugtabelle nicht. */
export interface ToolMeasures {
  tool: number;
  length_mm: number;
  diameter_mm: number;
  x_mm: number;
  y_mm: number;
}

export interface ToolTable {
  revision: number;
  /** Nennt beim Speichern, welche Tabelle der Bediener vor sich hatte. */
  checksum: string;
  tools: ToolEntry[];
  /** Mit diesen Werkzeugen rechnet LinuxCNC anders, etwa nach `G10 L1` in einem Programm. */
  deviations: ToolMeasures[];
}

/** Die gemerkte Höhe, gegen die der Service Werkzeuglängen rechnet. */
export interface LengthReference {
  /** Damit ist sie gesetzt, 0 für die leere Spindel. */
  tool: number;
  set_at: string;
}

export interface LengthFromPosition {
  length_mm: number;
  reference: LengthReference;
}

export interface Position {
  x: number;
  y: number;
  z: number;
}

/** Lage einer Stelle in Maschinenkoordinaten. Eine feste Stelle (G28, G30) hat keine Drehung. */
export interface ZeroValues extends Position {
  rotation_deg?: number;
}

/** Die Nullpunktsysteme, die jemand benutzt, und woran ein neuer Verlauf zu erkennen ist. */
export interface Origins {
  history_checksum: string | null;
  systems: {
    wcs: Wcs;
    zero: ZeroValues;
    /** Dieses Programm hat hier zuletzt gefräst. */
    program: string | null;
  }[];
}

/** Alles, was der Status sagen kann. */
/**
 * Der Echtzeitteil hält Z gerade fest, und nichts im Programm bewegt es. `position` nennt dann, was
 * das Programm verlangt.
 */
export interface ZLock {
  /** Dort steht Z wirklich, in Maschinenkoordinaten. */
  machine_mm: number;
  /** Mit diesem Werkzeug rechnet das Programm gerade, 0 für keines. In der Spindel bleibt `tool`. */
  program_tool: number;
}

export interface StatusFields {
  activity: Activity;
  machine_state: MachinePowerState;
  mode: MachineMode;
  homed: Record<Axis, boolean>;
  position: {
    machine: Position;
    work: Position;
    dtg: Position;
    /** Eine Verschiebung mit G52 oder G92 ist in `work` eingerechnet. */
    shifted: boolean;
    /** `null`, wenn Nullpunkt und Werkzeuglänge zusammenpassen oder es niemand weiß. */
    z_doubt: ZDoubt | null;
    /** Weg je Achse, seit jemand „Ab hier messen“ gedrückt hat, `null`, solange niemand misst. */
    measured: Position | null;
    /** Ab hier zählt `measured`, in Maschinenkoordinaten. */
    measured_from: Position | null;
  };
  z_lock: ZLock | null;
  active_wcs: Wcs;
  origins: Origins;
  tool: {
    number: number;
    length_offset_active: boolean;
    length_offset_mm: number;
    /**
     * Nach abgebrochenen Wechseln steckt vielleicht schon eines davon, 0 für keines. Leer heißt: Es
     * gibt keinen Zweifel.
     */
    doubtful_numbers: number[];
    /** `false`, solange seit dem Start der Steuerung niemand gesagt hat, was steckt. */
    confirmed: boolean;
    /** Dieses steckte vor dem Start, 0 für keines. `null`, wenn es niemand weiß. */
    last_number: number | null;
  };
  overrides: {
    feed: number;
    rapid: number;
    spindle: number;
  };
  spindle: {
    direction: 'stopped' | 'cw' | 'ccw';
    rpm_set: number;
    rpm_actual: number | null;
    current_a: number | null;
    temp_c: number | null;
    drive_fault: {
      code: number | null;
      text: string | null;
    };
    stale: boolean;
    /** Gemessen, nicht verlangt: ausgeschaltet läuft sie noch aus. `null` heißt: Niemand weiß es. */
    at_rest: boolean | null;
  };
  program: {
    state: ProgramState;
    /** Laufart des jetzigen oder letzten Laufs, `null` vor dem ersten. */
    mode: RunMode | null;
    name: string | null;
    line: number | null;
    total_lines: number | null;
    progress: number | null;
    /** Pfad der Vorschau mit der Nummer `preview_revision`. Alle davor sind gefahren. */
    path_index: number | null;
    single_block: boolean;
    remaining_seconds: number | null;
    remaining_paused: boolean;
    /** Kennzeichen der Laufkopie, also der Fassung, die LinuxCNC geöffnet hat. */
    checksum: string | null;
    loaded_at: string | null;
    source: SourceState | null;
  };
  /** Kennzeichnet einen vom Service erneuerten Vorschau-Schnappschuss. */
  preview_revision: number;
  active_gcodes: string[];
  active_mcodes: string[];
  feed_rate_set: number;
  /** Kuratierte, vom Service gelieferte Beobachtungssignale (keine Befehle). */
  io: {
    limits: Record<Axis, AxisLimitState>;
    /** Störungsmeldung je Antrieb. `null` heißt: laut Profil nicht angeschlossen. */
    drive_faults: Record<Axis, boolean | null>;
    spindle_fault: boolean | null;
    /** Gemeldet oder gerechnet. `null` im Simulator. */
    spindle_at_speed: boolean | null;
    /** Kommt an, solange Not-Aus nicht gedrückt ist. */
    estop_feedback: boolean;
    spindle_enable: boolean;
    warnings: string[];
    /** Jede Eingangsklemme der Karte, auch die freien. `null` im Simulator. */
    terminals: TerminalState[] | null;
  };
  probing: ProbingState;
  /** Ändert sich nur mit dem Profil. Ob ein Weg oder eine Geschwindigkeit geht, prüft der Service. */
  axes: Record<Axis, AxisSetup>;
  /**
   * Verbindungszustände. Solange `linuxcnc` nicht `connected` ist, sind alle Maschinenwerte
   * dieses Status Platzhalter, siehe `readyStatus` in `state/action-availability.ts`.
   */
  link: {
    service: Extract<LinkState, 'connected' | 'disconnected'>;
    linuxcnc: ControlState;
    linuxcnc_failure: ControlFailure | null;
    hostmot2: LinkState;
    modbus: LinkState;
  };
  release: ReleaseChain;
  /** Worauf die Maschine wartet, bis jemand bestätigt. */
  pending: PendingToolChange[];
  /** Ändert sie sich, ist die Werkzeugtabelle eine andere. */
  tool_table_checksum: string | null;
  /** `null`, solange sich niemand eine Höhe gemerkt hat. */
  length_reference: LengthReference | null;
  profile_activation: ProfileActivationStatus | null;
  /** `null`, solange niemand im Einrichtbetrieb ist. */
  setup: SetupModeState | null;
  /** `null`, wenn im Profil keine Parkstelle steht. */
  parking: ParkingPlace | null;
  commissioning: CommissioningStatus;
  access: {
    role: AccessRole;
    /** Ob andere Geräte zusehen können und unter welcher Adresse. Zu lesen mit `readNetwork`. */
    network: NetworkState;
  };
}

/** Ob andere Geräte zusehen können (ADR-0028). */
export interface NetworkState {
  state: 'closed' | 'open' | 'failed';
  address: string | null;
  cause: string | null;
}

/**
 * Was gerade gilt. Ein Feld fehlt, solange es sich nicht lesen lässt. Alle anderen stimmen dann
 * trotzdem.
 */
export type StatusData = Partial<StatusFields> & Pick<StatusFields, 'access'>;

export type StatusPatch = Partial<StatusFields>;

export interface StatusMessage {
  v: 1;
  type: 'status';
  seq: number;
  full: boolean;
  /** Wann die Werte gemessen wurden, in ms nach der Uhr des Service. */
  sent_at: number;
  data: StatusPatch;
  /** Diese Felder lassen sich gerade nicht lesen. Ihr früherer Wert gilt nicht mehr. */
  unreadable: string[];
}

export type CommandAction =
  | 'machine.enable'
  | 'machine.disable'
  | 'machine.park_and_disable'
  | 'control.restart'
  | 'axis.home'
  | 'axis.leave_limit'
  | 'jog.start'
  | 'jog.renew'
  | 'jog.stop'
  | 'jog.increment'
  | 'setup.enter'
  | 'setup.step'
  | 'setup.leave'
  | 'spindle.try'
  | `commissioning.${'get' | 'begin' | 'answer' | 'skip' | 'discard' | 'end'}`
  | 'wcs.set_active'
  | 'wcs.zero_axis'
  | 'wcs.history.get'
  | 'wcs.take_back'
  | 'position.measure_from_here'
  | 'mdi.execute'
  | 'override.set'
  | 'program.load'
  | 'program.check'
  | 'program.forget_parts'
  | 'program.start'
  | 'program.pause'
  | 'program.resume'
  | 'program.stop'
  | 'program.set_single_block'
  | 'tool.table.get'
  | 'tool.table.update'
  | 'tool.set_in_spindle'
  | 'tool.length_reference.set'
  | 'tool.length_from_position'
  | 'tool_change.confirm'
  | `probe.${ProbingKind}`
  | 'probe.apply';

export type CommandParams = Record<string, unknown>;

export interface CommandRequest {
  v: 1;
  type: 'command';
  id: string;
  action: CommandAction;
  params: CommandParams;
  /** `sent_at` der Werte, die der Bediener vor sich hatte. */
  seen_at?: number;
  /** Dasselbe Kommando noch einmal, weil seine Antwort ausblieb. Nur, wenn es anhält. */
  resent?: true;
}

/** Der Service hat ein Kommando, das anhält. Ob es gewirkt hat, sagt erst die Antwort. */
export interface CommandReceipt {
  v: 1;
  type: 'command.received';
  id: string;
}

/** Wann die Frage nach der Zeit beim Service ankam, auf derselben Uhr wie `sent_at`. */
export interface ClockResponse {
  v: 1;
  type: 'clock.response';
  id: string;
  now: number;
}

export type CommandResponse = AcceptedCommandResponse | RejectedCommandResponse;

export interface AcceptedCommandResponse {
  v: 1;
  type: 'command.response';
  id: string;
  status: 'accepted';
  message?: string;
  data?: Record<string, unknown>;
}

export interface RejectedCommandResponse {
  v: 1;
  type: 'command.response';
  id: string;
  status: 'rejected';
  reason: string;
  message?: string;
  data?: Record<string, unknown>;
}

export interface ApiEvent {
  v: 1;
  type: 'event';
  event_id: string;
  /** Fortlaufend seit dem Start des Service. */
  number: number;
  name: string;
  severity: 'info' | 'warning' | 'error';
  sender: 'service' | 'linuxcnc';
  message: string;
  /** Wortlaut von LinuxCNC, wenn `message` ihn übersetzt. */
  original?: string;
  data?: Record<string, unknown>;
  timestamp: string;
}

export interface AccessResponse {
  v: 1;
  type: 'access.response';
  id: string;
  status: 'accepted' | 'rejected';
  role?: AccessRole;
  access_token?: string;
  /** Die Version, die auf der Maschine läuft (ADR-0033). */
  release?: string;
  reason?: string;
  locked_seconds?: number;
}

/** Was der Zugang verlangt: am Rechner den Zugangsschlüssel, im Netz das Kennwort (ADR-0028). */
export type AccessMethod = 'access_key' | 'password';

/** Der Service verlangt eine Anmeldung, bevor er etwas schickt. */
export interface AccessDemand {
  v: 1;
  type: 'access.required';
  method: AccessMethod;
}

export type ServerMessage =
  | StatusMessage
  | ClockResponse
  | CommandReceipt
  | CommandResponse
  | ApiEvent
  | AccessResponse
  | AccessDemand;

export function parseServerMessage(raw: string): ServerMessage | null {
  try {
    const document: unknown = JSON.parse(raw);
    return parseServerDocument(document);
  } catch {
    return null;
  }
}

export function parseServerDocument(document: unknown): ServerMessage | null {
  if (!isRecord(document) || document.v !== 1 || typeof document.type !== 'string') {
    return null;
  }
  if (document.type === 'status') {
    return parseStatusMessage(document);
  }
  if (document.type === 'command.response') {
    return parseCommandResponse(document);
  }
  if (document.type === 'command.received') {
    return typeof document.id === 'string'
      ? { v: 1, type: 'command.received', id: document.id }
      : null;
  }
  if (document.type === 'clock.response') {
    const { id, now } = document;
    return typeof id === 'string' && typeof now === 'number'
      ? { v: 1, type: 'clock.response', id, now }
      : null;
  }
  if (document.type === 'event') {
    return parseEvent(document);
  }
  if (document.type === 'access.response') {
    return parseAccessResponse(document);
  }
  if (document.type === 'access.required') {
    const { method } = document;
    return isOneOf(method, ['access_key', 'password'])
      ? { v: 1, type: 'access.required', method }
      : null;
  }
  return null;
}

function parseStatusMessage(document: Record<string, unknown>): StatusMessage | null {
  const { data, full, sent_at, seq } = document;
  if (
    !Number.isInteger(seq) ||
    (seq as number) < 0 ||
    typeof full !== 'boolean' ||
    !isNumber(sent_at) ||
    !isRecord(data)
  ) {
    return null;
  }
  // Ein Feld, das diese Oberfläche nicht versteht, nimmt die anderen nicht mit.
  const known = statusFieldNames.filter((name) => name in data);
  const patch = Object.fromEntries(
    known.filter((name) => statusFields[name](data[name])).map((name) => [name, data[name]]),
  ) as StatusPatch;
  if (full && patch.access === undefined) {
    return null;
  }
  return {
    v: 1,
    type: 'status',
    seq: seq as number,
    full,
    sent_at,
    data: patch,
    unreadable: [
      ...(isStringArray(data.invalid) ? data.invalid : []),
      ...known.filter((name) => !(name in patch)),
    ],
  };
}

function parseCommandResponse(document: Record<string, unknown>): CommandResponse | null {
  if (typeof document.id !== 'string' || typeof document.status !== 'string') {
    return null;
  }
  const base = {
    v: 1 as const,
    type: 'command.response' as const,
    id: document.id,
    message: typeof document.message === 'string' ? document.message : undefined,
    data: isRecord(document.data) ? document.data : undefined,
  };
  if (document.status === 'accepted') {
    return { ...base, status: 'accepted' };
  }
  if (document.status === 'rejected' && typeof document.reason === 'string') {
    return { ...base, status: 'rejected', reason: document.reason };
  }
  return null;
}

function parseEvent(document: Record<string, unknown>): ApiEvent | null {
  if (
    typeof document.event_id !== 'string' ||
    typeof document.name !== 'string' ||
    !isCount(document.number) ||
    !isOneOf(document.severity, ['info', 'warning', 'error']) ||
    !isOneOf(document.sender, ['service', 'linuxcnc']) ||
    typeof document.message !== 'string' ||
    typeof document.timestamp !== 'string'
  ) {
    return null;
  }
  return {
    v: 1,
    type: 'event',
    event_id: document.event_id,
    number: document.number,
    name: document.name,
    severity: document.severity,
    sender: document.sender,
    message: document.message,
    original: typeof document.original === 'string' ? document.original : undefined,
    data: isRecord(document.data) ? document.data : undefined,
    timestamp: document.timestamp,
  };
}

function parseAccessResponse(document: Record<string, unknown>): AccessResponse | null {
  if (typeof document.id !== 'string') return null;
  if (document.status === 'accepted') {
    if (
      !isOneOf(document.role, ['observer', 'operator']) ||
      typeof document.access_token !== 'string' ||
      typeof document.release !== 'string'
    ) {
      return null;
    }
    return {
      v: 1,
      type: 'access.response',
      id: document.id,
      status: 'accepted',
      role: document.role,
      access_token: document.access_token,
      release: document.release,
    };
  }
  if (document.status === 'rejected' && typeof document.reason === 'string') {
    return {
      v: 1,
      type: 'access.response',
      id: document.id,
      status: 'rejected',
      reason: document.reason,
      locked_seconds: isCount(document.locked_seconds) ? document.locked_seconds : undefined,
    };
  }
  return null;
}

type StatusFieldName = keyof StatusFields;

/** Prüft je Feld, ob die Oberfläche damit etwas anfangen kann. */
const statusFields: Record<StatusFieldName, (value: unknown) => boolean> = {
  activity: (value) => isOneOf(value, activities),
  machine_state: (value) => isOneOf(value, ['estop', 'off', 'on']),
  mode: (value) => isOneOf(value, ['manual', 'auto', 'mdi']),
  homed: isHomedFlags,
  position: isPositionGroup,
  z_lock: (value) => value === null || isZLock(value),
  active_wcs: (value) => isOneOf(value, wcsValues),
  origins: isOrigins,
  tool: isTool,
  overrides: isOverrides,
  spindle: isSpindle,
  program: isProgram,
  preview_revision: isCount,
  active_gcodes: isStringArray,
  active_mcodes: isStringArray,
  feed_rate_set: isNumber,
  io: isIo,
  probing: isProbing,
  axes: (value) => isRecord(value) && axes.every((axis) => isAxisSetup(value[axis])),
  link: isLink,
  release: isRelease,
  pending: (value) => Array.isArray(value) && value.every(isPendingToolChange),
  tool_table_checksum: isTextOrNull,
  length_reference: (value) => value === null || isLengthReference(value),
  profile_activation: (value) => value === null || isActivation(value),
  setup: (value) => value === null || isSetupMode(value),
  parking: (value) => value === null || isParkingPlace(value),
  commissioning: isCommissioning,
  access: isAccess,
};

export const statusFieldNames = Object.keys(statusFields) as StatusFieldName[];

/** Prüft eine ganze Zahl ab 0. */
export function isCount(value: unknown): value is number {
  return Number.isInteger(value) && (value as number) >= 0;
}

function isPendingToolChange(value: unknown): value is PendingToolChange {
  return (
    isRecord(value) &&
    typeof value.event_id === 'string' &&
    value.kind === 'tool_change' &&
    typeof value.since === 'string' &&
    (value.spindle_at_rest === null || typeof value.spindle_at_rest === 'boolean') &&
    isRecord(value.tool) &&
    (value.tool.tool === 0 || isToolEntry(value.tool))
  );
}

/** Prüft die Antwort auf `tool.table.*`. */
export function isToolTable(value: unknown): value is ToolTable {
  return (
    isRecord(value) &&
    isCount(value.revision) &&
    typeof value.checksum === 'string' &&
    Array.isArray(value.tools) &&
    value.tools.every(isToolEntry) &&
    Array.isArray(value.deviations) &&
    value.deviations.every(isToolMeasures)
  );
}

function isToolMeasures(value: unknown): value is ToolMeasures {
  return (
    isRecord(value) &&
    [value.tool, value.length_mm, value.diameter_mm, value.x_mm, value.y_mm].every(isNumber)
  );
}

function isLengthReference(value: unknown): value is LengthReference {
  return isRecord(value) && isCount(value.tool) && typeof value.set_at === 'string';
}

/** Prüft die Antwort auf `tool.length_from_position`. */
export function isLengthFromPosition(value: unknown): value is LengthFromPosition {
  return isRecord(value) && isNumber(value.length_mm) && isLengthReference(value.reference);
}

/** Prüft einen Eintrag der Werkzeugtabelle. */
export function isToolEntry(value: unknown): value is ToolEntry {
  return (
    isRecord(value) &&
    Number.isInteger(value.tool) &&
    Number.isInteger(value.pocket) &&
    isOneOf(value.type, toolTypes) &&
    isNumber(value.length_mm) &&
    isNumber(value.diameter_mm) &&
    typeof value.comment === 'string'
  );
}

function isHomedFlags(value: unknown): value is Record<Axis, boolean> {
  return (
    isRecord(value) &&
    typeof value.x === 'boolean' &&
    typeof value.y === 'boolean' &&
    typeof value.z === 'boolean'
  );
}

function isPositionGroup(value: unknown): value is StatusFields['position'] {
  return (
    isRecord(value) &&
    isPosition(value.machine) &&
    isPosition(value.work) &&
    isPosition(value.dtg) &&
    typeof value.shifted === 'boolean' &&
    (value.z_doubt === null || isZDoubt(value.z_doubt)) &&
    (value.measured === null || isPosition(value.measured)) &&
    (value.measured_from === null || isPosition(value.measured_from))
  );
}

function isZDoubt(value: unknown): value is ZDoubt {
  return (
    isRecord(value) &&
    isCount(value.tool) &&
    isNumber(value.zeroed_length_mm) &&
    isNumber(value.length_mm)
  );
}

function isZLock(value: unknown): value is ZLock {
  return isRecord(value) && isNumber(value.machine_mm) && isCount(value.program_tool);
}

function isOrigins(value: unknown): value is Origins {
  return (
    isRecord(value) &&
    isTextOrNull(value.history_checksum) &&
    Array.isArray(value.systems) &&
    value.systems.every(
      (system) =>
        isRecord(system) &&
        isOneOf(system.wcs, wcsValues) &&
        isZeroValues(system.zero) &&
        isTextOrNull(system.program),
    )
  );
}

export function isZeroValues(value: unknown): value is ZeroValues {
  return (
    isPosition(value) &&
    isRecord(value) &&
    (value.rotation_deg === undefined || isNumber(value.rotation_deg))
  );
}

export function isTextOrNull(value: unknown): value is string | null {
  return value === null || typeof value === 'string';
}

/** Prüft eine Stelle, etwa die Antwort auf `position.measure_from_here`. */
export function isPosition(value: unknown): value is Position {
  return isRecord(value) && isNumber(value.x) && isNumber(value.y) && isNumber(value.z);
}

function isTool(value: unknown): value is StatusFields['tool'] {
  return (
    isRecord(value) &&
    Number.isInteger(value.number) &&
    (value.number as number) >= 0 &&
    typeof value.length_offset_active === 'boolean' &&
    isNumber(value.length_offset_mm) &&
    Array.isArray(value.doubtful_numbers) &&
    value.doubtful_numbers.every(isNumber) &&
    typeof value.confirmed === 'boolean' &&
    (value.last_number === null || isCount(value.last_number))
  );
}

function isOverrides(value: unknown): value is StatusFields['overrides'] {
  return (
    isRecord(value) && isNumber(value.feed) && isNumber(value.rapid) && isNumber(value.spindle)
  );
}

function isSpindle(value: unknown): value is StatusFields['spindle'] {
  return (
    isRecord(value) &&
    isOneOf(value.direction, ['stopped', 'cw', 'ccw']) &&
    isNumber(value.rpm_set) &&
    (value.rpm_actual === null || isNumber(value.rpm_actual)) &&
    (value.current_a === null || isNumber(value.current_a)) &&
    (value.temp_c === null || isNumber(value.temp_c)) &&
    isDriveFault(value.drive_fault) &&
    typeof value.stale === 'boolean' &&
    (value.at_rest === null || typeof value.at_rest === 'boolean')
  );
}

function isProgram(value: unknown): value is StatusFields['program'] {
  return (
    isRecord(value) &&
    isOneOf(value.state, programStates) &&
    (value.mode === null || isOneOf(value.mode, runModes)) &&
    (value.name === null || typeof value.name === 'string') &&
    (value.line === null || (Number.isInteger(value.line) && (value.line as number) >= 1)) &&
    (value.total_lines === null ||
      (Number.isInteger(value.total_lines) && (value.total_lines as number) >= 1)) &&
    (value.progress === null ||
      (isNumber(value.progress) &&
        (value.progress as number) >= 0 &&
        (value.progress as number) <= 1)) &&
    (value.path_index === null ||
      (Number.isInteger(value.path_index) && (value.path_index as number) >= 0)) &&
    typeof value.single_block === 'boolean' &&
    (value.remaining_seconds === null ||
      (isNumber(value.remaining_seconds) && value.remaining_seconds >= 0)) &&
    typeof value.remaining_paused === 'boolean' &&
    (value.checksum === null || typeof value.checksum === 'string') &&
    (value.loaded_at === null || typeof value.loaded_at === 'string') &&
    (value.source === null || isOneOf(value.source, sourceStates))
  );
}

/**
 * SAFETY: Only the role decides. Without `access` a full status does not count, and the page begins
 * all over again. After an update an open page may not know what the service says about the network.
 * That must not cost the machine its values and „Stopp“.
 */
function isAccess(value: unknown): value is StatusFields['access'] {
  return isRecord(value) && isOneOf(value.role, ['observer', 'operator']);
}

/** Nenne den Zustand des Zugangs im Netz, `null`, wenn diese Oberfläche ihn nicht versteht. */
export function readNetwork(access: StatusFields['access']): NetworkState | null {
  const network: unknown = access.network;
  return isRecord(network) &&
    isOneOf(network.state, ['closed', 'open', 'failed']) &&
    (network.address === null || typeof network.address === 'string') &&
    (network.cause === null || typeof network.cause === 'string')
    ? (network as unknown as NetworkState)
    : null;
}

function isIo(value: unknown): value is StatusFields['io'] {
  return (
    isRecord(value) &&
    isLimitStates(value.limits) &&
    isRecord(value.drive_faults) &&
    isBooleanOrNull(value.drive_faults.x) &&
    isBooleanOrNull(value.drive_faults.y) &&
    isBooleanOrNull(value.drive_faults.z) &&
    isBooleanOrNull(value.spindle_fault) &&
    isBooleanOrNull(value.spindle_at_speed) &&
    typeof value.estop_feedback === 'boolean' &&
    typeof value.spindle_enable === 'boolean' &&
    isStringArray(value.warnings) &&
    (value.terminals === null ||
      (Array.isArray(value.terminals) && value.terminals.every(isTerminal)))
  );
}

function isTerminal(value: unknown): value is TerminalState {
  return (
    isRecord(value) &&
    typeof value.current === 'boolean' &&
    isStringArray(value.uses) &&
    isBooleanOrNull(value.normally_closed)
  );
}

function isSetupMode(value: unknown): value is SetupModeState {
  return (
    isRecord(value) &&
    (value.moving === null || isOneOf(value.moving, axes)) &&
    isPosition(value.moved_mm)
  );
}

function isParkingPlace(value: unknown): value is ParkingPlace {
  return (
    isRecord(value) &&
    isNumberOrNull(value.x_mm) &&
    isNumberOrNull(value.y_mm) &&
    isNumber(value.z_mm) &&
    isNumber(value.max_tool_mm)
  );
}

function isCommissioning(value: unknown): value is CommissioningStatus {
  return (
    isRecord(value) &&
    isCount(value.revision) &&
    isRecord(value.pages) &&
    Object.values(value.pages).every((state) => isOneOf(state, ['open', 'done', 'absent'])) &&
    commissioningPages.every((page) => page in (value.pages as object)) &&
    (value.next === null || isOneOf(value.next, commissioningPages)) &&
    (value.running === null || isRunningProof(value.running)) &&
    typeof value.required === 'boolean' &&
    Array.isArray(value.unproven_axes) &&
    value.unproven_axes.every((axis) => isOneOf(axis, axes))
  );
}

function isRunningProof(value: unknown): value is RunningProof {
  return (
    isRecord(value) &&
    isOneOf(value.page, commissioningPages) &&
    isTextOrNull(value.proof) &&
    typeof value.by === 'string' &&
    isOneOf(value.step, commissioningSteps) &&
    isBooleanOrNull(value.tripped) &&
    (value.other_terminal === null || isCount(value.other_terminal)) &&
    isNumberOrNull(value.moved_mm) &&
    isTextOrNull(value.hint)
  );
}

function isProbing(value: unknown): value is ProbingState {
  return (
    isRecord(value) &&
    (value.running === null || isOneOf(value.running, probingKinds)) &&
    isRecord(value.directions) &&
    Object.entries(value.directions).every(
      ([axis, direction]) => isOneOf(axis, ['x', 'y']) && isOneOf(direction, ['plus', 'minus']),
    ) &&
    isNumberOrNull(value.jog_limit_mm_min) &&
    (value.touching === null || isOneOf(value.touching, feelers)) &&
    (value.result === null || isProbingResult(value.result)) &&
    (value.probe === null ||
      (isFeeler(value.probe) &&
        isCount(value.probe.tool) &&
        isNumber(value.probe.max_search_distance_mm))) &&
    (value.toolsetter === null ||
      (isFeeler(value.toolsetter) &&
        isNumber(value.toolsetter.plate_diameter_mm) &&
        isOneOf(value.toolsetter.tooth_direction, ['plus', 'minus']) &&
        (value.toolsetter.reference === null || isLengthReference(value.toolsetter.reference))))
  );
}

function isFeeler(value: unknown): value is FeelerState & Record<string, unknown> {
  return isRecord(value) && isBooleanOrNull(value.tripped) && typeof value.proven === 'boolean';
}

function isProbingResult(value: unknown): value is ProbingResult {
  return (
    isRecord(value) &&
    typeof value.result_id === 'string' &&
    isOneOf(value.kind, probingKinds) &&
    typeof value.measured_at === 'string' &&
    typeof value.expires_at === 'string' &&
    isTextOrNull(value.failure) &&
    (value.spot === null || isSpot(value.spot)) &&
    [value.diameter_mm, value.length_mm, value.shift_mm].every(isNumberOrNull) &&
    (value.tool === null || isCount(value.tool))
  );
}

/** SAFETY: A number it cannot read must not look like an axis that has not been measured. */
function isSpot(value: unknown): value is Partial<Position> {
  return (
    isRecord(value) &&
    axes.some((axis) => axis in value) &&
    Object.entries(value).every(([axis, at]) => isOneOf(axis, axes) && isNumber(at))
  );
}

function isNumberOrNull(value: unknown): value is number | null {
  return value === null || isNumber(value);
}

function isBooleanOrNull(value: unknown): value is boolean | null {
  return value === null || typeof value === 'boolean';
}

function isLimitStates(value: unknown): value is Record<Axis, AxisLimitState> {
  return (
    isRecord(value) &&
    isAxisLimitState(value.x) &&
    isAxisLimitState(value.y) &&
    isAxisLimitState(value.z)
  );
}

function isAxisLimitState(value: unknown): value is AxisLimitState {
  return (
    isRecord(value) &&
    isBooleanOrNull(value.min) &&
    isBooleanOrNull(value.max) &&
    isBooleanOrNull(value.home)
  );
}

function isAxisSetup(value: unknown): value is AxisSetup {
  return (
    isRecord(value) &&
    isNumber(value.travel_min_mm) &&
    isNumber(value.travel_max_mm) &&
    isNumber(value.max_velocity_mm_min) &&
    value.max_velocity_mm_min > 0 &&
    isRecord(value.homing) &&
    isCount(value.homing.sequence) &&
    (value.homing.method === 'manual'
      ? value.homing.direction === null
      : value.homing.method === 'switch' && isOneOf(value.homing.direction, ['plus', 'minus'])) &&
    isBooleanOrNull(value.holds_without_power)
  );
}

function isLink(value: unknown): value is StatusFields['link'] {
  return (
    isRecord(value) &&
    isOneOf(value.service, ['connected', 'disconnected']) &&
    isOneOf(value.linuxcnc, ['starting', 'connected', 'failed']) &&
    (value.linuxcnc_failure === null || isControlFailure(value.linuxcnc_failure)) &&
    isOneOf(value.hostmot2, ['sim', 'connected', 'disconnected', 'error', 'not_configured']) &&
    isOneOf(value.modbus, ['sim', 'connected', 'disconnected', 'error', 'not_configured'])
  );
}

function isControlFailure(value: unknown): value is ControlFailure {
  return (
    isRecord(value) &&
    typeof value.cause === 'string' &&
    isOneOf(value.during, ['start', 'operation']) &&
    isStringArray(value.output)
  );
}

function isRelease(value: unknown): value is ReleaseChain {
  return (
    isRecord(value) &&
    typeof value.granted === 'boolean' &&
    typeof value.heartbeat === 'boolean' &&
    isBooleanOrNull(value.card) &&
    isBooleanOrNull(value.drives) &&
    typeof value.estop_chain === 'boolean'
  );
}

function isActivation(value: unknown): value is ProfileActivationStatus {
  return (
    isRecord(value) &&
    typeof value.name === 'string' &&
    isOneOf(value.state, ['starting', 'ready', 'rolled_back', 'failed']) &&
    (value.message === null || typeof value.message === 'string')
  );
}

function isDriveFault(value: unknown): value is StatusFields['spindle']['drive_fault'] {
  return (
    isRecord(value) &&
    (value.code === null || (Number.isInteger(value.code) && (value.code as number) >= 0)) &&
    (value.text === null || typeof value.text === 'string')
  );
}

function isStringArray(value: unknown): value is string[] {
  return Array.isArray(value) && value.every((item) => typeof item === 'string');
}

export function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function isNumber(value: unknown): value is number {
  return typeof value === 'number' && Number.isFinite(value);
}

function isOneOf<T extends string>(value: unknown, allowed: readonly T[]): value is T {
  return typeof value === 'string' && allowed.includes(value as T);
}
