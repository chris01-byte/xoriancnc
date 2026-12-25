import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';

import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { App } from '../src/app';
import type { StatusFields } from '../src/api/protocol';
import { de } from '../src/i18n/de';
import { pressGuard } from '../src/state/press-guard';
import { FakeWebSocket } from './fake-websocket';
import {
  baseStatus,
  fullStatus,
  pendingToolChange,
  statusDelta,
  toolChangeStatus,
} from './fixtures';
import { pointer } from './pointer';

const css = readFileSync(resolve(import.meta.dirname, '../src/styles/global.css'), 'utf8');

/**
 * Was sich drücken lässt, kurz nachdem etwas über der Seite verschwunden ist. Hier wirken Stilvorlage,
 * Klassen und Knöpfe zusammen, deshalb mit der echten Stilvorlage.
 */
describe('SAFETY: Gesperrte Seite', () => {
  let socket: FakeWebSocket;

  beforeEach(() => {
    vi.useFakeTimers();
    pressGuard.quietMs = 700;
    pressGuard.surpriseMs = 2000;
    const style = document.createElement('style');
    style.textContent = css;
    document.head.replaceChildren(style);
    vi.stubGlobal(
      'WebSocket',
      vi.fn(function open() {
        socket = new FakeWebSocket();
        return socket;
      }),
    );
    vi.stubGlobal('fetch', vi.fn().mockReturnValue(new Promise(() => undefined)));
  });

  afterEach(() => {
    cleanup();
    vi.advanceTimersByTime(2500);
    document.head.replaceChildren();
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  const pass = (milliseconds: number) => act(() => vi.advanceTimersByTimeAsync(milliseconds));
  const open = (status: StatusFields) => {
    render(<App />);
    act(() => {
      socket.open();
      socket.receive(fullStatus(status));
    });
  };
  /** Die Tafel erscheint und verschwindet wieder, ohne dass jemand drückt. */
  const guard = async () => {
    await pass(2200);
    act(() => socket.receive(statusDelta(1, {})));
    expect(document.body.dataset.guarded).toBe('true');
  };
  const canBeHit = (element: Element) => getComputedStyle(element).pointerEvents !== 'none';
  const hittable = () =>
    [...document.querySelectorAll('button, input, select, textarea, summary, a, canvas')]
      .filter(canBeHit)
      .map((element) => element.textContent);

  it.each([
    [de.navigation.setup, [de.setup.disable]],
    [de.navigation.execute, [de.execute.pause, de.execute.stop]],
    [de.navigation.program, []],
    [de.navigation.tools, []],
    [de.navigation.diagnostics, []],
  ])('nimmt unter „%s“ nur an, was anhält', async (view, stopping) => {
    open(baseStatus);
    fireEvent.click(screen.getByRole('button', { name: view }));
    expect(hittable().length).toBeGreaterThan(stopping.length + 5);
    // Der Hinweis zum Schutz verblasst langsam. Er liegt über allem und fängt trotzdem nichts ab.
    expect(canBeHit(screen.getByText(de.pressHint))).toBe(false);

    await guard();
    // „Stopp“ von der Tafel bleibt so lange stehen.
    expect(hittable()).toEqual([...stopping, de.execute.stop]);
    await pass(1900);
    expect(hittable()).toEqual([...stopping, de.execute.stop]);
    // Die Verbindung besteht weiter, sonst käme die Tafel wieder.
    act(() => socket.receive(statusDelta(2, {})));
    await pass(200);
    expect(hittable().length).toBeGreaterThan(stopping.length + 5);
  });

  it('lässt keinen Druck durch einen Dialog hindurch auf „Stopp“ der Seite', async () => {
    open(toolChangeStatus);
    await guard();
    const dialog = screen.getByRole('dialog', { name: de.toolChange.title });
    // Was auf den Dialog trifft, bleibt an ihm hängen.
    expect(canBeHit(dialog)).toBe(true);
    expect(canBeHit(within(dialog).getByRole('button', { name: de.toolChange.stop }))).toBe(true);
  });

  it('der nächste Werkzeugwechsel lässt sich nach 2 s bestätigen, auch wenn jemand weiterdrückt', async () => {
    // Seine eigene Sperre war dann vorbei und der Knopf grün, aber der Schutz der Seite lag noch
    // darüber, und jeder Druck verlängerte ihn.
    open(toolChangeStatus);
    act(() => socket.receive(statusDelta(1, { activity: 'program', pending: [] })));
    const next = { ...pendingToolChange, event_id: 'der-naechste' };
    act(() => socket.receive(statusDelta(2, { activity: 'tool_change', pending: [next] })));
    const button = () => screen.getByRole('button', { name: /^T2 ist eingesetzt/ });

    for (let seq = 3; seq < 13; seq += 1) {
      pointer('pointerDown', {}, button());
      pointer('pointerUp', {}, button());
      await pass(100);
      expect(canBeHit(button())).toBe(true);
      expect(button()).toBeDisabled();
      expect(button()).toHaveTextContent(de.hold.early);
      await pass(100);
      act(() => socket.receive(statusDelta(seq, {})));
    }
    expect(document.body.dataset.guarded).toBeDefined();
    expect(canBeHit(button())).toBe(true);
    expect(button()).toBeEnabled();
  });

  it('hält auch Tafel, Anmeldung und Hinweis undurchlässig', () => {
    document.body.dataset.guarded = 'true';
    const { container } = render(
      <div className="app-shell">
        {['dialog-backdrop', 'access-dialog', 'stop-panel', 'stop-notice'].map((layer) => (
          <div className={layer} key={layer}>
            <p>
              <button>{layer}</button>
            </p>
            <button className="stop-button">Stopp</button>
          </div>
        ))}
      </div>,
    );
    for (const layer of container.firstElementChild!.children) {
      expect(canBeHit(layer), layer.className).toBe(true);
      expect(canBeHit(within(layer as HTMLElement).getByText(layer.className))).toBe(false);
      expect(canBeHit(within(layer as HTMLElement).getByText('Stopp'))).toBe(true);
    }
    delete document.body.dataset.guarded;
  });
});
