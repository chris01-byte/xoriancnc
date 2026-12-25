import {
  BufferGeometry,
  CanvasTexture,
  Group,
  LineBasicMaterial,
  LineSegments,
  Sprite,
  SpriteMaterial,
  Vector3,
} from 'three';

import { axes } from '../api/protocol';
import { de } from '../i18n/de';

const labelPixels = 64;
/** Anteil an der Bildhöhe, unabhängig davon, wie nah die Kamera ist. */
const labelScale = 0.055;

/** Achsenkreuz im Nullpunkt. Die Buchstaben zeigen, wohin plus ist. */
export class AxisCross extends Group {
  private readonly lines: LineSegments<BufferGeometry, LineBasicMaterial>;
  private readonly labels: Sprite[];

  public constructor(length: number) {
    super();
    const ends = [new Vector3(length, 0, 0), new Vector3(0, length, 0), new Vector3(0, 0, length)];
    const points = ends.flatMap((end) => [new Vector3(), end]);
    this.lines = new LineSegments(
      new BufferGeometry().setFromPoints(points),
      new LineBasicMaterial(),
    );
    this.labels = axes.map((axis, index) => {
      const label = createLabel(de.axis[axis]);
      label.position.copy(ends[index]!).multiplyScalar(1.08);
      return label;
    });
    this.add(this.lines, ...this.labels);
  }

  public recolor(color: string): void {
    this.lines.material.color.set(color);
    for (const { material } of this.labels) material.color.set(color);
  }

  public dispose(): void {
    this.lines.geometry.dispose();
    this.lines.material.dispose();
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
  const map = new CanvasTexture(canvas);
  const label = new Sprite(new SpriteMaterial({ map, sizeAttenuation: false }));
  label.scale.setScalar(labelScale);
  return label;
}
