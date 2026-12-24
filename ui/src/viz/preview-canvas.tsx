import { useEffect, useRef } from 'react';

import type { ProgramPreview } from '../api/program-api';
import { de } from '../i18n/de';
import { PreviewScene } from './preview-scene';

interface PreviewCanvasProps {
  preview: ProgramPreview;
  /** `program.path_index` aus dem Status. */
  pathIndex: number | null;
}

/** Interaktive Ansicht einer ausschließlich vom Service berechneten Vorschau. */
export function PreviewCanvas({ preview, pathIndex }: PreviewCanvasProps) {
  const hostRef = useRef<HTMLDivElement>(null);
  const sceneRef = useRef<PreviewScene | null>(null);

  useEffect(() => {
    const host = hostRef.current;
    if (host === null) return undefined;
    let scene: PreviewScene;
    try {
      scene = new PreviewScene(host, preview);
    } catch {
      // SAFETY: Ohne WebGL fehlt nur das Bild. Ungefangen nähme der Fehler die ganze Seite mit,
      // auch den Stoppknopf.
      const message = document.createElement('p');
      message.className = 'view-status';
      message.textContent = de.execute.previewWithoutWebGl;
      host.replaceChildren(message);
      return () => message.remove();
    }
    sceneRef.current = scene;
    return () => {
      sceneRef.current = null;
      scene.dispose();
    };
  }, [preview]);

  useEffect(() => sceneRef.current?.showProgress(pathIndex), [pathIndex, preview]);

  return <div aria-label={de.execute.previewCanvas} className="preview-canvas" ref={hostRef} />;
}
