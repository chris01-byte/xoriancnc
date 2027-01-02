import { commissioningPages, type CommissioningPage, type StatusData } from '../api/protocol';

/** Ohne Nachweis auf diesen Seiten lässt der Service an einer Karte niemanden einschalten. */
const beforePower: readonly CommissioningPage[] = ['card', 'estop', 'switches'];
/** Hier zieht jemand Drähte ab und betätigt Schalter. */
export const withoutPower: readonly CommissioningPage[] = ['card', 'estop', 'switches', 'probes'];

/**
 * Nennt die Seiten, auf denen noch ein Nachweis fehlt, bevor jemand einschalten kann. Das ist nur
 * Komfort für Knöpfe und Hinweise: Verbindlich prüft der Service (ADR-0042).
 */
export function missingBeforePower(status: StatusData | null): readonly CommissioningPage[] {
  const state = status?.commissioning;
  if (!state?.required) return [];
  return beforePower.filter((page) => state.pages[page] === 'open');
}

/**
 * Ob gerade jemand Schalter und Drähte anfasst, weil der Bildschirm es verlangt. So lange lehnt der
 * Service das Einschalten ab, gleich von welchem Gerät.
 */
export function isSomebodyInside(status: StatusData | null): boolean {
  const running = status?.commissioning?.running;
  return running != null && withoutPower.includes(running.page);
}

/** Nennt jede Seite, auf der es an dieser Maschine etwas zu prüfen gibt. */
export function pagesInUse(status: StatusData | null): readonly CommissioningPage[] {
  const pages = status?.commissioning?.pages;
  return pages === undefined ? [] : commissioningPages.filter((page) => pages[page] !== 'absent');
}
