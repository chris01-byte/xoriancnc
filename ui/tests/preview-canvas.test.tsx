import { act, cleanup, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { de } from '../src/i18n/de';
import { chooseTheme } from '../src/state/theme';
import { PreviewCanvas } from '../src/viz/preview-canvas';
import { preview } from './fixtures';

const scene = vi.hoisted(() => ({
  create: vi.fn(),
  showProgress: vi.fn(),
  recolor: vi.fn(),
  dispose: vi.fn(),
}));

vi.mock('../src/viz/preview-scene', () => ({
  PreviewScene: class {
    public constructor(...args: unknown[]) {
      scene.create(...args);
    }
    public showProgress = scene.showProgress;
    public recolor = scene.recolor;
    public dispose = scene.dispose;
  },
}));

beforeEach(() => vi.resetAllMocks());
afterEach(cleanup);

/** Ruft auf, was die Szene bei verlorenem WebGL aufrufen soll. */
function loseWebGl() {
  const onLost = scene.create.mock.lastCall?.[2] as () => void;
  onLost();
}

describe('PreviewCanvas', () => {
  it('baut die Bahn nur einmal auf, egal wie oft sich der Fortschritt ändert', () => {
    // Früher entstand bei jeder Zeile alles neu. Bei großen Programmen stand der Browser.
    const rendered = render(<PreviewCanvas pathIndex={null} preview={preview} />);
    for (const pathIndex of [0, 1, 2]) {
      rendered.rerender(<PreviewCanvas pathIndex={pathIndex} preview={preview} />);
    }

    expect(scene.create).toHaveBeenCalledTimes(1);
    expect(scene.showProgress.mock.calls).toEqual([[null], [0], [1], [2]]);

    rendered.rerender(<PreviewCanvas pathIndex={2} preview={{ ...preview }} />);
    expect(scene.dispose).toHaveBeenCalledTimes(1);
    expect(scene.create).toHaveBeenCalledTimes(2);
    expect(scene.showProgress).toHaveBeenLastCalledWith(2);
  });

  it('färbt sich um, ohne neu zu entstehen, wenn jemand hell oder dunkel wählt', () => {
    render(<PreviewCanvas pathIndex={null} preview={preview} />);
    scene.recolor.mockClear();
    act(() => chooseTheme('dark'));
    expect(scene.recolor).toHaveBeenCalledTimes(1);
    expect(scene.create).toHaveBeenCalledTimes(1);
    act(() => chooseTheme('light'));
  });

  it('SAFETY: lässt ohne WebGL den Rest der Seite stehen', () => {
    scene.create.mockImplementation(() => {
      throw new Error('Error creating WebGL context.');
    });
    render(
      <>
        <button>{de.stop.label}</button>
        <PreviewCanvas pathIndex={null} preview={preview} />
      </>,
    );

    expect(screen.getByRole('button', { name: de.stop.label })).toBeEnabled();
    expect(screen.getByText(de.execute.previewWithoutWebGl)).toBeInTheDocument();
  });

  it('sagt, wenn der Browser das Bild später verliert', () => {
    // Sonst bliebe das letzte stehen und sähe aus wie ein stehendes Programm.
    const rendered = render(<PreviewCanvas pathIndex={null} preview={preview} />);

    loseWebGl();

    expect(screen.getByText(de.execute.previewWithoutWebGl)).toBeInTheDocument();
    expect(scene.dispose).toHaveBeenCalledTimes(1);
    rendered.rerender(<PreviewCanvas pathIndex={3} preview={preview} />);
    expect(scene.showProgress).not.toHaveBeenCalledWith(3);

    // Mit der nächsten Vorschau versucht er es neu.
    rendered.rerender(<PreviewCanvas pathIndex={3} preview={{ ...preview }} />);
    expect(screen.queryByText(de.execute.previewWithoutWebGl)).not.toBeInTheDocument();
    expect(scene.create).toHaveBeenCalledTimes(2);
  });
});
