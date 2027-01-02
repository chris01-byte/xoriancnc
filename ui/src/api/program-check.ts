import {
  axes,
  isCount,
  isRecord,
  runModes,
  wcsValues,
  type Axis,
  type Position,
  type RunMode,
  type Wcs,
} from './protocol';
import { isZeroCause, type ZeroCause } from './zero-history';

/** Ergebnis von `program.check`, siehe `program.schema.json#/$defs/program_check`. */
export interface ProgramCheck {
  check_id: string;
  program: string;
  /** Für diese Laufart gilt die Prüfung. */
  mode: RunMode;
  /** Hier schneidet es zum ersten Mal, im Nullpunktsystem aus `origin`. `null`, wenn es offen ist. */
  first_cut: { x_mm: number; y_mm: number } | null;
  findings: Finding[];
  /** Was für den Service sonst noch auf dem Tisch steht. Leer, solange er nach nichts davon fragt. */
  other_parts: OtherPart[];
  /** `null` ohne Vorschau. */
  axes: Record<Axis, AxisRange> | null;
  tools: UsedTool[];
  origin: ProgramOrigin;
  /** So oft wartet das Programm auf ein anderes Werkzeug. `null` ohne Vorschau. */
  tool_changes: number | null;
  estimated_seconds: number | null;
}

const severities = ['block', 'confirm', 'note'] as const;

export interface Finding {
  code: string;
  /** `block` sperrt den Start, `confirm` verlangt eine Bestätigung, `note` ist nur ein Hinweis. */
  severity: (typeof severities)[number];
  message: string;
  line: number | null;
}

/** Ein Stück einer Achse, in Maschinenkoordinaten. */
export interface Range {
  min_mm: number;
  max_mm: number;
}

/** Ein Bereich auf dem Tisch, in dem der Service noch ein früheres Teil vermutet. */
export interface OtherPart {
  /** So nennt es `program.forget_parts`, zusammen mit der `check_id`. */
  number: number;
  /** Dieses Programm hat dort zuletzt gefräst. `null`: Dort hat zuletzt jemand genullt. */
  program: string | null;
  wcs: Wcs;
  /**
   * SAFETY: Here somebody has to look before the service forgets it, for here he warns no more. There
   * may be a whole row of parts, and the one of another program right beside.
   */
  region: { x: Range; y: Range };
  /**
   * SAFETY: This program mills there as well. It may be the very part it goes on with, under the name
   * of the program before. So it is marked as present until somebody says otherwise.
   */
  may_be_own: boolean;
}

export interface AxisRange extends Range {
  travel_min_mm: number;
  travel_max_mm: number;
}

export interface UsedTool {
  tool: number;
  /** `null`, wenn es nicht in der Werkzeugtabelle steht. */
  length_mm: number | null;
}

export interface ProgramOrigin {
  wcs: Wcs;
  position: Position;
  rotation_deg: number;
  /** Beide `null`, wenn dazu nichts im Verlauf steht. */
  changed_at: string | null;
  changed_by: ZeroCause | null;
}

/**
 * Liest die Antwort des Service. Was nicht zum Vertrag passt, gilt als gescheiterte Prüfung.
 *
 * SAFETY: Ein unbekannter Schweregrad darf nie wie „nichts gefunden“ aussehen.
 */
export function parseProgramCheck(value: unknown): ProgramCheck | null {
  if (
    !isRecord(value) ||
    typeof value.check_id !== 'string' ||
    typeof value.program !== 'string' ||
    !runModes.includes(value.mode as RunMode) ||
    !(value.first_cut === null || isPlace(value.first_cut)) ||
    !Array.isArray(value.findings) ||
    !value.findings.every(isFinding) ||
    !Array.isArray(value.other_parts) ||
    !value.other_parts.every(isOtherPart) ||
    !(value.axes === null || isRanges(value.axes)) ||
    !Array.isArray(value.tools) ||
    !value.tools.every(isUsedTool) ||
    !isOrigin(value.origin) ||
    !(value.tool_changes === null || isCount(value.tool_changes)) ||
    !(value.estimated_seconds === null || isNumber(value.estimated_seconds))
  ) {
    return null;
  }
  return value as unknown as ProgramCheck;
}

function isPlace(value: unknown): value is NonNullable<ProgramCheck['first_cut']> {
  return isRecord(value) && isNumber(value.x_mm) && isNumber(value.y_mm);
}

function isFinding(value: unknown): value is Finding {
  return (
    isRecord(value) &&
    typeof value.code === 'string' &&
    severities.includes(value.severity as Finding['severity']) &&
    typeof value.message === 'string' &&
    (value.line === null || Number.isInteger(value.line))
  );
}

function isOtherPart(value: unknown): value is OtherPart {
  return (
    isRecord(value) &&
    isCount(value.number) &&
    (value.program === null || typeof value.program === 'string') &&
    wcsValues.includes(value.wcs as Wcs) &&
    isRecord(value.region) &&
    isRange(value.region.x) &&
    isRange(value.region.y) &&
    typeof value.may_be_own === 'boolean'
  );
}

function isRange(value: unknown): value is Range {
  return isRecord(value) && isNumber(value.min_mm) && isNumber(value.max_mm);
}

function isRanges(value: unknown): value is Record<Axis, AxisRange> {
  return (
    isRecord(value) &&
    axes.every((axis) => {
      const range = value[axis];
      return (
        isRecord(range) &&
        isRange(range) &&
        isNumber(range.travel_min_mm) &&
        isNumber(range.travel_max_mm)
      );
    })
  );
}

function isUsedTool(value: unknown): value is UsedTool {
  return (
    isRecord(value) &&
    Number.isInteger(value.tool) &&
    (value.length_mm === null || isNumber(value.length_mm))
  );
}

function isOrigin(value: unknown): value is ProgramOrigin {
  if (!isRecord(value) || !isRecord(value.position)) return false;
  const { position } = value;
  return (
    wcsValues.includes(value.wcs as Wcs) &&
    axes.every((axis) => isNumber(position[axis])) &&
    isNumber(value.rotation_deg) &&
    (value.changed_at === null || typeof value.changed_at === 'string') &&
    (value.changed_by === null || isZeroCause(value.changed_by))
  );
}

function isNumber(value: unknown): value is number {
  return typeof value === 'number' && Number.isFinite(value);
}
