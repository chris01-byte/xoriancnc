import { useEffect, useRef } from 'react';

import type { ProgramPreview } from '../api/program-api';
import { de } from '../i18n/de';
import { useTheme } from '../state/theme';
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
  const [theme] = useTheme();

  useEffect(() => {
    const host = hostRef.current;
    if (host === null) return undefined;
    const explain = () => {
      const message = document.createElement('p');
      message.className = 'hint';
      message.textContent = de.execute.previewWithoutWebGl;
      host.replaceChildren(message);
    };
    const removeScene = () => {
      sceneRef.current?.dispose();
      sceneRef.current = null;
    };
    try {
      sceneRef.current = new PreviewScene(host, preview, () => {
        // Das letzte Bild bliebe sonst stehen und sähe aus wie ein stehendes Programm.
        removeScene();
        explain();
      });
    } catch {
      // SAFETY: Ohne WebGL fehlt nur das Bild. Ungefangen nähme der Fehler die ganze Seite mit,
      // auch den Stoppknopf.
      explain();
    }
    return () => {
      removeScene();
      host.replaceChildren();
    };
  }, [preview]);

  useEffect(() => {
    sceneRef.current?.showProgress(pathIndex);
  }, [pathIndex, preview]);
  useEffect(() => {
    sceneRef.current?.recolor();
  }, [preview, theme]);

  return <div aria-label={de.execute.previewCanvas} className="preview-canvas" ref={hostRef} />;
}
