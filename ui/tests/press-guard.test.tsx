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
import { ConfirmDialog } from '../src/components/confirm-dialog';
import { ConnectionLost } from '../src/components/connection-lost';
import { StartDialog } from '../src/components/start-dialog';
import { Stop } from '../src/components/stop';
import { StopButton } from '../src/components/stop-button';
import { StopNoticeBar } from '../src/components/stop-notice';
import { ToolChangeDialog } from '../src/components/tool-change-dialog';
import { ProbingDialog } from '../src/features/probing/probing-dialog';
import type { CommandSender } from '../src/features/setup/use-continuous-jog';
import { de } from '../src/i18n/de';
import { pressGuard, useSettled } from '../src/state/press-guard';
import type { StopNotice } from '../src/state/stop-courier';
import { acceptedResponse, baseStatus, pendingToolChange } from './fixtures';
import { expectTextFocused } from './focus';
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
    // Wer dann noch drückt, meinte den Dialog.
    const change = render(
      <ToolChangeDialog pending={pendingToolChange} sendCommand={neverAnswered} />,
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
    ['die Tafel', <ConnectionLost key="" measuredAt={0} />],
    [
      'der Antastdialog',
      <ProbingDialog
        key=""
        kinds={['edge']}
        onClose={vi.fn()}
        question={de.probing.choose}
        sendCommand={neverAnswered}
        status={baseStatus}
        title={de.probing.title}
      />,
    ],
    [
      'die Anmeldung',
      <AccessDialog
        key=""
        login={{ method: 'access_key', refusal: null, lockedUntil: null, retries: false }}
        onAuthenticate={vi.fn()}
        onType={vi.fn()}
        typed=""
        wasLoggedIn={false}
      />,
    ],
    [
      'der Startdialog',
      <StartDialog key="" canStart onClose={vi.fn()} program={null} sendCommand={neverAnswered} />,
    ],
    [
      'der Werkzeugwechsel',
      <ToolChangeDialog key="" pending={pendingToolChange} sendCommand={neverAnswered} />,
    ],
    [
      'der Hinweis zum Stopp',
      <StopNoticeBar key="" needsLogin={false} notice={notice} onDismiss={vi.fn()} />,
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
  const change = <ToolChangeDialog pending={pendingToolChange} sendCommand={neverAnswered} />;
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
    rerender(page(<StopButton onStop={vi.fn()}>Antasten abbrechen</StopButton>));
    lieBelow(screen.getByRole('button', { name: 'Antasten abbrechen' }));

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
    expectTextFocused(screen.getByRole('dialog'));

    await pass(750);
    fireEvent.click(yes);
    expect(onConfirm).toHaveBeenCalledTimes(1);
  });

  it('SAFETY: wer weiter auf „Stopp“ drückt, nimmt den Hinweis dazu nicht ungelesen weg', async () => {
    // Am Telefon war die Warnung sonst nach jedem zweiten Druck weg.
    const refused = { ...notice, state: 'refused', retrying: false } as const;
    render(<StopNoticeBar needsLogin={false} notice={refused} onDismiss={vi.fn()} />);
    const read = () => screen.getByRole('button', { name: de.stopNotice.dismiss });
    for (let taps = 0; taps < 5; taps += 1) {
      tap();
      await pass(1000);
      expect(read()).toBeDisabled();
    }
    await pass(1950);
    expect(read()).toBeDisabled();
    await pass(100);
    expect(read()).toBeEnabled();
  });
});

describe('Weiterdrücken nach „Stopp“', () => {
  const onStop = vi.fn();
  const press = () => {
    fireEvent.keyDown(screen.getByRole('button', { name: de.stop.label }), { key: 'Enter' });
  };
  beforeEach(() => onStop.mockClear());

  it('SAFETY: Danach nimmt die Seite kurz nichts anderes an', async () => {
    render(<Stop isUnderway={false} onStop={onStop} />);
    press();
    expect(onStop).toHaveBeenCalledTimes(1);
    expect(isGuarded()).toBe(true);
    await pass(650);
    expect(isGuarded()).toBe(true);
    await pass(100);
    expect(isGuarded()).toBe(false);
  });

  it.each([
    ['darauf', inside, 7],
    // Der fünfte Druck, 30 px zu tief, führte die MDI-Zeile aus.
    ['daneben', outside, 1],
  ])('SAFETY: und zwar, solange jemand weiter %s drückt', async (_where, place, stops) => {
    layOut();
    render(<Stop isUnderway={false} onStop={onStop} />);
    press();
    for (let taps = 0; taps < 6; taps += 1) {
      await pass(400);
      expect(isGuarded()).toBe(true);
      const stop = screen.getByRole('button', { name: de.stop.label });
      tap(place, place === inside ? stop : document.body);
    }
    expect(onStop).toHaveBeenCalledTimes(stops);
    await pass(750);
    expect(isGuarded()).toBe(false);
  });

  it('SAFETY: auch keine Taste, die etwas auslöst oder eine Achse fährt', async () => {
    // Nach Esc traf die nächste Taste den Knopf, der gerade den Fokus hatte.
    const onKey = vi.fn();
    render(<Stop isUnderway={false} onStop={onStop} />);
    render(
      <div onKeyDown={onKey}>
        <button>Einschalten</button>
        <input aria-label="MDI" />
        <input aria-label="Kennwort" type="password" />
        <textarea aria-label="Code" />
      </div>,
    );
    const target = (role: string, name: string) => screen.getByRole(role, { name });
    /** Ob die Taste dort ankommt und der Browser tut, was sie sonst bewirkt. */
    const works = (key: string, element: Element) => {
      onKey.mockClear();
      const isLeft = fireEvent.keyDown(element, { key });
      expect(onKey.mock.calls.length).toBe(isLeft ? 1 : 0);
      return isLeft;
    };
    const acting = ['Enter', ' ', 'ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight'];
    const button = target('button', 'Einschalten');
    for (const key of acting) expect(works(key, button), key).toBe(true);

    fireEvent.keyDown(document.body, { key: 'Escape' });
    expect(isGuarded()).toBe(true);
    for (const key of [...acting, 'PageUp', 'PageDown']) {
      expect(works(key, button), key).toBe(false);
    }
    expect(document.body.dataset.guarded).toBe('pressed');
    // Schreiben geht weiter, nur ausführen nicht.
    const line = target('textbox', 'MDI');
    for (const key of ['G', ' ', 'ArrowLeft']) expect(works(key, line), key).toBe(true);
    expect(works('Enter', line)).toBe(false);
    // Ein verschlucktes Leerzeichen sieht im Kennwort niemand.
    const password = screen.getByLabelText('Kennwort');
    expect(works(' ', password)).toBe(true);
    expect(works('Enter', password)).toBe(false);
    expect(works('Enter', target('textbox', 'Code'))).toBe(true);
    // Und „Stopp“ geht immer.
    const before = onStop.mock.calls.length;
    fireEvent.keyDown(screen.getByRole('button', { name: de.stop.label }), { key: 'Enter' });
    expect(onStop).toHaveBeenCalledTimes(before + 1);

    await pass(400);
    works('Enter', button);
    await pass(650);
    expect(isGuarded()).toBe(true);
    await pass(100);
    expect(works('Enter', button)).toBe(true);
  });
});

describe('Die Leertaste nach „Stopp“', () => {
  it('SAFETY: löst beim Loslassen nichts mehr aus, eine Bedienhilfe am „Stopp“ schon', async () => {
    // Der Browser klickt erst dann. Eine MDI-Zeile fuhr 0,3 s nach dem „Stopp“ los.
    const [onStop, onClick] = [vi.fn(), vi.fn()];
    render(<Stop isUnderway={false} onStop={onStop} />);
    render(
      <>
        <button onClick={onClick}>Ausführen</button>
        <input aria-label="Bestätigt" type="checkbox" />
      </>,
    );
    const run = screen.getByRole('button', { name: 'Ausführen' });
    const check = screen.getByRole('checkbox');
    fireEvent.click(run, { detail: 0 });
    expect(onClick).toHaveBeenCalledTimes(1);

    fireEvent.keyDown(document.body, { key: 'Escape' });
    fireEvent.click(run, { detail: 0 });
    fireEvent.click(check, { detail: 0 });
    expect(onClick).toHaveBeenCalledTimes(1);
    expect(check).not.toBeChecked();
    fireEvent.click(screen.getByRole('button', { name: de.stop.label }), { detail: 0 });
    expect(onStop).toHaveBeenCalledTimes(2);

    await pass(750);
    fireEvent.click(run, { detail: 0 });
    expect(onClick).toHaveBeenCalledTimes(2);
  });
});

describe('Zwei Werkzeugwechsel kurz nacheinander', () => {
  const sendCommand = vi.fn<CommandSender>().mockResolvedValue(acceptedResponse('x'));
  const change = (event_id: string) => (
    <ToolChangeDialog
      key={event_id}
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
