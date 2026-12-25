import type { PreviewPath, ProgramPreview } from '../api/program-api';

export type Motion = PreviewPath['motion'];
export const motions = ['rapid', 'feed'] as const satisfies readonly Motion[];

export const progressStates = ['completed', 'active', 'remaining'] as const;
export type PathProgress = (typeof progressStates)[number];

/**
 * Alle Strecken einer Bewegungsart in einem Feld, je Strecke zwei Endpunkte.
 *
 * Ein großes Programm hat Zehntausende Pfade. Ein eigenes Objekt für jeden davon hielte den
 * Browser an, und mit ihm den Stoppknopf.
 */
export interface Lane {
  positions: Float32Array;
  /**
   * Erster Eckpunkt jedes Pfads, am Ende die Zahl aller Eckpunkte. Ein Pfad der anderen
   * Bewegungsart ist hier leer.
   */
  starts: Uint32Array;
}

/** Ausschnitt einer Bahn, wie ihn `BufferGeometry.setDrawRange` erwartet. */
export interface DrawRange {
  start: number;
  count: number;
}

/** Gitter unter der Bahn. Es zeigt, wie groß sie ist. */
export interface GridFit {
  center: [number, number, number];
  divisions: number;
  size: number;
}

export interface CameraFit {
  center: [number, number, number];
  /** Halbmesser einer Kugel um alles, was zu sehen sein soll. */
  radius: number;
}

/** Übernimmt die Punkte des Service unverändert, ohne G-Code zu deuten. */
export function createLane(paths: readonly PreviewPath[], motion: Motion): Lane {
  const starts = new Uint32Array(paths.length + 1);
  let vertices = 0;
  paths.forEach((path, index) => {
    starts[index] = vertices;
    if (path.motion === motion) vertices += 2 * (path.points.length / 3 - 1);
  });
  starts[paths.length] = vertices;

  const positions = new Float32Array(vertices * 3);
  let next = 0;
  for (const path of paths) {
    if (path.motion !== motion) continue;
    for (let from = 0; from + 6 <= path.points.length; from += 3) {
      for (let offset = 0; offset < 6; offset += 1) {
        positions[next + offset] = path.points[from + offset] ?? 0;
      }
      next += 6;
    }
  }
  return { positions, starts };
}

/**
 * Teilt eine Bahn nach dem Pfad, den der Status nennt (`program.path_index`).
 *
 * Ohne Angabe gilt nichts als gefahren. Ist sie so groß wie die Zahl der Pfade, ist alles gefahren.
 */
export function drawRanges(lane: Lane, pathIndex: number | null): Record<PathProgress, DrawRange> {
  const last = lane.starts.length - 1;
  const end = lane.starts[last] ?? 0;
  const begin = pathIndex === null ? 0 : (lane.starts[Math.min(pathIndex, last)] ?? 0);
  const next = pathIndex === null ? 0 : (lane.starts[Math.min(pathIndex + 1, last)] ?? 0);
  return {
    completed: { start: 0, count: begin },
    active: { start: begin, count: next - begin },
    remaining: { start: next, count: end - next },
  };
}

/** Nenne Mitte und Größe dessen, was die Kamera zeigen soll. */
export function cameraFit(bounds: ProgramPreview['bounds']): CameraFit {
  const [minX, minY, minZ] = bounds.min;
  const [maxX, maxY, maxZ] = bounds.max;
  return {
    center: [(minX + maxX) / 2, (minY + maxY) / 2, (minZ + maxZ) / 2],
    radius: Math.max(Math.hypot(maxX - minX, maxY - minY, maxZ - minZ) / 2, 1),
  };
}

/** Von diesen Weiten nimmt das Gitter die erste, mit der es nicht zu eng wird. */
const spacings = [1, 10, 100, 1000];
const mostDivisions = 60;

/** Legt ein Gitter in Höhe des tiefsten Punkts, dessen Linien auf glatten Koordinaten liegen. */
export function gridFit(bounds: ProgramPreview['bounds']): GridFit {
  const [minX, minY, minZ] = bounds.min;
  const [maxX, maxY] = bounds.max;
  const extent = Math.max(maxX - minX, maxY - minY, 1) * 1.6;
  const spacing = spacings.find((width) => extent / width <= mostDivisions) ?? spacings.at(-1)!;
  // Eine gerade Zahl, sonst läge die Mitte zwischen zwei Linien.
  const divisions = Math.max(2, 2 * Math.ceil(extent / spacing / 2));
  const onLine = (from: number, to: number) => Math.round((from + to) / 2 / spacing) * spacing;
  return {
    center: [onLine(minX, maxX), onLine(minY, maxY), minZ],
    divisions,
    size: divisions * spacing,
  };
}
