/**
 * Verlässt das Feld, in das gerade jemand tippt. Erst damit gilt, was darin steht.
 *
 * SAFETY: With F1 to F6 nobody leaves it. A number typed to its end was gone without a word, and the
 * old one stayed in force (B-430).
 */
export function leaveTheField(): void {
  const field = document.activeElement;
  if (field instanceof HTMLInputElement || field instanceof HTMLTextAreaElement) field.blur();
}
