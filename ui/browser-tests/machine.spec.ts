import { expect, test, type Locator, type Page, type Response } from '@playwright/test';

import {
  button,
  chooseFile,
  middle,
  openMachine,
  openView,
  pressStep,
  shownPlace,
  stopButton,
} from './pages';

/**
 * Die wichtigsten Handgriffe an einem echten LinuxCNC im Simulator, so wie ein Bediener sie macht. Jeder
 * Test bringt die Maschine zuerst selbst in einen bekannten Zustand.
 */
test.describe.configure({ mode: 'serial', timeout: 90_000 });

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
/** Wie `program`, und es taucht ein. Wie tief, sagt es in Maschinenkoordinaten. */
const plunging = [
  'G21 G90 G17',
  'T5 M6',
  'G43 H5',
  'S1000 M3',
  'G0 X5 Y5',
  'G53 G0 Z-50',
  'G53 G1 Z-60 F600',
  'G1 X60',
  'G53 G0 Z0',
  'M2',
];
const slow = 20_000;
/** Eine Referenzfahrt über den ganzen Verfahrweg, mit der Geschwindigkeit aus dem Profil. */
const wholeTravel = 60_000;

const state = (page: Page) => page.locator('.state-field');
const axisValue = (page: Page, axis: string) =>
  page.getByRole('status', { name: `Istwert ${axis}` });
const read = shownPlace;

async function home(page: Page): Promise<void> {
  await button(page, 'Referenzfahrt').click();
  // Steht eine Achse nach einem Abbruch noch auf ihrem Schalter, ist das zu bestätigen.
  for (const looked of await page.getByRole('dialog').getByRole('checkbox').all()) {
    await looked.check();
  }
  await button(page, 'Referenzfahrt starten').click();
}

/** Öffne die Seite, schalte ein und referenziere, wenn es nötig ist. */
async function makeReady(page: Page): Promise<void> {
  await openMachine(page);
  await expect(state(page)).toContainText(/Not-Aus|Maschine aus|Nicht referenziert|Bereit/, {
    timeout: slow,
  });
  if (/Not-Aus|Maschine aus/.test((await state(page).textContent())!)) {
    await button(page, 'Maschine einschalten').click();
    await expect(state(page)).toContainText(/Nicht referenziert|Bereit/);
  }
  if ((await state(page).textContent())!.includes('Nicht referenziert')) await home(page);
  await expect(state(page)).toContainText('Bereit', { timeout: wholeTravel });
}

interface Tool {
  diameter: string;
  length: string;
  number: string;
  type: 'Schaftfräser' | 'Taster';
}
const cutter: Tool = { diameter: '6', length: '10', number: '5', type: 'Schaftfräser' };

/** Lege ein Werkzeug an, falls es fehlt. Ohne Angabe das, das `program` braucht. */
async function ensureTool(page: Page, tool: Tool = cutter): Promise<void> {
  await openView(page, 'Werkzeuge');
  await expect(page.getByRole('table')).toBeVisible();
  await page.waitForTimeout(500);
  if ((await button(page, `T${tool.number}`).count()) > 0) return;
  await button(page, 'Werkzeug anlegen').click();
  await page.getByLabel('Nummer').fill(tool.number);
  await page.getByLabel('Tasche').fill(tool.number);
  await page.getByRole('dialog').getByRole('button', { name: tool.type, exact: true }).click();
  await page.getByLabel('Durchmesser (mm)').fill(tool.diameter);
  await page.getByLabel('Länge (mm)').fill(tool.length);
  await button(page, 'Werkzeug speichern').click();
  await expect(button(page, `T${tool.number}`)).toBeVisible();
}

/** Sag der Steuerung, was wirklich steckt. */
async function tellWhatIsIn(page: Page, what: string): Promise<void> {
  await openView(page, 'Werkzeuge');
  if (what !== 'nichts') await button(page, what).click();
  await button(page, 'Was steckt?').click();
  const dialog = page.getByRole('dialog', { name: 'Was steckt in der Spindel?' });
  await dialog.getByRole('button', { name: what, exact: true }).click();
  await dialog.getByRole('button', { name: 'So ist es' }).click();
  await expect(dialog).toHaveCount(0);
}

/** Antwort auf die nächste Anfrage dieser Art an diesen Weg. */
function answerTo(page: Page, method: string, path: string): Promise<Response> {
  return page.waitForResponse(
    (response) => response.request().method() === method && response.url().endsWith(path),
  );
}

/** Lade dieses Programm hoch. Liegt vom vorigen Test noch eines unter dem Namen, ersetze es. */
async function upload(page: Page, name: string, text: string): Promise<void> {
  await openView(page, 'Programm');
  const first = answerTo(page, 'PUT', name);
  await chooseFile(page, name, text);
  if ((await first).status() === 428) {
    const second = answerTo(page, 'PUT', name);
    await button(page, 'Überschreiben').click();
    await second;
  }
  await expect(button(page, name)).toHaveAttribute('aria-pressed', 'true');
}

async function uploadAndLoad(page: Page, lines: readonly string[] = program): Promise<void> {
  await upload(page, 'browsertest.ngc', lines.join('\n'));
  await button(page, 'In Maschine laden').click();
  // Derselbe Name kann noch vom vorigen Lauf dastehen, dann aber mit „Fertig“ oder „Abgebrochen“.
  await expect(page.locator('.program-bar')).toContainText('browsertest.ngc');
  await expect(page.locator('.program-bar')).toContainText('Geladen');
  await expect(state(page)).toContainText('Bereit');
}

/** Öffne diesen Startdialog mit leerer Spindel. Steckte T5 noch, verlangte LinuxCNC keinen Wechsel. */
async function openStart(page: Page, key: 'Start' | 'Probelauf'): Promise<void> {
  await execute(page, 'M61 Q0');
  await expect(page.getByLabel('MDI-Zeile')).toHaveValue('');
  await expect(page.locator('.technology__tool')).toContainText('0 kein Werkzeug');
  // „Bereit“ steht auch noch einen Augenblick da, nachdem die Zeile angenommen ist.
  await page.waitForTimeout(500);
  await expect(state(page)).toContainText('Bereit');
  await openView(page, 'Ausführen');
  await expect(button(page, key)).toBeEnabled();
  await button(page, key).click();
  await expectChecked(page);
}

/** Warte, bis die Prüfung fertig ist. */
async function expectChecked(page: Page): Promise<void> {
  const ranges = page.getByRole('dialog').getByText('Fahrbereich in Maschinenkoordinaten');
  await expect(ranges).toBeVisible({ timeout: slow });
}

/** Beantworte jede Frage und starte. */
async function confirmAndStart(page: Page, key: string): Promise<void> {
  const questions = page.getByRole('dialog').getByRole('checkbox');
  for (const finding of await questions.all()) await finding.check();
  await button(page, key).click();
}

async function start(page: Page): Promise<void> {
  await openStart(page, 'Start');
  await confirmAndStart(page, 'Programm starten');
}

/** Drücke darauf und halte, bis die Seite zeigt, was es bewirken soll. */
async function hold(page: Page, target: Locator, until: () => Promise<void>): Promise<void> {
  await target.scrollIntoViewIfNeeded();
  await expect(target).toBeEnabled();
  const { x, y } = await middle(target);
  await page.mouse.move(x, y);
  await page.mouse.down();
  await until();
  await page.mouse.up();
}

async function confirmToolChange(page: Page): Promise<void> {
  await expect(page.getByRole('dialog', { name: 'Werkzeugwechsel' })).toBeVisible({
    timeout: slow,
  });
  const confirm = page.getByRole('button', { name: /^T5 ist eingesetzt/ });
  await expect(confirm).toBeEnabled({ timeout: slow });
  await hold(page, confirm, () =>
    expect(page.getByRole('dialog', { name: 'Werkzeugwechsel' })).toHaveCount(0, {
      timeout: 5000,
    }),
  );
}

/** Führe eine Zeile aus, ohne auf ihr Ende zu warten. */
async function execute(page: Page, line: string): Promise<void> {
  await openView(page, 'Programm');
  await page.getByLabel('MDI-Zeile').fill(line);
  await button(page, 'Zeile ausführen').click();
}

/** Wo alle Achsen stehen, in Maschinenkoordinaten. */
async function places(page: Page): Promise<number[]> {
  await button(page, 'Maschine').click();
  return Promise.all(['X', 'Y', 'Z'].map((axis) => read(page, axis)));
}

/** Fahre im Eilgang dorthin und warte, bis alles steht. */
async function goTo(page: Page, x: number, y: number, z: number): Promise<void> {
  await execute(page, `G53 G0 X${x} Y${y} Z${z}`);
  await expect.poll(() => places(page), { timeout: slow }).toEqual([x, y, z]);
  await expect(state(page)).toContainText('Bereit', { timeout: slow });
}

/** Fahre dorthin und nenne, wo X dann am Werkstück steht. */
async function goToOnPart(page: Page, x: number): Promise<number> {
  await goTo(page, x, 20, -20);
  await openView(page, 'Einrichten');
  await page.getByRole('button', { name: /^Werkstück/ }).click();
  return read(page, 'X');
}

/** Nenne die Länge des Werkzeugs, das steckt. Ein Test davor hat es vielleicht neu vermessen. */
async function lengthInIt(page: Page): Promise<number> {
  const told = await page.locator('.technology__tool').textContent();
  return Number(/Länge ([\d.]+)/.exec(told!)![1]);
}

/** Nulle hier alle drei Achsen in diesem Nullpunktsystem. */
async function zeroHere(page: Page, wcs: string): Promise<void> {
  await openView(page, 'Einrichten');
  await button(page, wcs).click();
  await expect(button(page, `Werkstück ${wcs}`)).toBeVisible();
  for (const axis of ['X', 'Y', 'Z']) {
    await button(page, `${axis} auf 0 setzen`).click();
    const dialog = page.getByRole('dialog', { name: 'Nullpunkt setzen' });
    const systems = dialog.getByRole('group', { name: 'In welchem Koordinatensystem?' });
    const isHere = systems.getByRole('button', { name: new RegExp(`^${wcs}`) });
    if ((await systems.count()) > 0) await isHere.click();
    await button(page, 'Nullpunkt setzen').click();
    await expect(axisValue(page, axis)).toHaveText('0.000');
  }
}

/** Sie stehen, wenn sich vier Zehntelsekunden lang nichts ändert. */
async function expectStandstill(page: Page): Promise<number[]> {
  const stopped = await places(page);
  await page.waitForTimeout(400);
  expect(await places(page)).toEqual(stopped);
  return stopped;
}

/**
 * Tu etwas, was anhält, und miss, wie weit diese Achse danach noch fährt. So lange darf es dauern, bis
 * der Druck auch auf einem langsamen Rechner ankommt und die Achse steht.
 */
const longestStopSeconds = 1.2;
async function expectShortWay(
  page: Page,
  axis: string,
  mmPerMinute: number,
  stop: () => Promise<void>,
): Promise<void> {
  const before = await read(page, axis);
  await stop();
  await expect
    .poll(async () => {
      const place = await read(page, axis);
      await page.waitForTimeout(250);
      return (await read(page, axis)) === place;
    })
    .toBe(true);
  const way = Math.abs((await read(page, axis)) - before);
  expect(way).toBeLessThan((mmPerMinute / 60) * longestStopSeconds);
}

test('Einschalten und referenzieren', async ({ page }) => {
  await makeReady(page);
  await expect(page.locator('.position__homed[data-homed="true"]')).toHaveCount(3);
});

test('SAFETY: Jede Taste des Kreuzes fährt einen Schritt in die Richtung, die darauf steht', async ({
  page,
}) => {
  await makeReady(page);
  await goTo(page, 50, 50, -50);
  await openView(page, 'Einrichten');
  await button(page, '1 mm').click();
  for (const axis of ['X', 'Y', 'Z']) {
    const before = await read(page, axis);
    for (const [sign, expected] of [
      ['+', before + 1],
      ['−', before],
      ['−', before - 1],
    ] as const) {
      await page
        .locator('.jog-key')
        .filter({ hasText: `${axis}${sign}` })
        .click();
      await expect.poll(() => read(page, axis)).toBeCloseTo(expected, 3);
      await expect(state(page)).toContainText('Bereit');
    }
  }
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
  await page.waitForTimeout(800);
  expect(await read(page, 'Y')).toBe(stopped);
  // Angehalten hat das Loslassen und nicht erst der Totmann.
  await expect(page.locator('.message-line')).not.toContainText('nicht mehr erneuert');

  // Hält ihn weiter jemand fest, genügt Esc.
  await button(page, 'Dauernd').click();
  await page.mouse.move(x + width / 2, y + height / 2);
  await page.mouse.down();
  await expect(state(page)).toContainText('Joggen');
  await page.keyboard.press('Escape');
  await expect(state(page)).toContainText('Bereit');
  const afterEscape = await read(page, 'Y');
  await page.waitForTimeout(400);
  expect(await read(page, 'Y')).toBe(afterEscape);
  await page.mouse.up();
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

test('Eine Achse bekommt an einer Kante eine Zahl, und das lässt sich zurücknehmen', async ({
  page,
}) => {
  await makeReady(page);
  const before = await goToOnPart(page, 30);
  await button(page, 'X auf 0 setzen').click();
  await page.getByLabel('X ist hier (mm)').fill('-3');
  await button(page, 'Nullpunkt setzen').click();
  await expect(axisValue(page, 'X')).toHaveText('-3.000');

  await button(page, 'Nullpunkte').click();
  const latest = page.getByRole('dialog').getByRole('listitem').first();
  await expect(latest).toContainText('am Bildschirm gesetzt');
  await latest.getByRole('button', { name: 'Zurücknehmen' }).click();
  await page
    .getByRole('dialog', { name: 'Zurücknehmen' })
    .getByRole('button', { name: 'Zurücknehmen' })
    .click();
  await expect(latest).toContainText('zurückgenommen');
  await button(page, 'Schließen').click();
  await expect(axisValue(page, 'X')).toHaveText(before.toFixed(3));
});

test('SAFETY: Bei zwei Nullpunkten sagt der Bediener, welcher gemeint ist', async ({ page }) => {
  // Nach jedem Programm gilt G54. Wer für das Teil in G55 nullt, verstellte sonst das erste.
  await makeReady(page);
  await goToOnPart(page, 40);
  await button(page, 'G55').click();
  await expect(button(page, 'Werkstück G55')).toBeVisible();
  await button(page, 'X auf 0 setzen').click();
  const dialog = page.getByRole('dialog', { name: 'Nullpunkt setzen' });
  const systems = dialog.getByRole('group', { name: 'In welchem Koordinatensystem?' });
  if ((await systems.count()) > 0) await systems.getByRole('button', { name: /^G55/ }).click();
  await button(page, 'Nullpunkt setzen').click();
  await expect(axisValue(page, 'X')).toHaveText('0.000');

  await button(page, 'G54').click();
  await expect(button(page, 'Werkstück G54')).toBeVisible();
  const inG54 = await read(page, 'X');
  await button(page, 'X auf 0 setzen').click();
  await expect(button(page, 'Nullpunkt setzen')).toBeDisabled();
  await systems.getByRole('button', { name: /^G55/ }).click();
  await page.getByLabel('X ist hier (mm)').fill('7,5');
  await button(page, 'Nullpunkt setzen').click();
  // Es gilt dann auch, und das andere ist geblieben, wie es war.
  await expect(button(page, 'Werkstück G55')).toBeVisible();
  await expect(axisValue(page, 'X')).toHaveText('7.500');
  await button(page, 'G54').click();
  await expect(axisValue(page, 'X')).toHaveText(inG54.toFixed(3));
});

test('Eine Strecke messen, ohne einen Nullpunkt anzurühren', async ({ page }) => {
  await makeReady(page);
  const before = await goToOnPart(page, 30);
  await button(page, 'Strecke messen').click();
  await expect(button(page, 'Strecke')).toHaveAttribute('aria-pressed', 'true');
  await expect(axisValue(page, 'X')).toHaveText('0.000');
  expect(await goToOnPart(page, 42.5)).toBeCloseTo(before + 12.5);
  await button(page, 'Strecke').click();
  await expect(axisValue(page, 'X')).toHaveText('12.500');
});

test('Eine Werkzeuglänge gegen die Bezugshöhe, und welches Werkzeug steckt', async ({ page }) => {
  await makeReady(page);
  await ensureTool(page);
  await tellWhatIsIn(page, 'nichts');
  // Mit der leeren Spindel an den festen Punkt, dann mit T5.
  await goTo(page, 30, 20, -60);
  await openView(page, 'Werkzeuge');
  await button(page, 'Bezugshöhe').click();
  await button(page, 'Höhe merken').click();
  await expect(page.getByRole('dialog')).toHaveCount(0);
  await goTo(page, 30, 20, -24.75);
  await openView(page, 'Werkzeuge');
  await button(page, 'T5').click();
  await button(page, 'Bearbeiten').click();
  await button(page, 'Länge aus Z-Position').click();
  await expect(page.getByLabel('Länge (mm)')).toHaveValue('35.25');
  await button(page, 'Werkzeug speichern').click();
  await expect(page.getByRole('dialog')).toHaveCount(0);

  // Danach gelten Nummer und Länge zusammen.
  await tellWhatIsIn(page, 'T5');
  await expect(page.locator('.technology__tool')).toContainText('5');
  await expect(page.locator('.technology__tool')).toContainText('Länge 35.250');
});

/** Der Taster und das gedachte Teil im Simulator, siehe docs/wiki/antasten.md. */
const probe: Tool = { diameter: '3,97', length: '89,5', number: '99', type: 'Taster' };
const part = { left: 100, front: 80 };

test('SAFETY: Eine Ecke antasten, und erst der Knopf macht daraus einen Nullpunkt', async ({
  page,
}) => {
  await makeReady(page);
  await ensureTool(page, probe);
  await tellWhatIsIn(page, 'T99');
  // Oben hinüber und dann neben der Ecke hinunter, wie von Hand.
  await goTo(page, 92, 88, -5);
  await goTo(page, 92, 88, -45.5);
  await openView(page, 'Einrichten');
  await button(page, 'Antasten').click();
  await button(page, 'Außenecke').click();
  await expect(button(page, 'Antasten starten')).toBeDisabled();
  await button(page, 'vorn links').click();
  await page.getByLabel(/hinter der vorderen Kante/).fill('12');
  await button(page, 'Antasten starten').click();
  await expect(state(page)).toContainText('Antasten');
  const result = page.getByRole('dialog', { name: 'Gemessen' });
  await expect(result).toBeVisible({ timeout: 40_000 });
  await expect(state(page)).toContainText('Bereit');

  const systems = result.getByRole('group', { name: 'In welchem Koordinatensystem?' });
  if ((await systems.count()) > 0) await systems.getByRole('button', { name: /^G54/ }).click();
  await button(page, 'Nullpunkt setzen').click();
  await expect(result).toHaveCount(0);
  const [x, y] = await places(page);
  await page.getByRole('button', { name: /^Werkstück/ }).click();
  await expect.poll(() => read(page, 'X')).toBeCloseTo(x! - part.left, 1);
  await expect.poll(() => read(page, 'Y')).toBeCloseTo(y! - part.front, 1);
  await button(page, 'Nullpunkte').click();
  await expect(page.getByRole('dialog').getByRole('listitem').first()).toContainText('angetastet');
  await button(page, 'Schließen').click();
});

test('SAFETY: „Stopp“ hält auch eine Suche an, und mit dem Taster dreht keine Spindel', async ({
  page,
}) => {
  await makeReady(page);
  await ensureTool(page, probe);
  await tellWhatIsIn(page, 'T99');
  await goTo(page, 20, 20, -5);
  await execute(page, 'M3 S1000');
  await expect(page.locator('.message-line')).toContainText('T99, der Taster');
  await openView(page, 'Einrichten');
  await button(page, 'Antasten').click();
  await button(page, 'Kante').click();
  await button(page, 'rechts').click();
  await button(page, 'Antasten starten').click();
  await expect(state(page)).toContainText('Antasten');
  await expect.poll(async () => (await read(page, 'X')) !== 20).toBe(true);
  await expectShortWay(page, 'X', 600, () => stopButton(page).click());
  await expect(page.getByRole('dialog', { name: 'Nichts gemessen' })).toContainText('angehalten');
  await button(page, 'Schließen').click();
  await goTo(page, 20, 20, -5);
  await tellWhatIsIn(page, 'nichts');
});

test('Eine unmögliche Fahrt lehnt LinuxCNC ab, und das steht auf Deutsch da', async ({ page }) => {
  await makeReady(page);
  await openView(page, 'Programm');
  await page.getByLabel('MDI-Zeile').fill('G0 X9000');
  await button(page, 'Zeile ausführen').click();
  await expect(page.locator('.message-line')).toContainText('über die Grenze der Achse X hinaus');
  await expect(state(page)).toContainText('Bereit');
});

test('SAFETY: Was MDI nicht annimmt, steht mit seinem Grund da', async ({ page }) => {
  await makeReady(page);
  await execute(page, 'M3 S12.000');
  await expect(page.locator('.message-line')).toContainText('S12.000 sind für LinuxCNC 12 U/min');
  await expect(state(page)).toContainText('Bereit');
});

test('SAFETY: „Stopp“ hält eine MDI-Zeile an', async ({ page }) => {
  await makeReady(page);
  await goTo(page, 20, 20, -20);
  await execute(page, 'G53 G1 X300 F1200');
  await expect(state(page)).toContainText('Vorgang läuft');
  await expect.poll(async () => (await places(page))[0]).toBeGreaterThan(25);
  await expectShortWay(page, 'X', 1200, () => stopButton(page).click());
  await expect(state(page)).toContainText('Bereit');
  await expectStandstill(page);
});

test('SAFETY: „Stopp“ hält eine Referenzfahrt an', async ({ page }) => {
  await makeReady(page);
  // Weit weg von den Schaltern. Sonst wäre die Fahrt vorbei, bevor jemand anhalten kann.
  await goTo(page, 100, 80, -100);
  await openView(page, 'Einrichten');
  await home(page);
  await expect(state(page)).toContainText('Achsen fahren, Spindel steht');
  await expect.poll(async () => (await places(page))[2]).toBeGreaterThan(-99);
  // So schnell sucht Z laut `profiles/sim.toml` ihren Schalter.
  await expectShortWay(page, 'Z', 400, () => stopButton(page).click());
  // Wäre sie zu Ende gefahren, hieße es „Bereit“.
  await expect(state(page)).toContainText('Nicht referenziert');
  const [x, y] = await expectStandstill(page);
  expect([x, y]).toEqual([100, 80]);
});

test('Ein Programm mit Werkzeugwechsel läuft bis zum Ende', async ({ page }) => {
  await makeReady(page);
  await ensureTool(page);
  await uploadAndLoad(page);
  await start(page);
  await expect(state(page)).toContainText('T5 einsetzen', { timeout: slow });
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
  await confirmToolChange(page);
  await expect(page.locator('.blocks [aria-current]')).toContainText('G1 X60', { timeout: slow });

  await expectShortWay(page, 'X', 600, () => button(page, 'Pause').click());
  await expect(state(page)).toContainText('Pause');
  await expectStandstill(page);
  await hold(page, page.getByRole('button', { name: /^Fortsetzen/ }), () =>
    expect(state(page)).toContainText('Programm läuft', { timeout: 5000 }),
  );

  await expectShortWay(page, 'X', 600, () => page.keyboard.press('Escape'));
  await expect(page.locator('.program-bar')).toContainText('Abgebrochen');
  await expect(state(page)).toContainText('Bereit');
  await expectStandstill(page);
});

test('SAFETY: Im Probelauf fährt alles außer Z, und danach steckt noch dasselbe Werkzeug', async ({
  page,
}) => {
  await makeReady(page);
  await ensureTool(page);
  await uploadAndLoad(page, plunging);
  await goTo(page, 200, 150, -70);
  await openStart(page, 'Probelauf');
  await expect(page.getByText('im Probelauf gesperrt')).toBeVisible();
  await confirmAndStart(page, 'Probelauf starten');

  // Nach oben fährt Z wirklich. Erst wenn es gesperrt ist, steht „Probelauf“ da.
  await expect(state(page)).toContainText('Probelauf', { timeout: slow });
  const held = page.getByText('gesperrt bei Maschine 0.000');
  await expect(held).toBeVisible();
  await button(page, 'Maschine').click();
  await expect(axisValue(page, 'Z')).toHaveText('-60.000', { timeout: slow });
  await expect(held).toBeVisible();
  await expect(page.locator('.technology__tool')).toContainText('0 kein Werkzeug');
  // Wie lang T5 ist, hat vielleicht schon ein anderer Test gemessen.
  await expect(page.locator('.technology__tool')).toContainText(/Programm: T5, Länge \d+\.\d{3}/);
  // Niemand muss etwas einsetzen.
  await expect(page.getByRole('dialog')).toHaveCount(0);

  await expect(page.locator('.program-bar')).toContainText('Nur geprobt', { timeout: 60_000 });
  await expect(state(page)).toContainText('Bereit');
  await expect(held).toHaveCount(0);
  await expect(axisValue(page, 'Z')).toHaveText('0.000');
  await expect(page.locator('.technology__tool')).toContainText('0 kein Werkzeug');
});

test('SAFETY: „Stopp“ beendet auch einen Probelauf, und Z gehört danach wieder dem Bediener', async ({
  page,
}) => {
  await makeReady(page);
  await ensureTool(page);
  await uploadAndLoad(page, plunging);
  await openStart(page, 'Probelauf');
  await confirmAndStart(page, 'Probelauf starten');
  await expect(page.locator('.blocks [aria-current]')).toContainText('G1 X60', { timeout: slow });
  // Den Eilgang stellt man beim ersten Lauf herunter. Die gedachte Achse kam dann in 30 s zurück, und
  // so lange stand da „Stopp nicht bestätigt, Not-Aus benutzen!“ (B-381).
  const rapid = page.getByRole('slider', { name: 'Eilgang' });
  await rapid.focus();
  await rapid.press('Home');
  await expectShortWay(page, 'X', 600, () => stopButton(page).click());
  await expect(stopButton(page)).not.toContainText('Hält an', { timeout: 2000 });
  await expect(page.locator('.program-bar')).toContainText('Abgebrochen');
  await expect(state(page)).toContainText('Bereit', { timeout: 6000 });
  await expect(page.getByText('Not-Aus benutzen')).toHaveCount(0);
  await rapid.focus();
  await rapid.press('End');
  await goTo(page, 20, 20, -20);
});

test('SAFETY: „Sicher anfahren“ fährt zuerst nach oben und dann über den ersten Schnitt', async ({
  page,
}) => {
  await makeReady(page);
  await ensureTool(page);
  await uploadAndLoad(page, plunging);
  await goTo(page, 200, 150, -70);
  await openStart(page, 'Start');
  await button(page, 'Sicher anfahren').click();
  await expect(page.getByText(/über den ersten Schnitt bei X 5, Y 5\./)).toBeVisible({
    timeout: slow,
  });
  await expectChecked(page);
  await confirmAndStart(page, 'Anfahren und starten');

  // Bis dahin läuft noch kein Satz des Programms.
  await expect(state(page)).toContainText('Vorgang läuft');
  await button(page, 'Maschine').click();
  const seen: number[][] = [];
  await expect
    .poll(
      async () => {
        seen.push(await Promise.all(['X', 'Z'].map((axis) => read(page, axis))));
        return seen.at(-1)![0];
      },
      { intervals: [50], timeout: slow },
    )
    .toBeLessThan(190);
  // Sobald X losfährt, ist Z oben.
  expect(seen.at(-1)![1]).toBeCloseTo(0, 1);

  // „Pause“ hält auch diesen Weg an. Abgelehnt, drehte 3 s später die Spindel (B-382).
  await expectShortWay(page, 'X', 3000, () => button(page, 'Pause').click());
  await expect(state(page)).toContainText('Pause');
  await expectStandstill(page);
  expect(await read(page, 'X')).toBeGreaterThan(10);
  await hold(page, page.getByRole('button', { name: /^Fortsetzen/ }), () =>
    expect(state(page)).toContainText('Vorgang läuft', { timeout: 5000 }),
  );

  await confirmToolChange(page);
  await expect(page.locator('.program-bar')).toContainText('Fertig', { timeout: 60_000 });
});

test('SAFETY: Im Einrichtbetrieb fährt eine Achse ohne Referenz genau einen Schritt je Druck', async ({
  page,
}) => {
  await makeReady(page);
  await goTo(page, 50, 50, -50);
  await openView(page, 'Einrichten');
  await button(page, 'Maschine ausschalten').click();
  await expect(state(page)).toContainText('Maschine aus');
  await button(page, 'Maschine einschalten').click();
  await expect(state(page)).toContainText('Nicht referenziert');

  await button(page, 'Einrichtbetrieb').click();
  await button(page, 'Einrichtbetrieb einschalten').click();
  await expect(state(page)).toContainText('Einrichtbetrieb');
  await button(page, '1 mm').click();
  let expected = await places(page);
  for (const [index, axis, way] of [
    [0, 'X plus', 1],
    [1, 'Y minus', -1],
    [2, 'Z minus', -1],
  ] as const) {
    // Auch wer doppelt drückt, bekommt einen Schritt. Der zweite wird nicht aufgehoben.
    await button(page, `${axis}, 1 mm`).dblclick();
    expected = expected.with(index, expected[index]! + way);
    await expect.poll(() => places(page)).toEqual(expected);
    expect(await expectStandstill(page)).toEqual(expected);
    await expect(button(page, `${axis}, 1 mm`)).toBeEnabled();
  }

  // Wer die Ansicht verlässt, hat ihn ausgeschaltet.
  await openView(page, 'Ausführen');
  await expect(state(page)).toContainText('Nicht referenziert');
});

test('Im Simulator lässt sich die Inbetriebnahme üben', async ({ page }) => {
  await makeReady(page);
  await tellWhatIsIn(page, 'nichts');
  await openView(page, 'Konfiguration');
  const toolbar = page.getByRole('toolbar');
  await toolbar.getByRole('button', { name: 'Inbetriebnahme' }).click();
  await page.getByLabel('Wer prüft?').fill('AB');
  const order = page.locator('.task__order');
  const begin = page.getByRole('button', { name: /^(Seite beginnen|Weiter prüfen)$/ });
  const next = page.getByRole('button', { name: /^Weiter mit „/ });
  const step = async (axis: string) => {
    const mode = button(page, 'Einrichtbetrieb');
    if ((await mode.getAttribute('aria-pressed')) !== 'true') await mode.click();
    await expect(mode).toHaveAttribute('aria-pressed', 'true');
    // Z ist oben am Ende ihres Wegs, X und Y sind nach der Referenzfahrt am Anfang. Vorgewählt ist
    // 1 mm: Ein Zehntel sieht an der Maschine niemand.
    await pressStep(page, `${axis} ${axis === 'Z' ? 'minus' : 'plus'}, 1 mm`);
  };

  for (const axis of ['X', 'Y', 'Z']) {
    await begin.click();
    await expect(order).toHaveText(`${axis} einen Schritt fahren`);
    await step(axis);
    await expect(order).toHaveText(`Wohin ist ${axis} gerade gefahren?`);
    await button(page, 'Wie der Pfeil').click();
    await expect(order).toHaveCount(0);
  }
  await next.click();
  for (const axis of ['X', 'Y', 'Z']) {
    await step(axis);
    await step(axis);
    await begin.click();
    for (let count = 0; count < 5; count += 1) await step(axis);
    await expect(order).toHaveText('Was zeigt die Messuhr?');
    await page.getByLabel('Gemessen (mm)').fill('5');
    await button(page, 'Übernehmen').click();
    await expect(order).toHaveCount(0);
  }
  await next.click();
  await begin.click();
  // Zuerst Z, damit das Werkzeug oben ist, und jede ist gleich nach der vorigen verlangt.
  for (const axis of ['Z', 'X', 'Y']) {
    const wanted = page.getByText(`Referenzfahrt von ${axis} starten`);
    await expect(wanted).toBeVisible();
    await toolbar.getByRole('button', { name: 'Referenzfahrt' }).click();
    await button(page, 'Referenzfahrt starten').click();
    await expect(wanted).toHaveCount(0, { timeout: wholeTravel });
  }
  await expect(order).toHaveCount(0);
  await next.click();
  for (const way of ['rechts', 'links']) {
    await begin.click();
    await expect(order).toHaveText(`Spindel ${way} herum: kurz laufen lassen`);
    const run = page.getByRole('button', { name: /^Laufen lassen/ });
    await page.getByLabel('Drehzahl (U/min)').fill('3000');
    await expect(run).toBeEnabled({ timeout: slow });
    await hold(page, run, () =>
      expect(state(page)).toContainText('Vorgang läuft', { timeout: 5000 }),
    );
    await expect(order).toHaveText('Wie herum ist sie gelaufen?', { timeout: slow });
    await button(page, 'Richtig herum').click();
    await expect(order).toHaveCount(0);
  }
  await expect(page.getByText('Alles ist nachgewiesen.')).toBeVisible();
});

test('SAFETY: Nach einem Teil, das weg ist, fragt der Service, bis es ihm jemand sagt', async ({
  page,
}) => {
  test.slow(); // Drei Durchläufe an zwei Teilen, und dazwischen fährt die Maschine quer über den Tisch.
  const milling = (wcs: string) => [
    `G21 G90 G17 ${wcs}`,
    'T5 M6',
    'G43 H5',
    'S1000 M3',
    'G0 Z5',
    'G0 X0 Y0',
    'G1 Z-3 F600',
    'G1 X20',
    'G53 G0 Z0',
    'M2',
  ];
  const finish = async () => {
    await confirmAndStart(page, 'Programm starten');
    await expect(page.locator('.program-bar')).toContainText('Fertig', { timeout: 60_000 });
    await expect(state(page)).toContainText('Bereit');
  };
  const openDialog = async () => {
    // Genau dort, wo das hohe Teil steht, kommt das nächste Programm herunter.
    await goTo(page, 110, 100, 0);
    await openView(page, 'Ausführen');
    await expect(button(page, 'Start')).toBeEnabled();
    await button(page, 'Start').click();
    await expectChecked(page);
  };
  await makeReady(page);
  await ensureTool(page);
  await tellWhatIsIn(page, 'T5');
  await goTo(page, 100, 100, -40);
  await zeroHere(page, 'G54');
  await upload(page, 'hohes-teil.ngc', milling('G54').join('\n'));
  await button(page, 'In Maschine laden').click();
  await expect(page.locator('.program-bar')).toContainText('hohes-teil.ngc');
  await openDialog();
  await finish();

  await goTo(page, 250, 100, -80);
  await zeroHere(page, 'G55');
  await upload(page, 'flaches-teil.ngc', milling('G55').join('\n'));
  await button(page, 'In Maschine laden').click();
  await expect(page.locator('.program-bar')).toContainText('flaches-teil.ngc');
  await openDialog();
  const dialog = page.getByRole('dialog');
  const parts = dialog.getByRole('group', { name: 'Steht hier noch ein früheres Teil?' });
  // Gefräst hat es dort von X 100 bis 120. Nachzusehen ist 5 cm weiter.
  await expect(parts).toContainText('Hier steht noch eines: Maschine X 50 bis 170, Y 50 bis 150');
  await expect(parts).toContainText('zuletzt „hohes-teil.ngc“ in G54');
  await hold(page, parts.getByRole('button', { name: /^Hier steht keines mehr/ }), () =>
    expect(parts).toHaveCount(0),
  );
  await expectChecked(page);
  await expect(dialog).not.toContainText('hohes-teil.ngc');
  await finish();

  // Auch beim nächsten Mal nicht, und das eigene Teil kennt er weiter.
  await openDialog();
  await expect(dialog).not.toContainText('hohes-teil.ngc');
  await expect(parts).toHaveCount(0);
  await finish();

  // Ein zweites Programm am selben Teil, mit einem eigenen Nullpunkt 30 mm tiefer. Das Teil steht noch
  // da. Deshalb ist es schon angekreuzt, und halten lässt sich nichts.
  await execute(page, `G10 L2 P3 X300 Y100 Z${-110 - (await lengthInIt(page))} R0`);
  await expect(page.getByLabel('MDI-Zeile')).toHaveValue('');
  await upload(page, 'zweite-seite.ngc', milling('G56').join('\n'));
  await button(page, 'In Maschine laden').click();
  await expect(page.locator('.program-bar')).toContainText('zweite-seite.ngc');
  await openDialog();
  const own = parts.getByRole('checkbox', { name: /zuletzt „flaches-teil\.ngc“ in G55/ });
  await expect(own).toBeChecked();
  await expect(parts).toContainText('Dort fräst auch dieses Programm.');
  await expect(
    parts.getByRole('button', { name: /^In den anderen steht keines mehr/ }),
  ).toBeDisabled();
  await button(page, 'Abbrechen').click();
});

test.describe('SAFETY: Fallen aus dem Prüfbericht: Nichts ersetzt, was niemand gesehen hat', () => {
  const beginning = 'G21 G90\nG0 X1\nM2\n';
  const foreign = 'G21 G90\nG0 X99\nM2\n';
  const work = 'G21 G90\nG0 X2 Y2\nG1 Z-1 F100\n(eine Stunde Arbeit)\nM2\n';

  test('im Editor, beim Hochladen und beim Löschen von Programmen', async ({ context, page }) => {
    // Jeder dieser Wege hatte eine Datei still ersetzt (B-40).
    await openMachine(page);
    await upload(page, 'falle-anderes.ngc', foreign);
    await upload(page, 'falle-teil.ngc', beginning);
    await button(page, 'In Maschine laden').click();
    await expect(page.locator('.program-bar')).toContainText('falle-teil.ngc');
    const other = await context.newPage();
    await openMachine(other);
    await openView(other, 'Programm');
    /** Was wirklich gespeichert ist, an einem zweiten Gerät gelesen. */
    const stored = async (name: string) => {
      const answer = answerTo(other, 'GET', name);
      await button(other, name).click();
      return (await answer).text();
    };

    const text = page.getByRole('textbox', { name: 'G-Code' });
    await button(page, 'Bearbeiten').click();
    await text.fill(work);
    await button(page, 'Prüfen').click();
    await expect(page.locator('.code .note').last()).toContainText(
      'Zum ersten Mal schneidet es in',
    );
    expect(await stored('falle-teil.ngc')).toBe(beginning);

    // Weder der Wechsel der Ansicht noch ein Neuladen nimmt etwas mit.
    await openView(page, 'Diagnose');
    await openView(page, 'Programm');
    await expect(text).toHaveValue(work);
    await page.reload();
    await openView(page, 'Programm');
    await expect(text).toHaveValue(work);

    await button(page, 'Speichern unter').click();
    await page.getByLabel('Dateiname').fill('falle-anderes.ngc');
    await page.getByRole('dialog').getByRole('button', { name: 'Speichern' }).click();
    await expect(page.getByRole('dialog')).toContainText('„falle-anderes.ngc“ gibt es schon.');
    await button(page, 'Abbrechen').click();
    expect(await stored('falle-anderes.ngc')).toBe(foreign);

    // Am zweiten Gerät ist jemand schneller.
    await button(other, 'falle-teil.ngc').click();
    await button(other, 'Bearbeiten').click();
    await other.getByRole('textbox', { name: 'G-Code' }).fill(foreign);
    await button(other, 'Speichern').click();
    await expect(button(other, 'Bearbeiten')).toBeVisible();
    await button(page, 'Speichern').click();
    await expect(page.getByRole('dialog')).toContainText('wurde geändert, seit das Bearbeiten');
    await button(page, 'Abbrechen').click();
    await expect(text).toHaveValue(work);
    expect(await stored('falle-teil.ngc')).toBe(foreign);
    await button(page, 'Verwerfen').click();
    await button(page, 'Änderungen verwerfen').click();

    await chooseFile(page, 'falle-teil.ngc', work);
    await expect(page.getByRole('dialog')).toContainText('„falle-teil.ngc“ gibt es schon.');
    await button(page, 'Abbrechen').click();
    expect(await stored('falle-teil.ngc')).toBe(foreign);

    // Auf diesem Bildschirm steht noch der alte Text.
    await button(page, 'falle-anderes.ngc').click();
    await expect(page.locator('.code-listing')).toContainText('X99');
    await button(other, 'falle-anderes.ngc').click();
    await button(other, 'Bearbeiten').click();
    await other.getByRole('textbox', { name: 'G-Code' }).fill(work);
    await button(other, 'Speichern').click();
    await expect(button(other, 'Bearbeiten')).toBeVisible();
    await button(page, 'Löschen').click();
    await button(page, 'Programm löschen').click();
    await expect(page.getByRole('dialog')).toContainText('wurde geändert, seit es auf diesem');
    await button(page, 'Abbrechen').click();
    await expect(page.locator('.code-listing')).toContainText('eine Stunde Arbeit');
    expect(await stored('falle-anderes.ngc')).toBe(work);

    // Hat es jemand gesehen und will es, geht es.
    await button(page, 'Löschen').click();
    await button(page, 'Programm löschen').click();
    await expect(button(page, 'falle-anderes.ngc')).toHaveCount(0);
  });

  test('im Expertenmodus für Profile', async ({ context, page }) => {
    // Aus einem Profil für eine Karte wurde eines für den Simulator, samt „gültig“ (B-39).
    await openMachine(page);
    await openView(page, 'Konfiguration');
    await button(page, 'Entwurf aus Profil erstellen').first().click();
    await button(page, 'Expertenmodus').click();
    const own = `# von Hand geschrieben
[machine]
name   =   "UHPC-Fräse"   # drei Leerzeichen, mit Absicht

[ controller ]
type = 'mesa'
board = "7i95"
ip = "192.168.111.122"
`;
    const text = page.getByRole('textbox', { name: 'Expertenmodus' });
    await page.getByLabel('Profilname').fill('falle');
    await text.fill(own);
    await button(page, 'Entwurf speichern').click();
    const other = await context.newPage();
    await openMachine(other);
    await openView(other, 'Konfiguration');
    const draft = other.locator('.profiles > div').filter({ hasText: 'falle' });
    const answer = answerTo(other, 'GET', '/profiles/falle');
    await draft.getByRole('button', { name: 'Entwurf fortsetzen' }).click();
    expect(await (await answer).text()).toBe(own);

    // Der am zweiten Gerät ist schneller, und der erste ersetzt ihn nicht.
    await button(other, 'Expertenmodus').click();
    const changed = own.replace('7i95', '7i96s');
    await other.getByRole('textbox', { name: 'Expertenmodus' }).fill(changed);
    const saved = answerTo(other, 'PUT', '/profiles/falle');
    await button(other, 'Entwurf speichern').click();
    expect((await saved).status()).toBe(200);
    await text.fill(own.replace('122', '123'));
    await button(page, 'Entwurf speichern').click();
    const refusal = page.getByRole('region', { name: 'Konfiguration' }).getByRole('alert');
    await expect(refusal).toContainText('an anderer Stelle geändert');

    await button(other, 'Profile').click();
    const again = answerTo(other, 'GET', '/profiles/falle');
    await draft.getByRole('button', { name: 'Entwurf fortsetzen' }).click();
    expect(await (await again).text()).toBe(changed);
    await button(other, 'Profile').click();
    await draft.getByRole('button', { name: 'Löschen' }).click();
    await button(other, 'Entwurf löschen').click();
    await expect(draft).toHaveCount(0);
  });
});

test('SAFETY: „Parken und ausschalten“ fährt nach oben, zur Seite, hinunter und geht erst dann aus', async ({
  page,
}) => {
  await makeReady(page);
  await tellWhatIsIn(page, 'nichts');
  await goTo(page, 50, 50, -60);
  await openView(page, 'Einrichten');
  await button(page, 'Maschine').click();
  await button(page, 'Parken und ausschalten').click();
  const key = page.getByRole('dialog').getByRole('button', { name: /^Parken und ausschalten/ });
  await expect(key).toBeEnabled();
  await hold(page, key, () => expect(page.getByRole('dialog')).toHaveCount(0, { timeout: 5000 }));

  const seen: number[][] = [];
  await expect
    .poll(
      async () => {
        seen.push(await Promise.all(['X', 'Y', 'Z'].map((axis) => read(page, axis))));
        return state(page).textContent();
      },
      { intervals: [50], timeout: wholeTravel },
    )
    .toContain('Maschine aus');
  expect(seen.at(-1)).toEqual([200, 290, -40]);
  const sideways = seen.filter(([x = 0, y = 0]) => x > 51 && y > 51 && (x < 199 || y < 289));
  expect(sideways.length).toBeGreaterThan(5);
  expect(Math.min(...sideways.map(([, , z = 0]) => z))).toBeCloseTo(0, 1);
});

test('SAFETY: „Maschine ausschalten“ schaltet aus, danach ist nichts mehr referenziert', async ({
  page,
}) => {
  await makeReady(page);
  await button(page, 'Maschine ausschalten').click();
  await expect(state(page)).toContainText('Maschine aus', { timeout: 1500 });
  await expect(page.locator('.position__homed[data-homed="false"]')).toHaveCount(3);
  await expect(page.getByRole('button', { name: /^X plus/ })).toBeDisabled();
});
