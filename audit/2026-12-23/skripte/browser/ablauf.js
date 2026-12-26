const { chromium } = require('playwright'); const fs = require('fs');
const S = '/tmp/claude-0/s/311100217987/scratchpad';
(async () => {
  const b = await chromium.launch({ args: ['--use-gl=swiftshader', '--enable-unsafe-swiftshader'] });
  const c = await b.newContext({ viewport: { width: 1366, height: 900 }, deviceScaleFactor: 2, locale: 'de-DE' });
  const p = await c.newPage(); const errs = []; p.on('pageerror', e => errs.push(e.message)); p.on('console', m => m.type() === 'error' && errs.push(m.text()));
  const shot = n => p.screenshot({ path: `${S}/ui-shots/${n}.jpg`, type: 'jpeg', quality: 72 });
  const t0 = Date.now(); const log = (...a) => console.log(`[${((Date.now() - t0) / 1000).toFixed(1)}]`, ...a);
  const facts = async () => (await p.locator('.status-fact').allInnerTexts()).map(x => x.replace(/\n/g, ': ')).join(' | ');
  const btn = n => p.getByRole('button', { name: n, exact: true });
  const en = async (...ns) => { const o = {}; for (const n of ns) { const l = btn(n); o[n] = (await l.count()) ? (await l.first().isEnabled() ? 'aktiv' : 'gesperrt') : 'fehlt'; } return JSON.stringify(o); };
  await p.goto('http://127.0.0.1:8400/'); await p.waitForTimeout(1200); log('Start:', await facts()); await shot('01-not-aus');
  await btn('Maschine einschalten').click(); await p.waitForTimeout(800); log('ein:', await facts());
  await btn('Alle Achsen referenzieren').click(); log('Referenzfahrt: Rückfrage vor Bewegung?', await p.getByRole('dialog').count() > 0); await p.waitForTimeout(700); log('während Referenzfahrt:', await facts()); log(await en('Alle Achsen referenzieren', 'Achse X referenzieren')); await p.waitForTimeout(3500); await shot('02-referenziert');
  await btn('Programm').click(); await p.locator('input[type=file]').setInputFiles('/home/user/xoriancnc/profiles/beispiele/nut.ngc'); await p.waitForTimeout(700);
  await p.getByLabel('MDI-Zeile').fill('G53 G0 X50 Y50 Z-20'); await btn('Ausführen').last().click(); await p.waitForTimeout(3000); await shot('03-programm');
  await btn('Einrichten').click(); await btn('Achse X nullen').click(); await p.waitForTimeout(200); await shot('04-nullen'); await btn('Nullpunkt setzen').click(); await p.waitForTimeout(500); await btn('Achse Y nullen').click(); await btn('Nullpunkt setzen').click(); await p.waitForTimeout(500); await btn('Achse Z nullen').click(); await btn('Nullpunkt setzen').click(); await p.waitForTimeout(700);
  await btn('Programm').click(); await p.getByRole('button', { name: 'nut.ngc', exact: true }).click(); await btn('In Maschine laden').click(); await p.waitForTimeout(600);
  await btn('Ausführen').first().click(); await p.waitForTimeout(2500); await shot('05-vorschau'); log('geladen:', await en('Start', 'Pause', 'Fortsetzen', 'Stopp'));
  await btn('Start').click(); await p.waitForTimeout(200); await shot('06-startdialog'); await btn('Programm starten').click(); await p.waitForTimeout(2500); await shot('07-laeuft'); log('läuft:', await facts()); log('Bedienbar im Lauf:', await en('Start', 'Pause', 'Fortsetzen', 'Stopp')); log((await p.locator('.program-facts').innerText()).replace(/\n/g, ' '));
  for (const v of ['Einrichten', 'Werkzeuge', 'Programm', 'Diagnose']) { await btn(v).click(); await p.waitForTimeout(250); log(`Ansicht ${v}: Stopp-Knopf vorhanden:`, await btn('Stopp').count() > 0, '| Ausschalten:', await btn('Maschine ausschalten').count() > 0); if (v === 'Diagnose') await shot('08-diagnose'); }
  await btn('Ausführen').first().click(); await btn('Stopp').click(); await p.waitForTimeout(1200); log('nach Stopp:', await facts()); log(await en('Start', 'Pause', 'Fortsetzen', 'Stopp')); await btn('Einrichten').click(); await p.waitForTimeout(300); log('Einrichten nach dem Lauf:', await en('Maschine einschalten', 'Maschine ausschalten', 'Alle Achsen referenzieren', 'X plus', 'Achse X nullen')); await shot('09-nach-dem-lauf');
  log('Browserfehler:', errs.slice(0, 5)); await b.close();
})().catch(e => { console.log('FEHLER', e.message.slice(0, 600)); process.exit(1); });
