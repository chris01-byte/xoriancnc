import { BufferAttribute, BufferGeometry } from 'three';

import type { PreviewPath, ProgramPreview } from '../api/program-api';

export type PathProgress = 'completed' | 'active' | 'remaining';

export interface PreviewGeometry {
  geometry: BufferGeometry;
  motion: PreviewPath['motion'];
  progress: PathProgress;
  line: number;
}

export interface CameraFit {
  center: [number, number, number];
  distance: number;
}

/**
 * Ordnet eine bereits vom Service gelieferte Bahnzeile ihrem Laufzustand zu.
 * Die UI wertet nur die Quellzeilennummer aus, niemals G-Code-Syntax.
 */
export function pathProgress(pathLine: number, currentLine: number | null): PathProgress {
  if (currentLine === null || pathLine > currentLine) {
    return 'remaining';
  }
  return pathLine === currentLine ? 'active' : 'completed';
}

/**
 * Übernimmt die flachen Service-Punkte direkt in Float32-Attribute für
 * Three.js. Die Bahn bleibt dabei eine serverseitig interpretierte Geometrie.
 */
export function createPreviewGeometries(
  preview: ProgramPreview,
  currentLine: number | null,
): PreviewGeometry[] {
  return preview.paths.map((path) => {
    const geometry = new BufferGeometry();
    geometry.setAttribute('position', new BufferAttribute(new Float32Array(path.points), 3));
    return {
      geometry,
      motion: path.motion,
      progress: pathProgress(path.line, currentLine),
      line: path.line,
    };
  });
}

/** Liefert Mittelpunkt und ausreichenden Kameraabstand aus den Service-Bounds. */
export function cameraFit(bounds: ProgramPreview['bounds']): CameraFit {
  const [minX, minY, minZ] = bounds.min;
  const [maxX, maxY, maxZ] = bounds.max;
  const size = Math.max(maxX - minX, maxY - minY, maxZ - minZ, 1);
  return {
    center: [(minX + maxX) / 2, (minY + maxY) / 2, (minZ + maxZ) / 2],
    distance: size * 1.8,
  };
}
