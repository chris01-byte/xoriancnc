import {
  axes,
  isCount,
  isRecord,
  isTextOrNull,
  isZeroValues,
  wcsValues,
  type Wcs,
  type ZeroValues,
} from './protocol';

const causes = ['button', 'probe', 'mdi', 'program', 'taken_back', 'unknown'] as const;

/** Wodurch sich ein Nullpunkt geändert hat. */
export interface ZeroCause {
  kind: (typeof causes)[number];
  /** Die Zeile in MDI oder der Name des Programms. */
  detail: string | null;
}

/** Ein Nullpunktsystem oder eine der festen Stellen von `G28` und `G30`. */
export type ZeroPlace = Wcs | 'g28' | 'g30';

export interface ZeroChange {
  id: number;
  at: string;
  cause: ZeroCause;
  place: ZeroPlace;
  before: ZeroValues;
  after: ZeroValues;
  /** Solange noch gilt, was sie gesetzt hat. */
  can_be_taken_back: boolean;
}

/** Antwort auf `wcs.history.get`, siehe `zero.schema.json#/$defs/zero_history`. */
export interface ZeroHistory {
  /** Die neueste zuerst. */
  changes: ZeroChange[];
  /** Warum sich gerade nichts festhalten lässt. */
  problem: string | null;
}

/** Welche Achsen eine Änderung bewegt hat. */
export function movedAxes({ after, before }: ZeroChange) {
  return axes.filter((axis) => before[axis] !== after[axis]);
}

export function isZeroCause(value: unknown): value is ZeroCause {
  return (
    isRecord(value) &&
    causes.includes(value.kind as ZeroCause['kind']) &&
    isTextOrNull(value.detail)
  );
}

export function isZeroHistory(value: unknown): value is ZeroHistory {
  return (
    isRecord(value) &&
    Array.isArray(value.changes) &&
    value.changes.every(isZeroChange) &&
    isTextOrNull(value.problem)
  );
}

function isZeroChange(value: unknown): value is ZeroChange {
  return (
    isRecord(value) &&
    isCount(value.id) &&
    typeof value.at === 'string' &&
    isZeroCause(value.cause) &&
    [...wcsValues, 'g28', 'g30'].includes(value.place as ZeroPlace) &&
    isZeroValues(value.before) &&
    isZeroValues(value.after) &&
    typeof value.can_be_taken_back === 'boolean'
  );
}
