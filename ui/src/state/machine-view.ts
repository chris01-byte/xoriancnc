import { axes, type StatusData } from '../api/protocol';
import { de, interpolate } from '../i18n/de';
import { unreadableFields, visibleStatus } from './action-availability';
import { isSomebodyInside, missingBeforePower } from './commissioning';
import { axesOnLimit } from './limits';
import type { MachineStoreState } from './machine-store';

/** Was das Zustandsfeld zeigen kann. Die Reihenfolge und die Farben nennt ADR-0035. */
export type MachineKind = keyof typeof de.machine;

/** Die Bedeutung der Farben nach IEC 60204-1. */
export type Tone = 'danger' | 'caution' | 'running' | 'action' | 'neutral' | 'lost';

export interface MachineView {
  kind: MachineKind;
  tone: Tone;
  title: string;
  /** Was zu tun ist oder was sich bewegt. */
  detail: string;
}

const tones: Record<MachineKind, Tone> = {
  login: 'neutral',
  connecting: 'neutral',
  lost: 'lost',
  unreadable: 'danger',
  unknown_reference: 'caution',
  failed: 'danger',
  estop: 'danger',
  starting: 'neutral',
  off: 'neutral',
  tool_change: 'action',
  homing: 'running',
  probing: 'running',
  jogging: 'running',
  setup: 'caution',
  program_paused: 'caution',
  program: 'running',
  dry_run: 'running',
  moving: 'running',
  not_homed: 'caution',
  idle: 'neutral',
};

/** Sagt in einem Wort, was die Maschine tut, und in einem Satz, was daraus folgt. */
export function describeMachine(state: MachineStoreState, isObserver = false): MachineView {
  const status = visibleStatus(state);
  const kind = kindOf(state, status);
  const { title } = de.machine[kind];
  const usual = (isObserver ? forObservers[kind] : undefined) ?? de.machine[kind].detail;
  const missing = kind in needsNoValues ? null : missingText(status);
  // SAFETY: Even before what cannot be read. It is measured, and somebody may reach in.
  const isTurning = kind in standsStill && status?.spindle?.at_rest === false;
  return {
    kind,
    // SAFETY: Something is wrong, but whatever moves keeps the colour of moving.
    tone: missing !== null && tones[kind] === 'neutral' ? 'caution' : tones[kind],
    title,
    detail:
      state.freshness === 'stale' && status !== null
        ? de.connection.outdated
        : isTurning
          ? de.spindleState.stillTurning
          : (missing ?? detailOf(kind, status) ?? usual),
  };
}

/** Was nur an der Maschine geht, gibt es auf anderen Geräten nicht zu drücken. */
const forObservers: Partial<Record<MachineKind, string>> = de.machineFromAfar;

/** Hier gibt es keine Werte, oder es steht schon da, was fehlt. */
const needsNoValues: Partial<Record<MachineKind, true>> = {
  login: true,
  connecting: true,
  lost: true,
  unreadable: true,
  unknown_reference: true,
  failed: true,
  starting: true,
};
/** Hier fährt keine Achse, und jemand greift vielleicht in die Maschine. */
const standsStill: Partial<Record<MachineKind, true>> = {
  // Der Umrichter misst auch ohne LinuxCNC weiter.
  failed: true,
  starting: true,
  estop: true,
  off: true,
  not_homed: true,
  setup: true,
};
/** So viele Namen haben in der zweiten Zeile Platz. */
const mostNames = 2;

/**
 * Nenne, was gerade nicht zu lesen ist, `null`, wenn nichts fehlt.
 *
 * SAFETY: It used to be a bar above the view. On a phone it moved every key when it went away, and
 * „Z minus“ lay where „Z plus“ had been. Here it moves nothing. „Diagnose“ tells more.
 */
function missingText(status: StatusData | null): string | null {
  const missing = unreadableFields(status);
  if (missing.length === 0) return null;
  return missing.length > mostNames
    ? interpolate(de.unreadable.many, { count: missing.length })
    : interpolate(de.unreadable.title, {
        fields: missing.map((name) => de.statusField[name]).join(', '),
      });
}

function kindOf(state: MachineStoreState, status: StatusData | null): MachineKind {
  if (state.connection === 'login') return 'login';
  if (state.freshness === 'lost') return 'lost';
  if (status === null) return 'connecting';
  const { activity, homed, link } = status;
  // SAFETY: Whether something moves is unknown. This must never look like „Bereit“. Without `link`
  // nobody knows whether the values are measured at all.
  if (activity === undefined || link === undefined) return 'unreadable';
  if (activity === 'program') return runOf(status);
  // SAFETY: The program is over, but until the lock lets go LinuxCNC is wrong about Z.
  if (activity === 'moving' && status.z_lock) return 'dry_run';
  if (activity !== 'idle') return activity;
  if (homed === undefined) return 'unknown_reference';
  return axes.every((axis) => homed[axis]) ? 'idle' : 'not_homed';
}

/**
 * Sag, was für ein Lauf das ist.
 *
 * SAFETY: „Probelauf“ comes from the lock itself and from nothing else. Before it holds, and once it
 * is gone, Z really moves. That is no line of the program either, nor is the way to the first cut.
 * And right after „Start“ the status still tells of the run before.
 */
function runOf({ program, z_lock }: StatusData): MachineKind {
  if (z_lock) return 'dry_run';
  if (program !== undefined && program.state !== 'active') return 'moving';
  const isOnTheWay = program?.mode === 'safe_approach' && program.line === null;
  return program?.mode === 'z_locked' || isOnTheWay ? 'moving' : 'program';
}

/** Nenne die Achsen auf einem Endschalter. Vorher lässt sich die Maschine nicht einschalten. */
function onLimitText(status: StatusData | null): string | null {
  const names = axesOnLimit(status?.io).map(({ axis }) => de.axis[axis]);
  return names.length === 0 ? null : interpolate(de.onLimit, { axes: names.join(', ') });
}

/** Was die Achsen tun. Solange Z gesperrt ist, sagt es auch das. */
function axesText(kind: keyof typeof de.axesToo, status: StatusData | null): string {
  if (!status?.z_lock) return de.axesToo[kind];
  if (kind === 'program_paused') return de.axesHeld.paused;
  return status.activity === 'moving' ? de.axesHeld.releasing : de.axesToo[kind];
}

function detailOf(kind: MachineKind, status: StatusData | null): string | null {
  switch (kind) {
    case 'failed':
      return status?.link?.linuxcnc_failure?.cause ?? null;
    case 'tool_change': {
      const tool = status?.pending?.[0]?.tool.tool;
      if (tool === undefined) return null;
      return tool === 0 ? de.toolChange.emptySpindle : interpolate(de.toolChange.insert, { tool });
    }
    case 'off':
    case 'estop':
    case 'not_homed': {
      // SAFETY: Without power she runs down for seconds. If nobody measures it, say so.
      const unmeasured = status?.spindle?.at_rest === null ? de.spindleState.off.unmeasured : null;
      // SAFETY: Whoever stands in front of another screen does not see him (B-435).
      const inside = isSomebodyInside(status) ? de.someoneInside : null;
      const obstacle = inside ?? (kind === 'off' ? onLimitText(status) : null);
      if (obstacle !== null) return unmeasured === null ? obstacle : `${obstacle}. ${unmeasured}`;
      // Solange etwas fehlt, hülfe der Hinweis auf „Maschine einschalten“ niemandem.
      if (kind === 'off' && unmeasured === null && missingBeforePower(status).length > 0) {
        return de.needsProofs;
      }
      if (kind !== 'not_homed' || unmeasured !== null) return unmeasured;
      const missing = axes.filter((axis) => status?.homed?.[axis] !== true);
      const names = missing.map((axis) => de.axis[axis]).join(', ');
      return interpolate(de.machine.not_homed.detail, { axes: names });
    }
    case 'program':
    case 'dry_run':
    case 'program_paused':
    case 'homing':
    case 'probing':
    case 'jogging':
    case 'moving':
    case 'idle': {
      const spindle = status?.spindle;
      if (spindle === undefined) return null;
      const { atRest, turning, unmeasured } =
        de.spindleState[spindle.direction === 'stopped' ? 'off' : 'on'];
      const text =
        spindle.at_rest === null ? unmeasured : spindle.at_rest === true ? atRest : turning;
      return interpolate(axesText(kind, status), { spindle: text });
    }
    default:
      return null;
  }
}
