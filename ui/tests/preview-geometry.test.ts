import { describe, expect, it } from 'vitest';

import previewExample from '../../docs/api/examples/preview.example.json';
import type { ProgramPreview } from '../src/api/program-api';
import { cameraFit, createLane, drawRanges, gridFit, motions } from '../src/viz/preview-geometry';

const preview = previewExample as ProgramPreview;

describe('Vorschau-Geometrie', () => {
  it('legt alle Strecken einer Bewegungsart in ein Feld, je Strecke zwei Endpunkte', () => {
    const paths: ProgramPreview['paths'] = [
      { motion: 'rapid', line: 1, tool: 0, points: [0, 0, 0, 1, 0, 0] },
      { motion: 'feed', line: 2, tool: 0, points: [1, 0, 0, 2, 0, 0, 2, 3, 0] },
      { motion: 'rapid', line: 3, tool: 0, points: [2, 3, 0, 0, 0, 0] },
    ];

    const feed = createLane(paths, 'feed');
    expect(Array.from(feed.positions)).toEqual([1, 0, 0, 2, 0, 0, 2, 0, 0, 2, 3, 0]);
    expect(Array.from(feed.starts)).toEqual([0, 0, 4, 4]);
    const rapid = createLane(paths, 'rapid');
    expect(Array.from(rapid.positions)).toEqual([0, 0, 0, 1, 0, 0, 2, 3, 0, 0, 0, 0]);
    expect(Array.from(rapid.starts)).toEqual([0, 2, 2, 4]);
  });

  it('verliert keine Strecke des Beispiels aus dem Vertrag', () => {
    const segments = preview.paths.map((path) => path.points.length / 3 - 1);
    const drawn = motions.map((motion) => createLane(preview.paths, motion).positions.length / 6);

    expect(drawn.reduce((sum, count) => sum + count)).toBe(
      segments.reduce((sum, count) => sum + count),
    );
  });

  it.each([
    // Ohne Angabe gilt nichts als gefahren.
    [null, [0, 0, 6]],
    [0, [0, 0, 6]],
    [1, [0, 4, 2]],
    [2, [4, 0, 2]],
    [3, [4, 2, 0]],
    // So nennt der Status ein Programm, das zu Ende ist.
    [4, [6, 0, 0]],
    [99, [6, 0, 0]],
  ])('teilt die Bahn beim Pfad %s nach gefahren, aktiv und offen', (pathIndex, counts) => {
    const lane = { positions: new Float32Array(18), starts: Uint32Array.from([0, 0, 4, 4, 6]) };

    const { completed, active, remaining } = drawRanges(lane, pathIndex);

    expect([completed.count, active.count, remaining.count]).toEqual(counts);
    expect(completed.start).toBe(0);
    expect(active.start).toBe(completed.count);
    expect(remaining.start).toBe(completed.count + active.count);
  });

  it('richtet die Kamera an den Bounds des Service aus', () => {
    const { center, radius } = cameraFit(preview.bounds);
    expect(center).toEqual([40, 20, 5]);
    // Eine Kugel um den ganzen Kasten: Keine Ecke ragt hinaus.
    const [x, y, z] = preview.bounds.max;
    expect(radius).toBeCloseTo(Math.hypot(x - 40, y - 20, z - 5), 6);
    const nothing = { min: [1, 1, 1], max: [1, 1, 1] } as typeof preview.bounds;
    expect(cameraFit(nothing).radius).toBe(1);
  });

  it.each([
    [[0, 0, -5], [80, 40, 10], 10, [40, 20, -5]],
    [[-25, -5, -14], [165, 105, 55], 10, [70, 50, -14]],
    [[0, 0, 0], [5, 3, 1], 1, [3, 2, 0]],
    [[0, 0, 0], [900, 300, 1], 100, [500, 200, 0]],
  ] as const)(
    'legt das Gitter für %o bis %o auf glatte Koordinaten',
    (min, max, spacing, center) => {
      const grid = gridFit({ min: [...min], max: [...max] });
      expect(grid.size / grid.divisions).toBe(spacing);
      expect(grid.divisions % 2).toBe(0);
      expect(grid.center).toEqual(center);
      // Es reicht über die Bahn hinaus.
      expect(grid.size).toBeGreaterThan(Math.max(max[0] - min[0], max[1] - min[1]));
    },
  );
});
