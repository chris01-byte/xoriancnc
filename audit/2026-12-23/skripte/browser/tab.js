// P5/P11: Dauer-Jog halten, dann Tab verstecken / Fenster verlässt den Fokus / Tab schließen. Tatsächliche Achslage kommt direkt aus dem HAL.
const { chromium } = require('playwright'); const { execSync } = require('child_process');
const istX = () => Number(execSync(`nsenter -t $(/tmp/claude-0/s/311100217987/scratchpad/pw/pid.sh) -m -i chroot /opt/u2604 su - pruefer -c "halcmd getp joint.0.pos-fb"`).toString().trim());
(async () => {
  const b = await chromium.launch(); const c = await b.newContext({ viewport: { width: 1366, height: 900 }, locale: 'de-DE' }); let p = await c.newPage();
  const btn = n => p.getByRole('button', { name: n, exact: true });
  const offen = async () => { await p.goto('http://127.0.0.1:8400/'); await p.waitForTimeout(700); };
  await offen(); await btn('Maschine einschalten').click(); await p.waitForTimeout(700); await btn('Alle Achsen referenzieren').click(); await p.waitForTimeout(4000);
  const jog = () => p.getByRole('region', { name: 'Kontinuierliches Joggen' }).getByRole('button', { name: 'X plus' });
  for (const [name, tun] of [
    ['Tab versteckt (Ereignis nachgestellt)', () => p.evaluate(() => { Object.defineProperty(document, 'visibilityState', { value: 'hidden', configurable: true }); document.dispatchEvent(new Event('visibilitychange')); })],
    ['Fenster verliert Fokus (Ereignis nachgestellt)', () => p.evaluate(() => window.dispatchEvent(new Event('blur')))],
    ['Tab geschlossen', () => p.close()],
  ]) {
    const box = await jog().boundingBox(); await jog().scrollIntoViewIfNeeded(); const q = await jog().boundingBox();
    await p.mouse.move(q.x + q.width / 2, q.y + q.height / 2); await p.mouse.down(); await p.waitForTimeout(1500);
    const vor = istX(); await tun(); await new Promise(r => setTimeout(r, 300)); const a = istX(); await new Promise(r => setTimeout(r, 1200)); const e = istX();
    console.log(`${name}: fuhr (X ${vor.toFixed(2)}), 0,3 s danach X ${a.toFixed(2)}, weitere 1,2 s später X ${e.toFixed(2)} -> ${Math.abs(e - a) < 0.01 ? 'steht' : 'FÄHRT WEITER'}`);
    if (p.isClosed()) { p = await c.newPage(); } else { await p.mouse.up(); } await offen();
  }
  await b.close();
})().catch(e => { console.log('FEHLER', e.message.slice(0, 700)); process.exit(1); });
