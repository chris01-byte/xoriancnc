import { expect, type Locator, type Page } from '@playwright/test';

export const views = [
  'Einrichten',
  'Ausführen',
  'Werkzeuge',
  'Programm',
  'Diagnose',
  'Konfiguration',
] as const;
export type View = (typeof views)[number];

export const button = (page: Page, name: string) => page.getByRole('button', { name, exact: true });
/** Darauf steht außerdem „Esc“ oder „Hält an“. */
export const stopButton = (page: Page) => page.getByRole('button', { name: /^Stopp/ });

export async function middle(target: Locator) {
  const { height, width, x, y } = (await target.boundingBox())!;
  return { x: x + width / 2, y: y + height / 2 };
}

/**
 * Wo „Stopp“ für das Auge endet, genau wie das Zustandsfeld daneben. Auf manchen Bildschirmen gehört
 * ihm noch ein Streifen darunter.
 */
export const visibleEndOfStop = (page: Page) =>
  page.locator('.state-field').evaluate((field) => field.getBoundingClientRect().bottom);

/** Warte, bis die Seite nach einem Druck auf „Stopp“ oder einem Dialog wieder alles annimmt. */
export const untilUnguarded = (page: Page) =>
  expect(page.locator('body[data-guarded]')).toHaveCount(0, { timeout: 4000 });

export async function openView(page: Page, view: View): Promise<void> {
  await page.getByRole('navigation').getByRole('button', { name: view }).click();
  if (view === 'Konfiguration' && (await page.getByRole('dialog').count()) > 0) {
    await button(page, 'Konfiguration öffnen').click();
  }
}
