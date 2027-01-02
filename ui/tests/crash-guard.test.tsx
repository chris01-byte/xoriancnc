import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { CrashGuard, reloadsAfterMs } from '../src/components/crash-guard';
import { de } from '../src/i18n/de';

describe('SAFETY: Zerbricht die Oberfläche selbst', () => {
  const reload = vi.fn();
  const Broken = ({ isBroken }: { isBroken: boolean }) => {
    if (isBroken) throw new Error('Kein Zugriff auf undefined');
    return <button>Stopp</button>;
  };
  const shown = (isBroken: boolean) => (
    <CrashGuard reload={reload}>
      <Broken isBroken={isBroken} />
    </CrashGuard>
  );
  beforeEach(() => {
    vi.useFakeTimers();
    reload.mockClear();
    // React schreibt jeden solchen Fehler auch in die Konsole.
    vi.spyOn(console, 'error').mockImplementation(() => undefined);
  });
  afterEach(() => {
    cleanup();
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  it('steht da, wie sich die Maschine noch anhalten lässt, und nicht nur eine leere Seite', () => {
    const { rerender } = render(shown(false));
    expect(screen.getByRole('button', { name: 'Stopp' })).toBeInTheDocument();

    rerender(shown(true));

    const crash = screen.getByRole('alert');
    expect(crash).toHaveTextContent(de.crash.title);
    expect(crash).toHaveTextContent('Not-Aus an der Maschine drücken');
    expect(crash).toHaveTextContent('Kein Zugriff auf undefined');
  });

  it('kommt sie von selbst wieder', () => {
    render(shown(true));
    act(() => void vi.advanceTimersByTime(reloadsAfterMs - 1));
    expect(reload).not.toHaveBeenCalled();
    act(() => void vi.advanceTimersByTime(1));
    expect(reload).toHaveBeenCalledOnce();
  });

  it('kann jemand auch gleich neu laden', () => {
    render(shown(true));
    fireEvent.click(screen.getByRole('button', { name: de.crash.reload }));
    expect(reload).toHaveBeenCalledOnce();
  });
});
