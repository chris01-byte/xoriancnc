import { expect, type Locator, type Page } from '@playwright/test';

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

/** Liegt ganz im Bild, und nichts verdeckt es. */
export async function expectInside(page: Page, target: Locator): Promise<void> {
  const { height, width } = page.viewportSize()!;
  const box = (await target.boundingBox())!;
  const text = await target.innerText();
  expect(box.x, text).toBeGreaterThanOrEqual(0);
  expect(box.y, text).toBeGreaterThanOrEqual(0);
  expect(box.x + box.width, text).toBeLessThanOrEqual(width + 0.5);
  expect(box.y + box.height, text).toBeLessThanOrEqual(height + 0.5);
  const isCovered = await target.evaluate((element) => {
    const { height: high, left, top, width: wide } = element.getBoundingClientRect();
    return !element.contains(document.elementFromPoint(left + wide / 2, top + high / 2));
  });
  expect(isCovered, text).toBe(false);
}

/** So hoch ist eine Zeile, `--code-line`. */
const lineHeight = 26;

/**
 * Öffnet im Editor die Suche und sucht. Neben allen Hinweisen müssen noch fünf Zeilen Text Platz haben,
 * in die Felder muss etwas hineinpassen, und die gefundene Zeile muss zu sehen sein.
 */
export async function findInText(page: Page, text: Locator, wanted: string, line: number) {
  await page.getByRole('button', { name: 'Suchen und ersetzen' }).click();
  const search = page.getByLabel('Suchen', { exact: true });
  await expect(search).toBeFocused();
  await expectInside(page, search);
  for (const field of [search, page.getByLabel('Ersetzen durch')]) {
    expect((await field.boundingBox())!.width).toBeGreaterThan(115);
  }
  await expectNothingSticksOut(page);
  expect((await text.boundingBox())!.height).toBeGreaterThanOrEqual(5 * lineHeight);
  await search.fill(wanted);
  await search.press('Enter');
  await expect(text).toBeFocused();
  const isInSight = () =>
    text.evaluate(
      (area, middle) => {
        const { left, top } = area.getBoundingClientRect();
        return document.elementFromPoint(left + 20, top + middle - area.scrollTop) === area;
      },
      (line - 0.5) * lineHeight,
    );
  await expect.poll(isInSight).toBe(true);
}
