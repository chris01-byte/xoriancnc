import { expect, test, type Page } from '@playwright/test';

import {
  baseStatus,
  pendingToolChange,
  toolChangeStatus,
  withProgram,
} from '../tests/status-fixtures';
import { mostEditableLines } from '../src/features/program/editable';
import { FakeService } from './fake-service';
import { Fingers } from './fingers';
import { actions, button, expectOnly, middle, openView, stopButton, untilUnguarded } from './pages';
import { openProfile } from './profiles';

const running = withProgram(
  { name: 'halterung.ngc', state: 'active', line: 4 },
  { activity: 'program', mode: 'auto' },
);

test.describe('Stopp', () => {
  test('SAFETY: wirkt beim Drücken, nicht erst beim Loslassen', async ({ page }) => {
    const service = await FakeService.open(page, running);
    const place = await middle(stopButton(page));
    await page.mouse.move(place.x, place.y);
    await page.mouse.down();
    await expect.poll(() => actions(service)).toEqual(['program.stop']);
    await page.mouse.up();
    await page.waitForTimeout(200);
    expect(actions(service)).toEqual([]);
  });

  test('SAFETY: wirkt, während in der Vorschau eine Maustaste gehalten wird', async ({ page }) => {
    const service = await FakeService.open(page, running);
    await openView(page, 'Ausführen');
    const preview = await middle(page.locator('.preview-canvas canvas'));
    const stop = await middle(stopButton(page));
    await page.mouse.move(preview.x, preview.y);
    await page.mouse.down({ button: 'left' });
    await page.mouse.move(stop.x, stop.y, { steps: 5 });
    await page.mouse.down({ button: 'right' });
    await expect.poll(() => actions(service)).toEqual(['program.stop']);
    await page.mouse.up({ button: 'right' });
    await page.mouse.up({ button: 'left' });
  });

  test('SAFETY: Esc hält an, auch beim Tippen, und der Text bleibt stehen', async ({ page }) => {
    const service = await FakeService.open(page);
    await openView(page, 'Programm');
    const line = page.getByLabel('MDI-Zeile');
    await line.fill('G0 X1');
    service.takeSent();
    await page.keyboard.press('Escape');
    await expect.poll(() => actions(service)).toEqual(['program.stop']);
    await expect(line).toHaveValue('G0 X1');
  });

  test('SAFETY: Danach setzt ein Druck daneben kurz nichts in Gang', async ({ page }) => {
    const service = await FakeService.open(page, {
      ...baseStatus,
      activity: 'off',
      machine_state: 'off',
    });
    await stopButton(page).click();
    await expect.poll(() => actions(service)).toEqual(['program.stop']);
    const enable = await middle(button(page, 'Maschine einschalten'));
    await page.mouse.click(enable.x, enable.y);
    await page.waitForTimeout(150);
    expect(actions(service)).toEqual([]);
    await untilUnguarded(page);
    await page.mouse.click(enable.x, enable.y);
    await expect.poll(() => actions(service)).toEqual(['machine.enable']);
  });

  test('sagt „Hält an“, bis der Service antwortet', async ({ page }) => {
    const service = await FakeService.open(page, running);
    await expect(page.getByText('Programm läuft')).toBeVisible();
    service.answers['program.stop'] = ({ id }) => ({ v: 1, type: 'command.received', id });
    await stopButton(page).click();
    await expect(stopButton(page)).toContainText('Hält an');
  });
});

test.describe('Stopp mit mehreren Fingern', () => {
  test.use({ hasTouch: true });

  test('SAFETY: wirkt, während ein anderer Finger aufliegt', async ({ page }) => {
    const service = await FakeService.open(page, running);
    const fingers = await Fingers.on(page);
    await fingers.press(0, { x: 600, y: 650 });
    await fingers.press(1, await middle(stopButton(page)));
    await expect.poll(() => actions(service)).toEqual(['program.stop']);
    await fingers.lift(1);
    await fingers.lift(0);
    await page.waitForTimeout(200);
    expect(actions(service)).toEqual([]);
  });

  test('SAFETY: wirkt, während ein anderer Finger etwas rollt', async ({ page }) => {
    const service = await FakeService.open(page, running);
    service.programs['lang.ngc'] = 'G1 X1\n'.repeat(500);
    await openView(page, 'Programm');
    await button(page, 'lang.ngc').click();
    await expect(page.locator('.code-listing')).toContainText('G1');
    await untilUnguarded(page);
    service.takeSent();
    const fingers = await Fingers.on(page);
    const from = await middle(page.locator('.code-listing'));
    await fingers.press(0, from);
    for (let step = 1; step <= 8; step += 1) {
      await fingers.move(0, { x: from.x, y: from.y - 12 * step });
      await page.waitForTimeout(16);
    }
    await fingers.press(1, await middle(stopButton(page)));
    await expect.poll(() => actions(service)).toEqual(['program.stop']);
    await fingers.lift(1);
    await fingers.lift(0);
  });

  test('SAFETY: bricht das Bestätigen eines Werkzeugwechsels ab', async ({ page }) => {
    const service = await FakeService.open(page, toolChangeStatus);
    const confirm = page.getByRole('button', { name: /T2 ist eingesetzt/ });
    await expect(confirm).toBeEnabled({ timeout: 4000 });
    const fingers = await Fingers.on(page);
    await fingers.press(0, await middle(confirm));
    await page.waitForTimeout(400);
    await fingers.press(1, await middle(stopButton(page)));
    await page.waitForTimeout(1300);
    await expectOnly(page, service, ['program.stop']);
  });
});

test.describe('Dialoge', () => {
  test('SAFETY: Mit der Tabulatortaste erreicht niemand etwas dahinter', async ({ page }) => {
    await FakeService.open(page);
    await button(page, 'Referenzfahrt').click();
    await expect(page.getByRole('dialog')).toBeVisible();
    const reached = new Set<string>();
    for (let press = 0; press < 25; press += 1) {
      await page.keyboard.press('Tab');
      reached.add(
        await page.evaluate(() => {
          const { activeElement } = document;
          if (activeElement === null || activeElement === document.body) return 'nichts';
          if (activeElement.closest('.stop') !== null) return 'Stopp';
          return activeElement.closest('[role="dialog"]') === null
            ? `dahinter: ${activeElement.textContent}`
            : 'Dialog';
        }),
      );
    }
    expect([...reached].filter((place) => place.startsWith('dahinter'))).toEqual([]);
    expect(reached).toContain('Stopp');
    expect(reached).toContain('Dialog');
  });

  test('SAFETY: Eine Referenzfahrt sagt erst, wohin sie fährt', async ({ page }) => {
    const service = await FakeService.open(page);
    await button(page, 'Referenzfahrt').click();
    await expect(page.getByRole('dialog')).toContainText('Z nach oben');
    await expect(page.getByRole('listitem')).toHaveText([
      'Z nach oben',
      'X nach minus, Y nach minus',
    ]);
    // Ein Doppeltipp auf die Taste darf sie nicht gleich bestätigen.
    const start = button(page, 'Referenzfahrt starten');
    await expect(start).toBeDisabled();
    expect(actions(service)).toEqual([]);
    await start.click();
    await expect
      .poll(() => service.takeSent())
      .toEqual([{ action: 'axis.home', params: { axis: 'all' } }]);
  });

  test('SAFETY: Ein Werkzeugwechsel gilt erst nach einer Sekunde Halten', async ({ page }) => {
    const service = await FakeService.open(page, toolChangeStatus);
    const confirm = page.getByRole('button', { name: /T2 ist eingesetzt/ });
    await expect(confirm).toBeEnabled({ timeout: 4000 });
    await confirm.click();
    await confirm.focus();
    await page.keyboard.press('Enter');
    await page.waitForTimeout(200);
    expect(actions(service)).toEqual([]);
    const place = await middle(confirm);
    await page.mouse.move(place.x, place.y);
    await page.mouse.down();
    await expect
      .poll(() => service.takeSent(), { timeout: 3000 })
      .toEqual([
        {
          action: 'tool_change.confirm',
          params: { event_id: pendingToolChange.event_id, tool: 2 },
        },
      ]);
    await page.mouse.up();
  });

  test('Esc schließt eine Rückfrage und hält zugleich an', async ({ page }) => {
    const service = await FakeService.open(page);
    await button(page, 'X auf 0 setzen').click();
    await expect(page.getByRole('dialog')).toBeVisible();
    await page.keyboard.press('Escape');
    await expect(page.getByRole('dialog')).toHaveCount(0);
    await expectOnly(page, service, ['program.stop']);
  });
});

test.describe('Joggen', () => {
  test('SAFETY: fährt dauernd nur, solange jemand hält', async ({ page }) => {
    const service = await FakeService.open(page);
    await button(page, 'Dauernd').click();
    const place = await middle(page.getByRole('button', { name: 'X plus, Dauernd' }));
    await page.mouse.move(place.x, place.y);
    await page.mouse.down();
    await page.waitForTimeout(500);
    await page.mouse.up();
    await page.waitForTimeout(200);
    const sent = service.takeSent();
    expect(sent[0]).toEqual({
      action: 'jog.start',
      params: expect.objectContaining({ axis: 'x', direction: 'plus', velocity_mm_min: 600 }),
    });
    expect(sent.at(-1)?.action).toBe('jog.stop');
    expect(sent.filter(({ action }) => action === 'jog.renew').length).toBeGreaterThan(1);
  });

  test('SAFETY: Pfeiltasten fahren nur, wenn es jemand einschaltet', async ({ page }) => {
    const service = await FakeService.open(page);
    await button(page, 'G54').focus();
    for (const key of ['ArrowRight', 'ArrowUp', 'PageDown']) await page.keyboard.press(key);
    await page.waitForTimeout(200);
    expect(actions(service)).toEqual([]);
    const keys = page.getByRole('button', { name: /Mit Tasten fahren/ });
    await keys.click();
    await page.keyboard.press('ArrowRight');
    await expect
      .poll(() => service.takeSent())
      .toEqual([
        {
          action: 'jog.increment',
          params: { axis: 'x', direction: 'plus', distance_mm: 0.1, velocity_mm_min: 600 },
        },
      ]);
    // Sobald jemand etwas anderes berührt, ist es wieder aus.
    await button(page, 'Maschine').click();
    await expect(keys).toHaveAttribute('aria-pressed', 'false');
  });
});

test.describe('SAFETY: Loslassen hält an, was inzwischen auch geschah', () => {
  test.use({ hasTouch: true });

  const events: [string, (page: Page, service: FakeService, fingers: Fingers) => Promise<void>][] =
    [
      [
        'Ein zweiter Finger tippt auf eine Schrittweite',
        async (page, _service, fingers) => {
          await fingers.press(2, await middle(button(page, '1 mm')));
          await fingers.lift(2);
        },
      ],
      [
        'Jemand klickt mit der Maus auf eine Schrittweite',
        async (page) => {
          const { x, y } = await middle(button(page, '1 mm'));
          await page.mouse.click(x, y);
        },
      ],
      [
        'Jemand klickt mit der Maus auf eine Geschwindigkeit',
        async (page) => {
          const { x, y } = await middle(button(page, '100 %'));
          await page.mouse.click(x, y);
        },
      ],
      [
        'Jemand öffnet mit der Maus die Meldungen',
        async (page) => {
          const { x, y } = await middle(page.locator('.message-line'));
          await page.mouse.click(x, y);
          await expect(page.getByRole('dialog')).toBeVisible();
        },
      ],
      ['Jemand wechselt mit F2 die Ansicht', (page) => page.keyboard.press('F2')],
      [
        'Die Grenzen der Achsen lassen sich nicht mehr lesen',
        async (page, service) => {
          service.hide('axes');
          await expect(page.getByText('nicht lesbar').first()).toBeVisible();
        },
      ],
    ];
  for (const [name, happens] of events) {
    test(name, async ({ page }) => {
      const service = await FakeService.open(page);
      await button(page, 'Dauernd').click();
      const fingers = await Fingers.on(page);
      await fingers.press(1, await middle(page.getByRole('button', { name: 'X plus, Dauernd' })));
      await expect.poll(() => actions(service)).toContain('jog.start');
      await happens(page, service, fingers);
      await page.waitForTimeout(200);
      await fingers.lift(1);
      await page.waitForTimeout(100);
      const sent = actions(service);
      expect(sent.at(-1)).toBe('jog.stop');
      expect(sent.filter((action) => action !== 'jog.renew')).toEqual(['jog.stop']);
      await page.waitForTimeout(400);
      expect(actions(service)).toEqual([]);
    });
  }
});

/** Was `audit/2026-12-23/skripte/browser/fallen.js` an der ersten Oberfläche ausgelöst hat. */
test.describe('SAFETY: Fallen aus dem Prüfbericht', () => {
  /** Halte eine Taste so lange, dass sie sich wiederholt. */
  async function hold(page: Page, key: string, milliseconds: number) {
    for (let held = 0; held < milliseconds; held += 33) {
      await page.keyboard.down(key);
      await page.waitForTimeout(33);
    }
    await page.keyboard.up(key);
  }

  for (const [key, confirm] of [
    ['Start', 'Programm starten'],
    ['Probelauf', 'Probelauf starten'],
  ] as const) {
    test(`Enter auf „${key}“ gehalten startet nichts`, async ({ page }) => {
      const service = await FakeService.open(page, {
        ...running,
        activity: 'idle',
        mode: 'manual',
        program: { ...running.program, state: 'loaded' },
      });
      await openView(page, 'Ausführen');
      await button(page, key).focus();
      await hold(page, 'Enter', 1500);
      await expect(page.getByRole('dialog')).toBeVisible();
      await expect(button(page, confirm)).toBeEnabled();
      await hold(page, 'Enter', 500);
      expect(actions(service).filter((action) => action !== 'program.check')).toEqual([]);
    });
  }

  test('Bild ab fährt nichts, während ein Dialog offen ist', async ({ page }) => {
    const service = await FakeService.open(page);
    await page.getByRole('button', { name: /Mit Tasten fahren/ }).click();
    await button(page, 'Z auf 0 setzen').click();
    await expect(page.getByRole('dialog')).toBeVisible();
    await hold(page, 'PageDown', 700);
    expect(actions(service)).toEqual([]);
  });

  test('Enter bestätigt keinen Werkzeugwechsel, der von selbst erscheint', async ({ page }) => {
    const service = await FakeService.open(page, running);
    await openView(page, 'Diagnose');
    await expect(button(page, 'Diagnose')).toBeFocused();
    service.show(toolChangeStatus);
    await expect(page.getByRole('dialog', { name: 'Werkzeugwechsel' })).toBeVisible();
    await hold(page, 'Enter', 2500);
    await hold(page, 'Space', 1500);
    expect(actions(service)).toEqual([]);
  });

  test('Der Werkzeugwechsel bleibt stehen, auch wenn Meldungen folgen', async ({ page }) => {
    const service = await FakeService.open(page, toolChangeStatus);
    const dialog = page.getByRole('dialog', { name: 'Werkzeugwechsel' });
    await expect(dialog).toBeVisible();
    for (let number = 0; number < 30; number += 1) service.report(`Meldung ${number}`, 'error');
    await expect(page.locator('.message-line')).toContainText('Meldung 29');
    await expect(dialog).toBeVisible();
  });
});

test('SAFETY: Zerbricht die Oberfläche, steht da, was noch anhält, und sie kommt von selbst wieder', async ({
  page,
}) => {
  await FakeService.open(page, running);
  await expect(stopButton(page)).toBeVisible();
  // Damit schreibt sie jeden Istwert. So etwas kommt in keinem Ablauf vor, darum hier von Hand.
  await page.evaluate(() => {
    Number.prototype.toFixed = () => {
      throw new Error('Zerbrochen');
    };
  });

  await expect(page.getByRole('heading', { name: 'Die Anzeige ist ausgefallen' })).toBeVisible();
  await expect(page.getByText('Not-Aus an der Maschine drücken')).toBeInViewport();
  await expect(stopButton(page)).toBeVisible({ timeout: 15_000 });
  await expect(page.locator('.state-field')).toContainText('Programm läuft');
});

test('F1 bis F6 wechseln die Ansicht, aber nicht hinter einem Dialog', async ({ page }) => {
  await FakeService.open(page);
  await page.evaluate(() => Object.assign(window, { stillHere: true }));
  await page.keyboard.press('F5');
  await expect(page.getByRole('region', { name: 'Diagnose' })).toBeVisible();
  await page.keyboard.press('F1');
  await button(page, 'X auf 0 setzen').click();
  await page.keyboard.press('F4');
  await expect(page.getByRole('region', { name: 'Einrichten' })).toBeAttached();
  expect(await page.evaluate(() => 'stillHere' in window)).toBe(true);
});

test('Ein Entwurf übersteht den Wechsel der Ansicht', async ({ page }) => {
  await FakeService.open(page, withProgram({ name: 'halterung.ngc' }));
  await openView(page, 'Programm');
  await button(page, 'Bearbeiten').click();
  const text = page.getByRole('textbox', { name: 'G-Code' });
  await text.fill('G21\nG0 X5\nM2');
  await openView(page, 'Diagnose');
  await openView(page, 'Programm');
  await expect(text).toHaveValue('G21\nG0 X5\nM2');
});

test('SAFETY: Ein Entwurf übersteht, dass sich die Seite neu lädt', async ({ page }) => {
  // Zerbricht die Anzeige, lädt sie sich von selbst neu. Eine Stunde Arbeit war dann weg (B-39).
  await FakeService.open(page, withProgram({ name: 'halterung.ngc' }));
  await openView(page, 'Programm');
  await button(page, 'Bearbeiten').click();
  const text = page.getByRole('textbox', { name: 'G-Code' });
  await text.fill('G21\n(eine Stunde Arbeit)\nM2');
  await page.reload();
  await openView(page, 'Programm');
  await expect(text).toHaveValue('G21\n(eine Stunde Arbeit)\nM2');
  await expect(page.getByText('nicht gespeichert')).toBeVisible();
  // Gespeichert oder verworfen ist er danach auch weg.
  await button(page, 'Verwerfen').click();
  await page.getByRole('dialog').getByRole('button', { name: 'Änderungen verwerfen' }).click();
  await page.reload();
  await openView(page, 'Programm');
  await expect(button(page, 'Bearbeiten')).toBeEnabled();
});

test('SAFETY: Auch ein Profil im Editor übersteht das', async ({ page }) => {
  await openProfile(page);
  await button(page, 'Expertenmodus').click();
  const text = page.getByRole('textbox', { name: 'Expertenmodus' });
  await text.fill('# eine Stunde Arbeit');
  await page.reload();
  await openView(page, 'Konfiguration');
  await expect(text).toHaveValue('# eine Stunde Arbeit');
});

test.describe('Große Programme', () => {
  const oneMebibyte = 'G1 X123.456 Y123.456 F1800\n'.repeat(39_000);

  test('1 MiB G-Code steht in unter einer Sekunde da', async ({ page }) => {
    const service = await FakeService.open(page);
    service.programs['gross.ngc'] = oneMebibyte;
    expect(oneMebibyte.length).toBeGreaterThan(1024 * 1024);
    await openView(page, 'Programm');
    const before = Date.now();
    await button(page, 'gross.ngc').click();
    await expect(page.locator('.code-listing')).toContainText('G1');
    expect(Date.now() - before).toBeLessThan(1000);
  });

  test('SAFETY: Tippen hält die Seite auch im größten Entwurf nicht an', async ({ page }) => {
    const service = await FakeService.open(page);
    service.programs['gross.ngc'] = 'G1 X1 Y2\n'.repeat(mostEditableLines - 1);
    await openView(page, 'Programm');
    await button(page, 'gross.ngc').click();
    await button(page, 'Bearbeiten').click();
    await page.getByRole('textbox', { name: 'G-Code' }).click();
    const times = await page.evaluate(async () => {
      const measured: number[] = [];
      for (let key = 0; key < 12; key += 1) {
        const before = performance.now();
        document.execCommand('insertText', false, 'G');
        await new Promise((resolve) => requestAnimationFrame(() => setTimeout(resolve)));
        measured.push(performance.now() - before);
      }
      return measured.sort((one, other) => one - other);
    });
    await expect(page.getByRole('textbox', { name: 'G-Code' })).toHaveValue(/G{12}/);
    // Der mittlere Wert, denn auf einem geteilten Rechner ist einer immer langsam.
    expect(times[6]).toBeLessThan(120);
  });

  test('sagt, wenn ein Programm zum Bearbeiten zu groß ist', async ({ page }) => {
    const service = await FakeService.open(page);
    service.programs['gross.ngc'] = 'G1 X1 Y2\n'.repeat(mostEditableLines + 1);
    await openView(page, 'Programm');
    await button(page, 'gross.ngc').click();
    await button(page, 'Bearbeiten').click();
    await expect(page.getByRole('dialog')).toContainText('zu groß');
  });
});
