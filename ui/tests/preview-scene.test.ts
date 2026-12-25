import { Color, Vector3, type Camera, type LineSegments, type Scene, type Sprite } from 'three';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import type { ProgramPreview } from '../src/api/program-api';
import { PreviewScene } from '../src/viz/preview-scene';
import { preview } from './fixtures';

/** Was zuletzt gezeichnet worden wäre, das ganze Bild und das Kreuz in der Ecke. jsdom kennt kein WebGL. */
const drawn = vi.hoisted(() => ({
  scene: null as Scene | null,
  camera: null as Camera | null,
  corner: null as { scene: Scene; camera: Camera } | null,
  loop: null as ((now: number) => void) | null,
}));
const size = { x: 800, y: 600 };

vi.mock('three', async (original) => ({
  ...(await original<typeof import('three')>()),
  WebGLRenderer: class {
    public autoClear = true;
    public domElement = document.createElement('canvas');
    private viewport: number[] = [0, 0, size.x, size.y];
    public clearDepth() {}
    public dispose() {}
    public getSize = () => size;
    public setPixelRatio() {}
    public setSize() {}
    public setViewport(...viewport: number[]) {
      this.viewport = viewport;
    }
    public setAnimationLoop(loop: ((now: number) => void) | null) {
      drawn.loop = loop;
    }
    public render(scene: Scene, camera: Camera) {
      // Wer nicht vorher löscht, malt über das, was schon da ist.
      if (this.autoClear) Object.assign(drawn, { scene, camera, corner: null });
      else drawn.corner = { scene, camera };
      const isWhole = this.viewport.join() === [0, 0, size.x, size.y].join();
      expect(isWhole).toBe(this.autoClear);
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

  it('zeigt mit dem Kreuz in der Ecke, wohin plus ist, auch wenn jemand die Ansicht dreht', () => {
    const written = new Map<HTMLCanvasElement, string>();
    vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockImplementation(function (
      this: HTMLCanvasElement,
    ) {
      return { fillText: (text: string) => written.set(this, text) } as never;
    });
    scene.dispose();
    scene = new PreviewScene(document.createElement('div'), program, vi.fn());
    draw();
    const lettered = (toward: Vector3) => {
      const { scene: cross } = drawn.corner!;
      const label = cross.children.find(
        (child) =>
          (child as Sprite).isSprite &&
          child.position.clone().normalize().distanceTo(toward) < 0.01,
      ) as Sprite;
      return written.get(label.material.map!.image as HTMLCanvasElement);
    };
    const directions = {
      X: new Vector3(1, 0, 0),
      Y: new Vector3(0, 1, 0),
      Z: new Vector3(0, 0, 1),
    };
    for (const [letter, toward] of Object.entries(directions)) {
      expect(lettered(toward)).toBe(letter);
    }
    for (const turn of [0, 1, 2.5]) {
      drawn.camera!.position.applyAxisAngle(new Vector3(0, 0, 1), turn);
      drawn.camera!.lookAt(5, 5, 5);
      drawn.camera!.updateMatrixWorld();
      scene.showProgress(null);
      draw();
      for (const toward of Object.values(directions)) {
        // Dieselbe Richtung im Bild und in der Ecke, dort nur ohne Fluchtpunkt.
        const { camera } = drawn.corner!;
        camera.updateMatrixWorld();
        const inCorner = toward.clone().transformDirection(camera.matrixWorldInverse);
        const inView = toward.clone().transformDirection(drawn.camera!.matrixWorldInverse);
        expect(inCorner.distanceTo(inView)).toBeLessThan(0.001);
        expect(toward.clone().project(camera).length()).toBeLessThan(1.1);
      }
    }
  });
});
