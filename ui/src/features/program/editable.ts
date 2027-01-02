/**
 * Darüber braucht ein Textfeld im Browser zu lange für jede Taste, auch ganz ohne unseren Code: im
 * Versuch 80 ms bei 40 000 und 200 ms bei 100 000 Zeilen.
 */
export const mostEditableLines = 20_000;
export const mostEditableCharacters = 1024 * 1024;

/**
 * Sagt, ob sich ein Programm hier bearbeiten lässt.
 *
 * SAFETY: While the page hangs, neither a press on „Stopp“ nor Esc gets through.
 */
export function isEditable(text: string): boolean {
  return text.length <= mostEditableCharacters && countLines(text) <= mostEditableLines;
}

/** Zähle, ohne den Text zu zerlegen. Das geschieht bei jeder Taste. */
export function countLines(text: string): number {
  let count = 1;
  for (let at = text.indexOf('\n'); at >= 0; at = text.indexOf('\n', at + 1)) count += 1;
  return count;
}
