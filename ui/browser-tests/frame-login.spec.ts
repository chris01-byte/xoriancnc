import { expect, test } from '@playwright/test';

import { baseStatus } from '../tests/status-fixtures';
import { FakeService } from './fake-service';
import { button, stopButton } from './pages';

/** Die Anmeldung auf jedem Gerät, das zusehen oder bedienen kann (ADR-0028). */
const screens = {
  Maschine: { width: 1280, height: 800 },
  'kleiner Bildschirm': { width: 1024, height: 600 },
  Tablet: { width: 768, height: 1024 },
  Telefon: { width: 390, height: 844 },
  'Telefon quer': { width: 844, height: 390 },
  'altes Telefon': { width: 320, height: 568 },
};
const watching = {
  ...baseStatus,
  access: { ...baseStatus.access, role: 'observer' as const },
};
const secret = 'Kühler Stahl 42';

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
