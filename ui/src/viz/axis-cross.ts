import {
  CanvasTexture,
  ConeGeometry,
  CylinderGeometry,
  Mesh,
  MeshBasicMaterial,
  OrthographicCamera,
  Scene,
  Sprite,
  SpriteMaterial,
  Vector2,
  Vector3,
  type Camera,
  type WebGLRenderer,
} from 'three';

import { axes } from '../api/protocol';
import { de } from '../i18n/de';

/** Seitenlänge der Ecke, in der es liegt. */
const cornerPx = 110;
/** So weit reicht das Bild um den Ursprung. Ein Pfeil ist 1 lang. */
const reach = 1.5;
const labelPixels = 64;
const labelSize = 0.62;
/** Wohin plus ist, in der Reihenfolge von `axes`. */
const directions = [new Vector3(1, 0, 0), new Vector3(0, 1, 0), new Vector3(0, 0, 1)];

/**
 * Achsenkreuz unten links in der Vorschau, wie an Steuerungen üblich. Es zeigt nur, wohin plus ist,
 * und dreht sich mit der Ansicht.
 *
 * Früher lag es im Nullpunkt der Maschine. Der war selten im Bild, und zu sehen war manchmal nur ein
 * einzelnes „Y“ am Rand.
 */
export class AxisCross {
  private readonly scene = new Scene();
  private readonly camera = new OrthographicCamera(-reach, reach, reach, -reach, 0, 4 * reach);
  private readonly material = new MeshBasicMaterial();
  private readonly shaft = new CylinderGeometry(0.03, 0.03, 0.8).translate(0, 0.4, 0);
  private readonly tip = new ConeGeometry(0.09, 0.25).translate(0, 0.875, 0);
  private readonly labels: Sprite[];

  public constructor() {
    for (const geometry of [this.shaft, this.tip]) {
      for (const direction of directions) {
        const part = new Mesh(geometry, this.material);
        // Beide Formen stehen von sich aus auf der Y-Achse.
        part.quaternion.setFromUnitVectors(directions[1]!, direction);
        this.scene.add(part);
      }
    }
    this.labels = axes.map((axis, index) => {
      const label = createLabel(de.axis[axis]);
      label.position.copy(directions[index]!).multiplyScalar(1.25);
      return label;
    });
    this.scene.add(...this.labels);
  }

  public recolor(color: string): void {
    this.material.color.set(color);
    for (const { material } of this.labels) material.color.set(color);
  }

  /** Zeichne es über das fertige Bild, so gedreht, wie `view` gerade schaut. */
  public draw(renderer: WebGLRenderer, view: Camera): void {
    this.camera.quaternion.copy(view.quaternion);
    this.camera.position.set(0, 0, 2 * reach).applyQuaternion(view.quaternion);
    const { x: width, y: height } = renderer.getSize(new Vector2());
    renderer.autoClear = false;
    renderer.clearDepth();
    renderer.setViewport(0, 0, cornerPx, cornerPx);
    renderer.render(this.scene, this.camera);
    renderer.setViewport(0, 0, width, height);
    renderer.autoClear = true;
  }

  public dispose(): void {
    this.shaft.dispose();
    this.tip.dispose();
    this.material.dispose();
    for (const { material } of this.labels) {
      material.map?.dispose();
      material.dispose();
    }
  }
}

function createLabel(letter: string): Sprite {
  const canvas = document.createElement('canvas');
  canvas.width = canvas.height = labelPixels;
  const context = canvas.getContext('2d');
  if (context !== null) {
    context.font = `700 ${labelPixels * 0.8}px ${getComputedStyle(document.body).fontFamily}`;
    context.textAlign = 'center';
    context.textBaseline = 'middle';
    // Weiß, die Farbe kommt mit dem Schema dazu.
    context.fillStyle = 'white';
    context.fillText(letter, labelPixels / 2, labelPixels / 2);
  }
  const label = new Sprite(new SpriteMaterial({ map: new CanvasTexture(canvas) }));
  label.scale.setScalar(labelSize);
  return label;
}
