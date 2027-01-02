import { expect, test, type Locator, type Page } from '@playwright/test';

import { button, openMachine, openView, pressStep, shownPlace } from './pages';

/**
 * Jemand ohne Codekenntnis richtet eine Fräse ein. Er trägt ein, was in Schaltplan und Datenblatt steht,
 * und tut danach an der Maschine nur, was der Bildschirm sagt (ADR-0042).
 *
 * Alles davon ist echt bis auf die Karte und was an ihr hängt. Die Hände dazu reicht
 * `service/tests/hal/card_mill.py`. Dort liegt der Not-Aus an einer anderen Klemme, zwei Drähte sind
 * vertauscht, Y läuft verkehrt herum, und X fährt ein Viertel zu weit. Davon weiß hier niemand etwas.
 * Und zuerst steht er hinter der Maschine und verwechselt die beiden Enden von X.
 */
test.describe.configure({ timeout: 18 * 60_000 });

const axes = ['X', 'Y', 'Z'] as const;
type Axis = (typeof axes)[number];

test('Vom leeren Profil bis zur nachgewiesenen Maschine', async ({ page }) => {
  await openMachine(page);
  await expect(stateField(page)).toContainText(/Not-Aus|Maschine aus/);
  await openView(page, 'Konfiguration');
  await fillIn(page);
  await activate(page);
  await softkey(page, 'Inbetriebnahme').click();
  await page.getByLabel('Wer prüft?').fill('CB');

  const person = new Person(page);
  const wasCorrected: string[] = [];
  for (let offer = await person.offer(); offer !== 'nothing'; offer = await person.offer()) {
    if (offer === 'correct') wasCorrected.push(...(await correctTheProfile(page)));
    else await person.take(offer);
  }

  // Was falsch im Schaltplan und im Datenblatt stand, steht jetzt richtig im Profil, und sonst nichts.
  expect(wasCorrected).toEqual([
    'Not-Aus: Eingang 15 statt 0.',
    // Das war sein eigener Fehler.
    'Endschalter X minus: Eingang 2 statt 1.',
    'Endschalter X plus: Eingang 1 statt 2.',
    'Referenzschalter Y: Eingang 8 statt 7.',
    'Störungsmeldung Y: Eingang 7 statt 8.',
    // Das war keiner. Es konnte nur noch niemand wissen.
    'Z bleibt ohne Strom stehen.',
    'Achse Y fährt künftig andersherum.',
    expect.stringContaining('Achse X: 640 statt 800 Schritte je mm.'),
    // SAFETY: Erst die Fahrt auf den Schalter zeigt, an welchem Ende er sitzt (B-405).
    'Endschalter X minus: Eingang 1 statt 2.',
    'Endschalter X plus: Eingang 2 statt 1.',
  ]);

  await openView(page, 'Einrichten');
  await expect(stateField(page)).toContainText('Bereit');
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
  await expect(stateField(page)).toContainText(/Not-Aus|Maschine aus/, {
    timeout: 20_000,
  });
}

const stateField = (page: Page) => page.locator('.state-field');
const isOn = async (page: Page) =>
  !/Maschine aus|Not-Aus/.test((await stateField(page).textContent())!);
const softkey = (page: Page, name: string) =>
  page.getByRole('toolbar').getByRole('button', { name: new RegExp(`^${name}`) });

/** Macht aus allem, was sich bis hier gezeigt hat, ein neues Profil und aktiviert es. */
async function correctTheProfile(page: Page): Promise<string[]> {
  const found = page.getByRole('region', { name: 'Im Profil zu berichtigen' });
  const texts = (await found.locator('li > span > span').allTextContents()).map((one) =>
    one.trim(),
  );
  if (await isOn(page)) {
    await softkey(page, 'Maschine ausschalten').click();
    await expect.poll(() => isOn(page)).toBe(false);
  }
  await button(page, 'Entwurf mit diesen Werten').click();
  await activate(page);
  await softkey(page, 'Inbetriebnahme').click();
  return texts;
}

type Name = 'x' | 'y' | 'z';
interface Mill {
  place_mm: Record<Name, number>;
  spindle: 'cw' | 'ccw' | 'stopped';
  switch_mm: Record<string, number>;
}
const hands = 'http://127.0.0.1:8500/';
const look = async () => (await (await fetch(hands)).json()) as Mill;
const canTouch = async (what: string) => (await fetch(hands + what, { method: 'POST' })).ok;
const touch = async (what: string) => expect(await canTouch(what), what).toBe(true);

/** Was die Seite gerade anbietet. */
type Offer = 'begin' | 'correct' | 'next page' | 'nothing' | 'switch off' | 'switch on';

/** Steht vor der Maschine, liest den Auftrag und tut, was darin steht. Mehr weiß sie nicht. */
class Person {
  /** Diesen Schalter hält sie gerade gedrückt. */
  private held = '';
  /** Von hinten gesehen ist links rechts. Bei der Fahrt auf den Schalter merkt sie es. */
  private standsBehind = true;
  private hasPreparedTheSpindle = false;
  /** Wo die Achsen standen, bevor sie zuletzt etwas fahren ließ, oder wo die Messuhr genullt ist. */
  private before: Mill | null = null;
  /** Wie herum sie die Spindel zuletzt laufen sah. */
  private turned: Mill['spindle'] = 'stopped';

  public constructor(private readonly page: Page) {}

  /** Liest, wie es weitergeht, und sieht zweimal hin: Gleich nach einer Prüfung ändert sich noch etwas. */
  public async offer(): Promise<Offer> {
    let first: Offer | null = null;
    await expect
      .poll(
        async () => {
          const before = first;
          first = await this.offerNow();
          return first !== null && first === before;
        },
        { intervals: [400], timeout: 20_000 },
      )
      .toBe(true);
    return first!;
  }

  private async offerNow(): Promise<Offer | null> {
    const { page } = this;
    const says = async (text: string) => (await page.getByText(text).count()) > 0;
    const canPress = async (name: RegExp) => {
      const key = page.getByRole('button', { name });
      return (await key.count()) > 0 && (await key.isEnabled());
    };
    if (await says('Alles ist nachgewiesen.')) return 'nothing';
    if (await canPress(/^Weiter mit „/)) return 'next page';
    if (await says('Hier fehlt nur noch, was im Profil zu berichtigen ist.')) return 'correct';
    if (await says('Dafür muss die Maschine ausgeschaltet sein.')) return 'switch off';
    if (await says('Dafür muss die Maschine eingeschaltet sein.')) return 'switch on';
    return (await canPress(/^(Seite beginnen|Weiter prüfen)$/)) ? 'begin' : null;
  }

  public async take(offer: Offer): Promise<void> {
    const { page } = this;
    if (offer === 'next page') await page.getByRole('button', { name: /^Weiter mit „/ }).click();
    else if (offer === 'switch off') await softkey(page, 'Maschine ausschalten').click();
    else if (offer === 'switch on') await this.switchesOn();
    else await this.worksOnThePage();
  }

  /** Beginnt diese Seite und tut, was dasteht, bis nichts mehr verlangt ist. */
  private async worksOnThePage(): Promise<void> {
    const { page } = this;
    const title = (await page.locator('.commissioning__page h2').textContent())!;
    if (title.includes('Schalter')) await this.clearsTheSwitches();
    if (title.includes('Maßstab')) await this.takesOutThePlay();
    if (title.includes('Spindel')) await this.preparesTheSpindle();
    await page.getByRole('button', { name: /^(Seite beginnen|Weiter prüfen)$/ }).click();
    await expect(page.locator('.task')).toBeVisible();
    // Gleich nach dem Not-Aus laufen die Antriebe erst wieder an.
    await expect(page.locator('.task')).not.toHaveAttribute('data-step', 'wait', {
      timeout: 15_000,
    });

    // SAFETY: Ohne ein echtes Signal geht es nicht weiter, wie lange sie auch wartet.
    const first = await this.read();
    await page.waitForTimeout(700);
    expect(await this.read()).toEqual(first);

    for (let order = first; order !== null;) {
      const { hint, text } = order;
      await test.step(text, () => this.follows(text, hint));
      // Erst wenn sich am Auftrag etwas ändert, hat der Service es gesehen.
      await expect.poll(this.read, { timeout: 60_000 }).not.toEqual(order);
      order = await this.reads();
    }
  }

  /** Niemand handelt nach etwas, das nur kurz aufblitzt. */
  private async reads() {
    for (let before = await this.read(); ;) {
      await this.page.waitForTimeout(300);
      const now = await this.read();
      if (JSON.stringify(now) === JSON.stringify(before)) return now;
      before = now;
    }
  }

  /** Der Auftrag, was darunter steht und worauf der Service wartet. `null`: Verlangt ist nichts mehr. */
  private readonly read = () =>
    this.page.evaluate(() => {
      const task = document.querySelector<HTMLElement>('.task');
      return (
        task && {
          step: task.dataset.step,
          text: task.querySelector('.task__order')!.textContent,
          hint: task.querySelector('.note')?.textContent ?? '',
        }
      );
    });

  private async follows(order: string, hint: string): Promise<void> {
    const { page } = this;
    const [, of = ''] = /^(.+?)(?::| einen Schritt| mindestens)/.exec(order) ?? [];
    const key = (name: string | RegExp) => page.getByRole('button', { name });
    const wasIt = key(/^Das war /);
    if ((await wasIt.count()) > 0) {
      // Ja, genau den hat sie gemeint. Den Schalter lässt sie vorher los, den Draht noch nicht.
      await this.letsGo();
      await wasIt.click();
    } else if (/^Netzwerkkabel der Karte abziehen/.test(order)) await touch('unplug');
    else if (/Kabel wieder anstecken$/.test(order)) {
      await page.waitForTimeout(3000); // So lange geht sie zurück zum Bildschirm.
      await key('Steuerung neu starten').click({ timeout: 20_000 });
      await expect(stateField(page)).toContainText(/Not-Aus|Maschine aus/, { timeout: 40_000 });
    } else if (/^Fertig: alle Hände aus der Maschine/.test(order)) {
      // SAFETY: Erst jetzt nimmt sie die Hände heraus. Bis dahin schaltet niemand ein (B-435).
      await expect(softkey(page, 'Maschine einschalten')).toBeDisabled();
      await expect(page.locator('.task .note')).toHaveCount(0);
      await button(page, 'Prüfen beenden').click();
    } else if (order === 'Not-Aus entriegeln') await this.letsGo();
    else if (/^Kurz warten/.test(order)) await page.waitForTimeout(100);
    else if (order === 'Not-Aus drücken') await this.holds('estop');
    else if (order === 'Not-Aus wieder entriegeln') {
      // Er ist gar nicht gedrückt, und die Kette ist trotzdem offen. Auch dazu steht etwas da.
      if (this.held === '' && hint.includes('Dann den Not-Aus drücken')) await this.holds('estop');
      else await this.letsGo();
    } else if (/^Am Not-Aus einen Draht der Rückmeldung abziehen/.test(order)) {
      await touch('tear/estop');
    } else if (/^Den Draht wieder anklemmen/.test(order)) await touch('mend/estop');
    else if (/: jetzt betätigen$|eine Störung auslösen$/.test(order)) {
      await this.holds(this.seesAs(of));
    } else if (/: wieder loslassen$|die Störung wieder beheben$/.test(order)) await this.letsGo();
    else if (/^Nacheinander jeden Draht/.test(order)) await this.pullsEveryWire();
    else if (/mit dem Datenblatt vergleichen$/.test(order)) {
      await key('Stimmt mit dem Datenblatt überein').click();
    } else if (order === 'Maschine einschalten') await this.switchesOn();
    else if (/ kurz vor .+ stellen und einschalten$/.test(order)) {
      await this.placesItNear(/ kurz vor (.+) stellen/.exec(order)![1]!);
    } else if (/^Wie weit ist Z gesunken/.test(order)) {
      await expect(page.locator('.task')).toContainText('mindestens 30 Sekunden gedrückt lassen');
      await page.waitForTimeout(30_200);
      await this.measures(0);
      await this.letsGo();
    } else if (/ einen Schritt fahren$/.test(order)) await this.steps(of as Axis);
    else if (/^(Wohin ist|Ist) . gerade /.test(order)) await this.saysWhere();
    else if (/ mindestens 5 mm in derselben Richtung fahren$/.test(order)) {
      for (let count = 0; count < 10; count += 1) await this.steps(of as Axis, false);
    } else if (/^Was zeigt die Messuhr/.test(order)) await this.measures(await this.dial());
    else if (/^Mit .. in Schritten auf /.test(order)) await this.drivesOnto(order);
    else if (/^Referenzfahrt von/.test(order)) await this.homes();
    else if (/kurz laufen lassen$/.test(order)) await this.runs();
    else if (/^Wie herum ist sie gelaufen/.test(order)) {
      const wanted = this.turned === 'ccw' ? /links herum/i : /rechts herum/i;
      await expect(page.locator('.proofs tr[aria-current]')).toContainText(wanted);
      await key('Richtig herum').click();
    } else throw new Error(`Was heißt „${order}“?`);
  }

  // ---- Schalter und Drähte -------------------------------------------------------------------------

  private async holds(name: string): Promise<void> {
    await touch(`press/${name}`);
    this.held = name;
  }

  private async letsGo(): Promise<void> {
    if (this.held !== '') await touch(`release/${this.held}`);
    this.held = '';
  }

  /** Welchen Schalter sie dafür hält. */
  private seesAs(label: string): string {
    const name = nameOf(label);
    if (!this.standsBehind || !/^x-(min|max)$/.test(name)) return name;
    return name === 'x-min' ? 'x-max' : 'x-min';
  }

  /** Was oben auf der Seite steht: Vorher steht keine Achse auf einem Schalter. */
  private async clearsTheSwitches(): Promise<void> {
    await this.holds('estop');
    for (const [axis, place] of [
      ['x', 30],
      ['y', 25],
      ['z', -20],
    ] as const) {
      await touch(`push/${axis}/${place}`);
    }
    await this.letsGo();
    await this.page.waitForTimeout(1500); // So lange brauchen die Antriebe, bis sie wieder laufen.
  }

  /** Nimmt sich jeden Draht vor, der in der Liste als offen steht. */
  private async pullsEveryWire(): Promise<void> {
    const wires = this.page.locator('.proofs tr', { hasText: /^Draht an Eingang/ });
    for (const row of await wires.all()) {
      const text = (await row.textContent())!;
      if (!text.includes('offen') && !text.includes('neu nötig')) continue;
      const [, number] = /Eingang (\d+)/.exec(text)!;
      await touch(`tear/${number}`);
      await this.page.waitForTimeout(400);
      await touch(`mend/${number}`);
      await expect(row).toContainText('nachgewiesen');
    }
  }

  // ---- Einschalten und fahren ----------------------------------------------------------------------

  /** Nach dem Not-Aus meldet ein Antrieb noch einen Augenblick lang eine Störung. */
  private async switchesOn(): Promise<void> {
    const { page } = this;
    await this.letsGo();
    if (await this.standsOnALimit()) {
      await softkey(page, 'Vom Endschalter wegfahren').click();
      const dialog = page.getByRole('dialog', { name: 'Vom Endschalter wegfahren' });
      await holdsUntil(page, dialog.getByRole('button', { name: /nach (unten|plus|minus)/ }), () =>
        expect(dialog.getByText('Kein Endschalter ist mehr ausgelöst.')).toBeVisible(),
      );
      await button(page, 'Schließen').click();
    }
    await expect(async () => {
      if (!(await isOn(page))) await softkey(page, 'Maschine einschalten').click();
      await expect.poll(() => isOn(page), { timeout: 3000 }).toBe(true);
    }).toPass({ timeout: 20_000 });
  }

  /** Das sieht sie an der Maschine. */
  private async standsOnALimit(): Promise<boolean> {
    const { place_mm: place, switch_mm: at } = await look();
    return (['x', 'y', 'z'] as const).some(
      (axis) => place[axis] <= at[`${axis}-min`]! || place[axis] >= at[`${axis}-max`]!,
    );
  }

  /** Schiebt die Achse von Hand vor ihren Schalter. Dafür darf der Motor keinen Strom haben. */
  private async placesItNear(label: string): Promise<void> {
    const name = nameOf(label);
    const axis = name[0] as Name;
    const { switch_mm: at } = await look();
    const middle = (at[`${axis}-min`]! + at[`${axis}-max`]!) / 2;
    const inwards = at[name]! > middle ? -1 : 1;
    await this.holds('estop');
    await expect.poll(() => isOn(this.page)).toBe(false);
    await expect.poll(() => canTouch(`push/${axis}/${at[name]! + 3 * inwards}`)).toBe(true);
    await this.switchesOn();
  }

  private async steps(axis: Axis, looks = true): Promise<void> {
    await this.switchesTheSetupModeOn();
    if (looks) this.before = await look();
    await pressStep(this.page, `${axis} plus, 1 mm`);
  }

  private async switchesTheSetupModeOn(): Promise<void> {
    const mode = this.page.getByRole('button', { name: 'Einrichtbetrieb', exact: true });
    if ((await mode.getAttribute('aria-pressed')) === 'true') return;
    await mode.click();
    await expect(mode).toHaveAttribute('aria-pressed', 'true');
  }

  /** Vergleicht, was sie an der Maschine gesehen hat, mit dem Pfeil. */
  private async saysWhere(): Promise<void> {
    const shown = (await this.page.getByRole('img').getAttribute('aria-label'))!;
    const [axis, direction] = shown.toLowerCase().split(' ') as [Name, string];
    const way = (await look()).place_mm[axis] - this.before!.place_mm[axis];
    expect(Math.abs(way)).toBeGreaterThan(0.05);
    const isAsShown = way > 0 === (direction === 'plus');
    const answer = isAsShown ? /^(Ja, w|W)ie der Pfeil$/ : /^(Nein, a|A)ndersherum$/;
    await this.page.getByRole('button', { name: answer }).click();
    // Spätestens jetzt ist klar, welches Ende welches ist.
    if (axis === 'x' && (await this.standsOnALimit())) this.standsBehind = false;
  }

  /** Fährt langsam auf den Schalter zu, bis sich am Auftrag etwas ändert. */
  private async drivesOnto(order: string): Promise<void> {
    const { page } = this;
    const [, name, sign, label] = /^Mit (.)(.) in Schritten auf (.+) fahren$/.exec(order)!;
    const axis = name!.toLowerCase() as Name;
    const { place_mm: place, switch_mm: at } = await look();
    if (Math.abs(place[axis] - at[nameOf(label!)]!) > 6) await this.placesItNear(label!);
    await this.switchesTheSetupModeOn();
    const key = button(page, `${name} ${sign === '+' ? 'plus' : 'minus'}, 1 mm`);
    const begun = await this.read();
    const isOver = async () =>
      !(await isOn(page)) || JSON.stringify(await this.read()) !== JSON.stringify(begun);
    for (let count = 0; count < 9 && !(await isOver()); count += 1) {
      this.before = await look();
      const from = await shownPlace(page, name!);
      await key.click();
      await expect
        .poll(async () => {
          if (await isOver()) return true;
          return Math.abs((await shownPlace(page, name!)) - from) > 0.9 && (await key.isEnabled());
        })
        .toBe(true);
    }
  }

  /** Welche Achse gemeint ist, hat die Seite im Dialog schon gewählt. */
  private async homes(): Promise<void> {
    const { page } = this;
    await softkey(page, 'Referenzfahrt').click();
    const dialog = page.getByRole('dialog', { name: 'Referenzfahrt' });
    // Steht die Achse noch auf ihrem Schalter, will der Dialog es wissen. Sie hat es gesehen.
    for (const box of await dialog.getByRole('checkbox').all()) await box.check();
    await button(page, 'Referenzfahrt starten').click();
    await expect(dialog).toHaveCount(0);
  }

  // ---- Messen --------------------------------------------------------------------------------------

  /** Zwei Schritte in die Richtung, in der gemessen wird. Dann die Messuhr auf null. */
  private async takesOutThePlay(): Promise<void> {
    const axis = (await this.page
      .getByRole('button', { name: /^[XYZ] plus,/ })
      .getAttribute('aria-label'))![0] as Axis;
    await this.steps(axis);
    await this.steps(axis);
    this.before = await look();
  }

  private async dial(): Promise<number> {
    const now = await look();
    const ways = (['x', 'y', 'z'] as const).map((axis) =>
      Math.abs(now.place_mm[axis] - this.before!.place_mm[axis]),
    );
    return Math.round(Math.max(...ways) * 100) / 100;
  }

  private async measures(value: number): Promise<void> {
    await this.page.getByLabel('Gemessen (mm)').fill(String(value).replace('.', ','));
    await button(this.page, 'Übernehmen').click();
  }

  // ---- Spindel -------------------------------------------------------------------------------------

  /** Was oben auf der Seite steht: erst referenzieren, dann sagen, dass nichts steckt. */
  private async preparesTheSpindle(): Promise<void> {
    if (this.hasPreparedTheSpindle) return;
    const { page } = this;
    await this.homes();
    await expect(stateField(page)).toContainText('Referenzfahrt');
    await expect(stateField(page)).toContainText('Bereit', { timeout: 60_000 });
    await openView(page, 'Werkzeuge');
    await button(page, 'Was steckt?').click();
    const dialog = page.getByRole('dialog', { name: 'Was steckt in der Spindel?' });
    await dialog.getByRole('button', { name: 'nichts', exact: true }).click();
    await dialog.getByRole('button', { name: 'So ist es' }).click();
    await expect(dialog).toHaveCount(0);
    await openView(page, 'Konfiguration');
    this.hasPreparedTheSpindle = true;
  }

  private async runs(): Promise<void> {
    const { page } = this;
    const key = page.getByRole('button', { name: /^Laufen lassen/ });
    await expect(key).toBeEnabled({ timeout: 20_000 });
    await holdsUntil(page, key, () =>
      expect.poll(async () => (await look()).spindle).not.toBe('stopped'),
    );
    this.turned = (await look()).spindle;
  }
}

async function holdsUntil(page: Page, key: Locator, happened: () => Promise<void>): Promise<void> {
  await key.hover();
  await page.mouse.down();
  await page.waitForTimeout(1300);
  await page.mouse.up();
  await happened();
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
