import { expect, type Page } from '@playwright/test';

/**
 * Wartet auf die Schrift. Bis sie da ist, ordnet der Browser alles mit einer anderen an. Die ist breiter,
 * und „Konfiguration“ passt damit nicht auf seine Taste.
 */
export async function withItsFont(page: Page): Promise<void> {
  await page.evaluate(() => Promise.all([...document.fonts].map((font) => font.load())));
}

/** Nichts ist breiter als der Bildschirm, kein Text ist abgeschnitten, und jede Taste trifft ein Finger. */
export async function expectNothingSticksOut(page: Page): Promise<void> {
  await withItsFont(page);
  const problems = await page.evaluate(() => {
    const found: string[] = [];
    const root = document.scrollingElement!;
    if (root.scrollWidth > window.innerWidth || root.scrollHeight > window.innerHeight) {
      found.push(`Die Seite rollt: ${root.scrollWidth} × ${root.scrollHeight}`);
    }
    const parts =
      'button, .state-field, .pane, .jog__choices, .signal dt, .signal dd, .dialog__body';
    for (const element of document.querySelectorAll<HTMLElement>(parts)) {
      const { left, right, width } = element.getBoundingClientRect();
      if (width === 0) continue;
      const name = `${element.className}: ${element.textContent.slice(0, 40)}`;
      if (left < 0 || right > window.innerWidth) found.push(`Ragt hinaus: ${name}`);
      // Lange Namen und Programmzeilen dürfen länger sein als ihr Feld.
      const isListed = element.matches('.message-line, .files button, .code, .files');
      if (!isListed && element.scrollWidth > element.clientWidth + 1) {
        found.push(`Abgeschnitten: ${name}`);
      }
    }
    for (const key of document.querySelectorAll<HTMLElement>('button, summary, label.check')) {
      const { height, width } = key.getBoundingClientRect();
      if (width === 0) continue;
      if (height < 47.5)
        found.push(`Nur ${height.toFixed(0)} hoch: ${key.textContent.slice(0, 40)}`);
    }
    return found;
  });
  expect(problems).toEqual([]);
}
