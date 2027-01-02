import { statusFieldNames, type Activity, type StatusData } from '../api/protocol';
import type { MachineStoreState } from './machine-store';

/** Liefert den Status, solange seine Werte noch jemand sehen darf. */
export function visibleStatus({
  connection,
  freshness,
  status,
}: MachineStoreState): StatusData | null {
  return freshness === 'lost' || connection === 'login' ? null : status;
}

/**
 * Liefert den Status nur, solange die Steuerung bereit ist. Sonst sind alle Maschinenwerte darin
 * Platzhalter und dürfen nirgends wie gemessen aussehen. Lässt sich nicht einmal das lesen, auch.
 */
export function readyStatus(status: StatusData | null): StatusData | null {
  return status?.link?.linuxcnc === 'connected' ? status : null;
}

/** Nennt die Felder, die der Service gerade nicht lesen kann. */
export function unreadableFields(status: StatusData | null) {
  return status === null ? [] : statusFieldNames.filter((name) => !(name in status));
}

interface Rule {
  during: readonly Activity[];
  needsReference?: true;
  needsProgram?: true;
}

const idle: readonly Activity[] = ['idle'];
const nothingMoves: readonly Activity[] = ['idle', 'off', 'estop'];
const switchedOn: readonly Activity[] = [
  'tool_change',
  'homing',
  'probing',
  'jogging',
  'setup',
  'program_paused',
  'program',
  'moving',
  'idle',
];
const always: readonly Activity[] = ['estop', 'off', ...switchedOn];

/**
 * Spiegelt die Tabelle „Was wann erlaubt ist" aus docs/service/zustandsmaschine.md, damit Knöpfe
 * ausgegraut werden können. Das ist nur Komfort: Verbindlich prüft der Maschinenprozess.
 */
const rules = {
  'machine.enable': { during: always },
  'machine.disable': { during: always },
  'program.stop': { during: always },
  'jog.stop': { during: always },
  'machine.park_and_disable': { during: idle, needsReference: true },
  'axis.home': { during: ['idle', 'setup'] },
  'axis.leave_limit': { during: ['off', 'estop'] },
  'jog.start': { during: ['idle', 'jogging'], needsReference: true },
  'jog.increment': { during: idle, needsReference: true },
  'setup.enter': { during: idle },
  'setup.step': { during: ['setup'] },
  'setup.leave': { during: always },
  'spindle.try': { during: idle, needsReference: true },
  'wcs.set_active': { during: idle, needsReference: true },
  'wcs.zero_axis': { during: idle, needsReference: true },
  'wcs.take_back': { during: idle, needsReference: true },
  'position.measure_from_here': { during: idle, needsReference: true },
  'mdi.execute': { during: idle, needsReference: true },
  'override.set': { during: switchedOn },
  'program.load': { during: nothingMoves },
  'program.set_single_block': { during: ['idle', 'program_paused'] },
  'program.check': { during: idle, needsReference: true, needsProgram: true },
  'program.forget_parts': { during: idle, needsReference: true, needsProgram: true },
  'program.start': { during: idle, needsReference: true, needsProgram: true },
  'program.pause': { during: ['program'] },
  'program.resume': { during: ['program_paused'] },
  'tool.table.update': { during: nothingMoves },
  'tool.set_in_spindle': { during: idle, needsReference: true },
  'tool.length_reference.set': { during: idle, needsReference: true },
  'tool.length_from_position': { during: idle, needsReference: true },
  'probe.apply': { during: idle, needsReference: true },
} satisfies Record<string, Rule>;

export type RuledAction = keyof typeof rules;
export const ruledActions = Object.keys(rules) as RuledAction[];

/** Meldet, ob ein Kommando nach dem letzten Status Aussicht auf Erfolg hat. */
export function isAllowed(status: StatusData | null, action: RuledAction): boolean {
  const ready = readyStatus(status);
  if (ready === null) {
    return false;
  }
  const rule: Rule = rules[action];
  const { activity, homed, program } = ready;
  // SAFETY: Was sich nicht lesen lässt, erlaubt nichts.
  return (
    activity !== undefined &&
    rule.during.includes(activity) &&
    (!rule.needsReference || (homed !== undefined && homed.x && homed.y && homed.z)) &&
    (!rule.needsProgram || (program !== undefined && program.state !== 'none'))
  );
}

export interface SetupActionAvailability {
  connected: boolean;
  enable: boolean;
  disable: boolean;
  home: boolean;
  leaveLimit: boolean;
  enterSetup: boolean;
  setupStep: boolean;
  park: boolean;
  jog: boolean;
  step: boolean;
  jogStop: boolean;
  wcs: boolean;
  measure: boolean;
  override: boolean;
}

export interface ProgramActionAvailability {
  connected: boolean;
  load: boolean;
  start: boolean;
  pause: boolean;
  resume: boolean;
  stop: boolean;
  singleBlock: boolean;
  mdi: boolean;
}

/** Sagt für die Knöpfe zum Einrichten, was gerade geht. */
export function getSetupActionAvailability(state: MachineStoreState): SetupActionAvailability {
  const status = onlineStatus(state);
  return {
    connected: readyStatus(status) !== null,
    // Ist sie schon an, bewirkt es nichts. Neben „Maschine ausschalten“ sah es aus, als ginge beides.
    enable: isAllowed(status, 'machine.enable') && status?.machine_state !== 'on',
    // SAFETY: Immer, auch ohne Verbindung. Dann sagt die Oberfläche, dass nichts ankam.
    disable: true,
    home: isAllowed(status, 'axis.home'),
    leaveLimit: isAllowed(status, 'axis.leave_limit'),
    enterSetup: isAllowed(status, 'setup.enter'),
    setupStep: isAllowed(status, 'setup.step'),
    park: isAllowed(status, 'machine.park_and_disable') && status?.parking != null,
    jog: isAllowed(status, 'jog.start'),
    step: isAllowed(status, 'jog.increment'),
    jogStop: true,
    // SAFETY: Which zero point is about to change must stand there.
    wcs: isAllowed(status, 'wcs.zero_axis') && status?.active_wcs !== undefined,
    measure: isAllowed(status, 'position.measure_from_here'),
    override: isAllowed(status, 'override.set'),
  };
}

/** Sagt für die Knöpfe zum Programmlauf, was gerade geht. */
export function getProgramActionAvailability(state: MachineStoreState): ProgramActionAvailability {
  const status = onlineStatus(state);
  return {
    connected: readyStatus(status) !== null,
    load: isAllowed(status, 'program.load'),
    start: isAllowed(status, 'program.start'),
    pause: isAllowed(status, 'program.pause'),
    resume: isAllowed(status, 'program.resume'),
    // SAFETY: Immer, auch ohne Verbindung. Dann sagt die Oberfläche, dass Stopp nicht ankam.
    stop: true,
    singleBlock: isAllowed(status, 'program.set_single_block'),
    mdi: isAllowed(status, 'mdi.execute'),
  };
}

/** Ohne Verbindung käme kein Kommando an, auch wenn die Werte noch zu sehen sind. */
function onlineStatus(state: MachineStoreState): StatusData | null {
  return state.connection === 'online' ? visibleStatus(state) : null;
}
