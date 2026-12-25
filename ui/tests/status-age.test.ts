import { describe, expect, it } from 'vitest';

import { StatusAge } from '../src/state/status-age';

/** Der Service zählt seit seinem eigenen Nullpunkt. */
const serviceStart = 5_000_000;

function ageAt(age: StatusAge, now: number): number {
  return now - (age.lastMeasurement ?? Number.NEGATIVE_INFINITY);
}

describe('Alter der Werte', () => {
  it('ist ohne Verzögerung nur die Zeit seit der Ankunft', () => {
    const age = new StatusAge();
    expect(age.lastMeasurement).toBeNull();
    for (let now = 0; now <= 1000; now += 100) age.receive(serviceStart + now, now);

    expect(ageAt(age, 1000)).toBeLessThan(1);
    expect(ageAt(age, 1300)).toBeCloseTo(300, 0);
  });

  it('SAFETY: zählt mit, wie lange eine Nachricht unterwegs war', () => {
    // Im überlasteten Funknetz kommen die Werte gleichmäßig an, nur eben Sekunden zu spät.
    const age = new StatusAge();
    for (let now = 0; now <= 1000; now += 100) age.receive(serviceStart + now, now);
    for (let now = 4000; now <= 6000; now += 100) age.receive(serviceStart + now - 3000, now);

    expect(ageAt(age, 6000)).toBeGreaterThan(2900);
    // Danach ist sofort wieder alles gut.
    age.receive(serviceStart + 6100, 6100);
    expect(ageAt(age, 6100)).toBeLessThan(10);
  });

  it('SAFETY: wächst, wenn der Service nur noch dieselbe Messung verschickt', () => {
    const age = new StatusAge();
    for (let now = 0; now <= 1000; now += 100) age.receive(serviceStart + now, now);
    for (let now = 1100; now <= 3100; now += 100) age.receive(serviceStart + 1000, now);

    expect(ageAt(age, 3100)).toBeGreaterThan(2090);
  });

  it.each([1.0005, 0.9995])('bleibt klein, wenn eine Uhr %s-mal so schnell läuft', (rate) => {
    const age = new StatusAge();
    let highest = 0;
    for (let now = 0; now <= 24 * 3600 * 1000; now += 1000) {
      age.receive(serviceStart + now * rate, now);
      highest = Math.max(highest, ageAt(age, now));
    }
    expect(highest).toBeLessThan(5);
  });

  /** Eine Stunde lang gute Werte, dann ein Abriss. */
  function wellKnown(): StatusAge {
    const age = new StatusAge();
    age.begin(serviceStart, 0, 20);
    for (let now = 100; now <= 5000; now += 100) age.receive(serviceStart + now, now);
    return age;
  }

  it('SAFETY: merkt nach dem Wiederverbinden, dass die Leitung jetzt langsam ist', () => {
    // Gerade in einem überlasteten Netz reißt die Verbindung ab. Danach sah alles wieder gut aus.
    const age = wellKnown();
    age.begin(serviceStart + 7000, 8200, 2400);
    expect(ageAt(age, 8200)).toBeGreaterThan(1190);

    age.receive(serviceStart + 8300, 8300);
    expect(ageAt(age, 8300)).toBeLessThan(10);
  });

  it.each([
    ['viel kleiner', 17],
    ['noch immer größer', serviceStart + 300],
    ['ein wenig größer als erwartet', serviceStart + 9_000],
  ])('zählt nach einem Neustart des Rechners neu, auch wenn seine Uhr %s ist', (_case, sentAt) => {
    const age = wellKnown();
    age.begin(sentAt, 8000, 30);
    expect(ageAt(age, 8000)).toBe(0);
    age.receive(sentAt + 100, 8100);
    expect(ageAt(age, 8100)).toBeLessThan(1);
  });

  it('SAFETY: traut einer Leitung nicht, die schon beim Verbinden langsam ist', () => {
    // Bis zum ersten Status geht viermal etwas über die Leitung, hier je 0,6 s.
    const age = new StatusAge();
    age.begin(serviceStart, 2400, 2400);
    age.receive(serviceStart + 100, 2500);
    expect(ageAt(age, 2500)).toBeCloseTo(600, 0);

    // Lag es nur am Start der Seite, zeigt es die erste Antwort.
    age.answered(40);
    age.receive(serviceStart + 200, 2600);
    expect(ageAt(age, 2600)).toBeLessThan(250);
  });

  it('lässt sich von einer langsamen Antwort nicht verunsichern', () => {
    // Auf einen Stopp antwortet der Service erst, wenn die Achsen stehen.
    const age = wellKnown();
    for (const roundTripMs of [40, 1500]) {
      age.answered(roundTripMs);
      age.receive(serviceStart + 5100, 5100);
      expect(ageAt(age, 5100)).toBeLessThan(10);
    }
  });

  it('nimmt eine gewöhnliche Wartezeit beim Öffnen der Seite hin', () => {
    const age = new StatusAge();
    age.begin(serviceStart, 1200, 1200);
    expect(ageAt(age, 1200)).toBe(0);
  });
});
