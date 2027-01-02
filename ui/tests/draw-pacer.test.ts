import { describe, expect, it } from 'vitest';

import { DrawPacer } from '../src/viz/draw-pacer';

/** Zählt die Bilder einer Sekunde, wenn sich ständig etwas ändert und ein Bild so lange dauert. */
function framesWithin(milliseconds: number, frameMs: number, turned = false): number {
  const pacer = new DrawPacer();
  let frames = 0;
  for (let now = 1000; now < 1000 + milliseconds;) {
    const draws = pacer.draws(now, true, turned);
    frames += draws ? 1 : 0;
    now += draws ? frameMs : 16;
  }
  return frames;
}

describe('DrawPacer', () => {
  it('zeichnet jedes Bild, solange das schnell geht', () => {
    expect(framesWithin(1600, 16)).toBe(100);
  });

  it('SAFETY: lässt der Seite bei großen Programmen neun Zehntel der Zeit', () => {
    // Mit Software-Rendering dauerten 300 000 Wege 0,8 s je Bild, und „Stopp“ wartete mit.
    expect(framesWithin(60_000, 800)).toBeLessThanOrEqual(8);
  });

  it('folgt der Hand des Bedieners trotzdem', () => {
    expect(framesWithin(8_000, 800, true)).toBe(10);
  });

  it('zeichnet nur, wenn sich etwas geändert hat', () => {
    const pacer = new DrawPacer();

    expect(pacer.draws(1000, false, false)).toBe(false);
    expect(pacer.draws(1016, true, false)).toBe(true);
  });
});
