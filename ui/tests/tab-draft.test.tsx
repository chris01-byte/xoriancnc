import { act, cleanup, renderHook } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { isProfileDraft, type ProfileDraft } from '../src/features/profile/draft';
import { isProgramDraft, type ProgramDraft } from '../src/features/program/draft';
import { useTabDraft } from '../src/state/tab-draft';

const name = 'xorian.program-draft';
const draft: ProgramDraft = {
  name: 'teil.ngc',
  original: 'M2',
  text: 'G21\nM2',
  version: '"a"',
};
const open = () => renderHook(() => useTabDraft(name, isProgramDraft));
const kept = () => sessionStorage.getItem(name);

beforeEach(() => {
  sessionStorage.clear();
  vi.useFakeTimers();
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.restoreAllMocks();
});

describe('Ein Entwurf', () => {
  it('SAFETY: übersteht ein Neuladen der Seite', () => {
    // Zerbricht die Anzeige, lädt sie sich von selbst neu. Eine Stunde Arbeit war dann weg.
    const first = open();
    act(() => first.result.current[1](draft));
    act(() => window.dispatchEvent(new Event('pagehide')));
    expect(open().result.current[0]).toEqual(draft);
  });

  it('übersteht auch, dass die Seite zerbricht', () => {
    const first = open();
    act(() => first.result.current[1](draft));
    first.unmount();
    expect(open().result.current[0]).toEqual(draft);
  });

  it('SAFETY: kommt nicht bei jedem Anschlag in den Speicher', () => {
    // Ein Megabyte zu schreiben hält die Seite auf, und „Stopp“ mit ihr.
    const write = vi.spyOn(Storage.prototype, 'setItem');
    const { result } = open();
    for (const text of ['G', 'G2', 'G21']) {
      act(() => result.current[1]({ ...draft, text }));
      act(() => vi.advanceTimersByTime(200));
    }
    expect(write).not.toHaveBeenCalled();
    act(() => vi.advanceTimersByTime(600));
    expect(write).toHaveBeenCalledOnce();
    expect(kept()).toContain('G21');
  });

  it('ist weg, sobald er gespeichert oder verworfen ist', () => {
    const first = open();
    act(() => first.result.current[1](draft));
    act(() => vi.advanceTimersByTime(600));
    act(() => first.result.current[1](null));
    act(() => vi.advanceTimersByTime(600));
    expect(kept()).toBeNull();
    first.unmount();
    expect(open().result.current[0]).toBeNull();
  });

  it.each([
    ['kein JSON', '{'],
    ['etwas anderes', '[1]'],
    ['einer aus einer älteren Fassung', JSON.stringify({ ...draft, version: undefined })],
  ])('beginnt leer, wenn dort %s steht', (_, text) => {
    sessionStorage.setItem(name, text);
    expect(open().result.current[0]).toBeNull();
  });

  it('gilt ohne Speicher bis zum Neuladen', () => {
    vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => {
      throw new Error('gesperrt');
    });
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new Error('voll');
    });
    const { result } = open();
    act(() => result.current[1](draft));
    act(() => vi.advanceTimersByTime(600));
    expect(result.current[0]).toEqual(draft);
  });

  it('eines Profils wird nur vollständig wieder aufgenommen', () => {
    const profile: ProfileDraft = {
      page: 'expert',
      formPage: 'machine',
      name: 'fraese',
      opened: 2,
      stored: { name: null, text: '' },
      sent: [{ name: 'fraese', text: 'a' }],
      text: 'b',
    };
    expect(isProfileDraft(JSON.parse(JSON.stringify(profile)))).toBe(true);
    for (const change of [
      { page: 'gibt es nicht' },
      { formPage: 'auch nicht' },
      { name: 1 },
      { opened: -1 },
      { stored: { name: 'x' } },
      { sent: [{}] },
      { text: null },
    ]) {
      expect(isProfileDraft({ ...profile, ...change })).toBe(false);
    }
  });
});
