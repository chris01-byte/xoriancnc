import {
  AxesHelper,
  BufferAttribute,
  BufferGeometry,
  Color,
  LineBasicMaterial,
  LineDashedMaterial,
  LineSegments,
  PerspectiveCamera,
  Scene,
  WebGLRenderer,
} from 'three';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';

import type { ProgramPreview } from '../api/program-api';
import { previewTheme } from '../styles/theme';
import { DrawPacer } from './draw-pacer';
import {
  cameraFit,
  createLane,
  drawRanges,
  motions,
  progressStates,
  type Lane,
  type Motion,
  type PathProgress,
} from './preview-geometry';

interface Part {
  lane: Lane;
  line: LineSegments;
  progress: PathProgress;
}

/**
 * Eine Schleife fährt dieselbe Bahn mehrmals. Zuletzt gezeichnet liegt oben: Der aktive Weg darf
 * nie unter den noch offenen Durchläufen verschwinden.
 */
const layers: Record<PathProgress, number> = { remaining: 0, completed: 1, active: 2 };

const colors: Record<Motion, Record<PathProgress, string>> = {
  rapid: {
    completed: previewTheme.rapidCompleted,
    active: previewTheme.active,
    remaining: previewTheme.rapid,
  },
  feed: {
    completed: previewTheme.feed,
    active: previewTheme.active,
    remaining: previewTheme.remainingFeed,
  },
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
  private readonly axes: AxesHelper;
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
    this.scene.background = new Color(previewTheme.background);

    // CNC-Koordinaten bleiben Z-oben, unabhängig von der WebGL-Standardansicht.
    this.camera.up.set(0, 0, 1);
    this.controls = new OrbitControls(this.camera, this.renderer.domElement);
    this.controls.enableDamping = true;
    this.controls.enablePan = true;
    this.controls.zoomToCursor = true;
    const fit = cameraFit(preview.bounds);
    this.camera.position.set(
      fit.center[0] + fit.distance,
      fit.center[1] - fit.distance,
      fit.center[2] + fit.distance * 0.72,
    );
    this.controls.target.set(...fit.center);

    this.axes = new AxesHelper(Math.max(fit.distance * 0.35, 1));
    this.scene.add(this.axes);
    this.parts = motions.flatMap((motion) => createParts(preview, motion));
    for (const { line } of this.parts) this.scene.add(line);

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

  public dispose(): void {
    this.renderer.setAnimationLoop(null);
    window.removeEventListener('resize', this.resize);
    this.resizeObserver?.disconnect();
    this.controls.dispose();
    for (const { line } of this.parts) {
      line.geometry.dispose();
      (line.material as LineBasicMaterial).dispose();
    }
    this.axes.dispose();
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
    const line = new LineSegments(geometry, createMaterial(motion, colors[motion][progress]));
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
    return { lane, line, progress };
  });
}

/** Nichts davon ist durchsichtig, sonst zeichnete Three.js den Eilgang immer über alles. */
function createMaterial(motion: Motion, color: string): LineBasicMaterial {
  return motion === 'rapid'
    ? new LineDashedMaterial({ color, dashSize: 2.5, gapSize: 1.5 })
    : new LineBasicMaterial({ color });
}
