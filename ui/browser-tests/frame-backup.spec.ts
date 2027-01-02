import { expect, test, type Page } from '@playwright/test';

import type { RestorePlan, Stick } from '../src/api/storage-api';
import { FakeService } from './fake-service';
import { button, middle, openView, stopButton } from './pages';

const sizes = { Maschine: [1280, 800], klein: [1024, 600], Telefon: [390, 844] } as const;

const stick: Stick = {
  id: 'sda1',
  label: 'WERKSTATT',
  free_bytes: 14_900_000_000,
  is_writable: true,
  files: [
    { path: 'halterung-links.ngc', size_bytes: 48_200, modified_at: '2027-01-02T08:12:00Z' },
    { path: 'teile/platte 6 mm.nc', size_bytes: 12_300, modified_at: '2026-12-30T10:00:00Z' },
    {
      path: 'Fraese-2026-12-31-120000.xoriancnc.tar.gz',
      size_bytes: 1_640_000,
      modified_at: '2026-12-31T12:00:00Z',
    },
  ],
  is_complete: true,
};
const plan: RestorePlan = {
  plan_id: 'plan-1',
  created_at: '2026-12-31T12:00:00Z',
  release: '0.15.0-a1b2c3d4',
  machine: 'Portalfräse',
  is_this_machine: true,
  active_profile: { before: 'fraese-2', after: 'fraese' },
  changes: [
    { area: 'profiles', new: [], changed: [], gone: ['fraese-2'] },
    { area: 'programs', new: ['alte-halterung.ngc'], changed: ['deckel.ngc'], gone: ['neu.ngc'] },
    { area: 'zero_points', new: [], changed: ['G54', 'G55'], gone: [] },
    { area: 'tools', new: [], changed: ['T3'], gone: ['T12'] },
  ],
  proofs: 'kept',
  has_other_hal_lines: false,
};

/** Spielt Sicherung und Sticks nach. Zurück kommt, was die Seite davon verlangt hat. */
async function useStorage(page: Page): Promise<string[]> {
  const asked: string[] = [];
  await page.route(/\/api\/v1\/(backup|restore|sticks)/, async (route) => {
    const { pathname } = new URL(route.request().url());
    const place = decodeURIComponent(pathname.replace('/api/v1/', ''));
    if (place !== 'sticks') asked.push(`${route.request().method()} ${place}`);
    if (place === 'sticks') await route.fulfill({ json: { v: 1, sticks: [stick] } });
    else if (place === 'restore/check') await route.fulfill({ json: { v: 1, ...plan } });
    else if (place === 'restore')
      await route.fulfill({ status: 202, json: { v: 1, kept_as: 'davor.xoriancnc.tar.gz' } });
    else if (route.request().method() === 'PUT')
      await route.fulfill({
        status: 201,
        json: { v: 1, file: { path: 'x', size_bytes: 1, modified_at: '2027-01-02T08:12:00Z' } },
      });
    else if (place === 'backup')
      await route.fulfill({
        body: 'sicherung',
        headers: { 'content-disposition': 'attachment; filename="Fraese.xoriancnc.tar.gz"' },
      });
    else await route.fulfill({ body: 'G21\nM2\n' });
  });
  return asked;
}

/** SAFETY: An seiner Stelle muss wirklich „Stopp“ liegen, und er muss wirken. */
async function expectStop(page: Page, service: FakeService): Promise<void> {
  service.takeSent();
  const { x, y } = await middle(stopButton(page));
  await page.mouse.click(x, y);
  await expect.poll(() => service.takeSent().map(({ action }) => action)).toContain('program.stop');
}

async function openBackup(page: Page): Promise<void> {
  await openView(page, 'Konfiguration');
  await button(page, 'Sicherung').click();
}

for (const [name, [width, height]] of Object.entries(sizes)) {
  test.describe(name, () => {
    test.use({ viewport: { width, height } });

    test('zeigt ganz, was sich beim Zurückspielen ändert, und „Stopp“ bleibt frei', async ({
      page,
    }) => {
      const service = await FakeService.open(page);
      const asked = await useStorage(page);
      await openBackup(page);
      await page.getByLabel('Sicherung zurückspielen').setInputFiles({
        name: 'Fraese.xoriancnc.tar.gz',
        mimeType: 'application/gzip',
        buffer: Buffer.from('x'),
      });

      const dialog = page.getByRole('dialog', { name: 'Diese Sicherung zurückspielen?' });
      await expect(dialog.getByText('danach weg: neu.ngc')).toBeVisible();
      await expectStop(page, service);
      const confirm = button(page, 'Zurückspielen');
      await expect(confirm).toBeEnabled();
      expect(asked).toEqual(['POST restore/check']);
      await confirm.click();

      await expect(page.getByText('davor.xoriancnc.tar.gz')).toBeVisible();
      expect(asked).toEqual(['POST restore/check', 'POST restore']);
    });
  });
}

test.describe('am Bildschirm der Maschine', () => {
  test.use({ userAgent: 'Mozilla/5.0 (X11; Linux x86_64) Chrome/134.0.0.0 XorianScreen' });

  test('SAFETY: öffnet ein Programm vom Stick, ohne dass „Stopp“ verschwindet', async ({
    page,
  }) => {
    const service = await FakeService.open(page);
    await useStorage(page);
    await openView(page, 'Programm');
    page.on('filechooser', () => {
      throw new Error('Die Dateiauswahl des Browsers läge über „Stopp“.');
    });
    await button(page, 'Programm hochladen').click();

    const file = page.getByRole('button', { name: /halterung-links\.ngc/ });
    await expect(file).toBeVisible();
    await expect(page.getByText('xoriancnc.tar.gz')).toHaveCount(0);
    await expectStop(page, service);
    await expect(file).toBeEnabled();
    await file.click();

    await expect(page.getByRole('dialog')).toHaveCount(0);
    await expect.poll(() => service.programs['halterung-links.ngc']).toBe('G21\nM2\n');
  });

  test('speichert die Sicherung auf den Stick und sagt, wann er heraus darf', async ({ page }) => {
    const service = await FakeService.open(page);
    const asked = await useStorage(page);
    await openBackup(page);
    await button(page, 'Sicherung speichern').click();
    await page.getByRole('button', { name: /WERKSTATT.*15 GB frei/ }).click();

    await expect(page.getByText('Der Stick darf jetzt heraus.')).toBeVisible();
    await expectStop(page, service);
    expect(asked).toEqual(['GET backup', 'PUT sticks/sda1/files/Fraese.xoriancnc.tar.gz']);
  });

  test('speichert auch das Protokoll auf den Stick', async ({ page }) => {
    await FakeService.open(page);
    const asked = await useStorage(page);
    await page.route('**/api/v1/log/2026-12', (route) => route.fulfill({ body: '{}\n' }));
    await openView(page, 'Diagnose');
    await button(page, 'Protokoll speichern').click();
    await page.getByRole('button', { name: /WERKSTATT/ }).click();

    await expect(page.getByText('Der Stick darf jetzt heraus.')).toBeVisible();
    expect(asked).toEqual(['PUT sticks/sda1/files/xoriancnc-2026-12.jsonl']);
  });
});
