import { expect, test, type Locator, type Page } from '@playwright/test';

import type { RunningProof } from '../src/api/protocol';
import { expectNothingSticksOut } from './measure';
import { button } from './pages';
import { atTask, openProfile, openTask } from './profiles';

const screens = {
  '1280 × 800': { width: 1280, height: 800 },
  '1024 × 600': { width: 1024, height: 600 },
  '1920 × 1080': { width: 1920, height: 1080 },
  '768 × 1024': { width: 768, height: 1024 },
  '390 × 844': { width: 390, height: 844 },
  '320 × 568': { width: 320, height: 568 },
} as const;
/** Auf diesen steht alles nebeneinander. Auf den anderen rollt die Seite. */
const isPanel = ({ width }: { width: number }) => width > 900;

const formPages = [
  'Maschine',
  'Achsen',
  'Antriebe',
  'Schalter',
  'Referenz',
  'Spindel',
  'Taster',
  'Extras',
] as const;

const tasks: Record<string, Parameters<typeof openTask>[1]> = {
  'eine andere Klemme hat sich gemeldet': {
    page: 'switches',
    proof: 'switch.x.home',
    tripped: false,
    other_terminal: 12,
  },
  'ein Schalter war schon ausgelöst': {
    page: 'switches',
    proof: 'switch.x.home',
    step: 'answer',
    tripped: false,
    hint: 'Jetzt meldet er sich nicht mehr. Stand vorher die Achse darauf, war der Draht ab oder hat ihn schon jemand betätigt, noch einmal beginnen. Betätigt ihn gerade jemand, meldet er sich umgekehrt.',
  },
  'mit dem Datenblatt vergleichen': { page: 'drives', proof: 'drive.x', step: 'compare' },
  'wohin ist sie gefahren': {
    page: 'direction',
    proof: 'direction.y',
    step: 'answer',
    moved_mm: 1,
  },
  'auf den Endschalter fahren': {
    page: 'homing',
    proof: 'stop.z.max',
    step: 'drive',
    tripped: false,
    moved_mm: 0,
    hint: 'Die Achse steht schon auf diesem Endschalter. Zuerst mit „Vom Endschalter wegfahren“ oder, bei gedrücktem Not-Aus, von Hand herunter.',
  },
  'der Endschalter vom anderen Ende hat sich gemeldet': {
    page: 'homing',
    proof: 'stop.x.max',
    step: 'answer',
    tripped: false,
    moved_mm: 0.6,
    hint: 'Gemeldet hat sich Endschalter X minus, und der sollte am anderen Ende sitzen.',
  },
  'den Not-Aus entriegeln': { page: 'switches', proof: 'switch.x.min', step: 'release_estop' },
  'am Ende der Seite meldet sich noch etwas': {
    page: 'switches',
    step: 'done',
    hint: 'Jetzt sollte sich nichts mehr melden. Es meldet sich aber noch: Endschalter X minus und Taster. Ist dort nichts betätigt, abgezogen oder ausgesteckt, stimmt die Kontaktart nicht. Wer so beendet, prüft es danach noch einmal.',
  },
  'das andere Gerät ist weg': { page: 'switches', proof: 'switch.x.min', step: 'abandoned' },
  'die Messuhr ablesen': { page: 'scale', proof: 'scale.x', step: 'measure', moved_mm: 10 },
  'die Spindel laufen lassen': { page: 'spindle', proof: 'spindle.ccw', step: 'answer' },
};

for (const [name, size] of Object.entries(screens)) {
  test.describe(name, () => {
    test.use({ viewport: size });

    test('Jede Seite zum Ausfüllen passt auf den Bildschirm', async ({ page }) => {
      await openProfile(page);
      for (const title of formPages) {
        await test.step(title, async () => {
          const pages = page.getByRole('navigation', { name: 'Angaben' });
          await pages.getByRole('button', { name: new RegExp(`^${title}`) }).click();
          await expect(page.getByText(`Angaben: ${title}`)).toBeVisible();
          await expectNothingSticksOut(page);
          if (!isPanel(size)) return;
          // Was ein Feld bedeutet und wie es weitergeht, steht immer da, ohne zu rollen.
          await expectInside(page, page.locator('.profile-form__help'));
          await expectInside(page, page.locator('.profile-form > .actions'));
        });
      }
    });

    test('Der Expertenmodus passt auf den Bildschirm, auch mit der Suche', async ({ page }) => {
      await openProfile(page);
      await button(page, 'Expertenmodus').click();
      const text = page.getByRole('textbox', { name: 'Expertenmodus' });
      await text.fill('# Eine Zeile\n'.repeat(200));
      await expectNothingSticksOut(page);
      await button(page, 'Suchen und ersetzen').click();
      await expect(page.getByLabel('Ersetzen durch')).toBeVisible();
      await expectNothingSticksOut(page);
      await text.scrollIntoViewIfNeeded();
      expect((await text.boundingBox())!.height).toBeGreaterThan(100);
      if (!isPanel(size)) return;
      await expectInside(page, text);
      await expectInside(page, button(page, 'Entwurf speichern'));
    });

    test('Die Prüfung mit vielen Warnungen passt auf den Bildschirm', async ({ page }) => {
      await openProfile(page);
      await button(page, 'Prüfen und aktivieren').click();
      await expect(page.getByRole('checkbox')).toHaveCount(5);
      await expectNothingSticksOut(page);
    });

    for (const [what, running] of Object.entries(tasks)) {
      test(`Inbetriebnahme: ${what}`, async ({ page }) => {
        await openTask(page, running);
        await expect(page.locator('.task')).toBeVisible();
        await expectNothingSticksOut(page);
        for (const key of await page.locator('.task button').all()) {
          // Auf dem Telefon liegen unten fest die Tasten. Zu sehen ist es erst darüber.
          await key.evaluate((element) => element.scrollIntoView({ block: 'center' }));
          await expectInside(page, key);
        }
        if (!isPanel(size)) return;
        await expectInside(page, page.locator('.commissioning__keys'));
        // SAFETY: Frage und Antworten sind ganz zu sehen, ohne dass jemand rollt.
        await page.locator('.commissioning__body').evaluate((body) => body.scrollTo(0, 0));
        for (const key of await page.locator('.task button').all()) await expectInside(page, key);
      });
    }
  });
}

/** Liegt ganz im Bild, und nichts verdeckt es. */
async function expectInside(page: Page, target: Locator): Promise<void> {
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

/** Bringt den Auftrag in Sicht, wie jemand, der ihn liest. Auf dem Telefon ist dafür zu rollen. */
const seeTask = (page: Page) => page.locator('.task').evaluate((task) => task.scrollIntoView());

const at: Partial<RunningProof> & { page: 'direction' } = {
  page: 'direction',
  proof: 'direction.x',
  step: 'drive',
  moved_mm: 0,
};
const question = { ...at, step: 'answer', moved_mm: 1 } as const;

for (const name of ['1280 × 800', '1024 × 600', '390 × 844'] as const) {
  test.describe(`SAFETY: Die Fahrtasten der Inbetriebnahme auf ${name}`, () => {
    test.use({ viewport: screens[name] });

    test('bleiben, wo sie sind, was auch immer darüber steht', async ({ page }) => {
      // Nach dem ersten Schritt erscheint die Frage. Sie schob die Tasten nach unten, und wo eben noch
      // „X+“ war, lag „Gar nicht“.
      const service = await openTask(page, at);
      const key = button(page, 'X plus, 1 mm');
      await seeTask(page);
      const before = await key.boundingBox();
      for (const running of [
        question,
        { ...question, hint: 'Die Achse ist noch nicht weit genug gefahren. '.repeat(3) },
        at,
      ]) {
        service.show(atTask(running));
        await expect(page.locator('.task')).toHaveAttribute('data-step', running.step!);
        expect(await key.boundingBox()).toEqual(before);
      }
    });

    test('beantworten mit einem Doppelklick keine Frage', async ({ page }) => {
      const service = await openTask(page, at);
      service.answers['setup.step'] = ({ id }) => {
        service.show(atTask(question));
        return { v: 1, type: 'command.response', id, status: 'accepted' };
      };
      const key = button(page, 'X plus, 1 mm');
      await seeTask(page);
      const { height, width, x, y } = (await key.boundingBox())!;
      service.takeSent();
      for (let press = 0; press < 4; press += 1) {
        await page.mouse.click(x + width / 2, y + height / 2);
        await page.waitForTimeout(60);
      }
      const asked = service.takeSent().map(({ action }) => action);
      expect(asked.length).toBeGreaterThan(0);
      expect(new Set(asked)).toEqual(new Set(['setup.step']));
    });
  });
}
