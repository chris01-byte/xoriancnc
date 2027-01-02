import { expect, type Locator, type Page } from '@playwright/test';

import type { FakeService } from './fake-service';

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

/** Öffne die Oberfläche am echten Service, so wie es die Startseite tut. */
export async function openMachine(page: Page): Promise<void> {
  await page.goto(process.env.XORIAN_LINK!);
}

/** Was die Oberfläche seit dem letzten Aufruf verlangt hat. */
export const actions = (service: FakeService) => service.takeSent().map(({ action }) => action);

/** Prüfe, dass genau diese Kommandos ankommen und danach keines mehr, wie langsam der Rechner auch ist. */
export async function expectOnly(
  page: Page,
  service: FakeService,
  expected: readonly string[],
  message = '',
): Promise<void> {
  const seen: string[] = [];
  const all = () => {
    seen.push(...actions(service));
    return [...seen];
  };
  await expect.poll(all, { intervals: [20, 50, 100], message }).toEqual(expected);
  await page.waitForTimeout(100);
  expect(all(), message).toEqual(expected);
}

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

/** Wählt in „Programm“ eine Datei am Rechner. */
export async function chooseFile(page: Page, name: string, text: string): Promise<void> {
  const file = { name, mimeType: 'text/plain', buffer: Buffer.from(text) };
  await page.getByLabel('Programm hochladen').setInputFiles(file);
}

/** Was für diese Achse als Istwert dasteht. */
export const shownPlace = async (page: Page, axis: string) =>
  Number(await page.getByRole('status', { name: `Istwert ${axis}` }).textContent());

/**
 * Drückt auf eine Taste des Einrichtbetriebs und wartet, bis ihr Schritt gefahren ist. Ein kurzer ist
 * vorbei, bevor der Status ihn zeigt. Grau zu sehen ist die Taste dabei vielleicht nie.
 */
export async function pressStep(page: Page, label: string): Promise<void> {
  const [, axis = '', distance = ''] = /^(.) .+, (.+) mm$/.exec(label) ?? [];
  const key = button(page, label);
  await expect(key).toBeEnabled();
  const before = await shownPlace(page, axis);
  await key.click();
  await expect
    .poll(async () => Math.abs((await shownPlace(page, axis)) - before))
    .toBeGreaterThan(0.9 * Number(distance.replace(',', '.')));
  await expect(key).toBeEnabled();
}
