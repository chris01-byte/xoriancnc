import { describe, expect, it } from 'vitest';

import { clockSamples, StatusAge } from '../src/state/status-age';

/** Die Uhr des Service hat einen anderen Nullpunkt. */
const serviceStart = 8_640_000;

/**
 * Eine Leitung, auf der alles `upMs` hin und `downMs` zurück braucht. Die Uhr des Service läuft
 * `rate`-mal so schnell wie die der Seite.
 */
class Line {
  public readonly age = new StatusAge(0);
  public upMs = 5;
  public downMs = 5;
  public rate = 1;

  /** Um `now` kommt ein Status an und die Antwort auf die letzte Frage. */
  public arrive(now: number, isAnswered = true): void {
    if (isAnswered) {
      const askedAt = now - this.upMs - this.downMs;
      this.age.synchronise(askedAt, this.serviceTime(now - this.downMs));
    }
    this.age.receive(this.serviceTime(now - this.downMs), now);
  }

  public ageAt(now: number): number {
    return now - (this.age.lastMeasurement ?? Number.NaN);
  }

  private serviceTime(now: number): number {
    return serviceStart + now * this.rate;
  }
}

describe('Alter der Werte', () => {
  it('kennt vor dem ersten Status keines', () => {
    expect(new StatusAge(0).lastMeasurement).toBeNull();
  });

  it('nennt auf einer guten Leitung fast genau, wie alt sie sind', () => {
    const line = new Line();
    line.arrive(1000);

    expect(line.ageAt(1000)).toBeCloseTo(10);
    expect(line.ageAt(1400)).toBeCloseTo(410);
  });

  it.each([
    ['hin', 1500, 5],
    ['zurück', 5, 1500],
    ['in beide Richtungen', 700, 700],
  ])(
    'SAFETY: hält sie nie für jünger, als sie sind, auch nicht nach Stunden: %s',
    (_c, up, down) => {
      // Früher gewöhnte sich die Oberfläche an eine träge Leitung: nach einer Viertelstunde an 1 s.
      const line = new Line();
      line.upMs = up;
      line.downMs = down;
      for (let now = 5000; now <= 3 * 3600_000; now += 1000) line.arrive(now);

      expect(line.ageAt(3 * 3600_000)).toBeGreaterThanOrEqual(down);
      expect(line.ageAt(3 * 3600_000)).toBeCloseTo(up + down);
    },
  );

  it('SAFETY: merkt, wenn eine gute Leitung träge wird, und wenn sie wieder gut ist', () => {
    const line = new Line();
    line.arrive(1000);
    line.downMs = 1800;
    line.arrive(4000);
    // Der gute Augenblick davor verrät genau, wie spät es beim Service ist.
    expect(line.ageAt(4000)).toBeCloseTo(1805);

    line.downMs = 5;
    line.arrive(4100);
    expect(line.ageAt(4100)).toBeCloseTo(10);
  });

  it('merkt sich eine gute Antwort länger als ein paar Sekunden', () => {
    // Nur die Fragen brauchen länger, die Werte kommen weiter sofort an.
    const line = new Line();
    line.arrive(1000);
    line.upMs = 400;
    for (let now = 2000; now <= 16_000; now += 1000) line.arrive(now);

    expect(line.ageAt(16_000)).toBeLessThan(50);
  });

  it('hält gute Werte nicht für alt, nur weil eine Antwort auf sich warten ließ', () => {
    const line = new Line();
    line.arrive(1000);
    line.upMs = 900;
    line.arrive(2000);

    expect(line.ageAt(2000)).toBeCloseTo(10);
  });

  it('SAFETY: beginnt mit dem Schlimmsten, solange der Service die Frage nicht beantwortet', () => {
    const line = new Line();
    line.arrive(300, false);
    expect(line.ageAt(300)).toBe(300);

    for (let now = 400; now <= 2500; now += 100) line.arrive(now, false);
    expect(line.ageAt(2500)).toBe(2500);
    line.arrive(2600);
    expect(line.ageAt(2600)).toBeLessThan(20);
  });

  it.each([1.0005, 0.9995])('bleibt richtig, wenn eine Uhr %s-mal so schnell läuft', (rate) => {
    const line = new Line();
    line.rate = rate;
    let highest = 0;
    for (let now = 1000; now <= 24 * 3600_000; now += 1000) {
      line.arrive(now);
      highest = Math.max(highest, line.ageAt(now));
    }
    expect(highest).toBeLessThan(25);
  });

  it('holt es in Sekunden auf, wenn eine der Uhren gestellt wird', () => {
    // NTP lässt die Uhr des Rechners dafür eine Weile schneller oder langsamer laufen.
    const line = new Line();
    line.arrive(1000);
    line.rate = 0.9;
    for (let second = 2; second <= clockSamples + 2; second += 1) line.arrive(second * 1000);

    expect(line.ageAt((clockSamples + 2) * 1000)).toBeLessThan(25);
  });

  it('SAFETY: nach einem Standby zählt mindestens die Zeit seit der Ankunft', () => {
    // Die Uhr der Seite stand 60 s lang. Gemessen daran käme der Status aus der Zukunft.
    const age = new StatusAge(0);
    age.synchronise(1000, serviceStart);
    age.receive(serviceStart + 60_000, 1100);

    expect(age.lastMeasurement).toBe(1100);
  });
});
