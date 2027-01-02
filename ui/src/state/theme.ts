import { useCallback, useSyncExternalStore } from 'react';

export type Theme = 'light' | 'dark';

/** So heißt die Wahl im Speicher dieses Geräts. */
export const themeKey = 'xorian.theme';
const watchers = new Set<() => void>();

/** Welches Schema gerade gilt. Es steht am Wurzelelement, dort lesen es Stilvorlage und Vorschau. */
export function currentTheme(): Theme {
  return document.documentElement.dataset.theme === 'dark' ? 'dark' : 'light';
}

/** Wähle ein Schema und merke es für dieses Gerät. */
export function chooseTheme(theme: Theme): void {
  document.documentElement.dataset.theme = theme;
  try {
    localStorage.setItem(themeKey, theme);
  } catch {
    // Dann gilt es nur bis zum Neuladen.
  }
  for (const notice of watchers) notice();
}

/** Stelle beim Start wieder her, was zuletzt gewählt war. Vorgabe ist hell (ADR-0036). */
export function restoreTheme(): void {
  let stored: string | null = null;
  try {
    stored = localStorage.getItem(themeKey);
  } catch {
    // Manche Browser erlauben keinen Speicher.
  }
  document.documentElement.dataset.theme = stored === 'dark' ? 'dark' : 'light';
}

/** Das geltende Schema und ein Umschalter. */
export function useTheme(): [Theme, () => void] {
  const theme = useSyncExternalStore(watch, currentTheme);
  const toggle = useCallback(() => chooseTheme(currentTheme() === 'dark' ? 'light' : 'dark'), []);
  return [theme, toggle];
}

function watch(notice: () => void): () => void {
  watchers.add(notice);
  return () => watchers.delete(notice);
}
