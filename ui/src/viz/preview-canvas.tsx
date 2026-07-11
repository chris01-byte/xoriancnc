import { useEffect, useRef } from 'react';
import {
  AxesHelper,
  Color,
  Line,
  LineBasicMaterial,
  LineDashedMaterial,
  PerspectiveCamera,
  Scene,
  WebGLRenderer,
} from 'three';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';

import type { ProgramPreview } from '../api/program-api';
import { de } from '../i18n/de';
import { previewTheme } from '../styles/theme';
import { cameraFit, createPreviewGeometries, type PathProgress } from './preview-geometry';

interface PreviewCanvasProps {
  preview: ProgramPreview;
  currentLine: number | null;
}

/**
 * Interaktive Three.js-Ansicht einer ausschließlich vom Service berechneten
 * Vorschau. OrbitControls unterstützt Maus, Touch, Schwenken und Zoom.
 */
export function PreviewCanvas({ preview, currentLine }: PreviewCanvasProps) {
  const hostRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const host = hostRef.current;
    if (host === null) {
      return undefined;
    }

    const scene = new Scene();
    scene.background = new Color(previewTheme.background);
    const renderer = new WebGLRenderer({ antialias: true });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    renderer.domElement.className = 'preview-canvas__renderer';
    host.replaceChildren(renderer.domElement);

    const camera = new PerspectiveCamera(42, 1, 0.1, 100_000);
    // CNC-Koordinaten bleiben Z-oben, unabhängig von der WebGL-Standardansicht.
    camera.up.set(0, 0, 1);
    const controls = new OrbitControls(camera, renderer.domElement);
    controls.enableDamping = true;
    controls.enablePan = true;
    controls.zoomToCursor = true;

    const fit = cameraFit(preview.bounds);
    camera.position.set(
      fit.center[0] + fit.distance,
      fit.center[1] - fit.distance,
      fit.center[2] + fit.distance * 0.72,
    );
    controls.target.set(...fit.center);
    controls.update();
    const axes = new AxesHelper(Math.max(fit.distance * 0.35, 1));
    scene.add(axes);

    const pathObjects = createPreviewGeometries(preview, currentLine).map((path) => {
      const material = materialForPath(path.motion, path.progress);
      const line = new Line(path.geometry, material);
      if (path.motion === 'rapid') {
        line.computeLineDistances();
      }
      scene.add(line);
      return { line, material };
    });

    const resize = () => {
      const width = Math.max(host.clientWidth, 1);
      const height = Math.max(host.clientHeight, 1);
      camera.aspect = width / height;
      camera.updateProjectionMatrix();
      renderer.setSize(width, height, false);
    };
    resize();

    const resizeObserver =
      typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(() => resize());
    resizeObserver?.observe(host);
    window.addEventListener('resize', resize);
    renderer.setAnimationLoop(() => {
      controls.update();
      renderer.render(scene, camera);
    });

    return () => {
      renderer.setAnimationLoop(null);
      window.removeEventListener('resize', resize);
      resizeObserver?.disconnect();
      controls.dispose();
      for (const { line, material } of pathObjects) {
        line.geometry.dispose();
        material.dispose();
      }
      axes.geometry.dispose();
      if (Array.isArray(axes.material)) {
        axes.material.forEach((material) => material.dispose());
      } else {
        axes.material.dispose();
      }
      renderer.dispose();
      renderer.domElement.remove();
    };
  }, [currentLine, preview]);

  return <div aria-label={de.execute.previewCanvas} className="preview-canvas" ref={hostRef} />;
}

function materialForPath(
  motion: 'rapid' | 'feed',
  progress: PathProgress,
): LineBasicMaterial | LineDashedMaterial {
  const color = pathColor(motion, progress);
  if (motion === 'rapid') {
    return new LineDashedMaterial({
      color,
      dashSize: 2.5,
      gapSize: 1.5,
      transparent: true,
      opacity: 0.9,
    });
  }
  return new LineBasicMaterial({ color });
}

function pathColor(motion: 'rapid' | 'feed', progress: PathProgress): string {
  if (progress === 'completed') {
    return motion === 'rapid' ? previewTheme.rapidCompleted : previewTheme.feed;
  }
  if (progress === 'active') {
    return previewTheme.active;
  }
  return motion === 'rapid' ? previewTheme.rapid : previewTheme.remainingFeed;
}
