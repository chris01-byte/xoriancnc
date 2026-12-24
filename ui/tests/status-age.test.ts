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

  it('beginnt nach einem Neustart des Service neu', () => {
    const age = new StatusAge();
    age.receive(serviceStart, 0);
    age.restart();
    age.receive(17, 100);

    expect(ageAt(age, 100)).toBe(0);
  });
});
