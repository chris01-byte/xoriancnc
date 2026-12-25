/** Farben der Bahnvorschau. */
export interface PreviewColors {
  active: string;
  axes: string;
  background: string;
  done: string;
  feed: string;
  grid: string;
  rapid: string;
  rapidDone: string;
}

/** Lies sie aus `tokens.css`, für das Schema, das gerade gilt. */
export function previewColors(): PreviewColors {
  const style = getComputedStyle(document.documentElement);
  const read = (name: string) => style.getPropertyValue(name).trim();
  return {
    active: read('--color-preview-active'),
    axes: read('--color-preview-axes'),
    background: read('--color-preview'),
    done: read('--color-preview-done'),
    feed: read('--color-preview-feed'),
    grid: read('--color-preview-grid'),
    rapid: read('--color-preview-rapid'),
    rapidDone: read('--color-preview-rapid-done'),
  };
}
