import { Color, Vector3, type Camera, type LineSegments, type Scene, type Sprite } from 'three';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import type { ProgramPreview } from '../src/api/program-api';
import { AxisCross } from '../src/viz/axis-cross';
import { PreviewScene } from '../src/viz/preview-scene';
import { preview } from './fixtures';

/** Was zuletzt gezeichnet worden wäre. jsdom kennt kein WebGL. */
const drawn = vi.hoisted(() => ({
  scene: null as Scene | null,
  camera: null as Camera | null,
  loop: null as ((now: number) => void) | null,
}));

vi.mock('three', async (original) => ({
  ...(await original<typeof import('three')>()),
  WebGLRenderer: class {
    public domElement = document.createElement('canvas');
    public setPixelRatio() {}
    public setSize() {}
    public dispose() {}
    public setAnimationLoop(loop: ((now: number) => void) | null) {
      drawn.loop = loop;
    }
    public render(scene: Scene, camera: Camera) {
      Object.assign(drawn, { scene, camera });
    }
  },
}));

const colors = {
  active: '#010000',
  axes: '#020000',
  background: '#030000',
  done: '#040000',
  feed: '#050000',
  grid: '#060000',
  rapid: '#070000',
  rapidDone: '#080000',
};
vi.mock('../src/viz/preview-colors', () => ({ previewColors: () => colors }));

/** Erst Eilgang, dann drei Vorschubwege nach rechts, nach hinten und nach oben. */
const program: ProgramPreview = {
  ...preview,
  bounds: { min: [0, 0, 0], max: [10, 10, 10] },
  stats: { ...preview.stats, path_count: 4 },
  paths: [
    { motion: 'rapid', line: 1, tool: 1, points: [0, 0, 10, 0, 0, 0] },
    { motion: 'feed', line: 2, tool: 1, points: [0, 0, 0, 10, 0, 0] },
    { motion: 'feed', line: 3, tool: 1, points: [10, 0, 0, 10, 10, 0] },
    { motion: 'feed', line: 4, tool: 1, points: [10, 10, 0, 10, 10, 10] },
  ],
};

let scene: PreviewScene;
beforeEach(() => {
  scene = new PreviewScene(document.createElement('div'), program, vi.fn());
});
afterEach(() => scene.dispose());

const draw = () => {
  // Der Taktgeber zeichnet nicht in jedem Bild.
  for (let now = 1000; now < 2000; now += 16) drawn.loop?.(now);
};

/** Welche Endpunkte in welcher Farbe zu sehen sind. */
function lines(): Record<string, number[][]> {
  const found: Record<string, number[][]> = {};
  for (const child of drawn.scene!.children) {
    const line = child as LineSegments;
    if (!line.isLineSegments || !line.visible || line.geometry.drawRange.count === Infinity)
      continue;
    const { start, count } = line.geometry.drawRange;
    const color = `#${(line.material as unknown as { color: Color }).color.getHexString()}`;
    const name = Object.entries(colors).find(([, value]) => value === color)![0];
    const position = line.geometry.getAttribute('position');
    const ends = Array.from({ length: count }, (_, index) => [
      position.getX(start + index),
      position.getY(start + index),
      position.getZ(start + index),
    ]).filter((_, index) => index % 2 === 1);
    found[name] = [...(found[name] ?? []), ...ends];
  }
  return found;
}

describe('SAFETY: Bahnvorschau', () => {
  it('färbt Gefahrenes, Laufendes und Offenes so, wie es die Legende sagt', () => {
    scene.showProgress(2);
    draw();
    expect(lines()).toEqual({
      rapidDone: [[0, 0, 0]],
      done: [[10, 0, 0]],
      active: [[10, 10, 0]],
      feed: [[10, 10, 10]],
    });
    // Vor dem Start ist alles offen.
    scene.showProgress(null);
    draw();
    expect(Object.keys(lines()).sort()).toEqual(['feed', 'rapid']);
  });

  it('zeigt Plus an Z nach oben, an X nach rechts und an Y nach hinten', () => {
    draw();
    const at = (x: number, y: number, z: number) => new Vector3(x, y, z).project(drawn.camera!);
    // Die Mitte des Programms liegt in der Mitte des Bildes.
    const middle = at(5, 5, 5);
    expect(at(5, 5, 10).y).toBeGreaterThan(middle.y);
    expect(at(5, 5, 10).x).toBeCloseTo(middle.x);
    expect(at(10, 5, 5).x).toBeGreaterThan(middle.x);
    // Weiter weg vom Betrachter.
    expect(at(5, 10, 5).z).toBeGreaterThan(middle.z);
  });

  it('schreibt an jede Achse ihren eigenen Buchstaben', () => {
    const written = new Map<HTMLCanvasElement, string>();
    vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockImplementation(function (
      this: HTMLCanvasElement,
    ) {
      return { fillText: (text: string) => written.set(this, text) } as never;
    });
    const cross = new AxisCross(100);
    const labels = cross.children
      .filter((child) => (child as Sprite).isSprite)
      .map((child) => {
        const { material, position } = child as Sprite;
        const toward = position.clone().normalize().toArray();
        return [written.get(material.map!.image as HTMLCanvasElement), toward];
      });
    expect(labels).toEqual([
      ['X', [1, 0, 0]],
      ['Y', [0, 1, 0]],
      ['Z', [0, 0, 1]],
    ]);
    cross.dispose();
  });
});
