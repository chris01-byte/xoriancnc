/** Mit Strg oder Befehlstaste: Schreiben, Vergrößern und Neuladen. Alles andere braucht hier niemand. */
const usefulShortcuts = new Set([
  ...['a', 'c', 'v', 'x', 'y', 'z', 'insert', 'delete', 'backspace', 'home', 'end'],
  ...['arrowleft', 'arrowright', 'arrowup', 'arrowdown'],
  ...['+', '-', '=', '0', 'r'],
]);
/** Mit Alt: zurück, vor, zur Startseite und die Menüs von Chromium. */
const leavesThePage = new Set(['arrowleft', 'arrowright', 'home', 'd', 'e', 'f']);

/**
 * Halte Tasten vom Browser fern, mit denen er etwas über die Seite legt oder sie verlässt: Suche,
 * Druckvorschau, Lesezeichen, Menüs, Fragen.
 *
 * SAFETY: The next press only closes what lies there, even a press on „Stopp“ or on Esc. F7 is right
 * beside F6: Chromium asked about „Tastaturnavigation“, and not one of 20 presses stopped the machine.
 */
export function keepFromBrowser(event: KeyboardEvent): void {
  const { altKey, ctrlKey, metaKey, shiftKey } = event;
  const key = event.key.toLowerCase();
  // Mit AltGr schreibt jemand ein Zeichen, etwa eine eckige Klammer.
  if (event.getModifierState('AltGraph') || (ctrlKey && altKey)) return;
  const isUnwanted =
    // F11 schaltet nur auf den ganzen Bildschirm um.
    (/^f\d+$/.test(key) && key !== 'f11') ||
    ((ctrlKey || metaKey) && (!usefulShortcuts.has(key) || (shiftKey && key === 'delete'))) ||
    (altKey && leavesThePage.has(key));
  if (isUnwanted) event.preventDefault();
}
