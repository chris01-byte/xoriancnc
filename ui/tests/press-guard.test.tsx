import {
  act,
  cleanup,
  createEvent,
  fireEvent,
  render,
  renderHook,
  screen,
} from '@testing-library/react';
import type { ReactNode } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { AccessDialog } from '../src/components/access-dialog';
import { AfterStop } from '../src/components/after-stop';
import { ConfirmDialog } from '../src/components/confirm-dialog';
import { ConnectionLost } from '../src/components/connection-lost';
import { ProbeDialog } from '../src/components/probe-dialog';
import { RemainingStops } from '../src/components/remaining-stops';
import { StartDialog } from '../src/components/start-dialog';
import { StopButton } from '../src/components/stop-button';
import { StopNoticeBar } from '../src/components/stop-notice';
import { ToolChangeDialog } from '../src/components/tool-change-dialog';
import type { CommandSender } from '../src/features/setup/use-continuous-jog';
import { de } from '../src/i18n/de';
import { pressGuard, useSettled } from '../src/state/press-guard';
import type { StopNotice } from '../src/state/stop-courier';
import { acceptedResponse, baseStatus, pendingToolChange } from './fixtures';
import { pointer } from './pointer';

let count = 0;
beforeEach(() => {
  pressGuard.quietMs = 700;
  pressGuard.surpriseMs = 2000;
  pressGuard.calmMs = 3000;
  pressGuard.letGoMs = 1000;
  vi.useFakeTimers();
  // Die nachgebildete Uhr beginnt vor jedem Test von vorn, die echte nie.
  vi.advanceTimersByTime((count += 1) * 60_000);
});
afterEach(() => {
  fireEvent.blur(window);
  cleanup();
  vi.advanceTimersByTime(2500);
  vi.useRealTimers();
});

const pass = (milliseconds: number) => act(() => vi.advanceTimersByTimeAsync(milliseconds));
const isGuarded = () => document.body.dataset.guarded !== undefined;

const tap = (place: object = {}, target?: Element) => {
  pointer('pointerDown', place, target);
  pointer('pointerUp', place, target);
};
/** Gib allem auf der Seite einen Platz. jsdom ordnet nichts an. */
const layOut = () =>
  vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockImplementation(function rectangle(
    this: HTMLElement,
  ) {
    // Wer erst misst, wenn es schon weg ist, bekommt nichts.
    return this.isConnected ? new DOMRect(300, 200, 400, 200) : new DOMRect();
  });
const inside = { clientX: 310, clientY: 390 };
const outside = { clientX: 310, clientY: 410 };

const neverAnswered: CommandSender = () => new Promise(() => undefined);
const notice: StopNotice = {
  action: 'program.stop',
  state: 'undelivered',
  retrying: true,
  reason: null,
};

describe('Drücken, wo eben noch etwas anderes war', () => {
  const dialog = () => (
    <ConfirmDialog confirmLabel="Ja" onCancel={vi.fn()} onConfirm={vi.fn()} text="?" title="?" />
  );
  /** Der Bediener drückt auf einen Knopf darin, und er verschwindet. */
  const close = (rendered: { unmount: () => void }) => {
    tap();
    rendered.unmount();
  };

  it('SAFETY: die Seite nimmt erst wieder etwas an, wenn es eine Weile ruhig war', async () => {
    // Wer auf „Stopp“ hämmert, traf nach dem Verschwinden der Tafel den Knopf darunter. Im Versuch
    // waren das eine Referenzfahrt und ein Jog.
    const rendered = render(dialog());
    tap();
    await pass(100);
    expect(isGuarded()).toBe(false);
    rendered.unmount();
    expect(isGuarded()).toBe(true);

    for (let taps = 0; taps < 8; taps += 1) {
      await pass(250);
      expect(isGuarded()).toBe(true);
      tap();
    }
    await pass(600);
    expect(isGuarded()).toBe(true);
    await pass(150);
    expect(isGuarded()).toBe(false);
  });

  it('SAFETY: so lange gilt der Schutz in Wirklichkeit', async () => {
    // Alle Tests stellen das selbst ein.
    vi.resetModules();
    const { pressGuard: original } = await import('../src/state/press-guard');
    expect(original).toEqual({ quietMs: 700, surpriseMs: 2000, calmMs: 3000, letGoMs: 1000 });
  });

  const type = () => fireEvent.keyDown(window, { key: 'Enter' });
  const hold = async () => {
    pointer('pointerDown');
    await pass(900);
    pointer('pointerUp');
  };
  it.each([
    // Eine Tafel blitzte auf, und der Finger zu ihrem „Stopp“ kam eine Sekunde später: ein Jog.
    { how: 'von selbst', duration: 2000, act: () => undefined, agoMs: 0 },
    { how: 'lange nach einem Druck', duration: 2000, act: tap, agoMs: 600 },
    { how: 'auf einen Druck hin', duration: 700, act: tap, agoMs: 300 },
    { how: 'auf einen langen Druck hin', duration: 700, act: hold, agoMs: 300 },
    { how: 'auf eine Taste hin', duration: 700, act: type, agoMs: 300 },
  ])('SAFETY: verschwindet etwas $how, gilt der Schutz $duration ms', async (vanishing) => {
    const { act: before, agoMs, duration } = vanishing;
    const rendered = render(dialog());
    await before();
    await pass(agoMs);
    rendered.unmount();
    await pass(duration - 50);
    expect(isGuarded()).toBe(true);
    await pass(100);
    expect(isGuarded()).toBe(false);
  });

  it('SAFETY: der Wechseldialog verschwindet von selbst, auch gleich nach dem Bestätigen', async () => {
    // Wer dann den Fehler sieht, greift noch nach „Programm stoppen“.
    const change = render(
      <ToolChangeDialog
        inProgram
        onStop={vi.fn()}
        pending={pendingToolChange}
        sendCommand={neverAnswered}
      />,
    );
    close(change);
    await pass(1950);
    expect(isGuarded()).toBe(true);
    await pass(100);
    expect(isGuarded()).toBe(false);
  });

  it('SAFETY: was danach jemand selbst schließt, verkürzt den Schutz nicht', async () => {
    const [first, second] = [render(dialog()), render(dialog())];
    first.unmount();
    await pass(100);
    close(second);
    await pass(1950);
    expect(isGuarded()).toBe(true);
    await pass(100);
    expect(isGuarded()).toBe(false);
    // Danach ist das vergessen.
    close(render(dialog()));
    await pass(750);
    expect(isGuarded()).toBe(false);
  });

  it('hält niemanden auf, der längst woanders weiterarbeitet', async () => {
    layOut();
    close(render(dialog()));
    for (let taps = 0; taps < 2; taps += 1) {
      await pass(300);
      expect(isGuarded()).toBe(true);
      tap(outside);
    }
    await pass(150);
    expect(isGuarded()).toBe(false);
  });

  it('SAFETY: wer dort weiterdrückt, wo der Dialog lag, trifft nichts', async () => {
    layOut();
    close(render(dialog()));
    for (let taps = 0; taps < 8; taps += 1) {
      await pass(300);
      expect(isGuarded()).toBe(true);
      tap(inside);
    }
    await pass(750);
    expect(isGuarded()).toBe(false);
  });

  it('SAFETY: verschwindet mehreres nacheinander, gilt der Schutz überall dort', async () => {
    // Die Tafel geht, der Stopp kommt an, und gleich danach geht der Hinweis dazu.
    let place = new DOMRect(300, 200, 400, 200);
    vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockImplementation(() => place);
    const [first, second] = [render(dialog()), render(dialog())];
    close(first);
    await pass(400);
    place = new DOMRect(0, 0, 1280, 100);
    second.unmount();
    // Der Schutz beginnt von vorn und endet nicht schon mit dem ersten.
    await pass(400);
    expect(isGuarded()).toBe(true);
    for (let taps = 0; taps < 5; taps += 1) {
      tap(inside);
      await pass(300);
      expect(isGuarded()).toBe(true);
    }
    await pass(500);
    expect(isGuarded()).toBe(false);

    // War es einmal ruhig, zählt die alte Stelle nicht mehr.
    close(render(dialog()));
    await pass(600);
    tap(inside);
    await pass(150);
    expect(isGuarded()).toBe(false);
  });

  it('SAFETY: ein Finger, der schon lag, zählt überall', async () => {
    layOut();
    const rendered = render(dialog());
    pointer('pointerDown', outside);
    rendered.unmount();
    await pass(3000);
    expect(isGuarded()).toBe(true);
    pointer('pointerUp', outside);
    await pass(600);
    expect(isGuarded()).toBe(true);
    await pass(150);
    expect(isGuarded()).toBe(false);
  });

  it('SAFETY: auch der zweite Finger zählt', async () => {
    const rendered = render(dialog());
    pointer('pointerDown');
    pointer('pointerDown', { pointerId: 2, isPrimary: false });
    rendered.unmount();
    pointer('pointerUp');
    await pass(3000);
    expect(isGuarded()).toBe(true);
    pointer('pointerUp', { pointerId: 2, isPrimary: false });
    await pass(750);
    expect(isGuarded()).toBe(false);
  });

  it('sagt, warum ein Druck nichts bewirkt, aber nicht, wenn er anhält', async () => {
    render(<StopButton onStop={vi.fn()}>Stopp</StopButton>);
    render(dialog()).unmount();
    expect(document.body.dataset.guarded).toBe('true');
    pointer('pointerDown', {}, screen.getByRole('button', { name: 'Stopp' }));
    pointer('pointerUp');
    expect(document.body.dataset.guarded).toBe('true');
    tap();
    expect(document.body.dataset.guarded).toBe('pressed');
  });

  it.each([
    ['die Tafel', <ConnectionLost key="" measuredAt={0} onStop={vi.fn()} />],
    [
      'der Dialog nach dem Stopp',
      <AfterStop key="" activity="idle" onClose={vi.fn()} onStop={vi.fn()} />,
    ],
    [
      'der Antastdialog',
      <ProbeDialog
        key=""
        kind="edge"
        messages={[]}
        onClose={vi.fn()}
        sendCommand={neverAnswered}
        status={baseStatus}
      />,
    ],
    ['die Anmeldung', <AccessDialog key="" lastRole={null} onAuthenticate={vi.fn()} />],
    [
      'der Startdialog',
      <StartDialog key="" canStart onClose={vi.fn()} program={null} sendCommand={neverAnswered} />,
    ],
    [
      'der Werkzeugwechsel',
      <ToolChangeDialog
        inProgram
        key=""
        onStop={vi.fn()}
        pending={pendingToolChange}
        sendCommand={neverAnswered}
      />,
    ],
    [
      'der Hinweis zum Stopp',
      <StopNoticeBar
        key=""
        needsLogin={false}
        notice={notice}
        onDismiss={vi.fn()}
        onStop={vi.fn()}
      />,
    ],
  ])('SAFETY: das gilt auch, wenn %s verschwindet', async (_name, layer) => {
    const rendered = render(layer);
    await pass(1000);
    expect(isGuarded()).toBe(false);
    rendered.unmount();
    expect(isGuarded()).toBe(true);
  });

  it('SAFETY: ein Finger, der noch liegt, klickt nichts an, was darunter zum Vorschein kommt', async () => {
    const rendered = render(dialog());
    pointer('pointerDown');
    rendered.unmount();
    await pass(5000);
    expect(isGuarded()).toBe(true);

    pointer('pointerUp');
    await pass(600);
    expect(isGuarded()).toBe(true);
    await pass(150);
    expect(isGuarded()).toBe(false);
  });

  it.each([
    ['außerhalb des Fensters losgelassen', () => pointer('pointerMove', { pointerType: 'mouse' })],
    ['das Fenster verlassen', () => fireEvent.blur(window)],
    ['neu gedrückt', () => pointer('pointerDown', { pointerId: 2, pointerType: 'mouse' })],
    ['die Seite gerollt', () => pointer('pointerCancel')],
  ])('bleibt nicht für immer gesperrt, wenn jemand %s hat', async (_case, happens) => {
    const rendered = render(dialog());
    pointer('pointerDown', { pointerType: 'mouse', buttons: 1 });
    rendered.unmount();
    happens();
    pointer('pointerUp', { pointerId: 2, pointerType: 'mouse' });
    await pass(800);
    expect(isGuarded()).toBe(false);
  });
});

describe('Loslassen', () => {
  const touch = (name: 'touchStart' | 'touchEnd', target: Element) => {
    const event = createEvent[name](target);
    const touches = [{ identifier: 1, target, clientX: 5, clientY: 5 }];
    Object.defineProperty(event, 'changedTouches', { value: touches });
    fireEvent(target, event);
    return event;
  };
  const pause = () => screen.getByRole('button', { name: de.execute.pause });
  const page = (dialog: ReactNode) => (
    <>
      <main>
        <button type="button">Fortsetzen</button>
        <StopButton onStop={vi.fn()}>{de.execute.pause}</StopButton>
      </main>
      {dialog}
    </>
  );
  const change = (
    <ToolChangeDialog
      inProgram
      onStop={vi.fn()}
      pending={pendingToolChange}
      sendCommand={neverAnswered}
    />
  );
  const lieBelow = (element: Element) =>
    vi.spyOn(document, 'elementFromPoint').mockReturnValue(element);
  afterEach(() => vi.restoreAllMocks());

  it('SAFETY: hält nichts an, was erst zum Vorschein kam, weil der Dialog verschwunden ist', () => {
    // Der Browser klickt auf das, was beim Loslassen unter dem Finger liegt. Nach jedem Bestätigen
    // stand das Programm gleich wieder, denn dort lag „Pause“.
    const { rerender } = render(page(change));
    const inserted = screen.getByRole('button', { name: /ist eingesetzt/ });
    touch('touchStart', inserted);
    rerender(page(null));
    lieBelow(pause());

    expect(touch('touchEnd', inserted).defaultPrevented).toBe(true);
  });

  it('SAFETY: hält auch nichts an, was sich unter dem Finger auf die Seite gelegt hat', () => {
    const { rerender } = render(page(null));
    const resting = screen.getByRole('main');
    touch('touchStart', resting);
    rerender(page(change));
    lieBelow(screen.getByRole('button', { name: de.toolChange.stop }));

    expect(touch('touchEnd', resting).defaultPrevented).toBe(true);
  });

  it.each([
    ['trifft', pause],
    // Der Browser zählt das Loslassen. Ohne ihn verpuffte der Druck.
    ['knapp verfehlt hat', () => screen.getByRole('button', { name: 'Fortsetzen' })],
  ])('SAFETY: lässt jeden Druck gelten, der „Stopp“ %s', (_case, find) => {
    render(page(null));
    touch('touchStart', find());
    lieBelow(pause());
    expect(touch('touchEnd', find()).defaultPrevented).toBe(false);
  });

  it('mischt sich bei allem anderen nicht ein', () => {
    const { rerender } = render(page(change));
    const inserted = screen.getByRole('button', { name: /ist eingesetzt/ });
    touch('touchStart', inserted);
    rerender(page(null));
    lieBelow(screen.getByRole('button', { name: 'Fortsetzen' }));
    expect(touch('touchEnd', inserted).defaultPrevented).toBe(false);
  });
});

describe('„Stopp“ bleibt kurz stehen', () => {
  const stop = vi.fn();
  const page = (layers: ReactNode) => (
    <>
      {layers}
      <RemainingStops onStop={stop} />
    </>
  );
  const lost = (key: string) => <ConnectionLost key={key} measuredAt={null} onStop={vi.fn()} />;
  const remaining = () => screen.queryAllByRole('button', { name: 'Stopp' });
  beforeEach(() => stop.mockClear());

  it('SAFETY: sichtbar, genau dort, wo es lag, und so lange, wie es wirkt', async () => {
    layOut();
    const { rerender } = render(page(lost('eins')));
    rerender(page(null));

    const [button] = remaining();
    expect(button).toHaveStyle({ left: '300px', top: '200px', width: '400px', height: '200px' });
    tap({}, button);
    expect(stop).toHaveBeenCalledTimes(1);

    // Wer daneben drückt, verlängert nur den Schutz der Seite. Im Versuch brach noch 7 s später ein
    // Wischen das Programm ab.
    for (let presses = 0; presses < 3; presses += 1) {
      expect(remaining()).toHaveLength(1);
      await pass(600);
      tap(inside);
    }
    await pass(250);
    expect(isGuarded()).toBe(true);
    expect(remaining()).toHaveLength(0);
    tap(inside);
    expect(stop).toHaveBeenCalledTimes(1);
  });

  it('SAFETY: jedes, wenn mehreres nacheinander verschwindet', async () => {
    layOut();
    const { rerender } = render(page([lost('eins'), lost('zwei')]));
    rerender(page([lost('zwei')]));
    await pass(1000);
    rerender(page(null));
    expect(remaining()).toHaveLength(2);
    await pass(1100);
    expect(remaining()).toHaveLength(1);
    await pass(1000);
    expect(remaining()).toHaveLength(0);
  });

  it('nur, solange der Bildschirm gleich breit bleibt', () => {
    // Nach dem Drehen läge es woanders, zum Teil außerhalb des Bilds.
    layOut();
    const { rerender } = render(page(lost('eins')));
    rerender(page(null));
    act(() => void fireEvent(window, new Event('resize')));
    expect(remaining()).toHaveLength(1);
    vi.stubGlobal('innerWidth', window.innerWidth + 300);
    act(() => void fireEvent(window, new Event('resize')));
    vi.unstubAllGlobals();
    expect(remaining()).toHaveLength(0);
  });

  it('nur, wenn es von selbst verschwand', () => {
    const { rerender } = render(
      page(<AfterStop activity="idle" onClose={vi.fn()} onStop={stop} />),
    );
    expect(remaining()).toHaveLength(1);
    rerender(page(null));
    expect(remaining()).toHaveLength(0);
  });
});

describe('Bestätigen, was eben erst erschienen ist', () => {
  it('SAFETY: was kurz weg war, ist wieder neu', async () => {
    const hook = renderHook(({ shown }) => useSettled(shown), {
      initialProps: { shown: 'eins' as string | null },
    });
    await pass(750);
    expect(hook.result.current).toBe(true);
    for (const between of ['zwei', null]) {
      hook.rerender({ shown: between });
      expect(hook.result.current).toBe(false);
      await pass(100);
      hook.rerender({ shown: 'eins' });
      expect(hook.result.current).toBe(false);
      await pass(750);
      expect(hook.result.current).toBe(true);
    }
  });

  it('SAFETY: eine Rückfrage nimmt den zweiten Druck eines Doppeltipps nicht an', async () => {
    // Auf kleinen Bildschirmen liegt „Löschen“ in der Liste genau unter „Löschen“ in der Rückfrage.
    const onConfirm = vi.fn();
    render(
      <ConfirmDialog
        confirmLabel="Ja"
        onCancel={vi.fn()}
        onConfirm={onConfirm}
        text="?"
        title="?"
      />,
    );
    const yes = screen.getByRole('button', { name: 'Ja' });
    tap();
    fireEvent.click(yes);
    await pass(300);
    tap();
    fireEvent.click(yes);
    expect(onConfirm).not.toHaveBeenCalled();
    // Und mit der Eingabetaste, die den Dialog geöffnet hat, bestätigt ihn auch niemand.
    expect(yes).not.toHaveFocus();
    expect(screen.getByRole('dialog')).toHaveFocus();

    await pass(750);
    fireEvent.click(yes);
    expect(onConfirm).toHaveBeenCalledTimes(1);
  });

  it.each([
    [
      'die Bedienung nach „Stopp“ freigeben',
      de.afterStop.close,
      { everyMs: 300, quietMs: 700 },
      <AfterStop key="" activity="idle" onClose={vi.fn()} onStop={vi.fn()} />,
    ],
    [
      // Am Telefon war die Warnung sonst nach jedem zweiten Druck weg, ungelesen.
      'einen Hinweis zum Stopp wegnehmen, auch nicht einmal je Sekunde',
      de.stopNotice.dismiss,
      { everyMs: 1000, quietMs: 3000 },
      <StopNoticeBar
        key=""
        needsLogin={false}
        notice={{ ...notice, state: 'refused', retrying: false }}
        onDismiss={vi.fn()}
        onStop={vi.fn()}
      />,
    ],
  ])(
    'SAFETY: wer weiter auf „Stopp“ drückt, kann nicht %s',
    async (_case, name, { everyMs, quietMs }, layer) => {
      render(layer);
      for (let taps = 0; taps < 5; taps += 1) {
        tap();
        await pass(everyMs);
        expect(screen.getByRole('button', { name })).toBeDisabled();
        expect(screen.getByRole('button', { name: de.execute.stop })).toBeEnabled();
      }
      await pass(quietMs - everyMs - 50);
      expect(screen.getByRole('button', { name })).toBeDisabled();
      await pass(100);
      expect(screen.getByRole('button', { name })).toBeEnabled();
    },
  );
});

describe('Weiterdrücken nach „Stopp“', () => {
  const stopOf = () => screen.getByRole('button', { name: de.execute.stop });

  it('SAFETY: jeder Druck hält an, auch neben dem Knopf, bis der Bediener sich beruhigt', async () => {
    // „Programm stoppen“ im Dialog lag woanders als „Stopp“ auf der Tafel. Einer von sechs kam an.
    const onStop = vi.fn();
    render(<AfterStop activity="idle" onClose={vi.fn()} onStop={onStop} />);
    const text = screen.getByText(de.afterStop.hint);
    for (let taps = 1; taps <= 4; taps += 1) {
      await pass(1000);
      tap({}, text);
      expect(onStop).toHaveBeenCalledTimes(taps);
    }
    // Der Knopf selbst zählt nicht doppelt, und „Zurück“ hält nichts an.
    tap({}, stopOf());
    expect(onStop).toHaveBeenCalledTimes(5);
    tap({}, screen.getByRole('button', { name: de.afterStop.close }));
    expect(onStop).toHaveBeenCalledTimes(5);

    await pass(3050);
    tap({}, text);
    expect(onStop).toHaveBeenCalledTimes(5);
    tap({}, stopOf());
    expect(onStop).toHaveBeenCalledTimes(6);
  });

  it('auf „Keine Verbindung“ hält nur der Knopf an, sonst bräche jede Berührung etwas ab', () => {
    const onStop = vi.fn();
    render(<ConnectionLost measuredAt={0} onStop={onStop} />);
    tap({}, screen.getByText(de.connectionLost.hint));
    expect(onStop).not.toHaveBeenCalled();
    tap({}, stopOf());
    expect(onStop).toHaveBeenCalledTimes(1);
  });
});

describe('Zwei Werkzeugwechsel kurz nacheinander', () => {
  const sendCommand = vi.fn<CommandSender>().mockResolvedValue(acceptedResponse('x'));
  const change = (event_id: string) => (
    <ToolChangeDialog
      inProgram
      key={event_id}
      onStop={vi.fn()}
      pending={{ ...pendingToolChange, event_id }}
      sendCommand={sendCommand}
    />
  );
  const goOn = () => screen.getByRole('button', { name: /^T2 ist eingesetzt/ });

  it('SAFETY: wer den Finger liegen lässt, bestätigt nicht auch den nächsten, ungelesen', async () => {
    const rendered = render(change('eins'));
    // Der Dialog kommt von selbst, vielleicht unter einer Hand, die woandershin wollte.
    await pass(1950);
    expect(goOn()).toBeDisabled();
    await pass(100);
    expect(goOn()).toBeEnabled();
    pointer('pointerDown', { buttons: 1 }, goOn());
    await pass(1300);
    rendered.rerender(change('zwei'));
    // „Programm stoppen“ geht dagegen immer.
    expect(screen.getByRole('button', { name: de.toolChange.stop })).toBeEnabled();
    await pass(1950);
    expect(goOn()).toBeDisabled();
    await pass(3000);
    pointer('pointerUp', { buttons: 0 }, goOn());

    // Auch wer weiter hämmert, bestätigt nichts.
    for (let taps = 0; taps < 10; taps += 1) {
      tap({ buttons: 1 }, goOn());
      await pass(300);
    }
    expect(sendCommand.mock.calls).toEqual([
      ['tool_change.confirm', { event_id: 'eins', tool: 2 }],
    ]);
  });
});
