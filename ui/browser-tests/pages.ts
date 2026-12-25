import type { Page } from '@playwright/test';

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

export async function openView(page: Page, view: View): Promise<void> {
  await page.getByRole('navigation').getByRole('button', { name: view }).click();
  if (view === 'Konfiguration' && (await page.getByRole('dialog').count()) > 0) {
    await button(page, 'Konfiguration öffnen').click();
  }
}
