import { expect, test, type Page } from '@playwright/test';

import { baseStatus } from '../tests/status-fixtures';
import { FakeService } from './fake-service';
import { actions, button, stopButton, untilUnguarded } from './pages';

/** Die Anmeldung auf jedem Gerät, das zusehen oder bedienen kann (ADR-0028). */
const screens = {
  Maschine: { width: 1280, height: 800 },
  'kleiner Bildschirm': { width: 1024, height: 600 },
  Tablet: { width: 768, height: 1024 },
  Telefon: { width: 390, height: 844 },
  'Telefon quer': { width: 844, height: 390 },
  'altes Telefon quer': { width: 568, height: 320 },
  'altes Telefon': { width: 320, height: 568 },
};
const watching = {
  ...baseStatus,
  access: { ...baseStatus.access, role: 'observer' as const },
};
const secret = 'Kühler Stahl 42';
/** So heißt die Seite auf einem Tablet. Nur dort kommt sie verschlüsselt. */
const inNetwork = 'https://fraese.test:8443/';

/** Gib die gebaute Oberfläche unter der Adresse aus, die ein Tablet benutzt. */
async function serveInNetwork(page: Page, baseURL: string): Promise<void> {
  await page.route(`${inNetwork}**`, async (route) => {
    const { pathname } = new URL(route.request().url());
    await route.fulfill({ response: await route.fetch({ url: new URL(pathname, baseURL).href }) });
  });
}

for (const [name, viewport] of Object.entries(screens)) {
  test(`${name}: Die Anmeldung passt auf den Bildschirm und lässt sich ausfüllen`, async ({
    page,
  }) => {
    await page.setViewportSize(viewport);
    await FakeService.open(page, watching, { method: 'password', secret });
    const login = page.getByRole('dialog', { name: 'Zusehen' });
    await expect(login).toContainText('Bedienen und anhalten geht nur an der Maschine');
    // SAFETY: Ein „Stopp“ ohne Wirkung wäre schlimmer als keines.
    await expect(stopButton(page)).toHaveCount(0);

    await page.getByLabel('Kennwort').fill('falsch');
    await button(page, 'Anmelden').scrollIntoViewIfNeeded();
    await expect(button(page, 'Anmelden')).toBeInViewport({ ratio: 1 });
    await button(page, 'Anmelden').click();
    await expect(page.getByRole('alert')).toHaveText('Das Kennwort stimmt nicht.');
    // Nichts ragt seitlich hinaus.
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth),
    ).toBeLessThanOrEqual(0);

    await page.getByLabel('Kennwort').fill(secret);
    await page.keyboard.press('Enter');
    await expect(page.locator('.state-field')).toContainText('Bereit');
    await expect(page.getByRole('main')).toHaveAttribute('data-observer', 'true');
    await expect(stopButton(page)).toHaveCount(0);
  });
}

test('SAFETY: Im Netz gibt es zu keiner Zeit ein „Stopp“ und keine Taste der Maschine', async ({
  baseURL,
  page,
}) => {
  // Ein Tablet zeigte beides, bis der Service geantwortet hatte. Beides tat nichts.
  await page.addInitScript(() => {
    const seen = new Set<string>();
    (window as unknown as { seen: Set<string> }).seen = seen;
    new MutationObserver(() => {
      for (const each of document.querySelectorAll('.stop-button, .views button, .softkey')) {
        seen.add(each.textContent ?? '');
      }
    }).observe(document, { childList: true, subtree: true });
  });
  await serveInNetwork(page, baseURL!);
  const login = { method: 'password' as const, secret };
  const service = await FakeService.open(page, watching, login, inNetwork);
  await expect(page.getByLabel('Kennwort')).toBeVisible();
  await service.disconnect();
  await expect(page.getByRole('dialog', { name: 'Zusehen' })).toHaveCount(0);
  service.reconnect();
  await page.getByLabel('Kennwort').fill(secret);
  await untilUnguarded(page);
  await page.keyboard.press('Enter');
  await expect(page.locator('.state-field')).toContainText('Bereit');

  // Auch neu geladen, wenn der Service so lange schweigt, dass die Tafel kommt.
  await service.disconnect();
  await page.reload();
  await expect(page.getByRole('alertdialog')).toBeVisible();
  service.reconnect();
  await expect(page.locator('.state-field')).toContainText('Bereit');
  expect(await page.evaluate(() => [...(window as unknown as { seen: Set<string> }).seen])).toEqual(
    [],
  );

  // Hell und dunkel darf umschalten, wer zusieht. Eine Werkstatt ist selten so hell wie ein Büro.
  await button(page, 'Zur dunklen Darstellung wechseln').click();
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark');
});

for (const [name, viewport] of Object.entries(screens)) {
  test(`SAFETY: ${name}: Ein wartender Stopp verdeckt die Anmeldung nicht`, async ({ page }) => {
    await page.setViewportSize(viewport);
    const service = await FakeService.open(page);
    await expect(stopButton(page)).toBeVisible();
    await service.disconnect();
    await stopButton(page).click();
    await expect(page.getByRole('alert')).toContainText('Stopp nicht zugestellt');
    service.login = { method: 'access_key', secret: 'abc' };
    service.reconnect();

    const login = page.getByRole('dialog', { name: 'Kein Zugang' });
    await expect(login.getByRole('alert')).toContainText('Not-Aus benutzen!');
    const parts = [
      login.getByRole('alert'),
      login.getByRole('heading', { name: 'Kein Zugang' }),
      login.getByLabel('Zugangsschlüssel'),
      login.getByRole('button', { name: 'Anmelden' }),
    ];
    // Alles steht untereinander und lässt sich in das Bild rollen.
    const tops: number[] = [];
    for (const part of parts) {
      await part.scrollIntoViewIfNeeded();
      const { height, y } = (await part.boundingBox())!;
      const { height: space, y: start } = (await login.boundingBox())!;
      expect(y).toBeGreaterThanOrEqual(start - 1);
      expect(y + Math.min(height, space)).toBeLessThanOrEqual(start + space + 1);
      const scrolled = await login.evaluate((element) => element.scrollTop);
      tops.push(y + scrolled, y + scrolled + height);
    }
    expect(tops).toEqual([...tops].sort((left, right) => left - right));

    // Mit der Anmeldung geht er hinaus.
    await login.getByLabel('Zugangsschlüssel').fill(' http://127.0.0.1:8400/#key=abc ');
    await untilUnguarded(page);
    await page.keyboard.press('Enter');
    await expect(stopButton(page)).toBeVisible();
    await expect.poll(() => actions(service)).toContain('program.stop');
  });
}

test('SAFETY: Mit Schlüssel fragt die Seite nie, auch nicht nach einer Unterbrechung', async ({
  page,
}) => {
  const service = await FakeService.open(page, baseStatus, { method: 'access_key', secret: 'abc' });
  await expect(page.getByRole('dialog', { name: 'Kein Zugang' })).toBeVisible();

  // So öffnet die Startseite sie.
  await page.goto('/#key=abc');
  await expect(stopButton(page)).toBeVisible();
  expect(new URL(page.url()).hash).toBe('');

  let asked = 0;
  await page.exposeFunction('noticeDialog', () => (asked += 1));
  await page.evaluate(() => {
    new MutationObserver(() => {
      if (document.querySelector('.login') !== null) {
        void (window as unknown as { noticeDialog: () => void }).noticeDialog();
      }
    }).observe(document.body, { childList: true, subtree: true });
  });
  for (let count = 0; count < 3; count += 1) {
    await service.disconnect();
    service.reconnect();
    await expect(button(page, 'Referenzfahrt')).toBeEnabled();
  }
  await page.reload();
  await expect(stopButton(page)).toBeVisible();
  expect(asked).toBe(0);
});
