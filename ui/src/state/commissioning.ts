import {
  commissioningPages,
  type Axis,
  type CommissioningPage,
  type StatusData,
} from '../api/protocol';

/** Ohne Nachweis auf diesen Seiten lässt der Service an einer Karte niemanden einschalten. */
const beforePower: readonly CommissioningPage[] = ['card', 'estop', 'switches'];

/**
 * Nennt die Seiten, auf denen noch ein Nachweis fehlt, bevor jemand einschalten kann. Das ist nur
 * Komfort für Knöpfe und Hinweise: Verbindlich prüft der Service (ADR-0042).
 */
export function missingBeforePower(status: StatusData | null): readonly CommissioningPage[] {
  const state = status?.commissioning;
  if (!state?.required) return [];
  return beforePower.filter((page) => state.pages[page] === 'open');
}

/** Nennt jede Seite, auf der es an dieser Maschine etwas zu prüfen gibt. */
export function pagesInUse(status: StatusData | null): readonly CommissioningPage[] {
  const pages = status?.commissioning?.pages;
  return pages === undefined ? [] : commissioningPages.filter((page) => pages[page] !== 'absent');
}

/** Ob von dieser Achse noch niemand weiß, in welche Richtung sie fährt. */
export function isUnproven(status: StatusData | null, axis: Axis): boolean {
  return status?.commissioning?.directions_unproven.includes(axis) ?? false;
}
