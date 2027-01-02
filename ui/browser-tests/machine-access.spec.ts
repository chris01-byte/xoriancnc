import { createServer, type Server } from 'node:http';
import type { AddressInfo } from 'node:net';

import { chromium, expect, test, type Page } from '@playwright/test';

import { button, openMachine, openView } from './pages';

/** Wer an die Maschine kommt und wer nicht, mit echten Browsern am echten Service (ADR-0028). */
test.describe.configure({ mode: 'serial' });

const link = new URL(process.env.XORIAN_LINK ?? 'http://127.0.0.1:8400/#key=fehlt');
const service = link.origin;
const state = (page: Page) => page.locator('.state-field');
const noAccess = (page: Page) => page.getByRole('dialog', { name: 'Kein Zugang' });

let foreignSite: Server;
let foreign: string;

test.beforeAll(async () => {
  foreignSite = createServer((_request, response) => {
    response.setHeader('Content-Type', 'text/html');
    response.end('<!doctype html><title>fremd</title>');
  });
  await new Promise<void>((done) => foreignSite.listen(0, '127.0.0.1', done));
  foreign = `http://127.0.0.1:${(foreignSite.address() as AddressInfo).port}`;
});
test.afterAll(() => foreignSite.close());

/**
 * Versuche aus einer Webseite alles, was ein Browser erlaubt. Heraus kommt, was gelang.
 *
 * Das meiste verhindert schon der Browser. Dass auch der Service jede dieser Anfragen abweist,
 * prüfen seine eigenen Tests (`service/tests/test_access.py`).
 */
const attack = (page: Page) =>
  page.evaluate(async (target) => {
    const attempt = async (work: () => Promise<unknown>): Promise<string> => {
      try {
        return `gelungen: ${String(await work())}`;
      } catch {
        return 'gescheitert';
      }
    };
    const loads = (element: HTMLElement & { src: string }, path: string) =>
      new Promise((done, failed) => {
        element.onload = () => done(path);
        element.onerror = failed;
        element.src = target + path;
        document.body.append(element);
      });
    return {
      websocket: await attempt(
        () =>
          new Promise((done, failed) => {
            const socket = new WebSocket(`${target.replace('http', 'ws')}/ws`);
            socket.onopen = () => done('offen');
            socket.onmessage = done;
            socket.onclose = failed;
          }),
      ),
      lesen: await attempt(async () => (await fetch(`${target}/api/v1/health`)).text()),
      speichern: await attempt(() =>
        fetch(`${target}/api/v1/programs/fremd.ngc`, { method: 'PUT', body: 'M2' }),
      ),
      ausweis: await attempt(() =>
        fetch(`${target}/api/v1/programs`, { headers: { 'X-Xorian-Access': 'x' } }),
      ),
      skript: await attempt(() => loads(document.createElement('script'), '/')),
      bild: await attempt(() => loads(document.createElement('img'), '/api/v1/health')),
      // Diese Anfrage geht hinaus, auch wenn die Seite die Antwort nicht sieht.
      blind: await attempt(async () => {
        const url = `${target}/api/v1/profiles/sim/activate`;
        return (await fetch(url, { method: 'POST', mode: 'no-cors' })).type;
      }),
    };
  }, service);

test('Der Schlüssel verschwindet aus der Adresse und übersteht ein Neuladen', async ({
  context,
  page,
}) => {
  const violations: string[] = [];
  page.on('console', (message) => {
    if (message.text().includes('Content Security Policy')) violations.push(message.text());
  });
  await openMachine(page);
  await expect(state(page)).toContainText(/Not-Aus|Maschine aus|Nicht referenziert|Bereit/);
  expect(page.url()).toBe(`${service}/`);

  await page.reload();
  await expect(state(page)).toContainText(/Not-Aus|Maschine aus|Nicht referenziert|Bereit/);
  for (const view of ['Ausführen', 'Programm', 'Diagnose', 'Konfiguration'] as const) {
    await openView(page, view);
  }
  // Was die Oberfläche braucht, lässt ihre eigene Sperre für fremde Skripte durch.
  expect(violations).toEqual([]);

  const second = await context.newPage();
  await second.goto(service);
  await expect(noAccess(second)).toBeVisible();
  await expect(second.getByRole('button', { name: /^Stopp/ })).toHaveCount(0);
  await second.getByLabel('Zugangsschlüssel').fill('falsch');
  await button(second, 'Anmelden').click();
  await expect(second.getByRole('alert')).toContainText('Dieser Schlüssel gilt nicht');

  // Wer die Adresse mit Schlüssel in genau diesem Fenster öffnet, braucht nichts neu zu laden.
  await second.goto(link.href);
  await expect(state(second)).toContainText(/Not-Aus|Maschine aus|Nicht referenziert|Bereit/);
  expect(second.url()).toBe(`${service}/`);
});

test('SAFETY: Eine fremde Webseite kommt nicht an die Maschine', async ({ context, page }) => {
  await openMachine(page);
  await expect(state(page)).toContainText(/Not-Aus|Maschine aus|Nicht referenziert|Bereit/);
  const position = await page.getByRole('status', { name: 'Istwert X' }).textContent();

  const site = await context.newPage();
  await site.goto(foreign);
  const { blind, ...results } = await attack(site);
  expect([...new Set(Object.values(results))]).toEqual(['gescheitert']);
  // Ob der Service sie abgewiesen hat, sieht die Seite nicht. Seine eigenen Tests sehen nach.
  expect(blind).toMatch(/gescheitert|opaque/);
  // Auch nicht in einem Rahmen, über den sie eigene Knöpfe legt.
  await site.setContent(`<iframe src="${service}"></iframe>`);
  await site.waitForTimeout(500);
  await expect(site.frameLocator('iframe').locator('.frame')).toHaveCount(0);

  await openView(page, 'Programm');
  await expect(page.getByText('fremd.ngc')).toHaveCount(0);
  await openView(page, 'Einrichten');
  await expect(page.getByRole('status', { name: 'Istwert X' })).toHaveText(position!);
});

test('SAFETY: Ein Name, der auf den Rechner umgebogen ist, hilft nicht weiter', async () => {
  // So wird eine fremde Seite zur „eigenen“ des Service (DNS-Rebinding).
  const browser = await chromium.launch({
    args: ['--host-resolver-rules=MAP boese.example 127.0.0.1'],
  });
  try {
    const page = await browser.newPage();
    const answer = await page.goto(`http://boese.example:${link.port}/${link.hash}`);
    expect(answer?.status()).toBe(403);
    // Wer sich nur im Namen vertan hat, soll es lesen können.
    await expect(page.locator('body')).toContainText(
      'XorianCNC antwortet unter dieser Adresse nicht',
    );
    expect(
      await page.evaluate(async () => (await fetch('/api/v1/health').catch(() => null))?.status),
    ).toBe(403);
  } finally {
    await browser.close();
  }
});
