import {
  BufferAttribute,
  BufferGeometry,
  Color,
  GridHelper,
  LineBasicMaterial,
  LineDashedMaterial,
  LineSegments,
  PerspectiveCamera,
  Scene,
  Vector3,
  WebGLRenderer,
} from 'three';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';

import type { ProgramPreview } from '../api/program-api';
import { AxisCross } from './axis-cross';
import { DrawPacer } from './draw-pacer';
import { previewColors, type PreviewColors } from './preview-colors';
import {
  cameraFit,
  createLane,
  drawRanges,
  gridFit,
  motions,
  progressStates,
  type Lane,
  type Motion,
  type PathProgress,
} from './preview-geometry';

interface Part {
  lane: Lane;
  line: LineSegments<BufferGeometry, LineBasicMaterial>;
  motion: Motion;
  progress: PathProgress;
}

/**
 * Eine Schleife fährt dieselbe Bahn mehrmals. Zuletzt gezeichnet liegt oben: Der aktive Weg darf
 * nie unter den noch offenen Durchläufen verschwinden.
 */
const layers: Record<PathProgress, number> = { remaining: 0, completed: 1, active: 2 };

/** Von rechts vorn oben, wie jemand vor der Maschine steht. */
const viewFrom = new Vector3(0.75, -1, 0.8);

const lineColors: Record<Motion, Record<PathProgress, keyof PreviewColors>> = {
  rapid: { completed: 'rapidDone', active: 'active', remaining: 'rapid' },
  feed: { completed: 'done', active: 'active', remaining: 'feed' },
};

/**
 * Three.js-Ansicht einer Vorschau, die der Service berechnet hat. Maus und Touch drehen, schieben
 * und zoomen sie.
 *
 * Die Bahn wird einmal aufgebaut. Fortschritt verschiebt nur noch Grenzen darin, und gezeichnet
 * wird nur, wenn sich etwas geändert hat.
 */
export class PreviewScene {
  private readonly scene = new Scene();
  private readonly renderer: WebGLRenderer;
  private readonly camera = new PerspectiveCamera(42, 1, 0.1, 100_000);
  private readonly controls: OrbitControls;
  private readonly parts: Part[];
  private readonly axes: AxisCross;
  private readonly grid: GridHelper;
  private readonly resizeObserver: ResizeObserver | null;
  private readonly pacer = new DrawPacer();
  private outdated = true;

  /**
   * Wirft, wenn der Browser kein WebGL anbietet. Nimmt er es später weg, etwa weil der
   * Grafiktreiber neu startet, ruft er `onLost`.
   */
  public constructor(
    private readonly host: HTMLElement,
    preview: ProgramPreview,
    private readonly onLost: () => void,
  ) {
    this.renderer = new WebGLRenderer({ antialias: true });
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    this.renderer.domElement.className = 'preview-canvas__renderer';
    this.renderer.domElement.addEventListener('webglcontextlost', onLost);
    host.replaceChildren(this.renderer.domElement);

    // CNC-Koordinaten bleiben Z-oben, unabhängig von der WebGL-Standardansicht.
    this.camera.up.set(0, 0, 1);
    this.controls = new OrbitControls(this.camera, this.renderer.domElement);
    this.controls.enableDamping = true;
    this.controls.enablePan = true;
    this.controls.zoomToCursor = true;
    const fit = cameraFit(preview.bounds);
    // In einem schmalen Fenster ist die Breite das Enge.
    const narrowness = Math.max(host.clientHeight / Math.max(host.clientWidth, 1), 1);
    const distance = (fit.radius * narrowness) / Math.sin((this.camera.fov * Math.PI) / 360);
    this.camera.position
      .copy(viewFrom)
      .normalize()
      .multiplyScalar(distance)
      .add(new Vector3(...fit.center));
    this.controls.target.set(...fit.center);

    this.axes = new AxisCross(fit.radius * 0.4);
    const { center, divisions, size } = gridFit(preview.bounds);
    this.grid = new GridHelper(size, divisions);
    this.grid.rotation.x = Math.PI / 2;
    this.grid.position.set(...center);
    this.scene.add(this.axes, this.grid);
    this.parts = motions.flatMap((motion) => createParts(preview, motion));
    for (const { line } of this.parts) this.scene.add(line);
    this.recolor();

    this.resize();
    this.resizeObserver =
      typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(this.resize);
    this.resizeObserver?.observe(host);
    window.addEventListener('resize', this.resize);
    this.renderer.setAnimationLoop(this.draw);
  }

  /** Zeigt, wie weit die Maschine ist, siehe `drawRanges`. */
  public showProgress(pathIndex: number | null): void {
    for (const { lane, line, progress } of this.parts) {
      const { start, count } = drawRanges(lane, pathIndex)[progress];
      line.geometry.setDrawRange(start, count);
      line.visible = count > 0;
    }
    this.outdated = true;
  }

  /** Übernimmt die Farben des Schemas, das jetzt gilt. */
  public recolor(): void {
    const colors = previewColors();
    this.scene.background = new Color(colors.background);
    for (const { line, motion, progress } of this.parts) {
      line.material.color.set(colors[lineColors[motion][progress]]);
    }
    this.axes.recolor(colors.axes);
    const material = this.grid.material as LineBasicMaterial;
    material.vertexColors = false;
    material.color.set(colors.grid);
    this.outdated = true;
  }

  public dispose(): void {
    this.renderer.setAnimationLoop(null);
    window.removeEventListener('resize', this.resize);
    this.resizeObserver?.disconnect();
    this.controls.dispose();
    for (const { line } of this.parts) {
      line.geometry.dispose();
      line.material.dispose();
    }
    this.axes.dispose();
    this.grid.dispose();
    // Alte Zeichenflächen verlieren WebGL irgendwann. Das geht die neue nichts mehr an.
    this.renderer.domElement.removeEventListener('webglcontextlost', this.onLost);
    this.renderer.dispose();
    this.renderer.domElement.remove();
  }

  private readonly resize = (): void => {
    const width = Math.max(this.host.clientWidth, 1);
    const height = Math.max(this.host.clientHeight, 1);
    this.camera.aspect = width / height;
    this.camera.updateProjectionMatrix();
    this.renderer.setSize(width, height, false);
    this.outdated = true;
  };

  private readonly draw = (now: number): void => {
    // Nach dem Loslassen gleitet die Kamera noch aus, deshalb in jedem Bild nachfragen.
    if (this.pacer.draws(now, this.outdated, this.controls.update())) {
      this.outdated = false;
      this.renderer.render(this.scene, this.camera);
    }
  };
}

/** Drei Ausschnitte derselben Bahn. Die Punkte liegen dafür nur einmal im Speicher. */
function createParts(preview: ProgramPreview, motion: Motion): Part[] {
  const lane = createLane(preview.paths, motion);
  const positions = new BufferAttribute(lane.positions, 3);
  let distances: BufferAttribute | null = null;
  return progressStates.map((progress) => {
    const geometry = new BufferGeometry();
    geometry.setAttribute('position', positions);
    const line = new LineSegments(geometry, createMaterial(motion));
    if (motion === 'rapid') {
      if (distances === null) {
        line.computeLineDistances();
        distances = geometry.getAttribute('lineDistance') as BufferAttribute;
      }
      geometry.setAttribute('lineDistance', distances);
    }
    line.renderOrder = layers[progress];
    // Ob etwas davon im Bild ist, spart hier nichts und kostete einen Durchlauf aller Punkte.
    line.frustumCulled = false;
    return { lane, line, motion, progress };
  });
}

/** Nichts davon ist durchsichtig, sonst zeichnete Three.js den Eilgang immer über alles. */
function createMaterial(motion: Motion): LineBasicMaterial {
  return motion === 'rapid'
    ? new LineDashedMaterial({ dashSize: 2.5, gapSize: 1.5 })
    : new LineBasicMaterial();
}
