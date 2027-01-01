/** Liest, was sich dieses Gerät gemerkt hat. Ohne Speicher ist es leer. */
export function rememberedText(key: string): string {
  try {
    return localStorage.getItem(key) ?? '';
  } catch {
    return ''; // Manche Browser erlauben keinen Speicher.
  }
}

/** Merkt etwas für dieses Gerät, etwa ein Kürzel, das sonst jeder neu eintippt. */
export function rememberText(key: string, text: string): void {
  try {
    localStorage.setItem(key, text);
  } catch {
    // Dann gilt es nur bis zum Neuladen.
  }
}
