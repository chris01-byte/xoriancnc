import { renderHook } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { initialState, type MachineStoreState } from '../src/state/machine-store';
import { useMatchingPage } from '../src/state/release';

beforeEach(() => sessionStorage.clear());
afterEach(() => sessionStorage.clear());

const online: MachineStoreState = { ...initialState, connection: 'online', release: '0.16.0-neu' };

function reloadsOf(state: MachineStoreState, own: string | undefined = '0.15.0-alt') {
  const reload = vi.fn<() => void>();
  const { rerender } = renderHook(
    (shown: MachineStoreState) => useMatchingPage(shown, own, reload),
    { initialProps: state },
  );
  return { reload, show: rerender };
}

describe('useMatchingPage', () => {
  it('lädt nach einem Update die passende Seite, auch wieder zurück', () => {
    expect(reloadsOf(online).reload).toHaveBeenCalledOnce();
    expect(reloadsOf({ ...online, release: '0.15.0-alt' }).reload).not.toHaveBeenCalled();
    const back = reloadsOf({ ...online, release: '0.15.0-alt' }, '0.16.0-neu');
    expect(back.reload).toHaveBeenCalledOnce();
  });

  it('lädt nicht ohne Ende, wenn es nichts hilft', () => {
    expect(reloadsOf(online).reload).toHaveBeenCalledOnce();

    expect(reloadsOf(online).reload).not.toHaveBeenCalled();
  });

  it('bleibt beim Entwickeln, wie sie ist', () => {
    const reload = vi.fn<() => void>();
    renderHook(() => useMatchingPage(online, '', reload));
    expect(reload).not.toHaveBeenCalled();
  });

  it('SAFETY: lädt nie, solange ein Stopp unterwegs ist', () => {
    const notice = { action: 'program.stop', state: 'undelivered', retrying: true, reason: null };
    const { reload, show } = reloadsOf({ ...online, isStopUnderway: true });
    show({ ...online, stopNotice: notice } as MachineStoreState);
    show({ ...online, connection: 'interrupted' });
    show({ ...online, release: null });
    expect(reload).not.toHaveBeenCalled();

    show(online);

    expect(reload).toHaveBeenCalledOnce();
  });
});
