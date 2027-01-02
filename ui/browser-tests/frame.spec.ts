import { expect, test, type Locator, type Page } from '@playwright/test';

import type { OtherPart } from '../src/api/program-check';
import type { Activity, Axis, CommandAction, StatusFields } from '../src/api/protocol';
import { activities, wcsValues } from '../src/api/protocol';
import {
  acceptedResponse,
  baseStatus,
  preview,
  probeStatus,
  programCheck,
  rejectedResponse,
  toolChangeStatus,
  toolTable,
  withProgram,
  withResult,
} from '../tests/status-fixtures';
import { FakeService } from './fake-service';
import { expectNothingSticksOut, findInText, withItsFont } from './measure';
import { button, chooseFile, openView, stopButton, views } from './pages';
import { openProfile, openTask } from './profiles';

/** Maschine, kleiner und großer Bildschirm, Tablet und Telefon. */
const screens = {
  '1280 × 800': { width: 1280, height: 800, least: { width: 200, height: 88 } },
  '1024 × 600': { width: 1024, height: 600, least: { width: 200, height: 88 } },
  '1366 × 768': { width: 1366, height: 768, least: { width: 200, height: 88 } },
  '1920 × 1080': { width: 1920, height: 1080, least: { width: 200, height: 88 } },
  '768 × 1024': { width: 768, height: 1024, least: { width: 140, height: 80 } },
  '844 × 390': { width: 844, height: 390, least: { width: 140, height: 80 } },
  '390 × 844': { width: 390, height: 844, least: { width: 140, height: 80 } },
  '320 × 568': { width: 320, height: 568, least: { width: 140, height: 80 } },
} as const;
type Screen = (typeof screens)[keyof typeof screens];

const loaded = withProgram({ name: 'halterung.ngc' });

/** Ein Probelauf im Einzelsatz, der mit einem anderen Werkzeug rechnet, als steckt. */
const rehearsing = withProgram(
  {
    name: 'grundplatte-oben-mit-allen-bohrungen-v3-neu.ngc',
    state: 'active',
    mode: 'z_locked',
    line: 12345,
    total_lines: 54321,
    progress: 0.25,
    remaining_seconds: 5400,
    single_block: true,
  },
  {
    activity: 'program',
    position: {
      ...baseStatus.position,
      machine: { x: 123.5, y: 80, z: -119.875 },
      work: { x: 63.5, y: 20, z: -119.875 },
    },
    spindle: { ...baseStatus.spindle, rpm_set: 0 },
    tool: { ...baseStatus.tool, length_offset_active: true, length_offset_mm: 141.5 },
    z_lock: { machine_mm: -0.25, program_tool: 12 },
  },
);

const longName = 'grundplatte-oben-mit-allen-bohrungen-v3-neu.ngc';
/** Alle neun Nullpunktsysteme, und an einem davon hat jemand nur genullt. */
const formerParts: OtherPart[] = wcsValues.map((wcs, index) => ({
  number: index + 1,
  program: index === 1 ? null : longName,
  wcs,
  spots: Array.from({ length: index === 0 ? 2 : 1 }, (_spot, nth) => ({
    x_mm: 1234.5 - nth,
    y_mm: 1234.5,
  })),
  may_be_own: index === 1,
}));
const overSomething = {
  code: 'low_start',
  severity: 'confirm',
  line: 12,
  message: `Hier senkt es sich im Eilgang auf eine Stelle, an der „${longName}“ gefräst hat (G54).`,
};

const measures = { length_mm: 48.123, diameter_mm: 5.987, x_mm: 0.1, y_mm: 0 };
const zero = { x: -212.345, y: 123.456, z: -61.254, rotation_deg: 12.5 };
/** Alle neun benutzt, und jedes Programm heißt so lang, wie es Leute eben nennen. */
const manyOrigins: StatusFields['origins'] = {
  history_checksum: 'e'.repeat(64),
  systems: wcsValues.map((wcs) => ({ wcs, zero, program: `grundplatte-oben-${wcs}-v3-neu.ngc` })),
};
const longHistory = Array.from({ length: 50 }, (_, index) => ({
  id: 50 - index,
  at: '2026-12-29T14:20:00Z',
  cause: { kind: 'program', detail: 'grundplatte-oben-mit-allen-bohrungen-v3-neu.ngc' },
  place: wcsValues[index % wcsValues.length],
  before: { x: 0, y: 0, z: 0, rotation_deg: 0 },
  after: zero,
  can_be_taken_back: true,
}));

/** Alles, was sich über die Seite legen kann. */
const covers: Record<string, (page: Page) => Promise<FakeService>> = {
  Werkzeugwechsel: (page) => FakeService.open(page, toolChangeStatus),
  Meldungsliste: async (page) => {
    const service = await FakeService.open(page);
    await expect(page.getByText('Keine Meldungen')).toBeVisible();
    for (let count = 0; count < 60; count += 1) service.report('Eine lange Meldung. '.repeat(8));
    await page.getByRole('button', { name: /neue Meldungen/ }).click();
    return service;
  },
  Referenzfahrt: async (page) => {
    const service = await FakeService.open(page);
    await button(page, 'Referenzfahrt').click();
    return service;
  },
  'Referenzfahrt mit gedrücktem Taster': async (page) => {
    const toolsetter = { ...probeStatus.probing.toolsetter!, tripped: true };
    const probing = { ...probeStatus.probing, toolsetter, touching: 'probe' as const };
    const service = await FakeService.open(page, { ...probeStatus, probing });
    await button(page, 'Referenzfahrt').click();
    await page.getByRole('dialog').getByRole('button', { name: 'X', exact: true }).click();
    await expect(page.getByText('Den Taster berührt nichts')).toBeVisible();
    return service;
  },
  'Nullpunkt setzen': async (page) => {
    const service = await FakeService.open(page);
    await button(page, 'X auf 0 setzen').click();
    return service;
  },
  'Nullpunkt in einem von neun': async (page) => {
    const service = await FakeService.open(page, { ...baseStatus, origins: manyOrigins });
    await button(page, 'X auf 0 setzen').click();
    await expect(page.getByText('In welchem Koordinatensystem?')).toBeVisible();
    return service;
  },
  'Nullpunkte mit langem Verlauf': async (page) => {
    const service = await FakeService.open(page, { ...baseStatus, origins: manyOrigins });
    service.answers['wcs.history.get'] = ({ id }) => ({
      ...acceptedResponse(id),
      data: { changes: longHistory, problem: null },
    });
    await button(page, 'Nullpunkte').click();
    await expect(button(page, 'Zurücknehmen').first()).toBeVisible();
    return service;
  },
  'Maße in LinuxCNC': async (page) => {
    const service = await FakeService.open(page);
    const deviations = toolTable.tools.map(({ tool }) => ({ ...measures, tool }));
    service.useTable({ ...toolTable, deviations });
    await openView(page, 'Werkzeuge');
    await button(page, 'Vergleichen').click();
    return service;
  },
  'Was in der Spindel steckt': async (page) => {
    const tool = { ...baseStatus.tool, number: 0, confirmed: false, last_number: 2 };
    const service = await FakeService.open(page, { ...baseStatus, tool });
    await openView(page, 'Werkzeuge');
    await button(page, 'Was steckt?').click();
    return service;
  },
  Bezugshöhe: async (page) => {
    const service = await FakeService.open(page);
    await openView(page, 'Werkzeuge');
    await button(page, 'Bezugshöhe').click();
    return service;
  },
  'Startdialog mit vielen Befunden': async (page) => {
    const service = await FakeService.open(page, loaded);
    const findings = Array.from({ length: 30 }, (_, line) => ({
      code: 'outside_travel',
      severity: 'block',
      line,
      message: 'X fährt bis 412,5 mm, erlaubt sind 400 mm.',
    }));
    const answer = service.answers['program.check']!;
    service.answers['program.check'] = (command) => {
      const response = answer(command) as { data: object };
      return { ...response, data: { ...response.data, findings } };
    };
    await openView(page, 'Ausführen');
    await page.getByRole('button', { name: 'Start', exact: true }).click();
    await expect(page.getByText('Start gesperrt')).toBeVisible();
    return service;
  },
  'Startdialog mit früheren Teilen': async (page) => {
    const service = await FakeService.open(page, loaded);
    service.answers['program.check'] = ({ id, params: { mode } }) => ({
      ...acceptedResponse(id),
      data: { ...programCheck, mode, findings: [overSomething], other_parts: formerParts },
    });
    await openView(page, 'Ausführen');
    await page.getByRole('button', { name: 'Start', exact: true }).click();
    await expect(page.getByText('Stehen diese Teile noch auf dem Tisch?')).toBeAttached();
    return service;
  },
  Probelauf: async (page) => {
    const service = await FakeService.open(page, loaded);
    await openView(page, 'Ausführen');
    await button(page, 'Probelauf').click();
    await expect(page.getByText('X und Y fahren wirklich.')).toBeVisible();
    await expect(page.getByText('im Probelauf gesperrt')).toBeAttached();
    return service;
  },
  'Sicher anfahren': async (page) => {
    const service = await FakeService.open(page, loaded);
    service.answers['program.check'] = ({ id, params: { mode } }) => ({
      ...acceptedResponse(id),
      data: { ...programCheck, mode, first_cut: { x_mm: -112.345, y_mm: 212.345 } },
    });
    await openView(page, 'Ausführen');
    await page.getByRole('button', { name: 'Start', exact: true }).click();
    await button(page, 'Sicher anfahren').click();
    await expect(button(page, 'Anfahren und starten')).toBeVisible();
    return service;
  },
  'Hochladen, und das Programm gibt es schon': async (page) => {
    const service = await FakeService.open(page);
    service.programs[longName] = 'G21\n(eine Stunde Arbeit)\nM2';
    await openView(page, 'Programm');
    await chooseFile(page, longName, 'G21\nM2');
    await expect(page.getByText('Beim Überschreiben geht es verloren.')).toBeVisible();
    return service;
  },
  'Hochladen, und der Name geht hier nicht': async (page) => {
    const service = await FakeService.open(page);
    await openView(page, 'Programm');
    await chooseFile(page, 'Grundplatte oben, mit allen Bohrungen (v3, neu).ngc', 'G21\nM2');
    await expect(page.getByText('geht hier nicht')).toBeVisible();
    return service;
  },
  'Werkzeug anlegen': async (page) => {
    const service = await FakeService.open(page);
    await openView(page, 'Werkzeuge');
    await button(page, 'Werkzeug anlegen').click();
    return service;
  },
  'Rückfrage vor der Konfiguration': async (page) => {
    const service = await FakeService.open(page);
    await page.getByRole('navigation').getByRole('button', { name: 'Konfiguration' }).click();
    return service;
  },
  'gesperrte Funktion': async (page) => {
    const probing = { ...baseStatus.probing, probe: null };
    const service = await FakeService.open(page, { ...baseStatus, probing });
    await page.getByRole('button', { name: /^Antasten/ }).click();
    return service;
  },
  Antasten: async (page) => {
    const service = await FakeService.open(page, probeStatus);
    await button(page, 'Antasten').click();
    return service;
  },
  'Ecke antasten': async (page) => {
    const service = await covers.Antasten!(page);
    await button(page, 'Außenecke').click();
    await button(page, 'vorn links').click();
    return service;
  },
  'Antasten, während die Achsen fahren': async (page) => {
    const service = await covers['Ecke antasten']!(page);
    const probing = {
      ...probeStatus.probing,
      directions: { x: 'plus', y: 'plus' } as const,
      running: 'corner_outside' as const,
    };
    service.show({ activity: 'probing', probing });
    await expect(page.getByText('Die Achsen fahren.')).toBeVisible();
    return service;
  },
  'gestoppte Suche, und der Taster liegt noch an': async (page) => {
    const service = await covers['Antasten, während die Achsen fahren']!(page);
    const { probing } = withResult({ failure: 'Der Ablauf wurde angehalten.', spot: null });
    const probe = { ...probing.probe!, tripped: true };
    const touching = { jog_limit_mm_min: 120, probe, touching: 'probe' } as const;
    service.show({ activity: 'idle', probing: { ...probing, ...touching } });
    await expect(page.getByText('Der Taster berührt noch etwas.')).toBeVisible();
    return service;
  },
  'angetastete Ecke mit neun Nullpunkten': async (page) => {
    const service = await FakeService.open(page, { ...probeStatus, origins: manyOrigins });
    await button(page, 'Antasten').click();
    const spot = { x: 98.016, y: 78.016 };
    service.show({ probing: withResult({ kind: 'corner_outside', spot }).probing });
    await expect(page.getByText('In welchem Koordinatensystem?')).toBeVisible();
    return service;
  },
  'angetastete Ecke, die nicht mehr gilt': async (page) => {
    const service = await covers['angetastete Ecke mit neun Nullpunkten']!(page);
    service.show({ probing: probeStatus.probing });
    await expect(page.getByText('Dieses Ergebnis gilt nicht mehr.')).toBeVisible();
    return service;
  },
  'Länge eines breiten Werkzeugs': async (page) => {
    const service = await FakeService.open(page);
    const wide = { ...toolTable.tools[0]!, diameter_mm: 50 };
    service.useTable({ ...toolTable, tools: [wide] });
    await openView(page, 'Werkzeuge');
    await button(page, 'Werkzeug messen').click();
    await button(page, 'Werkzeuglänge').click();
    await expect(page.getByText('T1 ist breiter als die Tastfläche.')).toBeVisible();
    await page.getByRole('button', { name: /^außen an den Schneiden/ }).click();
    await expect(page.getByLabel('Eine Schneide zeigt dorthin')).toBeAttached();
    return service;
  },
  'Einrichtbetrieb einschalten': async (page) => {
    const homed = { x: false, y: false, z: false };
    const service = await FakeService.open(page, { ...baseStatus, homed });
    await button(page, 'Einrichtbetrieb').click();
    return service;
  },
  'Parken und ausschalten': async (page) => {
    const service = await FakeService.open(page);
    await button(page, 'Parken und ausschalten').click();
    await expect(page.getByText('Erst dort geht die Maschine aus.')).toBeAttached();
    return service;
  },
  'Nachweis übergehen': async (page) => {
    const service = await openTask(page, { page: 'switches', proof: 'fault.x' });
    await button(page, 'Übergehen …').click();
    return service;
  },
  'Schritte je Millimeter': async (page) => {
    const service = await openProfile(page);
    await page.getByRole('navigation', { name: 'Angaben' }).getByText('Antriebe').click();
    await button(page, 'Berechnen, X').click();
    return service;
  },
  'keine Verbindung': async (page) => {
    const service = await FakeService.open(page);
    await expect(page.getByText('Bereit')).toBeVisible();
    await service.disconnect();
    await expect(page.getByRole('alertdialog')).toBeVisible();
    return service;
  },
};

const busy =
  'Gerade fährt eine Achse. Bitte warten, bis alles steht, und es dann noch einmal versuchen.';

/** Der Service lehnt es ab. */
function refuse(service: FakeService, action: CommandAction): void {
  service.answers[action] = ({ id }) => rejectedResponse(id, 'busy', busy);
}

/** Ein anderes Fenster fährt eine Achse weg. */
function driveAway(service: FakeService, axis: Axis): void {
  const { machine } = baseStatus.position;
  service.show({
    position: { ...baseStatus.position, machine: { ...machine, [axis]: machine[axis] + 1 } },
  });
}

async function editFirstTool(page: Page): Promise<FakeService> {
  const service = await FakeService.open(page);
  await openView(page, 'Werkzeuge');
  await button(page, 'T1').click();
  await button(page, 'Bearbeiten').click();
  return service;
}

/** Alles, was in einem offenen Dialog dazukommt und jemand lesen muss, bevor er weiterdrückt. */
const additions: Record<string, (page: Page) => Promise<string>> = {
  'Nullpunkt setzen, und die Achse fährt weg': async (page) => {
    const systems = manyOrigins.systems.slice(0, 3);
    const origins = { ...manyOrigins, systems };
    const service = await FakeService.open(page, { ...baseStatus, origins });
    await button(page, 'X auf 0 setzen').click();
    driveAway(service, 'x');
    return 'Achse X ist inzwischen verfahren';
  },
  'Zurücknehmen einer alten Änderung, abgelehnt': async (page) => {
    const service = await covers['Nullpunkte mit langem Verlauf']!(page);
    refuse(service, 'wcs.take_back');
    await button(page, 'Zurücknehmen').last().click();
    await page
      .getByRole('dialog', { name: 'Zurücknehmen' })
      .getByRole('button', { name: 'Zurücknehmen' })
      .click();
    return busy;
  },
  'Länge aus Z-Position, und Z fährt weg': async (page) => {
    driveAway(await editFirstTool(page), 'z');
    return 'Z ist inzwischen verfahren';
  },
  'Länge aus Z-Position, abgelehnt': async (page) => {
    refuse(await editFirstTool(page), 'tool.length_from_position');
    await button(page, 'Länge aus Z-Position').click();
    return busy;
  },
  'Werkzeug speichern, abgelehnt': async (page) => {
    refuse(await editFirstTool(page), 'tool.table.update');
    await button(page, 'Werkzeug speichern').click();
    return busy;
  },
  'Maße übernehmen, abgelehnt': async (page) => {
    const service = await FakeService.open(page);
    const tools = [1, 2, 3, 4, 5].map((tool) => ({ ...toolTable.tools[0]!, tool, pocket: tool }));
    const deviations = tools.map(({ tool }) => ({ ...measures, tool }));
    service.useTable({ ...toolTable, tools, deviations });
    refuse(service, 'tool.table.update');
    await openView(page, 'Werkzeuge');
    await button(page, 'Vergleichen').click();
    await button(page, 'Maße von LinuxCNC').click();
    return busy;
  },
  'Was steckt, abgelehnt': async (page) => {
    const tool = { ...baseStatus.tool, number: 0, confirmed: false, last_number: 2 };
    const service = await FakeService.open(page, { ...baseStatus, tool });
    refuse(service, 'tool.set_in_spindle');
    await openView(page, 'Werkzeuge');
    await button(page, 'Was steckt?').click();
    await page.getByRole('dialog').getByRole('button', { name: 'T2' }).click();
    await button(page, 'So ist es').click();
    return busy;
  },
  'Bezugshöhe, und Z fährt weg': async (page) => {
    driveAway(await covers.Bezugshöhe!(page), 'z');
    return 'Z ist inzwischen verfahren';
  },
  'Bezugshöhe, abgelehnt': async (page) => {
    refuse(await covers.Bezugshöhe!(page), 'tool.length_reference.set');
    await button(page, 'Höhe merken').click();
    return busy;
  },
  'Antasten, abgelehnt': async (page) => {
    refuse(await covers['Ecke antasten']!(page), 'probe.corner_outside');
    await button(page, 'Antasten starten').click();
    return busy;
  },
  'Antasten, und die Achsen fahren weg': async (page) => {
    driveAway(await covers['Ecke antasten']!(page), 'y');
    return 'Die Achsen sind inzwischen verfahren.';
  },
  'Angetastete Ecke übernehmen, abgelehnt': async (page) => {
    refuse(await covers['angetastete Ecke mit neun Nullpunkten']!(page), 'probe.apply');
    await page.getByRole('dialog').getByRole('button', { name: /^G57/ }).click();
    await button(page, 'Nullpunkt setzen').click();
    return busy;
  },
};

/** Dazu der kleine Bildschirm, wenn jemand darauf tippt und die Bildschirmtastatur offen ist. */
const readingScreens = { ...screens, '1024 × 330': { width: 1024, height: 330 } };
for (const [name, { height, width }] of Object.entries(readingScreens)) {
  test.describe(`SAFETY: Was in einem Dialog dazukommt, ist auf ${name} ganz zu lesen`, () => {
    test.use({ viewport: { width, height } });

    for (const [addition, provoke] of Object.entries(additions)) {
      test(addition, async ({ page }) => {
        const says = await provoke(page);
        const note = page.locator('.dialog .note', { hasText: says });
        await expect(note).toBeVisible();
        await expect.poll(() => hiddenPartsOf(note)).toEqual([]);
      });
    }
  });
}

/** Ein kurzer Text ist da, nichts verdeckt ihn, und er ist nicht abgeschnitten. */
async function expectToRead(told: Locator): Promise<void> {
  await expect(told).toBeVisible();
  await withItsFont(told.page());
  await told.scrollIntoViewIfNeeded();
  const text = await told.innerText();
  expect(await hiddenPartsOf(told), text).toEqual([]);
  const isCut = await told.evaluate((box) => box.scrollWidth > box.clientWidth + 1);
  expect(isCut, text).toBe(false);
}

/** Welche Stellen eines Hinweises gerade etwas verdeckt oder außerhalb des Bildes liegen. */
function hiddenPartsOf(note: Locator): Promise<string[]> {
  return note.evaluate((element) => {
    const { height, left, top, width } = element.getBoundingClientRect();
    return [0.02, 0.5, 0.98].flatMap((x) =>
      [0.05, 0.5, 0.95].flatMap((y) => {
        const hit = document.elementFromPoint(left + width * x, top + height * y);
        return element.contains(hit) ? [] : [`${x}/${y}: ${hit?.className ?? 'außerhalb'}`];
      }),
    );
  });
}

for (const [name, size] of Object.entries(screens)) {
  test.describe(name, () => {
    test.use({ viewport: { width: size.width, height: size.height } });

    test('Stopp ist in jeder Ansicht ganz zu sehen und zu treffen', async ({ page }) => {
      const service = await FakeService.open(page, loaded);
      for (const view of views) {
        await test.step(view, async () => {
          await openView(page, view);
          await expectStopWorks(page, service, size);
          await expectNothingSticksOut(page);
          // Danach nimmt die Seite kurz nur Stopp an.
          await expect(page.locator('body[data-guarded]')).toHaveCount(0);
        });
      }
    });

    test('Mit dem Taster in der Spindel passt auch „Einrichten“', async ({ page }) => {
      await FakeService.open(page, probeStatus);
      await expect(page.getByText('Mit dem Taster höchstens')).toBeVisible();
      await expectNothingSticksOut(page);
    });

    test('SAFETY: Was im Einrichtbetrieb gilt, ist ganz zu lesen', async ({ page }) => {
      const moved_mm = { x: -1234.56, y: -1234.56, z: -123.45 };
      await FakeService.open(page, {
        ...baseStatus,
        activity: 'setup',
        homed: { x: false, y: false, z: false },
        setup: { moving: null, moved_mm },
      });
      await expect(page.locator('.state-field')).toContainText('Einrichtbetrieb');
      for (const told of ['Nur Endschalter halten an', 'Höchstens 2 mm/s.', '-123.450']) {
        await expectToRead(page.getByText(told).first());
      }
      await expectNothingSticksOut(page);
    });

    test('SAFETY: Was an Istwert und Tasten nicht stimmt, ist ganz zu lesen', async ({ page }) => {
      const z_doubt = { tool: 1, zeroed_length_mm: 150.125, length_mm: 141.5 };
      const tool = { ...baseStatus.tool, length_offset_active: true, length_offset_mm: 141.5 };
      const probe = { ...baseStatus.probing.probe!, proven: false };
      const limited = { ...baseStatus.probing, jog_limit_mm_min: 120, probe };
      const service = await FakeService.open(page, {
        ...baseStatus,
        position: { ...baseStatus.position, z_doubt },
        probing: limited,
        tool,
      });
      for (const text of [
        'Simulator',
        'Z passt nicht zu T1',
        'beim Nullen 150.125',
        'Bis feststeht, was steckt, höchstens 120 mm/min',
      ]) {
        await expectToRead(page.getByText(text).first());
      }
      for (const [touching, says] of [
        ['probe', 'Taster berührt etwas: wegfahren'],
        ['toolsetter', 'Messtaster gedrückt: wegfahren'],
      ] as const) {
        service.show({ probing: { ...limited, touching } });
        await expectToRead(page.getByText(says).first());
      }
      await expectNothingSticksOut(page);
    });

    test('SAFETY: Was im Probelauf gilt, ist ganz zu lesen', async ({ page }) => {
      const service = await FakeService.open(page, rehearsing);
      await openView(page, 'Ausführen');
      const bar = page.locator('.program-bar');
      for (const told of [
        page.locator('.state-field strong'),
        bar.getByText('Probelauf', { exact: true }),
        bar.getByText('Einzelsatz', { exact: true }),
        page.getByText('Z nur gerechnet'),
        page.getByText('gesperrt bei Maschine -0.250'),
        page.getByText('Programm: T12, Länge 141.500'),
      ]) {
        await expectToRead(told);
      }
      // Darüber reicht, unsichtbar, die Fläche des Reglers.
      await expect(
        page.locator('.technology').getByText('gesperrt', { exact: true }),
      ).toBeVisible();
      // Was Z wirklich tut, steht unter der Zahl und nicht darauf.
      const calculated = (await page.getByLabel('Istwert Z').boundingBox())!;
      const held = (await page.getByText('gesperrt bei Maschine').boundingBox())!;
      expect(held.y).toBeGreaterThanOrEqual(calculated.y + calculated.height - 0.5);
      // Vom Namen des Programms bleibt etwas übrig, und daneben ragt nichts hinaus.
      const name = (await bar.locator('.program-bar__name').boundingBox())!;
      expect(name.width).toBeGreaterThan(60);
      expect(await bar.evaluate((box) => box.scrollWidth <= box.clientWidth + 1)).toBe(true);
      await expectNothingSticksOut(page);

      // Danach steht überall, wie es ausging. Auf dem Telefon blieb nur „12 / 12“ (B-384).
      const over = { ...rehearsing.program, progress: 1, remaining_seconds: null };
      for (const [state, told] of [
        ['finished', 'Nur geprobt'],
        ['aborted', 'Abgebrochen'],
      ] as const) {
        service.show({ activity: 'idle', z_lock: null, program: { ...over, state } });
        await expectToRead(bar.getByText(told, { exact: true }));
        expect((await bar.locator('.program-bar__name').boundingBox())!.width).toBeGreaterThan(40);
        expect(await bar.evaluate((box) => box.scrollWidth <= box.clientWidth + 1)).toBe(true);
      }
    });

    test('SAFETY: Vor „Sicher anfahren“ steht ganz da, was frei sein muss', async ({ page }) => {
      // Auf einem quer gehaltenen Telefon lag der Satz halb unter dem gelben Streifen (B-387).
      await covers['Sicher anfahren']!(page);
      const told = page.locator('.approach p');
      await expect(told).toContainText(/^Nach oben muss das Werkzeug jetzt frei sein\./);
      const covering = await told.evaluate((element) => {
        const range = document.createRange();
        range.setStart(element.firstChild!, 0);
        range.setEnd(element.firstChild!, 'Nach oben muss das Werkzeug jetzt frei sein.'.length);
        return [...range.getClientRects()].flatMap(({ bottom, left, right, top }) =>
          [
            [left + 1, top + 2],
            [right - 1, bottom - 2],
          ].flatMap(([x = 0, y = 0]) => {
            const hit = document.elementFromPoint(x, y);
            return element.contains(hit) ? [] : [hit?.className ?? 'außerhalb'];
          }),
        );
      });
      expect(covering).toEqual([]);
    });

    test('SAFETY: Welche Teile noch dastehen könnten, ist Zeile für Zeile zu lesen', async ({
      page,
    }) => {
      const service = await covers['Startdialog mit früheren Teilen']!(page);
      const group = page.getByRole('group', { name: 'Stehen diese Teile noch auf dem Tisch?' });
      const parts = await group.getByRole('checkbox').all();
      expect(parts).toHaveLength(formerParts.length);
      for (const [index, part] of parts.entries()) {
        const line = group.locator('label').nth(index);
        await expectToRead(line);
        await expect(line).toContainText(`G5${index < 6 ? 4 + index : `9.${index - 5}`}`);
        await expect(part).toBeChecked({ checked: index === 1 });
        expect((await line.boundingBox())!.height).toBeGreaterThanOrEqual(47.5);
      }
      const gone = group.getByRole('button');
      await expectToRead(gone);
      // Ein Druck genügt nicht, auch keiner mit der Tastatur.
      await expect(gone).toBeEnabled();
      await gone.click();
      await gone.press('Enter');
      expect(service.takeSent().map(({ action }) => action)).not.toContain('program.forget_parts');
    });

    test('Im Editor ist nach dem Prüfen der Hinweis zu lesen und der Text zu sehen', async ({
      page,
    }) => {
      const service = await FakeService.open(page);
      service.programs['teil.ngc'] = `${'(Kopf)\n'.repeat(299)}G1 Z-1 F100\nM2`;
      const first_cut = { line: 300, wcs: 'g59.3', x_mm: -1234.567, y_mm: -1234.567 };
      service.draftPreview = { ...preview, paths: [], first_cut };
      await openView(page, 'Programm');
      await button(page, 'teil.ngc').click();
      await button(page, 'Bearbeiten').click();
      await button(page, 'Prüfen').click();
      const note = page.locator('.code .note');
      await expect(note).toContainText('in Zeile 300, bei X -1234,567 und Y -1234,567 mm (G59.3).');
      await expectToRead(note.locator('p'));
      await expectNothingSticksOut(page);
      await button(page, 'Zeile 300 zeigen').click();
      const text = page.getByRole('textbox', { name: 'G-Code' });
      const marked = page.locator('.editor__numbers [data-marked]');
      await expect(marked).toHaveText('300');
      // Die Nummer steht im Bild, und daneben genau ihre Zeile.
      await text.scrollIntoViewIfNeeded();
      const field = (await text.boundingBox())!;
      const number = (await marked.boundingBox())!;
      expect(field.height).toBeGreaterThan(100);
      expect(number.y).toBeGreaterThanOrEqual(field.y);
      expect(number.y + number.height).toBeLessThanOrEqual(field.y + field.height);
      expect(await lineAt(text, number.y + number.height / 2)).toBe(300);
      await findInText(page, text, 'Z-1', 300);
    });

    test('Stopp ist in jedem Zustand ganz zu sehen und zu treffen', async ({ page }) => {
      const service = await FakeService.open(page, loaded);
      for (const activity of activities.filter((each) => each !== 'tool_change')) {
        await test.step(activity, async () => {
          service.show(stateOf(activity));
          await expect(page.locator('.state-field')).toContainText(titles[activity]);
          await expectStopWorks(page, service, size);
        });
      }
    });

    test('Ein langer Grund für den Stillstand schiebt keine Taste über eine Überschrift', async ({
      page,
    }) => {
      const service = await FakeService.open(page, loaded);
      const cause = 'Die Profildatei ist geändert, jemand muss entscheiden. '.repeat(8);
      const failure = { cause, during: 'start' as const, output: [] };
      const { activity, link } = stateOf('failed');
      service.show({ activity, link: { ...link, linuxcnc_failure: failure } });
      await expect(page.getByText(cause.trim()).last()).toBeVisible();
      const title = page.locator('.jog > .pane__title');
      await title.scrollIntoViewIfNeeded();
      const covering = await title.evaluate((element) => {
        const { height, left, top, width } = element.getBoundingClientRect();
        return [0.1, 0.3, 0.5, 0.7, 0.9].flatMap((x) => {
          const hit = document.elementFromPoint(left + width * x, top + height / 2);
          return element.contains(hit) ? [] : [hit?.textContent];
        });
      });
      expect(covering).toEqual([]);
    });

    test('SAFETY: Was die Maschine tut, ist immer ganz zu lesen', async ({ page }) => {
      const service = await FakeService.open(page);
      const field = page.locator('.state-field');
      for (const [activity, spindle, sentence, z_lock = null] of sentences) {
        service.show({ activity, spindle: { ...baseStatus.spindle, ...spindle }, z_lock });
        await expect(field).toContainText(sentence);
        const isCut = await field.evaluate((box) =>
          [...box.querySelectorAll('strong, div > span')].some(
            // Die Buchstaben selbst ragen bis zu 2 px aus ihrer engen Zeile.
            (text) =>
              text.scrollWidth > text.clientWidth + 1 || text.scrollHeight > text.clientHeight + 3,
          ),
        );
        expect(isCut, sentence).toBe(false);
      }
    });

    for (const [cover, open] of Object.entries(covers)) {
      test(`Stopp ist neben „${cover}“ ganz zu sehen und zu treffen`, async ({ page }) => {
        const service = await open(page);
        if (cover === 'keine Verbindung') {
          await expectUncovered(stopButton(page), size);
          await stopButton(page).click();
          await expect(page.getByText('Stopp nicht zugestellt')).toBeVisible();
          await expectUncovered(stopButton(page), size);
        } else {
          await expect(page.getByRole('dialog')).toBeVisible();
          // Solange er fährt, gibt es darin nichts zu drücken.
          await expectDialogFits(page, size, !cover.includes('während die Achsen fahren'));
          await expectNothingSticksOut(page);
          await expectStopWorks(page, service, size);
        }
      });
    }
  });
}

/** Welche Zeile des Textes auf dieser Höhe steht. */
function lineAt(area: Locator, y: number): Promise<number> {
  return area.evaluate((element: HTMLTextAreaElement, height) => {
    const { borderTopWidth, lineHeight, paddingTop } = getComputedStyle(element);
    const begins = element.getBoundingClientRect().top + parseFloat(borderTopWidth);
    const into = height - begins - parseFloat(paddingTop) + element.scrollTop;
    return Math.floor(into / parseFloat(lineHeight)) + 1;
  }, y);
}

/** Die längsten Sätze des Zustandsfelds. */
const sentences: readonly [
  Activity,
  Partial<StatusFields['spindle']>,
  string,
  StatusFields['z_lock']?,
][] = [
  ['idle', { at_rest: null }, 'Achsen stehen, Spindel aus oder im Auslauf'],
  ['jogging', { at_rest: null }, 'Achse fährt, Spindel aus oder im Auslauf'],
  ['moving', { direction: 'cw', at_rest: true }, 'Fahrt möglich, Spindel ein, aber steht'],
  ['moving', { at_rest: null }, 'Fahrt möglich, Spindel aus oder im Auslauf'],
  ['homing', { at_rest: false }, 'Achsen fahren, Spindel läuft noch aus'],
  [
    'program',
    { at_rest: null },
    'X und Y fahren, Spindel aus oder im Auslauf',
    { machine_mm: 0, program_tool: 1 },
  ],
  [
    'program_paused',
    { at_rest: null },
    'Z gesperrt, Spindel aus oder im Auslauf',
    { machine_mm: 0, program_tool: 1 },
  ],
  [
    'moving',
    { at_rest: null },
    'Z wird entsperrt, Spindel aus oder im Auslauf',
    { machine_mm: 0, program_tool: 1 },
  ],
  ['off', { at_rest: false }, 'Vorsicht, die Spindel dreht noch'],
  ['off', {}, 'Unter „Einrichten“ einschalten'],
];

const titles: Record<Activity, string> = {
  starting: 'Steuerung startet',
  failed: 'Störung',
  estop: 'Not-Aus',
  off: 'Maschine aus',
  tool_change: 'Werkzeugwechsel',
  homing: 'Referenzfahrt',
  probing: 'Antasten',
  jogging: 'Joggen',
  setup: 'Einrichtbetrieb',
  program_paused: 'Pause',
  program: 'Programm läuft',
  moving: 'Vorgang läuft',
  idle: 'Bereit',
};

function stateOf(activity: Activity) {
  const { link } = baseStatus;
  if (activity === 'starting')
    return { activity, link: { ...link, linuxcnc: 'starting' as const } };
  if (activity === 'failed') {
    const linuxcnc_failure = {
      cause: 'LinuxCNC hat sich beendet.',
      during: 'operation' as const,
      output: Array.from({ length: 40 }, (_, line) => `Zeile ${line} `.repeat(20)),
    };
    return { activity, link: { ...link, linuxcnc: 'failed' as const, linuxcnc_failure } };
  }
  if (activity === 'program')
    return { activity, link, program: { ...loaded.program, state: 'active' as const } };
  return { activity, link };
}

/** Der Knopf ist groß genug, liegt ganz im Bild, und nichts verdeckt auch nur eine Ecke. */
async function expectUncovered(target: Locator, { height, least, width }: Screen): Promise<void> {
  const box = (await target.boundingBox())!;
  expect(box.width).toBeGreaterThanOrEqual(least.width);
  expect(box.height).toBeGreaterThanOrEqual(least.height);
  expect(box.x).toBeGreaterThanOrEqual(0);
  expect(box.y).toBeGreaterThanOrEqual(0);
  expect(box.x + box.width).toBeLessThanOrEqual(width);
  expect(box.y + box.height).toBeLessThanOrEqual(height);
  const covering = await target.evaluate((element) => {
    const { height, left, top, width } = element.getBoundingClientRect();
    const steps = [0.01, 0.25, 0.5, 0.75, 0.99];
    return steps.flatMap((x) =>
      steps.flatMap((y) => {
        const hit = document.elementFromPoint(left + width * x, top + height * y);
        return element.contains(hit) ? [] : [`${x}/${y}: ${hit?.outerHTML.slice(0, 80)}`];
      }),
    );
  });
  expect(covering).toEqual([]);
}

/** Ein Druck auf die Mitte und auf jede Ecke hält genau einmal an. */
async function expectStopWorks(page: Page, service: FakeService, screen: Screen): Promise<void> {
  const target = stopButton(page);
  await expectUncovered(target, screen);
  const box = (await target.boundingBox())!;
  service.takeSent();
  const inside = 4;
  for (const [x, y] of [
    [box.width / 2, box.height / 2],
    [inside, inside],
    [box.width - inside, inside],
    [inside, box.height - inside],
    [box.width - inside, box.height - inside],
  ] as const) {
    await page.mouse.click(box.x + x, box.y + y);
    await expect
      .poll(() => service.takeSent().map(({ action }) => action))
      .toEqual(['program.stop']);
  }
}

/** Der Dialog liegt ganz unter der Kopfzeile. Seine Knöpfe sind auch zu sehen, wenn er rollt. */
async function expectDialogFits(
  page: Page,
  { height, width }: Screen,
  hasKeys = true,
): Promise<void> {
  const header = (await page.locator('.frame__header').boundingBox())!;
  const dialog = page.locator('.dialog');
  const box = (await dialog.boundingBox())!;
  expect(box.y).toBeGreaterThanOrEqual(header.y + header.height);
  expect(box.y + box.height).toBeLessThanOrEqual(height);
  expect(box.x + box.width).toBeLessThanOrEqual(width);
  // Wo der Platz reicht, bleiben auch die Istwerte frei.
  if (width > 900) {
    const positions = (await page.locator('.positions').boundingBox())!;
    expect(box.x).toBeGreaterThanOrEqual(positions.x + positions.width);
  }
  const keys = dialog.locator('.dialog__actions button, .tool-change__confirm button');
  if (hasKeys) expect(await keys.count()).toBeGreaterThan(0);
  else await expect(dialog.getByRole('button')).toHaveCount(0);
  for (const key of await keys.all()) {
    const place = (await key.boundingBox())!;
    expect(place.y + place.height, await key.innerText()).toBeLessThanOrEqual(box.y + box.height);
  }
}

for (const [name, { height, width }] of Object.entries(screens)) {
  test(`SAFETY: Dass die Achsen gleich fahren, steht auf ${name} immer über der Taste`, async ({
    page,
  }) => {
    // Unter dem Rand hätte es niemand gelesen, und die Taste ginge trotzdem.
    await page.setViewportSize({ width, height });
    await covers['Ecke antasten']!(page);
    await expect(button(page, 'Antasten starten')).toBeEnabled();
    const warning = page.locator('.dialog .note', {
      hasText: 'Die Achsen fahren gleich von selbst.',
    });
    await expect.poll(() => hiddenPartsOf(warning)).toEqual([]);
    // Auf dem Bedienfeld gilt das auch für den Abstand. Dort stand sonst ungesehen eine 10.
    if (height < 600 || width < 700) return;
    const distance = page.getByLabel(/hinter der vorderen Kante/);
    await expect.poll(() => hiddenPartsOf(distance)).toEqual([]);
  });
}

for (const name of ['1280 × 800', '1024 × 600', '390 × 844'] as const) {
  test(`SAFETY: Ein Doppelklick wählt auf ${name} nicht mit, wohin der Taster fährt`, async ({
    page,
  }) => {
    // Unter dem zweiten Druck liegt schon die nächste Taste. So war „links“ gewählt (B-372).
    await page.setViewportSize(screens[name]);
    for (const kind of ['Kante', 'Außenecke', 'Innenecke']) {
      const service = await covers.Antasten!(page);
      const key = button(page, kind);
      await expect(key).toBeEnabled();
      await key.dblclick({ delay: 40 });
      await expect(page.getByRole('dialog')).toContainText('Bitte wählen');
      await page.waitForTimeout(900);
      const dialog = page.getByRole('dialog');
      await expect(dialog.getByRole('button', { pressed: true })).toHaveCount(0);
      await expect(button(page, 'Antasten starten')).toBeDisabled();
      expect(service.sent.filter(({ action }) => action.startsWith('probe.'))).toEqual([]);
    }
  });

  test(`SAFETY: Verfällt ein Ergebnis unter dem Finger, fährt auf ${name} nichts`, async ({
    page,
  }) => {
    // Dort lag gleich danach „Antasten starten“ (B-370).
    await page.setViewportSize(screens[name]);
    const service = await FakeService.open(page, probeStatus);
    await button(page, 'Antasten').click();
    const { probing } = withResult({ kind: 'bore', spot: { x: 190, y: 130 }, diameter_mm: 30 });
    service.show({ probing });
    const apply = button(page, 'Nullpunkt setzen');
    await expect(apply).toBeEnabled({ timeout: 5000 });
    const { height, width, x, y } = (await apply.boundingBox())!;
    service.show({ probing: probeStatus.probing });
    await expect(page.getByText('Dieses Ergebnis gilt nicht mehr.')).toBeVisible();
    for (let press = 0; press < 3; press += 1) {
      await page.mouse.click(x + width / 2, y + height / 2);
      await page.waitForTimeout(900);
    }
    expect(service.sent.filter(({ action }) => action.startsWith('probe.'))).toEqual([]);
  });
}
