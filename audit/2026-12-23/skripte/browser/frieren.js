const { chromium } = require('playwright'); const { execSync } = require('child_process');
const S = '/tmp/claude-0/s/311100217987/scratchpad';
(async () => {
  const b = await chromium.launch({ args: ['--use-gl=swiftshader', '--enable-unsafe-swiftshader'] }); const c = await b.newContext({ viewport: { width: 1366, height: 900 }, deviceScaleFactor: 2, locale: 'de-DE' }); const p = await c.newPage();
  const btn = n => p.getByRole('button', { name: n, exact: true }); const shot = n => p.screenshot({ path: `${S}/ui-shots/${n}.jpg`, type: 'jpeg', quality: 72 }); const log = (...a) => console.log(...a);
  const kopf = async () => (await p.locator('.connection-state').innerText()) + ' | ' + (await p.locator('.status-fact').first().innerText()).replace('\n', ' ') + ' | DRO ' + (await p.locator('.dro-value output').allInnerTexts()).join(' / ');
  await p.goto('http://127.0.0.1:8400/'); await p.waitForTimeout(900); await btn('Maschine einschalten').click(); await p.waitForTimeout(700); await btn('Alle Achsen referenzieren').click(); await p.waitForTimeout(4000);
  // VB-08 über das MDI-Feld der Oberfläche
  await btn('Einrichten').click(); await btn('Programm').click(); await p.waitForTimeout(500);
  await p.getByLabel('MDI-Zeile').fill('G59.1'); await p.getByLabel('MDI-Zeile').press('Enter'); await p.waitForTimeout(1500); log('nach G59.1:', await kopf()); await p.getByLabel('MDI-Zeile').fill('G53 G1 X80 F1500'); await p.getByLabel('MDI-Zeile').press('Enter'); await p.waitForTimeout(6000);
  const hal = execSync(`nsenter -t $(pgrep -x milltask | head -1) -m -i chroot /opt/u2604 su - pruefer -c "halcmd getp joint.0.pos-fb"`).toString().trim(); log('6 s später Anzeige:', await kopf(), '| tatsächlich X =', hal); await btn('Einrichten').click(); await p.waitForTimeout(200); await shot('10-eingefroren'); log('Hinweis auf veraltete Daten:', await p.getByRole('alert').count() > 0);
  await p.reload(); await p.waitForTimeout(3000); log('nach Neuladen der Seite:', await kopf()); await shot('11-kein-zugang'); 
  await b.close();
})().catch(e => { console.log('FEHLER', e.message.slice(0, 700)); process.exit(1); });
