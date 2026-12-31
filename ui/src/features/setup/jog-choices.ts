import type { Axis, StatusFields } from '../../api/protocol';
import { de, interpolate } from '../../i18n/de';
import { formatMillimetres } from '../../i18n/format';

/** `null` heißt dauernd: Die Achse fährt, solange jemand hält. */
export type JogStep = 0.01 | 0.1 | 1 | null;
export const jogSteps: readonly JogStep[] = [0.01, 0.1, 1, null];

/** Anteil an der Höchstgeschwindigkeit, die das Profil je Achse erlaubt. */
export type JogSpeed = 10 | 50 | 100;
export const jogSpeeds: readonly JogSpeed[] = [10, 50, 100];

/**
 * Rechnet den gewählten Anteil je Achse in mm/min um, `null`, wenn die Grenze nicht bekannt ist. Mit
 * dem Taster in der Spindel geht es höchstens so schnell wie `limit`.
 */
export function jogVelocity(
  setup: StatusFields['axes'] | undefined,
  axis: Axis,
  speed: JogSpeed,
  limit: number | null = null,
): number | null {
  const maximum = setup?.[axis].max_velocity_mm_min;
  return maximum === undefined ? null : Math.min((maximum * speed) / 100, limit ?? Infinity);
}

/** Was auf einer Taste des Kreuzes steht: wie weit ein Druck fährt. */
export function stepText(step: JogStep): string {
  return step === null
    ? de.setup.hold
    : interpolate(de.setup.millimetres, { value: formatMillimetres(step) });
}
