/** Mit Strg oder Befehlstaste: Schreiben, Vergrößern und Neuladen. Alles andere braucht hier niemand. */
const usefulShortcuts = new Set([
  ...['a', 'c', 'v', 'x', 'y', 'z', 'insert', 'delete', 'backspace', 'home', 'end'],
  ...['arrowleft', 'arrowright', 'arrowup', 'arrowdown'],
  ...['+', '-', '=', '0', 'r'],
]);
/** Mit Umschalt dazu heißt dasselbe etwas anderes: Suche in den Tabs, Entwicklerwerkzeuge, Vergessen. */
const uselessWithShift = new Set(['a', 'c', 'x', 'y', 'delete', 'backspace']);

/**
 * Halte Tasten vom Browser fern, mit denen er etwas über die Seite legt oder sie verlässt: Suche,
 * Druckvorschau, Lesezeichen, Menüs, Fragen.
 *
 * SAFETY: The next press only closes what lies there, even a press on „Stopp“ or on Esc. F7 is right
 * beside F6: Chromium asked about „Tastaturnavigation“, and not one of 20 presses stopped the machine.
 *
 * Strg+T, Strg+N und Strg+W gibt Chromium in einem gewöhnlichen Fenster nicht her, im Vollbild schon.
 */
export function keepFromBrowser(event: KeyboardEvent): void {
  const { altKey, ctrlKey, metaKey, shiftKey } = event;
  const key = event.key.toLowerCase();
  // Mit AltGr schreibt jemand ein Zeichen, etwa eine eckige Klammer.
  if (event.getModifierState('AltGraph') || (ctrlKey && altKey)) return;
  const isUnwanted =
    // F11 schaltet nur auf den ganzen Bildschirm um.
    (/^f\d+$/.test(key) && key !== 'f11') ||
    ((ctrlKey || metaKey) &&
      (!usefulShortcuts.has(key) || (shiftKey && uselessWithShift.has(key)))) ||
    // Zurück, vor, zur Startseite und in die Menüs. Andere Zeichen schreibt ein Mac so.
    (altKey && /^([a-z0-9]|arrow(left|right)|home)$/.test(key)) ||
    // Der Taskmanager von Chromium. Angehalten hat Esc trotzdem.
    (shiftKey && key === 'escape');
  if (isUnwanted) event.preventDefault();
}
