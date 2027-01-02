import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { de } from '../src/i18n/de';
import { pressGuard } from '../src/state/press-guard';
import { baseStatus, pendingToolChange, statusDelta, toolChangeStatus } from './fixtures';
import { pointer } from './pointer';
import { openView, pass, ServiceStub, stop } from './service';
import { allStyles } from './styles';

/**
 * Was sich drücken lässt, kurz nachdem jemand „Stopp“ gedrückt hat oder etwas über der Seite
 * verschwunden ist. Hier wirken Stilvorlage, Klassen und Knöpfe zusammen, deshalb mit der echten
 * Stilvorlage.
 */
describe('SAFETY: Gesperrte Seite', () => {
  const service = new ServiceStub();

  beforeEach(() => {
    service.install();
    pressGuard.quietMs = 700;
    pressGuard.surpriseMs = 2000;
    const style = document.createElement('style');
    style.textContent = allStyles;
    document.head.replaceChildren(style);
  });

  afterEach(() => {
    cleanup();
    vi.advanceTimersByTime(2500);
    document.head.replaceChildren();
    service.restore();
  });

  /** Die Tafel erscheint und verschwindet wieder, ohne dass jemand drückt. */
  const guard = async () => {
    await pass(2200);
    service.receive(statusDelta(1));
    expect(document.body.dataset.guarded).toBe('true');
  };
  const canBeHit = (element: Element) => getComputedStyle(element).pointerEvents !== 'none';
  const hittable = () =>
    [...document.querySelectorAll('button, input, select, textarea, summary, a, canvas')]
      .filter(canBeHit)
      .map((element) => element.firstChild?.textContent || element.textContent);

  it.each([
    ['setup', [de.setup.disable]],
    ['execute', [de.execute.pause]],
    ['program', []],
    ['tools', []],
    ['diagnostics', []],
  ] as const)('nimmt in der Ansicht „%s“ nur an, was anhält', async (view, stopping) => {
    service.open(baseStatus);
    openView(view);
    expect(hittable().length).toBeGreaterThan(stopping.length + 5);
    // Der Hinweis zum Schutz verblasst langsam. Er liegt über allem und fängt trotzdem nichts ab.
    expect(canBeHit(screen.getByText(de.pressHint))).toBe(false);

    await guard();
    expect(hittable()).toEqual([de.stop.label, ...stopping]);
    await pass(1900);
    expect(hittable()).toEqual([de.stop.label, ...stopping]);
    // Die Verbindung besteht weiter, sonst käme die Tafel wieder.
    service.receive(statusDelta(2));
    await pass(200);
    expect(hittable().length).toBeGreaterThan(stopping.length + 5);
  });

  it('gilt auch nach einem Druck auf „Stopp“', async () => {
    service.open(baseStatus);
    fireEvent.pointerDown(stop());
    fireEvent.mouseDown(stop());
    fireEvent.pointerUp(stop());
    expect(hittable()).toEqual([de.stop.label, de.setup.disable]);
    await pass(800);
    expect(hittable().length).toBeGreaterThan(5);
  });

  it('lässt keinen Druck durch einen Dialog hindurch', async () => {
    service.open(toolChangeStatus);
    await guard();
    const dialog = screen.getByRole('dialog', { name: de.toolChange.title });
    // Was auf den Dialog trifft, bleibt an ihm hängen.
    expect(canBeHit(dialog)).toBe(true);
    expect(canBeHit(within(dialog).getByText(de.toolChange.goesOn))).toBe(false);
    expect(canBeHit(stop())).toBe(true);
  });

  it('der nächste Werkzeugwechsel lässt sich nach 2 s bestätigen, auch wenn jemand weiterdrückt', async () => {
    // Seine eigene Sperre war dann vorbei und der Knopf grün, aber der Schutz der Seite lag noch
    // darüber, und jeder Druck verlängerte ihn.
    service.open(toolChangeStatus);
    service.receive(statusDelta(1, { activity: 'program', pending: [] }));
    const next = { ...pendingToolChange, event_id: 'der-naechste' };
    service.receive(statusDelta(2, { activity: 'tool_change', pending: [next] }));
    // Nicht über Rolle und Namen: Das rechnet hier jedes Mal die ganze Stilvorlage durch.
    const button = () => document.querySelector<HTMLElement>('.hold-button')!;

    for (let seq = 3; seq < 13; seq += 1) {
      pointer('pointerDown', {}, button());
      pointer('pointerUp', {}, button());
      await pass(100);
      expect(canBeHit(button())).toBe(true);
      expect(button()).toBeDisabled();
      expect(button()).toHaveTextContent(de.hold.early);
      await pass(100);
      service.receive(statusDelta(seq));
    }
    expect(document.body.dataset.guarded).toBeDefined();
    expect(canBeHit(button())).toBe(true);
    expect(button()).toBeEnabled();
  });

  it('hält auch Tafel, Anmeldung und Hinweis undurchlässig', () => {
    document.body.dataset.guarded = 'true';
    const { container } = render(
      <div className="frame">
        {['dialog-layer', 'login', 'lost', 'stop-notice'].map((layer) => (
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
