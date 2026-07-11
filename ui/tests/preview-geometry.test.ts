import { describe, expect, it } from 'vitest';

import previewExample from '../../docs/api/examples/preview.example.json';
import type { ProgramPreview } from '../src/api/program-api';
import { cameraFit, createPreviewGeometries, pathProgress } from '../src/viz/preview-geometry';

const preview = previewExample as ProgramPreview;

describe('Vorschau-Geometrie', () => {
  it('übernimmt die Beispielpunkte direkt als Float32Array in BufferGeometry', () => {
    const geometries = createPreviewGeometries(preview, 8);

    expect(geometries).toHaveLength(preview.paths.length);
    expect(geometries[0]?.geometry.getAttribute('position').array).toBeInstanceOf(Float32Array);
    expect(Array.from(geometries[0]?.geometry.getAttribute('position').array ?? [])).toEqual(
      preview.paths[0]?.points,
    );
    expect(geometries.map((geometry) => geometry.progress)).toEqual([
      'completed',
      'completed',
      'active',
      'remaining',
    ]);

    geometries.forEach(({ geometry }) => geometry.dispose());
  });

  it('hebt nur die Service-Zeile als aktiv hervor', () => {
    expect(pathProgress(4, 5)).toBe('completed');
    expect(pathProgress(5, 5)).toBe('active');
    expect(pathProgress(6, 5)).toBe('remaining');
    expect(pathProgress(6, null)).toBe('remaining');
  });

  it('richtet die Kamera an den Bounds des Service aus', () => {
    expect(cameraFit(preview.bounds)).toEqual({ center: [40, 20, 5], distance: 144 });
  });
});
