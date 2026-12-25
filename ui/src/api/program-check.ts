import { axes, wcsValues, type Axis, type Position, type Wcs } from './protocol';

/** Ergebnis von `program.check`, siehe `program.schema.json#/$defs/program_check`. */
export interface ProgramCheck {
  check_id: string;
  program: string;
  findings: Finding[];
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

export interface AxisRange {
  min_mm: number;
  max_mm: number;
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
  g92_active: boolean;
  /** `null`, wenn er sich seit dem Start der Steuerung nicht geändert hat. */
  changed_at: string | null;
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
    !Array.isArray(value.findings) ||
    !value.findings.every(isFinding) ||
    !(value.axes === null || isRanges(value.axes)) ||
    !Array.isArray(value.tools) ||
    !value.tools.every(isUsedTool) ||
    !isOrigin(value.origin) ||
    !(value.tool_changes === null || Number.isInteger(value.tool_changes)) ||
    !(value.estimated_seconds === null || isNumber(value.estimated_seconds))
  ) {
    return null;
  }
  return value as unknown as ProgramCheck;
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

function isRanges(value: unknown): value is Record<Axis, AxisRange> {
  return (
    isRecord(value) &&
    axes.every((axis) => {
      const range = value[axis];
      return (
        isRecord(range) &&
        isNumber(range.min_mm) &&
        isNumber(range.max_mm) &&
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
    typeof value.g92_active === 'boolean' &&
    (value.changed_at === null || typeof value.changed_at === 'string')
  );
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function isNumber(value: unknown): value is number {
  return typeof value === 'number' && Number.isFinite(value);
}
