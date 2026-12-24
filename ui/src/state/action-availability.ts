import type { Activity, StatusData } from '../api/protocol';
import type { MachineStoreState } from './machine-store';

/** Werte aus common.schema.json#/$defs/unavailable_function, die diese UI anbietet. */
export type UnavailableFunction = 'dry_run' | 'probe';

/**
 * Liefert den Status nur, solange die Steuerung bereit ist. Sonst sind alle Maschinenwerte darin
 * Platzhalter und dürfen nirgends wie gemessen aussehen.
 */
export function readyStatus(status: StatusData | null): StatusData | null {
  return status?.link.linuxcnc === 'connected' ? status : null;
}

/** Meldet, ob der Service eine Funktion laut Status in jedem Zustand ablehnt. */
export function isFunctionUnavailable(
  status: StatusData | null,
  name: UnavailableFunction,
): boolean {
  return status?.unavailable_functions.includes(name) ?? false;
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
  'jogging',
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
  'axis.home': { during: idle },
  'jog.start': { during: ['idle', 'jogging'], needsReference: true },
  'jog.increment': { during: idle, needsReference: true },
  'wcs.set_active': { during: idle, needsReference: true },
  'wcs.zero_axis': { during: idle, needsReference: true },
  'mdi.execute': { during: idle, needsReference: true },
  'override.set': { during: switchedOn },
  'program.load': { during: nothingMoves },
  'program.set_single_block': { during: ['idle', 'program_paused'] },
  'program.check': { during: idle, needsReference: true, needsProgram: true },
  'program.start': { during: idle, needsReference: true, needsProgram: true },
  'program.pause': { during: ['program'] },
  'program.resume': { during: ['program_paused'] },
  'tool.table.update': { during: nothingMoves },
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
  const { homed, program } = ready;
  return (
    rule.during.includes(ready.activity) &&
    (!rule.needsReference || (homed.x && homed.y && homed.z)) &&
    (!rule.needsProgram || program.state !== 'none')
  );
}

export interface SetupActionAvailability {
  connected: boolean;
  enable: boolean;
  disable: boolean;
  home: boolean;
  jog: boolean;
  step: boolean;
  jogStop: boolean;
  wcs: boolean;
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
    enable: isAllowed(status, 'machine.enable'),
    // SAFETY: Auch bei ausgefallener Steuerung. Der Service sagt dann, dass nichts ankam.
    disable: status !== null,
    home: isAllowed(status, 'axis.home'),
    jog: isAllowed(status, 'jog.start'),
    step: isAllowed(status, 'jog.increment'),
    jogStop: status !== null,
    wcs: isAllowed(status, 'wcs.zero_axis'),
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
    // SAFETY: Auch bei ausgefallener Steuerung. Der Service sagt dann, dass Stopp nicht ankam.
    stop: status !== null,
    singleBlock: isAllowed(status, 'program.set_single_block'),
    mdi: isAllowed(status, 'mdi.execute'),
  };
}

function onlineStatus(state: MachineStoreState): StatusData | null {
  return state.connection === 'online' ? state.status : null;
}
