/**
 * Ob diese Seite im Fenster am Rechner der Maschine läuft (`deploy/screen`, ADR-0033).
 *
 * SAFETY: The file dialog of the browser would lie over „Stopp“ there, so that window has none. The
 * page shows a list of its own instead.
 */
export function isMachineScreen(agent = navigator.userAgent): boolean {
  return agent.split(' ').includes('XorianScreen');
}
