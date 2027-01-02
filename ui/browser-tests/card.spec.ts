import { expect, test, type Page } from '@playwright/test';

import { button, openMachine, openView } from './pages';

/**
 * Jemand ohne Codekenntnis richtet eine Fräse ein. Er trägt ein, was in Schaltplan und Datenblatt steht,
 * und tut danach an der Maschine nur, was der Bildschirm sagt (ADR-0042).
 *
 * Alles davon ist echt bis auf die Karte und was an ihr hängt. Die Hände dazu reicht
 * `service/tests/hal/card_mill.py`. Dort sind zwei Drähte vertauscht, Y läuft verkehrt herum, und X
 * fährt ein Viertel zu weit. Davon weiß hier niemand etwas.
 */
test.describe.configure({ timeout: 14 * 60_000 });

const axes = ['X', 'Y', 'Z'] as const;
type Axis = (typeof axes)[number];

test('Vom leeren Profil bis zur nachgewiesenen Maschine', async ({ page }) => {
  await openMachine(page);
  await expect(page.locator('.state-field')).toContainText(/Not-Aus|Maschine aus/);
  await openView(page, 'Konfiguration');
  await fillIn(page);
  await activate(page);
  await softkey(page, 'Inbetriebnahme').click();
  await page.getByLabel('Wer prüft?').fill('CB');

  const person = new Person(page);
  const wasCorrected: string[] = [];
  while ((await page.getByText('Alles ist nachgewiesen.').count()) === 0) {
    const corrections = page.getByRole('region', { name: 'Im Profil zu berichtigen' });
    if ((await corrections.count()) > 0) {
      wasCorrected.push(...(await corrections.getByRole('listitem').allTextContents()));
      if (await softkey(page, 'Maschine ausschalten').isEnabled()) {
        await softkey(page, 'Maschine ausschalten').click();
        await expect(page.locator('.state-field')).toContainText('Maschine aus');
      }
      await button(page, 'Entwurf mit diesen Werten').click();
      await activate(page);
      await softkey(page, 'Inbetriebnahme').click();
      continue;
    }
    await person.workOnPage();
  }

  // Was falsch im Schaltplan und im Datenblatt stand, steht jetzt richtig im Profil, und sonst nichts.
  expect(wasCorrected).toEqual([
    'Referenzschalter Y: Eingang 8 statt 7.',
    'Störungsmeldung Y: Eingang 7 statt 8.',
    // Das war kein Fehler. Es konnte nur noch niemand wissen.
    'Z bleibt ohne Strom stehen.',
    'Achse Y fährt künftig andersherum.',
    expect.stringContaining('Achse X: 640 statt 800 Schritte je mm.'),
  ]);

  await openView(page, 'Einrichten');
  await expect(page.locator('.state-field')).toContainText('Bereit');
});

/** Trägt in jedes Feld ein, was Schaltplan und Datenblätter dazu sagen. */
async function fillIn(page: Page): Promise<void> {
  const open = async (name: string) => {
    await page
      .getByRole('navigation', { name: 'Angaben' })
      .getByRole('button', { name: new RegExp(`^${name}`) })
      .click();
    await expect(page.getByText(`Angaben: ${name}`)).toBeVisible();
  };
  const choose = async (group: string, name: string) => {
    const key = page.getByRole('group', { name: group, exact: true }).getByRole('button', { name });
    await key.click();
    await expect(key).toHaveAttribute('aria-pressed', 'true');
  };
  const enter = async (label: string, value: number | string) => {
    const field = page.getByLabel(label, { exact: true });
    await field.fill(String(value));
    await field.press('Tab');
  };
  const perAxis = async (name: string, values: readonly (number | string)[]) => {
    for (const [index, value] of values.entries()) await enter(`${axes[index]}, ${name}`, value);
  };

  await button(page, 'Neues Profil anlegen').click();
  await enter('Name des Profils', 'Fräse');
  await enter('Name der Maschine', 'Fräse');
  await choose('Steuerung', 'Mesa-Karte');
  await choose('Karte', '7i76E');
  await enter('Adresse der Karte', '10.9.9.9');
  await enter('Not-Aus-Rückmeldung', 0);

  await open('Achsen');
  await perAxis('Kleinste Stelle', [0, 0, -120]);
  await perAxis('Größte Stelle', [400, 300, 0]);
  await perAxis('Schnellste Fahrt', [3000, 3000, 1500]);
  await perAxis('Beschleunigung', [300, 300, 300]);

  await open('Antriebe');
  await perAxis('Schrittkanal', [0, 1, 2]);
  await perAxis('Schritte je mm', [800, 800, 800]);
  for (const axis of axes) await choose(`${axis}, Andersherum`, 'nein');
  await perAxis('Puls mindestens', ['2,5', '2,5', '2,5']);
  await perAxis('Pause mindestens', ['2,5', '2,5', '2,5']);
  await perAxis('Richtung davor', [5, 5, 5]);
  await perAxis('Richtung danach', [5, 5, 5]);
  await perAxis('Störungs-Eingang', [4, 8, 12]);

  await open('Schalter');
  await perAxis('Endschalter minus', [1, 5, 9]);
  await perAxis('Endschalter plus', [2, 6, 10]);
  await perAxis('Referenzschalter', [3, 7, 11]);

  await open('Referenz');
  for (const axis of axes) await choose(`${axis}, Referenz über`, 'Schalter');
  await choose('X, Sucht nach', 'minus');
  await choose('Y, Sucht nach', 'minus');
  await perAxis('Sucht mit', [600, 600, 600]);

  await open('Spindel');
  await enter('Kleinste Drehzahl', 0);
  await enter('Größte Drehzahl', 24000);
  await enter('Hochlauf', 2);
  await choose('Drehzahl über', '0 bis 10 V');
  await page.getByRole('button', { name: 'SPINENA' }).first().click();
  await page.getByRole('button', { name: 'SPINDIR' }).last().click();
  await enter('Eingang „Drehzahl erreicht“', 13);
  await button(page, 'Eingang „Drehzahl erreicht“, Öffner').click();
  await expect(button(page, 'Eingang „Drehzahl erreicht“, Schließer')).toBeVisible();
  await enter('Eingang „Störung“', 14);

  // Jede Seite sagt jetzt selbst, dass nichts mehr fehlt.
  const pages = page.getByRole('navigation', { name: 'Angaben' }).getByRole('button');
  for (const one of await pages.all()) {
    await expect(one).toHaveAccessibleName(/, vollständig$/);
  }
  await softkey(page, 'Prüfen und aktivieren').click();
}

/** Liest jede Warnung, bestätigt sie und aktiviert das Profil. */
async function activate(page: Page): Promise<void> {
  const apply = page.getByRole('button', { name: /^Profil „.+“ aktivieren$/ });
  await expect(button(page, 'Noch einmal prüfen')).toBeEnabled();
  if ((await page.getByRole('group', { name: 'Ist es dieselbe Maschine?' }).count()) > 0) {
    await button(page, 'Nein, eine andere').click();
  }
  for (const box of await page.getByRole('checkbox').all()) await box.check();
  const [, name] = /„(.+)“/.exec((await apply.textContent())!)!;
  await apply.click();
  // Genau dieses. Das vorige steht dort noch einen Augenblick lang als aktiv.
  await expect(page.getByText(`Profil „${name}“ ist aktiv.`)).toBeVisible({ timeout: 40_000 });
  await expect(page.locator('.state-field')).toContainText(/Not-Aus|Maschine aus/, {
    timeout: 20_000,
  });
}

const softkey = (page: Page, name: string) =>
  page.getByRole('toolbar').getByRole('button', { name: new RegExp(`^${name}`) });

interface Mill {
  place_mm: Record<'x' | 'y' | 'z', number>;
  spindle: 'cw' | 'ccw' | 'stopped';
}
const hands = 'http://127.0.0.1:8500/';
const look = async () => (await (await fetch(hands)).json()) as Mill;
const touch = async (what: string) => {
  const answer = await fetch(hands + what, { method: 'POST' });
  expect(answer.ok, what).toBe(true);
};

/** Steht vor der Maschine, liest den Auftrag und tut, was darin steht. Mehr weiß sie nicht. */
class Person {
  /** Diesen Draht hält sie in der Hand. */
  private wire = '';
  /** Wo die Achsen standen, bevor sie zuletzt etwas fahren ließ, oder wo die Messuhr genullt ist. */
  private before: Mill | null = null;
  /** Wie herum sie die Spindel zuletzt laufen sah. */
  private turned: Mill['spindle'] = 'stopped';

  public constructor(private readonly page: Page) {}

  /** Macht weiter, wo die Inbetriebnahme gerade steht, bis diese Seite nichts mehr verlangt. */
  public async workOnPage(): Promise<void> {
    const { page } = this;
    const next = page.getByRole('button', { name: /^Weiter mit „/ });
    if ((await next.count()) > 0) await next.click();
    const title = (await page.locator('.commissioning__page h2').textContent())!;
    if ((await page.getByText('Dafür muss die Maschine ausgeschaltet sein.').count()) > 0) {
      await softkey(page, 'Maschine ausschalten').click();
    } else if ((await page.getByText('Dafür muss die Maschine eingeschaltet sein.').count()) > 0) {
      await softkey(page, 'Maschine einschalten').click();
    }
    const begin = page.getByRole('button', { name: /^(Seite beginnen|Weiter prüfen)$/ });
    await expect(begin).toBeEnabled();
    if (title.includes('Maßstab')) await this.takeOutThePlay();
    if (title.includes('Spindel')) await this.preparesTheSpindle();
    await begin.click();
    await expect(this.task).toBeVisible();

    // SAFETY: Ohne ein echtes Signal geht es nicht weiter, wie lange sie auch wartet.
    const first = await this.read();
    await page.waitForTimeout(700);
    expect(await this.read()).toEqual(first);

    for (let order = first; order !== null; order = await this.read()) {
      const { text } = order;
      await test.step(text, () => this.follow(text));
      // Erst wenn sich am Auftrag etwas ändert, hat der Service es gesehen.
      await expect.poll(this.read, { timeout: 60_000 }).not.toEqual(order);
    }
  }

  private get task() {
    return this.page.locator('.task');
  }
  /** Der Auftrag und worauf der Service dabei wartet, `null`, wenn er nichts mehr verlangt. */
  private readonly read = () =>
    this.page.evaluate(() => {
      const task = document.querySelector<HTMLElement>('.task');
      return (
        task && {
          step: task.dataset.step,
          text: task.querySelector('.task__order')!.textContent,
        }
      );
    });

  private async follow(order: string): Promise<void> {
    const { page } = this;
    const [, of = ''] = /^(.+?)(?::| einen Schritt| mindestens)/.exec(order) ?? [];
    const key = (name: string | RegExp) => page.getByRole('button', { name });
    if (/^Netzwerkkabel der Karte abziehen/.test(order)) {
      await touch('unplug');
      await key('Steuerung neu starten').click({ timeout: 20_000 });
      await expect(page.locator('.state-field')).toContainText(/Not-Aus|Maschine aus/, {
        timeout: 40_000,
      });
    } else if (order === 'Not-Aus drücken') await touch('press/estop');
    else if (order === 'Not-Aus wieder entriegeln') await touch('release/estop');
    else if (/^Einen Draht der Not-Aus-Rückmeldung/.test(order)) {
      this.wire = /Eingang (\d+)/.exec((await this.task.textContent())!)![1]!;
      await touch(`tear/${this.wire}`);
    } else if (/^Den Draht wieder anklemmen/.test(order)) await touch(`mend/${this.wire}`);
    else if (/: jetzt betätigen$|eine Störung auslösen$/.test(order)) await this.press(of);
    else if (/: wieder loslassen$|die Störung wieder beheben$/.test(order)) {
      await touch(`release/${nameOf(of)}`);
    } else if (/^Nacheinander jeden Draht/.test(order)) await this.pullEveryWire();
    else if (/mit dem Datenblatt vergleichen$/.test(order)) {
      await key('Stimmt mit dem Datenblatt überein').click();
    } else if (order === 'Maschine einschalten') await softkey(page, order).click();
    else if (/^Wie weit ist Z gesunken/.test(order)) {
      await expect(this.task).toContainText('mindestens zehn Sekunden gedrückt lassen');
      await page.waitForTimeout(10_200);
      await this.measure(0);
      await touch('release/estop');
    } else if (/ einen Schritt fahren$/.test(order)) await this.step(of as Axis, '0,1 mm');
    else if (/^Wohin ist (.) gefahren/.test(order)) await this.saysWhere();
    else if (/ mindestens 5 mm in derselben Richtung fahren$/.test(order)) {
      for (let count = 0; count < 10; count += 1) await this.step(of as Axis, '1 mm', false);
    } else if (/^Was zeigt die Messuhr/.test(order)) await this.measure(await this.dial());
    else if (/^Referenzfahrt von/.test(order)) {
      await softkey(page, 'Referenzfahrt').click();
      await key('Referenzfahrt starten').click();
    } else if (/^Jetzt einen Endschalter von/.test(order)) await this.stopsIt(order);
    else if (/kurz laufen lassen$/.test(order)) await this.runs();
    else if (/^Wie herum ist sie gelaufen/.test(order)) {
      const wanted = this.turned === 'ccw' ? /links herum/i : /rechts herum/i;
      const current = page.locator('.proofs tr[aria-current]');
      await expect(current).toContainText(wanted);
      await key('Richtig herum').click();
    } else throw new Error(`Was heißt „${order}“?`);
  }

  /** Betätigt einen Schalter. Meldet sich eine andere Klemme, war er es trotzdem. */
  private async press(label: string): Promise<void> {
    await touch(`press/${nameOf(label)}`);
    const wasIt = this.page.getByRole('button', { name: new RegExp(`^Das war ${label}`) });
    const cleared = this.page.getByText(new RegExp(`^${label}: (wieder loslassen|die Störung)`));
    await expect(wasIt.or(cleared)).toBeVisible();
    if ((await wasIt.count()) === 0) return;
    await touch(`release/${nameOf(label)}`);
    await wasIt.click();
  }

  /** Nimmt sich jeden Draht vor, der in der Liste noch nicht als nachgewiesen steht. */
  private async pullEveryWire(): Promise<void> {
    const wires = this.page.locator('.proofs tr', { hasText: /^Draht an Eingang/ });
    for (const row of await wires.all()) {
      const text = (await row.textContent())!;
      if (text.includes('nachgewiesen')) continue;
      const [, number] = /Eingang (\d+)/.exec(text)!;
      await touch(`tear/${number}`);
      await this.page.waitForTimeout(400);
      await touch(`mend/${number}`);
      await expect(row).toContainText('nachgewiesen');
    }
  }

  /** Fährt einen Schritt nach plus. */
  private async step(axis: Axis, distance: string, looks = true): Promise<void> {
    const { page } = this;
    const mode = page.getByRole('button', { name: 'Einrichtbetrieb', exact: true });
    if ((await mode.getAttribute('aria-pressed')) !== 'true') {
      await mode.click();
      await expect(mode).toHaveAttribute('aria-pressed', 'true');
    }
    await page
      .getByRole('group', { name: 'Schrittweite' })
      .getByText(distance, { exact: true })
      .click();
    if (looks) this.before = await look();
    const key = page.getByRole('button', { name: `${axis} plus, ${distance}` });
    await expect(key).toBeEnabled();
    await key.click();
    await expect(key).toBeDisabled();
    await expect(key).toBeEnabled();
  }

  /** Vergleicht, was sie an der Maschine gesehen hat, mit dem Pfeil. */
  private async saysWhere(): Promise<void> {
    const shown = (await this.page.getByRole('img').getAttribute('aria-label'))!;
    const [axis, direction] = shown.toLowerCase().split(' ') as ['x' | 'y' | 'z', string];
    const way = (await look()).place_mm[axis] - this.before!.place_mm[axis];
    expect(Math.abs(way)).toBeGreaterThan(0.05);
    const isAsShown = way > 0 === (direction === 'plus');
    await button(this.page, isAsShown ? 'Wie der Pfeil' : 'Andersherum').click();
  }

  /** Zwei Schritte in die Richtung, in der gemessen wird. Dann die Messuhr auf null. */
  private async takeOutThePlay(): Promise<void> {
    const axis = (await this.page
      .getByRole('button', { name: /^[XYZ] plus,/ })
      .getAttribute('aria-label'))![0] as Axis;
    await this.step(axis, '1 mm');
    await this.step(axis, '1 mm');
    this.before = await look();
  }

  private async dial(): Promise<number> {
    const now = await look();
    const ways = (['x', 'y', 'z'] as const).map((axis) =>
      Math.abs(now.place_mm[axis] - this.before!.place_mm[axis]),
    );
    return Math.round(Math.max(...ways) * 100) / 100;
  }

  private async measure(value: number): Promise<void> {
    await this.page.getByLabel('Gemessen (mm)').fill(String(value).replace('.', ','));
    await button(this.page, 'Übernehmen').click();
  }

  /** Löst von Hand einen Endschalter aus, während die Achse fährt, und hält ihn, bis alles steht. */
  private async stopsIt(order: string): Promise<void> {
    const axis = /Endschalter von (.)/.exec(order)![1]!.toLowerCase();
    await touch(`press/${axis}-max`);
    await expect(this.page.locator('.state-field')).toContainText('Maschine aus');
    await touch(`release/${axis}-max`);
  }

  /** Was oben auf der Seite steht: erst referenzieren, dann sagen, dass nichts steckt. */
  private async preparesTheSpindle(): Promise<void> {
    const { page } = this;
    await softkey(page, 'Referenzfahrt').click();
    await button(page, 'Referenzfahrt starten').click();
    await expect(page.locator('.state-field')).toContainText('Referenzfahrt');
    await expect(page.locator('.state-field')).toContainText('Bereit', { timeout: 60_000 });
    await openView(page, 'Werkzeuge');
    await button(page, 'Was steckt?').click();
    const dialog = page.getByRole('dialog', { name: 'Was steckt in der Spindel?' });
    await dialog.getByRole('button', { name: 'nichts', exact: true }).click();
    await dialog.getByRole('button', { name: 'So ist es' }).click();
    await expect(dialog).toHaveCount(0);
    await openView(page, 'Konfiguration');
  }

  private async runs(): Promise<void> {
    await this.page.getByLabel('Drehzahl (U/min)').fill('6000');
    const key = this.page.getByRole('button', { name: /^Laufen lassen/ });
    await expect(key).toBeEnabled({ timeout: 20_000 });
    await key.hover();
    await this.page.mouse.down();
    await this.page.waitForTimeout(1300);
    await this.page.mouse.up();
    await expect.poll(async () => (await look()).spindle).not.toBe('stopped');
    this.turned = (await look()).spindle;
  }
}

/** „Endschalter X minus“ heißt an der Maschine `x-min`. */
function nameOf(label: string): string {
  if (label === 'Störungsmeldung der Spindel') return 'spindle-fault';
  const [, kind, axis, side] = /^(\S+) (.)(?: (\S+))?$/.exec(label)!;
  const names: Record<string, string> = {
    Endschalter: side === 'plus' ? 'max' : 'min',
    Referenzschalter: 'home',
    Störungsmeldung: 'fault',
  };
  return `${axis!.toLowerCase()}-${names[kind!]}`;
}
