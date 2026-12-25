import { axes, type StatusData } from '../api/protocol';
import { de, interpolate } from '../i18n/de';
import { visibleStatus } from './action-availability';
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
  failed: 'danger',
  estop: 'danger',
  starting: 'neutral',
  off: 'neutral',
  tool_change: 'action',
  homing: 'running',
  jogging: 'running',
  program_paused: 'caution',
  program: 'running',
  moving: 'running',
  not_homed: 'caution',
  idle: 'neutral',
};

/** Sagt in einem Wort, was die Maschine tut, und in einem Satz, was daraus folgt. */
export function describeMachine(state: MachineStoreState): MachineView {
  const status = visibleStatus(state);
  const kind = kindOf(state, status);
  const { title, detail } = de.machine[kind];
  return {
    kind,
    tone: tones[kind],
    title,
    detail:
      state.freshness === 'stale' && status !== null
        ? de.connection.outdated
        : (detailOf(kind, status) ?? detail),
  };
}

function kindOf(state: MachineStoreState, status: StatusData | null): MachineKind {
  if (state.connection === 'login') return 'login';
  if (state.freshness === 'lost') return 'lost';
  if (status === null) return 'connecting';
  const { activity, homed } = status;
  // SAFETY: Whether something moves is unknown. This must never look like „Bereit“.
  if (activity === undefined) return 'unreadable';
  const isHomed = homed !== undefined && axes.every((axis) => homed[axis]);
  return activity === 'idle' && !isHomed ? 'not_homed' : activity;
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
    case 'not_homed': {
      const missing = axes.filter((axis) => status?.homed?.[axis] !== true);
      const names = missing.map((axis) => de.axis[axis]).join(', ');
      return interpolate(de.machine.not_homed.detail, { axes: names });
    }
    case 'program':
    case 'program_paused':
    case 'idle': {
      // SAFETY: „Aus“ only means that it has been switched off. It may still be running down.
      const direction = status?.spindle?.direction;
      return direction === undefined
        ? null
        : de.spindleToo[kind][direction === 'stopped' ? 'off' : 'on'];
    }
    default:
      return null;
  }
}
