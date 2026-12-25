import { expect, test, type Page } from '@playwright/test';

import { baseStatus, rejectedResponse, withProgram } from '../tests/status-fixtures';
import { FakeService } from './fake-service';
import { Fingers } from './fingers';
import {
  actions,
  button,
  expectOnly,
  middle,
  openView,
  stopButton,
  untilUnguarded,
  visibleEndOfStop,
} from './pages';

/** Was Hände wirklich tun: wischen, danebengreifen, hämmern und Tasten festhalten. */
const running = withProgram(
  { name: 'halterung.ngc', state: 'active', line: 4 },
  { activity: 'program', mode: 'auto' },
);
const paused = withProgram(
  { name: 'halterung.ngc', state: 'active', line: 4 },
  { activity: 'program_paused', mode: 'auto' },
);
const scrolled = (page: Page) => page.locator('.frame__body').evaluate((body) => body.scrollTop);
const phone = { width: 390, height: 844 };
const tablet = { width: 768, height: 1024 };

/** Der Regler für den Vorschub und sein Griff. */
async function feedSlider(page: Page) {
  const slider = page.locator('.slider').filter({
    has: page.getByRole('slider', { name: 'Override Vorschub' }),
  });
  return { box: (await slider.boundingBox())!, handle: slider.locator('.slider__handle') };
}

test.describe('SAFETY: Regler für Vorschub und Spindel', () => {
  for (const [name, viewport] of Object.entries({ Telefon: phone, Tablet: tablet })) {
    test.describe(name, () => {
      test.use({ hasTouch: true, viewport });

      test('Antippen und Wischen verstellen nichts', async ({ page }) => {
        const service = await FakeService.open(page, running);
        await openView(page, 'Ausführen');
        await untilUnguarded(page);
        const fingers = await Fingers.on(page);
        const { box, handle } = await feedSlider(page);
        const knob = await middle(handle);
        const rightEnd = { x: box.x + box.width - 6, y: box.y + box.height / 2 };
        service.takeSent();
        for (const place of [rightEnd, knob]) {
          await fingers.press(1, place);
          await page.waitForTimeout(60);
          await fingers.lift(1);
        }
        // Nach oben gewischt, erst neben dem Griff, dann genau auf ihm, dabei etwas schräg.
        for (const from of [rightEnd, knob]) {
          await fingers.press(1, from);
          for (let step = 1; step <= 12; step += 1) {
            await fingers.move(1, { x: from.x - 2 * step, y: from.y - 12 * step });
            await page.waitForTimeout(16);
          }
          await fingers.lift(1);
          await page.waitForTimeout(400);
          expect(await scrolled(page)).toBeGreaterThan(50);
          await page.locator('.frame__body').evaluate((body) => body.scrollTo(0, 0));
          await page.waitForTimeout(100);
        }
        expect(service.takeSent()).toEqual([]);
      });

      test('Ein schnelles, schräges Wischen über den Griff verstellt nichts', async ({ page }) => {
        // Schon die erste Bewegung ist 50 px lang, und erst danach rollt die Seite.
        const service = await FakeService.open(page, running);
        await openView(page, 'Ausführen');
        await untilUnguarded(page);
        const fingers = await Fingers.on(page);
        for (const degrees of [20, 40, 50]) {
          for (const side of [-1, 1]) {
            const from = await middle((await feedSlider(page)).handle);
            service.takeSent();
            await fingers.press(1, from);
            const [dx, dy] = [Math.sin, Math.cos].map(
              (part) => 50 * part((degrees / 180) * Math.PI),
            );
            for (let step = 1; step <= 4; step += 1) {
              await fingers.move(1, { x: from.x + side * step * dx!, y: from.y - step * dy! });
              await page.waitForTimeout(16);
            }
            await fingers.lift(1);
            await page.waitForTimeout(200);
            expect(service.takeSent(), `${degrees}° neben der Senkrechten`).toEqual([]);
            await page.locator('.frame__body').evaluate((body) => body.scrollTo(0, 0));
            await page.waitForTimeout(400);
          }
        }
      });
    });
  }

  test.describe('mit dem Finger', () => {
    test.use({ hasTouch: true });

    test('Der Griff folgt, wenn jemand ihn zur Seite zieht', async ({ page }) => {
      const service = await FakeService.open(page, running);
      const fingers = await Fingers.on(page);
      const { box, handle } = await feedSlider(page);
      const from = await middle(handle);
      await fingers.press(1, from);
      const half = (box.width - 44) / 2;
      for (let step = 1; step <= 10; step += 1) {
        await fingers.move(1, { x: from.x - (half / 2 / 10) * step - 10, y: from.y });
        await page.waitForTimeout(20);
      }
      await fingers.lift(1);
      await page.waitForTimeout(100);
      const sent = service.takeSent();
      expect(new Set(sent.map(({ action }) => action))).toEqual(new Set(['override.set']));
      expect(sent.at(-1)!.params).toEqual({ target: 'feed', value: 50 });
    });
  });

  test('Ein Klick mit der Maus daneben verstellt nichts, und Ende springt nicht', async ({
    page,
  }) => {
    const service = await FakeService.open(page, running);
    const { box, handle } = await feedSlider(page);
    await page.mouse.click(box.x + box.width - 4, box.y + box.height / 2);
    await handle.click();
    await page.getByRole('slider', { name: 'Override Vorschub' }).focus();
    for (const key of ['End', 'PageUp', 'Home']) await page.keyboard.press(key);
    expect(service.takeSent()).toEqual([]);
    await page.keyboard.press('ArrowLeft');
    await expect
      .poll(() => service.takeSent())
      .toEqual([{ action: 'override.set', params: { target: 'feed', value: 99 } }]);
  });
});

test.describe('SAFETY: Der Streifen unter „Stopp“', () => {
  for (const [name, viewport] of Object.entries({
    'kleiner Bildschirm': { width: 800, height: 480 },
    'Telefon quer': { width: 844, height: 390 },
    'kleines Telefon quer': { width: 740, height: 360 },
  })) {
    test.describe(name, () => {
      test.use({ hasTouch: true, viewport });

      test('gehört zu „Stopp“, auch wenn gleich darunter eine Taste beginnt', async ({ page }) => {
        // Der Browser rückt einen Finger auf die nächste Taste. Das war einmal „Zeile ausführen“.
        test.setTimeout(90_000);
        const service = await FakeService.open(page, withProgram({ name: 'halterung.ngc' }));
        const fingers = await Fingers.on(page);
        const { x, width, y, height } = (await page.locator('.stop').boundingBox())!;
        const edge = await visibleEndOfStop(page);
        expect(y + height).toBe(edge + 16);
        let presses = 0;
        for (const view of ['Einrichten', 'Programm'] as const) {
          await openView(page, view);
          if (view === 'Programm') {
            // Erst wenn der Text da ist, stehen alle Tasten fest.
            await expect(page.locator('.code').getByText('T1')).toBeVisible();
            await page.getByLabel('MDI-Zeile').fill('G91 G0 X10');
          }
          const keys = page.locator('.frame__body button:enabled:not(.stop-button)');
          const below = await keys.evaluateAll(
            (all, [left, right]) => {
              const found = all.filter((key) => {
                const box = key.getBoundingClientRect();
                return key.closest('.views') === null && box.left < right! && box.right > left!;
              });
              found.forEach((key, index) => key.setAttribute('data-below-stop', String(index)));
              return found.length;
            },
            [x + 10, x + width - 10],
          );
          expect(below).toBeGreaterThan(2);
          for (let index = 0; index < below; index += 1) {
            const at = await page.locator(`[data-below-stop="${index}"]`).evaluate(
              (key, [left, right]) => {
                const body = key.closest('.frame__body')!;
                body.scrollBy(
                  0,
                  key.getBoundingClientRect().top - body.getBoundingClientRect().top,
                );
                const box = key.getBoundingClientRect();
                const isFlush = Math.abs(box.top - body.getBoundingClientRect().top) < 1;
                return isFlush
                  ? (Math.max(box.left, left!) + Math.min(box.right, right!)) / 2
                  : null;
              },
              [x, x + width],
            );
            if (at === null) continue; // So weit rollt die Seite nicht.
            for (const [below, radius] of [
              [9, 8],
              [14, 16],
            ] as const) {
              await untilUnguarded(page);
              service.takeSent();
              await fingers.press(1, { x: at, y: edge + below, radius });
              await page.waitForTimeout(30);
              await fingers.lift(1);
              await expectOnly(page, service, ['program.stop'], `${view}, ${below} px darunter`);
              presses += 1;
            }
          }
        }
        expect(presses).toBeGreaterThan(6);
      });

      test('ist längst verfehlt, und trotzdem setzt Weiterhämmern nichts in Gang', async ({
        page,
      }) => {
        // Nach 1,2 s traf ein Druck 30 px darunter „Zeile ausführen“.
        const service = await FakeService.open(page, withProgram({ name: 'halterung.ngc' }));
        const fingers = await Fingers.on(page);
        await openView(page, 'Programm');
        await page.getByLabel('MDI-Zeile').fill('G91 G0 X10');
        const execute = button(page, 'Zeile ausführen');
        const stop = await middle(stopButton(page));
        await execute.evaluate((key) => {
          const body = key.closest('.frame__body')!;
          body.scrollBy(0, key.getBoundingClientRect().top - body.getBoundingClientRect().top);
        });
        const below = await middle(execute);
        await untilUnguarded(page);
        service.takeSent();
        for (const place of [stop, ...Array.from({ length: 9 }, () => below)]) {
          await fingers.press(1, place);
          await page.waitForTimeout(60);
          await fingers.lift(1);
          await page.waitForTimeout(240);
        }
        await expectOnly(page, service, ['program.stop']);
        await untilUnguarded(page);
        await execute.tap();
        await expect.poll(() => actions(service)).toEqual(['mdi.execute']);
      });
    });
  }
});

test.describe('SAFETY: Direkt unter „Stopp“', () => {
  for (const [name, viewport] of Object.entries({
    Maschine: { width: 1280, height: 800 },
    Tablet: tablet,
    Telefon: phone,
  })) {
    test.describe(name, () => {
      test.use({ hasTouch: true, viewport });

      test('setzt ein verfehlter Druck nichts in Gang, wie weit auch gerollt ist', async ({
        page,
      }) => {
        const service = await FakeService.open(page, withProgram({ name: 'halterung.ngc' }));
        const stop = (await stopButton(page).boundingBox())!;
        const below = (await visibleEndOfStop(page)) + 12;
        for (const view of ['Einrichten', 'Ausführen', 'Werkzeuge', 'Programm'] as const) {
          await openView(page, view);
          await untilUnguarded(page);
          const keys = page.locator('.frame__body button:not(.stop-button)');
          const rolls = await page
            .locator('.frame__body')
            .evaluate((body) => body.scrollHeight - body.clientHeight);
          for (let top = 0; top <= rolls; top += 60) {
            await page.locator('.frame__body').evaluate((body, to) => body.scrollTo(0, to), top);
            const hit = await keys.evaluateAll(
              (all, [left, right, y]) =>
                [left!, (left! + right!) / 2, right!].flatMap((x) => {
                  const found = document.elementFromPoint(x, y!)?.closest('button');
                  return found && all.includes(found) ? [found.textContent] : [];
                }),
              [stop.x + 10, stop.x + stop.width - 10, below],
            );
            expect(hit, `${view}, ${top} px gerollt`).toEqual([]);
          }
          service.takeSent();
          await page.touchscreen.tap(stop.x + stop.width / 2, below);
          await page.waitForTimeout(50);
          const harmless = ['program.stop', 'program.pause', 'machine.disable'];
          expect(
            actions(service).filter((action) => !harmless.includes(action)),
            view,
          ).toEqual([]);
          await expect(page.getByRole('dialog'), view).toHaveCount(0);
        }
      });

      test('liegt nichts, womit jemand den Hinweis zum Stopp ungelesen schließt', async ({
        page,
      }) => {
        const service = await FakeService.open(page, running);
        service.answers['program.stop'] = ({ id }) =>
          rejectedResponse(id, 'internal_error', 'Der Maschinenprozess antwortet nicht.');
        await stopButton(page).click();
        await expect(page.getByText('Stopp nicht ausgeführt')).toBeVisible();
        const read = button(page, 'Gelesen');
        await expect(read).toBeEnabled({ timeout: 5000 });
        const stop = (await stopButton(page).boundingBox())!;
        const place = (await read.boundingBox())!;
        const isBeside = place.x + place.width <= stop.x || place.x >= stop.x + stop.width;
        expect(isBeside).toBe(true);
        if (viewport.width > 900) {
          // Was jetzt noch hilft, ist zu sehen und zu treffen.
          await untilUnguarded(page);
          service.takeSent();
          await page
            .getByRole('toolbar')
            .getByRole('button', { name: 'Maschine ausschalten' })
            .click();
          await expectOnly(page, service, ['machine.disable']);
        }
      });
    });
  }
});

test.describe('SAFETY: Tasten der Tastatur', () => {
  test('Nach Esc löst Enter kurz nichts aus, Schreiben geht weiter', async ({ page }) => {
    const service = await FakeService.open(page);
    await openView(page, 'Programm');
    await untilUnguarded(page);
    const line = page.getByLabel('MDI-Zeile');
    await line.fill('G0 X1');
    await page.keyboard.press('Escape');
    await page.keyboard.press('Enter');
    await page.keyboard.type('0');
    await page.keyboard.press('Enter');
    await expect(line).toHaveValue('G0 X10');
    await expectOnly(page, service, ['program.stop']);
    await untilUnguarded(page);
    await page.keyboard.press('Enter');
    await expect.poll(() => actions(service)).toEqual(['mdi.execute']);
  });

  test('Enter gehalten führt eine MDI-Zeile einmal aus, auch wenn sie abgelehnt wird', async ({
    page,
  }) => {
    const service = await FakeService.open(page);
    service.answers['mdi.execute'] = ({ id }) => rejectedResponse(id, 'busy');
    await openView(page, 'Programm');
    const line = page.getByLabel('MDI-Zeile');
    await line.fill('G91 G0 X10');
    for (let count = 0; count < 12; count += 1) {
      await page.keyboard.down('Enter');
      await page.waitForTimeout(40);
    }
    await page.keyboard.up('Enter');
    await expectOnly(page, service, ['mdi.execute']);
  });

  test('rollen einen langen Dialog', async ({ page }) => {
    const service = await FakeService.open(page);
    await expect(page.getByText('Keine Meldungen')).toBeVisible();
    for (let count = 0; count < 60; count += 1) service.report('Eine lange Meldung. '.repeat(8));
    await page.getByRole('button', { name: /neue Meldungen/ }).click();
    const text = page.locator('.dialog__body');
    await expect(text).toBeVisible();
    await page.keyboard.press('PageDown');
    await expect.poll(() => text.evaluate((body) => body.scrollTop)).toBeGreaterThan(100);
  });
});

test('SAFETY: „Fortsetzen“ wirkt erst, wenn jemand es eine Sekunde lang hält', async ({ page }) => {
  const service = await FakeService.open(page, paused);
  await openView(page, 'Ausführen');
  const resume = page.getByRole('button', { name: /^Fortsetzen/ });
  await untilUnguarded(page);
  await resume.click();
  await resume.focus();
  await page.keyboard.press('Enter');
  await page.waitForTimeout(200);
  expect(actions(service)).toEqual([]);
  const place = await middle(resume);
  await page.mouse.move(place.x, place.y);
  await page.mouse.down();
  await expect.poll(() => actions(service), { timeout: 3000 }).toEqual(['program.resume']);
  await page.mouse.up();
});

test('SAFETY: „Stopp“ bleibt rot, während jemand es hält', async ({ page }) => {
  await FakeService.open(page, running);
  const place = await middle(stopButton(page));
  await page.mouse.move(place.x, place.y);
  await page.mouse.down();
  const [red, green, blue] = await stopButton(page).evaluate((stop) =>
    getComputedStyle(stop).backgroundColor.match(/\d+/g)!.map(Number),
  );
  expect(red).toBeGreaterThan(100);
  expect(Math.max(green!, blue!)).toBeLessThan(60);
  await page.mouse.up();
});

test.describe('Am Telefon', () => {
  test.use({ hasTouch: true, viewport: phone });

  test('SAFETY: rückt keine Taste, wenn ein Hinweis kommt oder geht', async ({ page }) => {
    // Verlor ein anderes Gerät die Referenz, lag „Maschine einschalten“, wo eben noch „Mit Tasten
    // fahren“ war.
    const service = await FakeService.open(page);
    const places = () =>
      page.locator('.jog-key, .choice button, .softkeys button').evaluateAll((keys) => {
        const rolled = document.querySelector('.frame__body')!.scrollTop;
        return keys.map((key) => key.getBoundingClientRect().top + rolled);
      });
    await expect(page.getByText('Bereit')).toBeVisible();
    const before = await places();
    service.show({ homed: { x: false, y: false, z: false } });
    await expect(page.getByText('Erst alle referenzieren')).toBeVisible();
    expect(await places()).toEqual(before);
    service.show({ homed: baseStatus.homed });
    await expect(page.getByText('Erst alle referenzieren')).toHaveCount(0);
    await page.getByRole('button', { name: /^Mit Tasten fahren/ }).click();
    await expect(page.getByText('Pfeil- und Bildtasten fahren')).toHaveCount(1);
    expect(await places()).toEqual(before);
  });

  test('SAFETY: rückt keine Taste, wenn ein Wert nicht zu lesen ist', async ({ page }) => {
    // Der Balken verschwand von selbst, und „Z minus“ lag, wo eben noch „Z plus“ war.
    const service = await FakeService.open(page);
    const places = () =>
      page
        .locator('.jog-key, .softkeys button')
        .evaluateAll((keys) => keys.map((key) => key.getBoundingClientRect().top));
    await expect(page.getByText('Bereit')).toBeVisible();
    const before = await places();
    service.hide('position');
    await expect(page.locator('.state-field')).toContainText('Nicht lesbar: Position');
    expect(await places()).toEqual(before);
    service.show({ position: baseStatus.position });
    await expect(page.locator('.state-field')).toContainText('Achsen stehen');
    expect(await places()).toEqual(before);
  });
});

test.describe('Diagnose', () => {
  for (const viewport of [
    { width: 1024, height: 600 },
    { width: 844, height: 390 },
  ]) {
    test.describe(`${viewport.width} × ${viewport.height}`, () => {
      test.use({ viewport });

      test('zeigt jede Zeile, wenn jemand dorthin rollt', async ({ page }) => {
        // Die untersten fehlten einfach, auch „Umrichterfehler“.
        const service = await FakeService.open(page);
        await openView(page, 'Diagnose');
        service.hide('tool');
        await expect(page.getByRole('alert')).toContainText('Nicht lesbar: Werkzeug');
        const rows = page.locator('.diagnostics-view :is(.signal, .switches tbody tr)');
        expect(await rows.count()).toBeGreaterThan(15);
        for (const row of await rows.all()) {
          const isSeen = await row.evaluate((element) => {
            element.scrollIntoView({ block: 'nearest' });
            const { bottom, left, top } = element.getBoundingClientRect();
            const isHit = (y: number) =>
              element.contains(document.elementFromPoint(left + 20, y)) && y < innerHeight;
            return isHit(top + 3) && isHit(bottom - 3);
          });
          expect(isSeen, await row.innerText()).toBe(true);
        }
      });
    });
  }
});

test('SAFETY: Jede Taste des Kreuzes liegt dort, wohin sie fährt', async ({ page }) => {
  const service = await FakeService.open(page);
  const at = async (name: string) => {
    const key = page.getByRole('button', { name: new RegExp(`^${name}`) });
    await key.click();
    return middle(key);
  };
  const [up, down] = [await at('Z plus'), await at('Z minus')];
  const [back, front] = [await at('Y plus'), await at('Y minus')];
  const [right, left] = [await at('X plus'), await at('X minus')];
  expect(up.y).toBeLessThan(down.y);
  expect(back.y).toBeLessThan(front.y);
  expect(right.x).toBeGreaterThan(left.x);
  expect(service.takeSent().map(({ params }) => `${params.axis} ${params.direction}`)).toEqual([
    'z plus',
    'z minus',
    'y plus',
    'y minus',
    'x plus',
    'x minus',
  ]);
});
