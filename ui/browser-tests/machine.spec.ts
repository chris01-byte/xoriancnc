import { expect, test, type Page } from '@playwright/test';

import { button, openView, stopButton } from './pages';

/**
 * Die wichtigsten Handgriffe an einem echten LinuxCNC im Simulator, so wie ein Bediener sie macht. Jeder
 * Test bringt die Maschine zuerst selbst in einen bekannten Zustand.
 */
test.describe.configure({ mode: 'serial' });

const program = [
  'G21 G90 G17',
  'T5 M6',
  'G43 H5',
  'S1000 M3',
  'G0 X5 Y5',
  'G1 X60 F600',
  'G1 Y40',
  'M2',
];
const slow = 20_000;

const state = (page: Page) => page.locator('.state-field');
const axisValue = (page: Page, axis: string) =>
  page.getByRole('status', { name: `Istwert ${axis}` });
const read = async (page: Page, axis: string) => Number(await axisValue(page, axis).textContent());

async function home(page: Page): Promise<void> {
  await button(page, 'Referenzfahrt').click();
  await button(page, 'Referenzfahrt starten').click();
}

/** Öffne die Seite, schalte ein und referenziere, wenn es nötig ist. */
async function makeReady(page: Page): Promise<void> {
  await page.goto('/');
  await expect(state(page)).toContainText(/Not-Aus|Maschine aus|Nicht referenziert|Bereit/, {
    timeout: slow,
  });
  if (/Not-Aus|Maschine aus/.test((await state(page).textContent())!)) {
    await button(page, 'Maschine einschalten').click();
    await expect(state(page)).toContainText(/Nicht referenziert|Bereit/);
  }
  if ((await state(page).textContent())!.includes('Nicht referenziert')) await home(page);
  await expect(state(page)).toContainText('Bereit', { timeout: slow });
}

/** Lege das Werkzeug an, das `program` braucht, falls es fehlt. */
async function ensureTool(page: Page): Promise<void> {
  await openView(page, 'Werkzeuge');
  await expect(page.getByRole('table')).toBeVisible();
  await page.waitForTimeout(500);
  if ((await button(page, 'T5').count()) > 0) return;
  await button(page, 'Werkzeug anlegen').click();
  await page.getByLabel('Nummer').fill('5');
  await page.getByLabel('Tasche').fill('5');
  await page.getByLabel('Durchmesser (mm)').fill('6');
  await page.getByLabel('Länge (mm)').fill('10');
  await button(page, 'Werkzeug speichern').click();
  await expect(button(page, 'T5')).toBeVisible();
}

async function uploadAndLoad(page: Page): Promise<void> {
  await openView(page, 'Programm');
  await page.getByLabel('Programm hochladen').setInputFiles({
    name: 'browsertest.ngc',
    mimeType: 'text/plain',
    buffer: Buffer.from(program.join('\n')),
  });
  await expect(button(page, 'browsertest.ngc')).toHaveAttribute('aria-pressed', 'true');
  await button(page, 'In Maschine laden').click();
  await expect(page.locator('.program-bar')).toContainText('browsertest.ngc');
}

async function start(page: Page): Promise<void> {
  await openView(page, 'Ausführen');
  await expect(button(page, 'Start')).toBeEnabled();
  await button(page, 'Start').click();
  const dialog = page.getByRole('dialog');
  await expect(dialog.getByText('Fahrbereich in Maschinenkoordinaten')).toBeVisible({
    timeout: slow,
  });
  for (const finding of await dialog.getByRole('checkbox').all()) await finding.check();
  await button(page, 'Programm starten').click();
}

/** Halte den Knopf, bis der Wechsel bestätigt ist. */
async function confirmToolChange(page: Page): Promise<void> {
  const confirm = page.getByRole('button', { name: /^T5 ist eingesetzt/ });
  await expect(confirm).toBeEnabled({ timeout: slow });
  const { height, width, x, y } = (await confirm.boundingBox())!;
  await page.mouse.move(x + width / 2, y + height / 2);
  await page.mouse.down();
  await expect(page.getByRole('dialog', { name: 'Werkzeugwechsel' })).toHaveCount(0, {
    timeout: 5000,
  });
  await page.mouse.up();
}

test('Einschalten und referenzieren', async ({ page }) => {
  await makeReady(page);
  await expect(page.locator('.position__homed[data-homed="true"]')).toHaveCount(3);
});

test('Ein Druck auf das Tastenkreuz fährt genau einen Schritt', async ({ page }) => {
  await makeReady(page);
  await button(page, '1 mm').click();
  const before = await read(page, 'X');
  await page.getByRole('button', { name: 'X plus, 1 mm' }).click();
  await expect.poll(() => read(page, 'X')).toBeCloseTo(before + 1, 3);
  await expect(state(page)).toContainText('Bereit');
  await page.getByRole('button', { name: 'X minus, 1 mm' }).click();
  await expect.poll(() => read(page, 'X')).toBeCloseTo(before, 3);
});

test('SAFETY: „Dauernd“ fährt nur, solange jemand hält', async ({ page }) => {
  await makeReady(page);
  await button(page, 'Dauernd').click();
  const before = await read(page, 'Y');
  const { height, width, x, y } = (await page
    .getByRole('button', { name: 'Y plus, Dauernd' })
    .boundingBox())!;
  await page.mouse.move(x + width / 2, y + height / 2);
  await page.mouse.down();
  await expect(state(page)).toContainText('Joggen');
  await page.waitForTimeout(700);
  await page.mouse.up();
  await expect(state(page)).toContainText('Bereit');
  const stopped = await read(page, 'Y');
  expect(stopped).toBeGreaterThan(before + 1);
  await page.waitForTimeout(400);
  expect(await read(page, 'Y')).toBe(stopped);
});

test('Nullpunkt setzen und eine MDI-Zeile fahren', async ({ page }) => {
  await makeReady(page);
  await button(page, 'X auf 0 setzen').click();
  await button(page, 'Nullpunkt setzen').click();
  await expect(axisValue(page, 'X')).toHaveText('0.000');
  await openView(page, 'Programm');
  await page.getByLabel('MDI-Zeile').fill('G0 X12.5');
  await button(page, 'Zeile ausführen').click();
  await expect(axisValue(page, 'X')).toHaveText('12.500', { timeout: slow });
});

test('Eine unmögliche Fahrt lehnt LinuxCNC ab, und das steht auf Deutsch da', async ({ page }) => {
  await makeReady(page);
  await openView(page, 'Programm');
  await page.getByLabel('MDI-Zeile').fill('G0 X9000');
  await button(page, 'Zeile ausführen').click();
  await expect(page.locator('.message-line')).toContainText('über die Grenze der Achse X hinaus');
  await expect(state(page)).toContainText('Bereit');
});

test('SAFETY: „Stopp“ hält eine Referenzfahrt an', async ({ page }) => {
  await makeReady(page);
  await home(page);
  await expect(state(page)).toContainText('Referenzfahrt');
  await stopButton(page).click();
  await expect(state(page)).toContainText(/Nicht referenziert|Bereit/, { timeout: 5000 });
  const stopped = await Promise.all(['X', 'Y', 'Z'].map((axis) => read(page, axis)));
  await page.waitForTimeout(400);
  expect(await Promise.all(['X', 'Y', 'Z'].map((axis) => read(page, axis)))).toEqual(stopped);
});

test('Ein Programm mit Werkzeugwechsel läuft bis zum Ende', async ({ page }) => {
  await makeReady(page);
  await ensureTool(page);
  await uploadAndLoad(page);
  await start(page);
  await expect(page.getByRole('dialog', { name: 'Werkzeugwechsel' })).toBeVisible({
    timeout: slow,
  });
  await expect(state(page)).toContainText('T5 einsetzen');
  await confirmToolChange(page);
  await expect(state(page)).toContainText('Programm läuft');
  await expect(page.locator('.blocks [aria-current]')).toContainText('G1');
  await expect(page.locator('.program-bar')).toContainText('Fertig', { timeout: 60_000 });
  await expect(state(page)).toContainText('Bereit');
});

test('SAFETY: „Stopp“ und „Pause“ halten ein laufendes Programm an', async ({ page }) => {
  await makeReady(page);
  await ensureTool(page);
  await uploadAndLoad(page);
  await start(page);
  // Steckt T5 noch vom vorigen Lauf, verlangt LinuxCNC keinen Wechsel.
  const change = page.getByRole('dialog', { name: 'Werkzeugwechsel' });
  await expect(change.or(state(page).getByText('Programm läuft'))).toBeVisible({ timeout: slow });
  if ((await change.count()) > 0) await confirmToolChange(page);
  await expect(page.locator('.blocks [aria-current]')).toContainText('G1', { timeout: slow });

  await button(page, 'Pause').click();
  await expect(state(page)).toContainText('Pause', { timeout: 5000 });
  const paused = await read(page, 'X');
  await page.waitForTimeout(400);
  expect(await read(page, 'X')).toBe(paused);
  await button(page, 'Fortsetzen').click();
  await expect(state(page)).toContainText('Programm läuft');

  await page.keyboard.press('Escape');
  await expect(page.locator('.program-bar')).toContainText('Abgebrochen', { timeout: 5000 });
  await expect(state(page)).toContainText('Bereit', { timeout: 5000 });
  const stopped = await read(page, 'X');
  await page.waitForTimeout(400);
  expect(await read(page, 'X')).toBe(stopped);
});

test('SAFETY: „Maschine ausschalten“ schaltet aus, danach ist nichts mehr referenziert', async ({
  page,
}) => {
  await makeReady(page);
  await button(page, 'Maschine ausschalten').click();
  await expect(state(page)).toContainText('Maschine aus');
  await expect(page.locator('.position__homed[data-homed="false"]')).toHaveCount(3);
  await expect(page.getByRole('button', { name: /^X plus/ })).toBeDisabled();
});
