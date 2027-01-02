import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import type { Axis, Position, StatusData, StatusFields } from '../src/api/protocol';
import { homingSteps } from '../src/features/setup/homing-steps';
import type { CommandSender } from '../src/features/setup/use-continuous-jog';
import { useJogChoice } from '../src/features/setup/use-jog-choice';
import { de } from '../src/i18n/de';
import type { SetupActionAvailability } from '../src/state/action-availability';
import { pressGuard } from '../src/state/press-guard';
import { SetupView } from '../src/views/setup-view';
import {
  baseStatus,
  cardStatus,
  probeStatus,
  rejectedResponse,
  withoutField,
  withResult,
} from './fixtures';
import { expectTextFocused } from './focus';
import { pointer } from './pointer';

const available: SetupActionAvailability = {
  connected: true,
  enable: true,
  disable: true,
  home: true,
  leaveLimit: false,
  enterSetup: true,
  setupStep: true,
  park: true,
  jog: true,
  step: true,
  jogStop: true,
  wcs: true,
  measure: true,
  override: true,
};

function acceptedCommand() {
  return Promise.resolve({
    v: 1 as const,
    type: 'command.response' as const,
    id: 'test',
    status: 'accepted' as const,
  });
}

const sendCommand = vi.fn<CommandSender>();
/** Die Ansicht mit ihrer Wahl, wie die App sie zusammensetzt. */
function View({
  availability,
  onMeasure,
  onZero,
  status,
}: {
  availability: SetupActionAvailability;
  onMeasure?: (from: Position) => void;
  onZero?: () => void;
  status: StatusData | null;
}) {
  const choice = useJogChoice(status);
  return (
    <SetupView
      availability={availability}
      choice={choice}
      onMeasure={onMeasure}
      onZero={onZero}
      sendCommand={sendCommand}
      status={status}
    />
  );
}
const view = (availability = available, status: StatusData | null = baseStatus) => (
  <View availability={availability} status={status} />
);
const button = (name: string | RegExp) => screen.getByRole('button', { name });
const choose = (name: string) => fireEvent.click(button(name));
const jogKey = (axis: string, direction: string) => button(new RegExp(`^${axis} ${direction}`));
const keySwitch = () => button(new RegExp(de.setup.keyJog));
const isOn = () => keySwitch().getAttribute('aria-pressed') === 'true';
const right = { code: 'ArrowRight', key: 'ArrowRight' };
const down = { code: 'PageDown', key: 'PageDown' };
/** Drücke eine Taste dort, wo der Fokus ist. */
const press = (key: object) => fireEvent.keyDown(document.activeElement ?? document.body, key);
const actions = () => sendCommand.mock.calls.map(([action]) => action);

beforeEach(() => {
  sendCommand.mockReset().mockImplementation(acceptedCommand);
});
afterEach(() => {
  fireEvent.blur(window); // Kein Finger bleibt liegen.
  cleanup();
  vi.useRealTimers();
});

describe('Tastenkreuz', () => {
  it('SAFETY: nennt auf jeder Taste die Achse und die Richtung, in die sie fährt', () => {
    // Wörtlich und nicht aus der Sprachdatei: Vertauscht jemand sie dort, fällt es sonst nicht auf.
    render(view());
    const keys = [
      ['X+', 'x', 'plus'],
      ['X−', 'x', 'minus'],
      ['Y+', 'y', 'plus'],
      ['Y−', 'y', 'minus'],
      ['Z+', 'z', 'plus'],
      ['Z−', 'z', 'minus'],
    ] as const;
    for (const [text, axis, direction] of keys) {
      const key = screen.getByText(text).closest('button')!;
      expect(key.dataset.place).toBe(`${axis}-${direction}`);
      sendCommand.mockClear();
      fireEvent.click(key);
      expect(sendCommand).toHaveBeenCalledExactlyOnceWith(
        'jog.increment',
        expect.objectContaining({ axis, direction }),
      );
    }
  });

  it('SAFETY: fährt zuerst Schritte von 0,1 mm und mit einem Zehntel der Grenze im Profil', () => {
    render(view());
    fireEvent.click(jogKey('X', 'plus'));
    fireEvent.click(jogKey('Z', 'minus'));
    expect(sendCommand.mock.calls).toEqual([
      ['jog.increment', { axis: 'x', direction: 'plus', distance_mm: 0.1, velocity_mm_min: 600 }],
      ['jog.increment', { axis: 'z', direction: 'minus', distance_mm: 0.1, velocity_mm_min: 300 }],
    ]);
  });

  it.each([
    ['0,01 mm', 0.01],
    ['0,1 mm', 0.1],
    ['1 mm', 1],
  ])('fährt mit „%s“ genau so weit und sagt es auf jeder Taste', (name, distance_mm) => {
    render(view());
    choose(name);
    expect(button(name)).toHaveAttribute('aria-pressed', 'true');
    for (const axis of ['X', 'Y', 'Z']) {
      expect(jogKey(axis, 'plus')).toHaveTextContent(name);
      expect(jogKey(axis, 'minus')).toHaveTextContent(name);
    }
    fireEvent.click(jogKey('Y', 'minus'));
    expect(sendCommand).toHaveBeenCalledExactlyOnceWith(
      'jog.increment',
      expect.objectContaining({ axis: 'y', direction: 'minus', distance_mm }),
    );
  });

  it.each([
    ['50 %', 3000, 1500],
    ['100 %', 6000, 3000],
  ])('fährt mit %s der Grenze, die das Profil je Achse nennt', (name, forX, forZ) => {
    render(view());
    choose(name);
    fireEvent.click(jogKey('X', 'plus'));
    fireEvent.click(jogKey('Z', 'plus'));
    const speeds = sendCommand.mock.calls.map(([, params]) => params.velocity_mm_min);
    expect(speeds).toEqual([forX, forZ]);
    // Die Zahlen stehen auch da.
    expect(screen.getByText('Z', { selector: 'dt' }).nextSibling).toHaveTextContent(String(forZ));
  });

  it('SAFETY: beginnt nach jedem Einschalten wieder langsam, die Schrittweite bleibt', () => {
    // Der nächste an der Maschine weiß nicht, was der vorige gewählt hat (B-45).
    const rendered = render(view());
    choose('100 %');
    choose('1 mm');
    rendered.rerender(view(available, { ...baseStatus, machine_state: 'off' }));
    rendered.rerender(view());
    expect(button('10 %')).toHaveAttribute('aria-pressed', 'true');
    expect(button('1 mm')).toHaveAttribute('aria-pressed', 'true');
  });

  it('SAFETY: fährt „Dauernd“ nur, solange jemand drückt', () => {
    render(view());
    choose(de.setup.hold);
    const key = jogKey('X', 'plus');
    expect(key).toHaveTextContent(de.setup.hold);
    fireEvent.pointerDown(key);
    expect(sendCommand).toHaveBeenLastCalledWith('jog.start', {
      axis: 'x',
      direction: 'plus',
      velocity_mm_min: 600,
    });
    fireEvent.pointerUp(key);
    expect(sendCommand).toHaveBeenLastCalledWith('jog.stop', { axis: 'x' });
    // Ein Klick danach ist kein Schritt.
    fireEvent.click(key);
    expect(actions()).toEqual(['jog.start', 'jog.stop']);
  });

  it('SAFETY: ist gesperrt, solange die Grenzen aus dem Profil nicht zu lesen sind', () => {
    render(view(available, withoutField('axes')));
    for (const axis of ['X', 'Y', 'Z']) expect(jogKey(axis, 'plus')).toBeDisabled();
  });

  it.each<[string, Partial<SetupActionAvailability>, string, boolean]>([
    ['Schritte gesperrt sind', { step: false }, '0,1 mm', false],
    ['nur dauerndes Fahren gesperrt ist', { jog: false }, '0,1 mm', true],
    ['dauerndes Fahren gesperrt ist', { jog: false }, 'Dauernd', false],
    ['nur Schritte gesperrt sind', { step: false }, 'Dauernd', true],
  ])('lässt sich drücken, wenn %s: %o, %s: %s', (_case, changes, step, isEnabled) => {
    render(view({ ...available, ...changes }));
    choose(step);
    if (isEnabled) expect(jogKey('X', 'plus')).toBeEnabled();
    else expect(jogKey('X', 'plus')).toBeDisabled();
  });

  it('SAFETY: bleibt bei einer Achse bedienbar, die gerade fährt', () => {
    // Der Service nennt dann „Joggen“, und Schritte sind gesperrt. Loslassen muss trotzdem wirken.
    const rendered = render(view());
    choose(de.setup.hold);
    fireEvent.pointerDown(jogKey('X', 'plus'));
    rendered.rerender(view({ ...available, jog: false, step: false }));
    expect(jogKey('X', 'plus')).toBeEnabled();
    expect(jogKey('Y', 'plus')).toBeDisabled();
    fireEvent.pointerUp(jogKey('X', 'plus'));
    expect(actions()).toEqual(['jog.start', 'jog.stop']);
  });

  it('SAFETY: hält beim Loslassen an, auch wenn die Grenzen inzwischen unlesbar sind', () => {
    const rendered = render(view());
    choose(de.setup.hold);
    fireEvent.pointerDown(jogKey('X', 'plus'));
    rendered.rerender(view(available, withoutField('axes')));
    fireEvent.pointerUp(jogKey('X', 'plus'));
    expect(actions()).toEqual(['jog.start', 'jog.stop']);
  });

  it('SAFETY: Was eine Taste tut, ändert sich nicht, solange sie jemand hält', () => {
    // Sonst führe der Klick nach dem Loslassen noch einen Schritt.
    render(view());
    choose(de.setup.hold);
    fireEvent.pointerDown(jogKey('X', 'plus'));
    for (const name of ['1 mm', '100 %']) expect(button(name)).toBeDisabled();
    fireEvent.pointerUp(jogKey('X', 'plus'));
    for (const name of ['1 mm', '100 %']) expect(button(name)).toBeEnabled();
  });
});

describe('Fahren mit Tasten', () => {
  const switchOn = (step: string = de.setup.hold) => {
    choose(step);
    fireEvent.click(keySwitch());
    expect(isOn()).toBe(true);
    expect(keySwitch()).toHaveFocus();
  };

  it('SAFETY: bewegt nichts, solange es nicht eingeschaltet ist', () => {
    render(view());
    for (const target of [document.body, button('G54'), keySwitch()]) {
      fireEvent.keyDown(target, right);
      fireEvent.keyDown(target, down);
      fireEvent.keyUp(target, right);
    }
    expect(sendCommand).not.toHaveBeenCalled();
  });

  it.each([
    ['ArrowLeft', 'x', 'minus', 600],
    ['ArrowRight', 'x', 'plus', 600],
    ['ArrowUp', 'y', 'plus', 600],
    ['ArrowDown', 'y', 'minus', 600],
    ['PageUp', 'z', 'plus', 300],
    ['PageDown', 'z', 'minus', 300],
  ])(
    'SAFETY: fährt mit „%s“ %s %s, solange die Taste gehalten wird',
    (name, axis, direction, velocity_mm_min) => {
      render(view());
      switchOn();
      const key = { code: name, key: name };
      // Verhindert ist nur das Rollen der Seite.
      expect(press(key)).toBe(false);
      expect(press({ ...key, repeat: true })).toBe(false);
      fireEvent.keyUp(window, key);

      expect(sendCommand.mock.calls).toEqual([
        ['jog.start', { axis, direction, velocity_mm_min }],
        ['jog.stop', { axis }],
      ]);
    },
  );

  it('tut mit einer Schrittweite dasselbe wie das Tastenkreuz, auch wenn die Taste liegen bleibt', () => {
    render(view());
    switchOn('1 mm');
    press(down);
    press({ ...down, repeat: true });
    expect(sendCommand).toHaveBeenCalledExactlyOnceWith('jog.increment', {
      axis: 'z',
      direction: 'minus',
      distance_mm: 1,
      velocity_mm_min: 300,
    });
  });

  it.each(['ctrlKey', 'altKey', 'metaKey', 'shiftKey'])(
    'SAFETY: überlässt Pfeiltasten mit %s dem Browser',
    (name) => {
      render(view());
      switchOn();
      expect(press({ ...right, [name]: true })).toBe(true);
      expect(press({ ...down, [name]: true })).toBe(true);
      expect(sendCommand).not.toHaveBeenCalled();
    },
  );

  it('SAFETY: hält an, sobald die Befehlstaste dazukommt', () => {
    // Solange sie gehalten wird, meldet macOS für keine andere Taste das Loslassen.
    render(view());
    switchOn();
    press(right);
    fireEvent.keyDown(document.body, { key: 'Meta', code: 'MetaLeft', metaKey: true });
    expect(sendCommand).toHaveBeenLastCalledWith('jog.stop', { axis: 'x' });
  });

  it.each([
    ['ein Finger auf einem Regler', () => fireEvent.pointerDown(document.body)],
    ['ein weiterer Finger auf „Stopp“', () => fireEvent.touchStart(document.body)],
    ['das Mausrad', () => fireEvent.wheel(keySwitch())],
  ])('SAFETY: %s schaltet es ab, auch wenn die Taste den Fokus behält', (_case, happens) => {
    render(view());
    switchOn();
    happens();
    expect(isOn()).toBe(false);
    expect(keySwitch()).toHaveFocus();
    expect(press(right)).toBe(true);
    expect(sendCommand).not.toHaveBeenCalled();
  });

  it('SAFETY: fährt nicht, wenn die Taste nicht mehr zu sehen ist', () => {
    // Wer weggerollt ist und „Bild ab“ drückt, will weiterrollen.
    const inSight = document.elementFromPoint.bind(document);
    render(view());
    switchOn();
    document.elementFromPoint = () => document.body;
    expect(press(down)).toBe(true);
    document.elementFromPoint = inSight;
    expect(isOn()).toBe(false);
    expect(sendCommand).not.toHaveBeenCalled();
  });

  it('bleibt ein, wenn jemand die Taste selbst berührt', () => {
    render(view());
    switchOn();
    fireEvent.pointerDown(keySwitch());
    fireEvent.touchStart(keySwitch());
    expect(isOn()).toBe(true);
    expect(screen.getByText(de.setup.keyJogHint)).toBeInTheDocument();
  });

  it('SAFETY: fährt nach dem Totmann erst wieder, wenn jemand neu drückt', async () => {
    // Der Browser meldet eine gehaltene Taste immer wieder.
    vi.useFakeTimers();
    sendCommand.mockImplementation((action) =>
      action === 'jog.renew'
        ? Promise.resolve(rejectedResponse('test', 'jog_ended'))
        : acceptedCommand(),
    );
    render(view());
    switchOn();
    press(right);
    await act(() => vi.advanceTimersByTimeAsync(200));
    press({ ...right, repeat: true });
    expect(actions()).toEqual(['jog.start', 'jog.renew']);
    press(right);
    expect(sendCommand).toHaveBeenLastCalledWith('jog.start', expect.anything());
  });

  it('SAFETY: hält an, auch wenn dieselbe Taste beim Loslassen anders heißt', () => {
    // NumLock macht aus „Pfeil rechts“ auf dem Ziffernblock beim Loslassen eine „6“.
    render(view());
    switchOn();
    press({ code: 'Numpad6', key: 'ArrowRight' });
    fireEvent.keyUp(window, { code: 'Numpad6', key: '6' });

    expect(sendCommand.mock.calls.at(-1)).toEqual(['jog.stop', { axis: 'x' }]);
  });

  it('SAFETY: ist aus, sobald etwas anderes bedient wird, und hält trotzdem beim Loslassen an', () => {
    render(view());
    switchOn();
    press(right);
    const zero = button('X auf 0 setzen');
    act(() => zero.focus());
    expect(isOn()).toBe(false);
    fireEvent.click(zero);
    expectTextFocused(screen.getByRole('dialog'));
    press({ code: 'ArrowLeft', key: 'ArrowLeft' });
    fireEvent.keyUp(window, right);

    expect(actions()).toEqual(['jog.start', 'jog.stop']);
  });

  it('SAFETY: schaltet sich nach einer Minute ohne Taste ab, vorher nicht', () => {
    vi.useFakeTimers();
    render(view());
    switchOn();
    act(() => vi.advanceTimersByTime(50_000));
    press(down);
    act(() => vi.advanceTimersByTime(50_000));
    fireEvent.keyUp(window, down);
    press(right);
    act(() => vi.advanceTimersByTime(50_000));
    fireEvent.keyUp(window, right);
    act(() => vi.advanceTimersByTime(50_000));
    expect(isOn()).toBe(true);

    act(() => vi.advanceTimersByTime(11_000));
    expect(isOn()).toBe(false);
    expect(keySwitch()).toHaveFocus();
    sendCommand.mockClear();
    press(right);
    expect(sendCommand).not.toHaveBeenCalled();
  });

  it('SAFETY: ist nach einer Unterbrechung aus', () => {
    const rendered = render(view());
    switchOn();
    rendered.rerender(view(available, null));
    rendered.rerender(view());
    expect(isOn()).toBe(false);
  });

  it.each([
    [{ jog: false }, de.setup.hold],
    [{ step: false }, '1 mm'],
  ])('fährt nichts, was gerade gesperrt ist: %o', (changes, step) => {
    render(view({ ...available, ...changes }));
    switchOn(step);
    press(right);
    expect(sendCommand).not.toHaveBeenCalled();
  });
});

describe('Referenzfahrt', () => {
  const open = () => fireEvent.click(button(de.setup.home));
  const start = () => button(de.homing.start);

  it('SAFETY: sagt vorher, was wohin fährt, und fragt dann', () => {
    // „Alle Achsen referenzieren“ fuhr sonst sofort los (B-43).
    render(view());
    open();
    expect(sendCommand).not.toHaveBeenCalled();
    const dialog = screen.getByRole('dialog', { name: de.homing.title });
    expect(
      within(dialog)
        .getAllByRole('listitem')
        .map((step) => step.textContent),
    ).toEqual(['Z nach oben', 'X nach minus, Y nach minus']);
    expect(dialog).toHaveTextContent(de.homing.warning);
    expectTextFocused(dialog);
    fireEvent.click(start());
    expect(sendCommand).toHaveBeenCalledExactlyOnceWith('axis.home', { axis: 'all' });
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it('fährt auf Wunsch nur eine Achse und nennt dann nur diese', () => {
    render(view());
    open();
    const dialog = within(screen.getByRole('dialog'));
    fireEvent.click(dialog.getByRole('button', { name: 'Y' }));
    expect(dialog.getAllByRole('listitem').map((step) => step.textContent)).toEqual([
      'Y nach minus',
    ]);
    fireEvent.click(start());
    expect(sendCommand).toHaveBeenCalledExactlyOnceWith('axis.home', { axis: 'y' });
  });

  it('SAFETY: lässt sich erst starten, wenn die Reihenfolge zu lesen war, auch nach dem Wechsel', () => {
    vi.useFakeTimers();
    pressGuard.quietMs = 700;
    render(view());
    open();
    expect(start()).toBeDisabled();
    act(() => vi.advanceTimersByTime(800));
    expect(start()).toBeEnabled();
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Y' }));
    expect(start()).toBeDisabled();
    act(() => vi.advanceTimersByTime(800));
    expect(start()).toBeEnabled();
  });

  it('fährt nicht, wenn jemand abbricht', () => {
    render(view());
    open();
    fireEvent.click(button(de.common.cancel));
    open();
    fireEvent.keyDown(document.body, { key: 'Escape' });
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(sendCommand).not.toHaveBeenCalled();
  });

  it.each([
    ['axes', de.homing.unknown],
    ['io', de.homing.switchesUnknown],
  ] as const)('SAFETY: fährt nicht los, solange %s nicht zu lesen ist', (name, reason) => {
    render(view(available, withoutField(name)));
    open();
    expect(screen.getByRole('dialog')).toHaveTextContent(reason);
    expect(screen.queryByRole('listitem')).not.toBeInTheDocument();
    expect(start()).toBeDisabled();
  });

  /** Diese Achsen stehen laut Status auf ihrem Referenzschalter. */
  const standingOn = (...pressed: Axis[]) => {
    const limits = structuredClone(baseStatus.io.limits);
    for (const axis of pressed) limits[axis].home = true;
    return { ...baseStatus, io: { ...baseStatus.io, limits } };
  };
  const steps = () => screen.getAllByRole('listitem').map((step) => step.textContent);

  it('SAFETY: sagt, wohin eine Achse fährt, die schon auf ihrem Schalter steht', () => {
    // „Z nach oben“ stand da. Sie fuhr zuerst nach unten, bei klemmendem Schalter bis zum Anschlag.
    render(view(available, standingOn('z', 'x')));
    open();
    expect(steps()).toEqual([
      'Z zuerst nach unten, dann nach oben',
      'X zuerst nach plus, dann nach minus, Y nach minus',
    ]);
    expect(screen.getByRole('group', { name: de.homing.onSwitch })).toHaveTextContent(
      de.homing.onSwitchHint,
    );
    expect(start()).toBeDisabled();
    fireEvent.click(screen.getByRole('checkbox', { name: 'Z steht wirklich auf dem Schalter' }));
    expect(start()).toBeDisabled();
    fireEvent.click(screen.getByRole('checkbox', { name: 'X steht wirklich auf dem Schalter' }));
    fireEvent.click(start());
    expect(sendCommand).toHaveBeenCalledExactlyOnceWith('axis.home', {
      axis: 'all',
      on_switch: ['x', 'z'],
    });
  });

  it('SAFETY: vergisst eine Bestätigung nicht, lässt sie aber zurücknehmen', () => {
    render(view(available, standingOn('z')));
    open();
    const check = () => screen.getByRole('checkbox');
    fireEvent.click(check());
    fireEvent.click(check());
    expect(start()).toBeDisabled();
    fireEvent.click(check());
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Y' }));
    // Y steht auf keinem Schalter, da ist nichts zu bestätigen.
    expect(screen.queryByRole('checkbox')).not.toBeInTheDocument();
    fireEvent.click(start());
    expect(sendCommand).toHaveBeenCalledExactlyOnceWith('axis.home', { axis: 'y' });
  });

  it('SAFETY: vergisst sie, sobald niemand mehr weiß, ob sich etwas geändert hat', () => {
    const rendered = render(view(available, standingOn('y')));
    open();
    const unreadable: StatusData = standingOn('y');
    delete unreadable.io;
    const busy = { ...available, home: false };
    for (const between of [view(available, unreadable), view(busy, standingOn('y'))]) {
      fireEvent.click(screen.getByRole('checkbox'));
      expect(start()).toBeEnabled();
      rendered.rerender(between);
      expect(screen.queryByRole('checkbox')).not.toBeInTheDocument();
      expect(start()).toBeDisabled();
      rendered.rerender(view(available, standingOn('y')));
      expect(screen.getByRole('checkbox')).not.toBeChecked();
      expect(start()).toBeDisabled();
    }
  });

  it('SAFETY: fährt nicht, wenn ein ausgelöster Schalter frei wird, ohne dass etwas fuhr', () => {
    // Ein Wackelkontakt. Die Frage war weg, und X wäre von ihrem Schalter in den Anschlag gefahren.
    const rendered = render(view(available, standingOn('x')));
    open();
    rendered.rerender(view());
    const isLoose = () => {
      expect(screen.getByRole('dialog')).toHaveTextContent('obwohl nichts fuhr: X. Bitte Schalter');
      expect(screen.queryByRole('checkbox')).not.toBeInTheDocument();
      expect(start()).toBeDisabled();
    };
    isLoose();
    // Kurz läuft etwas anderes, etwa wählt ein zweites Gerät G55. Das repariert kein Kabel.
    rendered.rerender(view({ ...available, home: false }));
    expect(screen.getByRole('dialog')).toHaveTextContent(de.homing.notNow);
    rendered.rerender(view());
    isLoose();
    rendered.rerender(view(available, standingOn('x')));
    isLoose();
    // Die anderen Achsen haben damit nichts zu tun.
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Y' }));
    expect(start()).toBeEnabled();
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'X' }));
    isLoose();
    // Wer nachgesehen hat, öffnet den Dialog neu.
    fireEvent.click(button(de.common.cancel));
    open();
    expect(screen.getByRole('checkbox')).not.toBeChecked();
  });

  it('SAFETY: hält einen Schalter nicht für wackelig, wenn inzwischen jemand anderes fuhr', () => {
    const rendered = render(view(available, standingOn('x')));
    open();
    const busy = { ...available, home: false };
    rendered.rerender(view(busy, standingOn('x')));
    expect(screen.getByRole('dialog')).toHaveTextContent(de.homing.notNow);
    expect(start()).toBeDisabled();
    rendered.rerender(view(busy));
    rendered.rerender(view());
    expect(start()).toBeEnabled();
  });

  it('SAFETY: verlangt eine neue Bestätigung, wenn ein Schalter erst jetzt auslöst', () => {
    const rendered = render(view());
    open();
    expect(start()).toBeEnabled();
    rendered.rerender(view(available, standingOn('y')));
    expect(start()).toBeDisabled();
    expect(steps()).toEqual(['Z nach oben', 'X nach minus, Y zuerst nach plus, dann nach minus']);
  });

  it('ordnet nach der Nummer im Profil, gleiche Nummern fahren zusammen', () => {
    const axis = (sequence: number, direction: 'plus' | 'minus') => ({
      ...baseStatus.axes.x,
      homing: { method: 'switch' as const, sequence, direction },
    });
    const setup = { x: axis(2, 'plus'), y: axis(10, 'minus'), z: axis(2, 'minus') };
    expect(homingSteps(setup, 'all', [])).toEqual(['X nach plus, Z nach unten', 'Y nach minus']);
    expect(homingSteps(setup, 'all', ['x', 'y', 'z'])).toEqual([
      'X zuerst nach minus, dann nach plus, Z zuerst nach oben, dann nach unten',
      'Y zuerst nach plus, dann nach minus',
    ]);
  });
});

describe('Achse ohne Referenzschalter', () => {
  const byHand = (...names: Axis[]): StatusData => {
    const setup = structuredClone(baseStatus.axes);
    for (const axis of names) {
      setup[axis].homing = { method: 'manual', sequence: 2, direction: null };
    }
    return { ...baseStatus, axes: setup };
  };
  const open = () => fireEvent.click(button(de.setup.home));
  const start = () => button(de.homing.start);

  it('SAFETY: gilt erst, wenn jemand sagt, dass sie an ihrer Marke steht', () => {
    // LinuxCNC hält sie für referenziert, wo immer sie steht.
    render(view(available, byHand('y')));
    open();
    expect(screen.getAllByRole('listitem').map((step) => step.textContent)).toEqual([
      'Z nach oben',
      'X nach minus',
      'Y bleibt stehen und gilt dort als referenziert',
    ]);
    expect(start()).toBeDisabled();
    fireEvent.click(screen.getByRole('checkbox', { name: 'Y steht genau an ihrer Marke' }));
    fireEvent.click(start());
    expect(sendCommand).toHaveBeenCalledExactlyOnceWith('axis.home', {
      axis: 'all',
      at_mark: ['y'],
    });
  });

  it('SAFETY: muss neu bestätigt werden, wenn inzwischen jemand anderes etwas tat', () => {
    const rendered = render(view(available, byHand('y')));
    open();
    fireEvent.click(screen.getByRole('checkbox'));
    expect(start()).toBeEnabled();
    rendered.rerender(view({ ...available, home: false }, byHand('y')));
    rendered.rerender(view(available, byHand('y')));
    expect(start()).toBeDisabled();
  });

  it('warnt nur, wenn überhaupt etwas fährt, und fragt nur nach Achsen, um die es geht', () => {
    render(view(available, byHand('x', 'y', 'z')));
    open();
    expect(screen.queryByText(de.homing.warning)).not.toBeInTheDocument();
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'X' }));
    fireEvent.click(screen.getByRole('checkbox'));
    fireEvent.click(start());
    expect(sendCommand).toHaveBeenCalledExactlyOnceWith('axis.home', {
      axis: 'x',
      at_mark: ['x'],
    });
  });
});

describe('Referenzfahrt mit ausgelöstem Taster', () => {
  const open = () => fireEvent.click(button(de.setup.home));
  const start = () => button(de.homing.start);
  const only = (axis: string) =>
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: axis }));
  const pressed = (touching: 'probe' | null, toolsetter: boolean): StatusData => ({
    ...baseStatus,
    probing: {
      ...baseStatus.probing,
      probe: { ...baseStatus.probing.probe, tripped: true },
      toolsetter: { ...baseStatus.probing.toolsetter, tripped: toolsetter },
      touching,
    } as StatusFields['probing'],
  });
  const question = () => screen.queryByRole('group', { name: de.homing.touching });

  it('SAFETY: fährt X erst, wenn jemand nachgesehen hat', () => {
    // LinuxCNC hält nur an, wo eine Berührung beginnt. Beim zweiten Mal fuhr X 45 mm weiter (B-378).
    render(view(available, pressed('probe', true)));
    open();
    // Alle zusammen beginnen mit Z, und das fährt nach oben.
    expect(question()).toBeNull();
    expect(start()).toBeEnabled();
    only('Z');
    expect(question()).toBeNull();
    only('X');
    expect(question()).toHaveTextContent(de.homing.touchingHint.up);
    expect(start()).toBeDisabled();
    fireEvent.click(screen.getByRole('checkbox', { name: de.homing.untouched.probe }));
    expect(start()).toBeDisabled();
    fireEvent.click(screen.getByRole('checkbox', { name: de.homing.untouched.toolsetter }));
    fireEvent.click(start());
    expect(sendCommand).toHaveBeenCalledExactlyOnceWith('axis.home', {
      axis: 'x',
      untouched: ['probe', 'toolsetter'],
    });
  });

  it('fragt nicht nach einem Taster, der im Schrank liegt', () => {
    render(view(available, pressed(null, false)));
    open();
    only('X');
    expect(question()).toBeNull();
    fireEvent.click(start());
    expect(sendCommand).toHaveBeenCalledExactlyOnceWith('axis.home', { axis: 'x' });
  });

  it.each([
    ['nach unten', { z: { method: 'switch', sequence: 0, direction: 'minus' } }, 'byHand'],
    ['mit X zusammen', { z: { method: 'switch', sequence: 1, direction: 'plus' } }, 'up'],
    ['von Hand', { z: { method: 'manual', sequence: 2, direction: null } }, 'byHand'],
  ] as const)(
    'SAFETY: fragt auch bei allen Achsen, wenn Z %s referenziert',
    (_how, homing, hint) => {
      const status = pressed('probe', false);
      const axes = { ...baseStatus.axes, z: { ...baseStatus.axes.z, homing: homing.z } };
      render(view(available, { ...status, axes } as StatusData));
      open();
      expect(question()).toHaveTextContent(de.homing.touchingHint[hint]);
      expect(start()).toBeDisabled();
      only('Z');
      // Ohne Referenzschalter bewegt sich Z dabei nicht.
      if (homing.z.direction === 'minus') expect(question()).not.toBeNull();
      else expect(question()).toBeNull();
    },
  );

  it('SAFETY: vergisst die Antwort, sobald sich etwas geändert hat', () => {
    const { rerender } = render(view(available, pressed('probe', false)));
    open();
    only('X');
    const unreadable: StatusData = pressed('probe', false);
    delete unreadable.probing;
    const busy = { ...available, home: false };
    for (const between of [
      view(available, baseStatus),
      view(available, unreadable),
      view(busy, pressed('probe', false)),
    ]) {
      fireEvent.click(screen.getByRole('checkbox'));
      expect(start()).toBeEnabled();
      rerender(between);
      rerender(view(available, pressed('probe', false)));
      expect(start()).toBeDisabled();
    }
    rerender(view(available, unreadable));
    expect(screen.getByRole('dialog')).toHaveTextContent(de.homing.touchingUnknown);
    expect(start()).toBeDisabled();
  });
});

describe('Vom Endschalter wegfahren', () => {
  const off = { ...available, home: false, jog: false, leaveLimit: true, step: false };
  const tripped = (limits: Partial<StatusFields['io']['limits']>): StatusData => ({
    ...cardStatus,
    activity: 'off',
    io: { ...cardStatus.io, limits: { ...cardStatus.io.limits, ...limits } },
  });
  const at = (min: boolean, max: boolean) => ({ min, max, home: false });
  const open = () => fireEvent.click(button(de.setup.leaveLimit));
  /** Halte einen Knopf so lange, bis er wirkt. */
  const hold = (name: string) => {
    pointer('pointerDown', { button: 0 }, button(new RegExp(`^${name}`)));
    act(() => vi.advanceTimersByTime(1200));
    pointer('pointerUp', { button: 0 }, button(new RegExp(`^${name}`)));
  };
  const ways = () =>
    [...screen.getByRole('dialog').querySelectorAll('.hold-button__label')].map(
      (label) => label.textContent,
    );

  beforeEach(() => vi.useFakeTimers());

  it('gibt es nur, solange eine Achse auf einem steht', () => {
    const rendered = render(view(off, tripped({})));
    expect(screen.queryByText(de.setup.leaveLimit)).not.toBeInTheDocument();
    rendered.rerender(view(off, tripped({ y: at(false, true) })));
    expect(button(de.setup.leaveLimit)).toBeEnabled();
    rendered.rerender(view({ ...off, leaveLimit: false }, tripped({ y: at(false, true) })));
    expect(button(de.setup.leaveLimit)).toBeDisabled();
  });

  it('SAFETY: fährt nur weg vom Schalter, und erst nach einer Sekunde Halten', () => {
    render(view(off, tripped({ x: at(true, false), z: at(false, true) })));
    open();
    expect(ways()).toEqual(['X nach plus', 'Z nach unten']);
    fireEvent.click(button(/^X nach plus/));
    expect(sendCommand).not.toHaveBeenCalled();
    hold('X nach plus');
    expect(sendCommand).toHaveBeenLastCalledWith('axis.leave_limit', {
      axis: 'x',
      direction: 'plus',
    });
    hold('Z nach unten');
    expect(sendCommand).toHaveBeenLastCalledWith('axis.leave_limit', {
      axis: 'z',
      direction: 'minus',
    });
  });

  it('SAFETY: fragt nach der Richtung, wenn beide Schalter an einem Eingang hängen', () => {
    render(view(off, tripped({ y: at(true, true) })));
    open();
    expect(screen.getByRole('dialog')).toHaveTextContent('Beide Endschalter von Y');
    expect(ways()).toEqual(['Y nach minus', 'Y nach plus']);
  });

  it('SAFETY: sagt bei mehreren Achsen, dass vielleicht nur eine darauf steht', () => {
    // Alle oberen Schalter in Reihe, nur X stand darauf, und der Dialog bot Z an.
    const rendered = render(view(off, tripped({ x: at(false, true), z: at(true, true) })));
    open();
    const dialog = screen.getByRole('dialog');
    expect(dialog).toHaveTextContent('steht vielleicht nur eine Achse darauf');
    expect(dialog).toHaveTextContent('Steht X auf dem Endschalter:');
    expect(dialog).toHaveTextContent('Steht Z auf dem Endschalter, die Richtung weg davon wählen:');
    expect(dialog).not.toHaveTextContent('steht auf einem Endschalter');
    rendered.rerender(view(off, tripped({ x: at(false, true) })));
    expect(dialog).toHaveTextContent('X steht auf einem Endschalter.');
    expect(dialog).not.toHaveTextContent('vielleicht');
  });

  it('bleibt offen, sperrt unterwegs und sagt, wenn alles frei ist', () => {
    const rendered = render(view(off, tripped({ x: at(true, false) })));
    open();
    rendered.rerender(view({ ...off, leaveLimit: false }, tripped({ x: at(true, false) })));
    expect(button(/^X nach plus/)).toBeDisabled();
    rendered.rerender(view(off, tripped({})));
    expect(screen.getByRole('dialog')).toHaveTextContent(de.leaveLimit.free);
    const unreadable: StatusData = tripped({});
    delete unreadable.io;
    rendered.rerender(view(off, unreadable));
    expect(screen.getByRole('dialog')).toHaveTextContent(de.leaveLimit.unknown);
    fireEvent.click(button(de.dialog.close));
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it('SAFETY: warnt bei einer Achse, von der niemand weiß, wohin sie fährt', () => {
    // Läuft ihr Antrieb verkehrt herum, drückt „weg davon“ weiter auf den Schalter.
    const status = tripped({ x: at(true, false), y: at(true, false) });
    render(
      view(off, {
        ...status,
        commissioning: { ...cardStatus.commissioning, unproven_axes: ['y', 'z'] },
      }),
    );
    open();
    const dialog = screen.getByRole('dialog');
    const text = (axis: string) => de.leaveLimit.unproven.replaceAll('{axis}', axis);
    expect(dialog).toHaveTextContent(text('Y'));
    expect(dialog).not.toHaveTextContent(text('X'));
    expect(dialog).not.toHaveTextContent(text('Z'));
  });
});

describe('Einrichtbetrieb', () => {
  const unhomed: StatusData = { ...baseStatus, homed: { x: true, y: false, z: true } };
  const moved = { x: 0.1, y: -2.5, z: 0 };
  const inside = (moving: Axis | null = null): StatusData => ({
    ...unhomed,
    activity: 'setup',
    setup: { moving, moved_mm: moved },
  });
  const key = () => button(de.setup.setupMode);

  it('SAFETY: beginnt erst nach einer Rückfrage, die sagt, was dann nicht mehr schützt', () => {
    render(view(available, unhomed));
    fireEvent.click(key());
    expect(screen.getByRole('dialog')).toHaveTextContent(de.setup.setupText);
    choose(de.common.cancel);
    expect(sendCommand).not.toHaveBeenCalled();
    fireEvent.click(key());
    choose(de.setup.setupConfirm);
    expect(sendCommand).toHaveBeenCalledExactlyOnceWith('setup.enter', {});
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it('SAFETY: ist nur ohne Referenz zu haben, und nur, wenn er geht', () => {
    const rendered = render(view({ ...available, enterSetup: false }, unhomed));
    expect(key()).toBeDisabled();
    rendered.rerender(view(available, baseStatus));
    expect(screen.queryByRole('button', { name: de.setup.setupMode })).not.toBeInTheDocument();
    // Fehlt die Angabe, fährt niemand auf gut Glück mit Grenzen, die es vielleicht nicht gibt.
    rendered.rerender(view(available, withoutField('homed')));
    expect(key()).toBeEnabled();
  });

  it('SAFETY: fährt je Druck einen Schritt, auch wenn jemand die Taste hält', () => {
    vi.useFakeTimers();
    render(view(available, inside()));
    const plus = button('Y plus, 0,1 mm');
    pointer('pointerDown', { button: 0 }, plus);
    act(() => vi.advanceTimersByTime(3000));
    expect(sendCommand).not.toHaveBeenCalled();
    pointer('pointerUp', { button: 0 }, plus);
    fireEvent.click(plus);
    expect(sendCommand.mock.calls).toEqual([
      ['setup.step', { axis: 'y', direction: 'plus', distance_mm: 0.1 }],
    ]);
  });

  it('SAFETY: bietet höchstens 1 mm an und beginnt mit 0,1', () => {
    render(view(available, inside()));
    const sizes = within(screen.getByRole('group', { name: de.setup.step }));
    expect(sizes.getAllByRole('button').map(({ textContent }) => textContent)).toEqual([
      '0,01 mm',
      '0,1 mm',
      '1 mm',
    ]);
    expect(sizes.getByRole('button', { pressed: true })).toHaveTextContent('0,1 mm');
    fireEvent.click(sizes.getByRole('button', { name: '1 mm' }));
    choose('X minus, 1 mm');
    expect(sendCommand).toHaveBeenLastCalledWith('setup.step', {
      axis: 'x',
      direction: 'minus',
      distance_mm: 1,
    });
  });

  it('SAFETY: sperrt jede Taste, solange eine Achse unterwegs ist', () => {
    const rendered = render(view(available, inside('z')));
    for (const axis of ['X', 'Y', 'Z']) expect(button(`${axis} plus, 0,1 mm`)).toBeDisabled();
    rendered.rerender(view(available, inside()));
    expect(button('Z plus, 0,1 mm')).toBeEnabled();
    rendered.rerender(view({ ...available, setupStep: false }, inside()));
    expect(button('Z plus, 0,1 mm')).toBeDisabled();
  });

  it('zeigt, wie weit jede Achse gefahren ist, und geht auf einen Druck wieder aus', () => {
    render(view({ ...available, enterSetup: false }, inside()));
    expect(screen.getByLabelText(de.setup.moved)).toHaveTextContent('X0.100Y-2.500Z0.000');
    expect(key()).toHaveAttribute('aria-pressed', 'true');
    fireEvent.click(key());
    expect(sendCommand).toHaveBeenCalledExactlyOnceWith('setup.leave', {});
  });

  it('SAFETY: geht aus, sobald jemand die Ansicht verlässt', () => {
    // Sonst ließe sich eine Achse ohne Referenz noch bewegen, wenn sich niemand mehr daran erinnert.
    const rendered = render(view(available, inside()));
    rendered.unmount();
    expect(sendCommand).toHaveBeenCalledExactlyOnceWith('setup.leave', {});
    sendCommand.mockClear();
    render(view(available, unhomed)).unmount();
    expect(sendCommand).not.toHaveBeenCalled();
  });
});

describe('Parken und ausschalten', () => {
  const place = { x_mm: 380, y_mm: 20, z_mm: -95.5, max_tool_mm: 30 };
  const parked = (changes: Partial<typeof place> | null): StatusData => ({
    ...baseStatus,
    parking: changes === null ? null : { ...place, ...changes },
  });
  const open = () => fireEvent.click(button(de.parking.title));
  const steps = () =>
    [...screen.getByRole('dialog').querySelectorAll('li')].map(({ textContent }) => textContent);
  const hold = (milliseconds: number) => {
    const key = within(screen.getByRole('dialog')).getByRole('button', {
      name: new RegExp(`^${de.parking.title}`),
    });
    pointer('pointerDown', { button: 0 }, key);
    act(() => vi.advanceTimersByTime(milliseconds));
    pointer('pointerUp', { button: 0 }, key);
    return key;
  };

  beforeEach(() => vi.useFakeTimers());

  it('SAFETY: sagt jeden Weg vorher und fährt erst, wenn jemand hält', () => {
    render(view(available, parked({})));
    open();
    expect(steps()).toEqual([
      'Z fährt ganz nach oben.',
      'X fährt auf 380 und Y auf 20, in Maschinenkoordinaten.',
      'Z fährt langsam auf -95,5.',
      'Erst dort geht die Maschine aus.',
    ]);
    expect(screen.getByRole('dialog')).toHaveTextContent('höchstens 30 mm lang');
    hold(300);
    expect(sendCommand).not.toHaveBeenCalled();
    hold(1200);
    expect(sendCommand).toHaveBeenCalledExactlyOnceWith('machine.park_and_disable', {});
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it('lässt X und Y weg, wo sie bleiben, und sagt, wenn kein Werkzeug stecken darf', () => {
    render(
      view(available, {
        ...baseStatus,
        parking: { x_mm: null, y_mm: null, z_mm: -95, max_tool_mm: 0 },
      }),
    );
    open();
    expect(steps()).toHaveLength(3);
    expect(screen.getByRole('dialog')).toHaveTextContent(de.parking.emptyOnly);
  });

  it.each([
    ['niemand hat gesagt, was steckt', { tool: { ...baseStatus.tool, confirmed: false } }],
    ['ein Wechsel ist abgebrochen', { tool: { ...baseStatus.tool, doubtful_numbers: [2] } }],
  ])('SAFETY: sagt vorher, wenn es nicht geht: %s', (_, tool) => {
    // Erst nach einer Sekunde Halten lehnte der Service es ab, und der Dialog war zu.
    const rendered = render(view(available, { ...parked({}), ...tool }));
    open();
    expect(screen.getByRole('dialog')).toHaveTextContent(de.parking.toolUnknown);
    expect(hold(1200)).toBeDisabled();
    rendered.rerender(view(available, parked({})));
    expect(screen.queryByText(de.parking.toolUnknown)).not.toBeInTheDocument();
    hold(1200);
    expect(sendCommand).toHaveBeenCalledExactlyOnceWith('machine.park_and_disable', {});
  });

  it('SAFETY: gibt es nur mit Parkstelle im Profil und mit Referenz', () => {
    const rendered = render(view(available, parked(null)));
    const key = () => screen.queryByRole('button', { name: de.parking.title });
    expect(key()).not.toBeInTheDocument();
    rendered.rerender(view({ ...available, park: false }, parked({})));
    expect(key()).toBeDisabled();
    rendered.rerender(view(available, { ...parked({}), homed: { x: true, y: true, z: false } }));
    expect(key()).not.toBeInTheDocument();
  });

  it('SAFETY: fährt nicht an eine Stelle, die inzwischen niemand mehr lesen kann', () => {
    const rendered = render(view(available, parked({})));
    open();
    rendered.rerender(view(available, { ...withoutField('parking') }));
    expect(screen.getByRole('dialog')).toHaveTextContent(de.parking.unknown);
    expect(hold(1200)).toBeDisabled();
    rendered.rerender(view({ ...available, park: false }, parked({})));
    expect(hold(1200)).toBeDisabled();
    expect(sendCommand).not.toHaveBeenCalled();
  });
});

describe('Einrichten', () => {
  it('SAFETY: schaltet nicht ein, solange Karte, Not-Aus oder ein Schalter nicht nachgewiesen ist', () => {
    // Abgelehnt hätte es der Service ohnehin. So steht gleich da, woran es liegt.
    const open = (page: 'estop' | 'drives', required = true): StatusData => ({
      ...baseStatus,
      activity: 'off',
      machine_state: 'off',
      commissioning: {
        ...baseStatus.commissioning,
        pages: { ...baseStatus.commissioning.pages, [page]: 'open' },
        required,
      },
    });
    const key = () => button(new RegExp(`^${de.setup.enable}`));
    const rendered = render(view(available, open('estop')));
    expect(key()).toBeDisabled();
    expect(key()).toHaveTextContent(de.setup.needsProofs);
    for (const status of [open('drives'), open('estop', false)]) {
      rendered.rerender(view(available, status));
      expect(key()).toBeEnabled();
      expect(key()).not.toHaveTextContent(de.setup.needsProofs);
    }
  });

  it('SAFETY: schaltet nicht ein, solange an einem anderen Gerät jemand Drähte abzieht', () => {
    // Abgelehnt hätte es der Service. Bei dem anderen verschwand früher nur der Auftrag (B-410).
    const checking = (page: 'switches' | 'homing'): StatusData => ({
      ...cardStatus,
      activity: 'off',
      machine_state: 'off',
      io: {
        ...cardStatus.io,
        limits: { ...cardStatus.io.limits, x: { min: true, max: false, home: false } },
      },
      commissioning: {
        ...cardStatus.commissioning,
        running: {
          page,
          proof: null,
          by: 'CB',
          step: 'trip',
          tripped: null,
          other_terminal: null,
          moved_mm: null,
          hint: null,
        },
      },
    });
    const off = { ...available, leaveLimit: true };
    const rendered = render(view(off, checking('switches')));
    expect(button(new RegExp(`^${de.setup.enable}`))).toBeDisabled();
    expect(button(new RegExp(`^${de.setup.enable}`))).toHaveTextContent(de.setup.someoneInside);
    expect(button(de.setup.leaveLimit)).toBeDisabled();
    rendered.rerender(view(off, checking('homing')));
    expect(button(new RegExp(`^${de.setup.enable}`))).toBeEnabled();
    expect(button(de.setup.leaveLimit)).toBeEnabled();
  });

  it('SAFETY: jede Taste tut, was darauf steht', () => {
    // Wörtlich und nicht aus der Sprachdatei: Vertauscht jemand sie dort, fällt es sonst nicht auf.
    render(view());
    choose('Maschine einschalten');
    expect(sendCommand).toHaveBeenLastCalledWith('machine.enable', {});
    choose('Maschine ausschalten');
    expect(sendCommand).toHaveBeenLastCalledWith('machine.disable', {});
    choose('Dauernd');
    expect(screen.getByText('solange gehalten')).toBeInTheDocument();
    choose('1 mm');
    expect(screen.getByText('je Druck')).toBeInTheDocument();
  });

  it('sagt, warum ohne Referenz noch nichts fährt', () => {
    const rendered = render(view({ ...available, jog: false, step: false, wcs: false }));
    expect(rendered.getByText(de.setup.homeFirst)).toBeInTheDocument();

    rendered.rerender(view());
    expect(rendered.queryByText(de.setup.homeFirst)).not.toBeInTheDocument();
  });

  it('hat für jedes Koordinatensystem eine Taste', () => {
    const rendered = render(view(available, { ...baseStatus, active_wcs: 'g59.1' }));
    const group = within(screen.getByRole('group', { name: de.setup.selectWcs }));
    const names = group.getAllByRole('button').map((key) => key.textContent);
    expect(names).toEqual(['G54', 'G55', 'G56', 'G57', 'G58', 'G59', 'G59.1', 'G59.2', 'G59.3']);
    expect(button('G59.1')).toHaveAttribute('aria-pressed', 'true');
    choose('G55');
    expect(sendCommand).toHaveBeenCalledExactlyOnceWith('wcs.set_active', { wcs: 'g55' });
    rendered.rerender(view({ ...available, wcs: false }));
    for (const key of group.getAllByRole('button')) expect(key).toBeDisabled();
  });

  it('SAFETY: setzt einen Nullpunkt erst nach einer Rückfrage, die Achse und System nennt', () => {
    render(view());
    choose('Z auf 0 setzen');
    expect(sendCommand).not.toHaveBeenCalled();
    expect(screen.getByRole('dialog')).toHaveTextContent('Danach hat Z hier in G54 den Wert 0.');
    choose(de.setup.zeroConfirm);
    expect(sendCommand).toHaveBeenCalledExactlyOnceWith('wcs.zero_axis', {
      axis: 'z',
      wcs: 'g54',
      position_mm: 0,
    });
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it('SAFETY: fragt bei mehreren jedes Mal, welches gemeint ist, und schlägt keines vor', () => {
    // Nach jedem Programm gilt G54. Wer für das Teil in G55 nullte, verstellte es (B-176).
    const zero = { x: 1, y: 2, z: 3 };
    const systems = [
      { wcs: 'g54' as const, zero, program: 'platte.ngc' },
      { wcs: 'g55' as const, zero, program: null },
    ];
    const origins = { ...baseStatus.origins, systems };
    render(view(available, { ...baseStatus, origins }));
    choose('X auf 0 setzen');
    const dialog = within(screen.getByRole('dialog'));
    const choices = within(dialog.getByRole('group', { name: de.setup.zeroWhich }));
    const keys = choices.getAllByRole('button');
    expect(keys.map(({ textContent }) => textContent)).toEqual(['G54platte.ngc', 'G55']);
    for (const key of keys) expect(key).toHaveAttribute('aria-pressed', 'false');
    expect(button(de.setup.zeroConfirm)).toBeDisabled();
    fireEvent.click(keys[1]!);
    choose(de.setup.zeroConfirm);
    expect(sendCommand).toHaveBeenCalledExactlyOnceWith('wcs.zero_axis', {
      axis: 'x',
      wcs: 'g55',
      position_mm: 0,
    });
  });

  it('SAFETY: behält die Wahl, auch wenn ein anderes Gerät inzwischen etwas umstellt', () => {
    // G55 war noch leer und angetippt. Das andere Gerät ging zurück auf G54, und der Dialog mit ihm:
    // „Nullpunkt setzen“ verstellte dann das andere Teil.
    const zero = { x: 1, y: 2, z: 3 };
    const g54 = { wcs: 'g54' as const, zero, program: 'platte.ngc' };
    const g55 = { wcs: 'g55' as const, zero: { x: 0, y: 0, z: 0 }, program: null };
    const using = (...systems: (typeof g54 | typeof g55)[]) =>
      view(available, { ...baseStatus, origins: { ...baseStatus.origins, systems } });
    const rendered = render(using(g54, g55));
    choose('X auf 0 setzen');
    const keys = () =>
      within(screen.getByRole('group', { name: de.setup.zeroWhich })).getAllByRole('button');
    fireEvent.click(keys()[1]!);
    rendered.rerender(using(g54));
    expect(keys().map(({ textContent }) => textContent)).toEqual(['G54platte.ngc', 'G55']);
    choose(de.setup.zeroConfirm);
    expect(sendCommand).toHaveBeenCalledExactlyOnceWith('wcs.zero_axis', {
      axis: 'x',
      wcs: 'g55',
      position_mm: 0,
    });

    // Und stand nur eines da, tritt kein anderes an seine Stelle, ohne dass jemand gefragt wird.
    rendered.rerender(using(g55));
    choose('X auf 0 setzen');
    expect(screen.getByRole('dialog')).toHaveTextContent('hier in G55 den Wert 0.');
    rendered.rerender(using(g54));
    expect(keys().map(({ textContent }) => textContent)).toEqual(['G54platte.ngc', 'G55']);
    expect(button(de.setup.zeroConfirm)).toBeDisabled();
  });

  it('SAFETY: wer in das Zahlenfeld tippt, überschreibt die 0', () => {
    // Links von ihr angetippt, wurde aus „-3“ ein „-30“, und das ließ sich bestätigen.
    render(view());
    choose('X auf 0 setzen');
    const field = screen.getByLabelText<HTMLInputElement>('X ist hier (mm)');
    const marked = () => field.value.slice(field.selectionStart!, field.selectionEnd!);
    field.setSelectionRange(0, 0);
    fireEvent.click(field);
    expect(marked()).toBe('0');
    // Danach lässt sich die Zahl auch ändern.
    fireEvent.change(field, { target: { value: '-3' } });
    field.setSelectionRange(2, 2);
    fireEvent.click(field);
    expect(marked()).toBe('');
    fireEvent.blur(field);
    fireEvent.click(field);
    expect(marked()).toBe('-3');
  });

  it.each([
    ['-3', -3],
    [' 12,5 ', 12.5],
    ['10000', 10000],
  ])('SAFETY: legt ihn auch so, dass die Achse hier „%s“ hat', (text, position_mm) => {
    // An einer Kante sind es die 3 mm vom Rand des Fräsers zu seiner Mitte.
    render(view());
    choose('X auf 0 setzen');
    fireEvent.change(screen.getByLabelText('X ist hier (mm)'), { target: { value: text } });
    choose(de.setup.zeroConfirm);
    expect(sendCommand).toHaveBeenCalledExactlyOnceWith('wcs.zero_axis', {
      axis: 'x',
      wcs: 'g54',
      position_mm,
    });
  });

  it.each(['', '-', '3 mm', '1.2.3', '10001', 'Infinity'])(
    'SAFETY: setzt keinen auf „%s“',
    (text) => {
      render(view());
      choose('X auf 0 setzen');
      fireEvent.change(screen.getByLabelText('X ist hier (mm)'), { target: { value: text } });
      expect(screen.getByRole('dialog')).toHaveTextContent(de.setup.zeroNoNumber);
      expect(button(de.setup.zeroConfirm)).toBeDisabled();
    },
  );

  it('SAFETY: sagt, wenn „hier“ inzwischen woanders ist, und wartet damit kurz', () => {
    // Ein anderes Fenster fährt X weg. Der Nullpunkt läge dort, und nichts im Dialog sagte es.
    pressGuard.quietMs = 700;
    vi.useFakeTimers();
    const seen = vi.spyOn(Element.prototype, 'scrollIntoView');
    const at = (x: number) => {
      const position = { ...baseStatus.position, machine: { x, y: 20, z: -5 } };
      return view(available, { ...baseStatus, position });
    };
    const rendered = render(at(10));
    choose('X auf 0 setzen');
    act(() => vi.advanceTimersByTime(800));
    // So viel zittert die Anzeige eines stehenden Motors.
    rendered.rerender(at(10.01));
    expect(screen.queryByText(/inzwischen verfahren/)).not.toBeInTheDocument();
    expect(button(de.setup.zeroConfirm)).toBeEnabled();
    // Jedes Mal neu: Vielleicht hat er inzwischen weitergerollt.
    for (const [times, x] of [
      [1, 42],
      [2, 43],
    ] as const) {
      rendered.rerender(at(x));
      expect(screen.getByText(/Achse X ist inzwischen verfahren/)).toBeInTheDocument();
      expect(seen).toHaveBeenCalledTimes(times);
      expect(button(de.setup.zeroConfirm)).toBeDisabled();
      act(() => vi.advanceTimersByTime(800));
      expect(button(de.setup.zeroConfirm)).toBeEnabled();
    }
    seen.mockRestore();
  });

  it('SAFETY: setzt keinen, sobald niemand mehr weiß, welcher es wäre', () => {
    const rendered = render(view());
    choose('X auf 0 setzen');
    rendered.rerender(view(available, withoutField('origins')));
    expect(screen.getByRole('dialog')).toHaveTextContent(de.setup.zeroUnknown);
    expect(button(de.setup.zeroConfirm)).toBeDisabled();
    // Ein anderes Fenster schaltet aus. Grau ohne Grund hilft niemandem (B-319).
    expect(screen.getByRole('dialog')).not.toHaveTextContent('eingeschaltet, referenziert');
    rendered.rerender(view({ ...available, wcs: false }));
    expect(screen.getByRole('dialog')).toHaveTextContent('eingeschaltet, referenziert und in Ruhe');
    expect(button(de.setup.zeroConfirm)).toBeDisabled();
  });

  it('SAFETY: nimmt eine Änderung an Nullpunkten nur zurück, wenn es gerade geht', async () => {
    const zero = { x: 10, y: 20, z: -30, rotation_deg: 0 };
    const change = {
      id: 17,
      at: '2026-12-30T08:15:00Z',
      cause: { kind: 'button', detail: null },
      place: 'g54',
      before: zero,
      after: { ...zero, x: 42.5 },
      can_be_taken_back: true,
    };
    const history = { ...(await acceptedCommand()), data: { changes: [change], problem: null } };
    sendCommand.mockResolvedValue(history);
    const rendered = render(view());
    choose('Nullpunkte');
    expect(await screen.findByRole('button', { name: 'Zurücknehmen' })).toBeEnabled();
    rendered.rerender(view({ ...available, wcs: false }));
    expect(button('Zurücknehmen')).toBeDisabled();
  });

  it('tastet am Teil an und zeigt nach dem Übernehmen, wo die Achsen am Werkstück stehen', async () => {
    const onZero = vi.fn();
    const seen = (status: StatusData) => (
      <View availability={available} onZero={onZero} status={status} />
    );
    const { rerender } = render(seen(probeStatus));
    choose(de.probing.title);
    // Den Taster selbst misst man unter „Werkzeuge“.
    const { kinds } = de.probing;
    for (const name of [kinds.edge, kinds.corner_inside, kinds.bore, kinds.surface]) {
      expect(button(name)).toBeInTheDocument();
    }
    expect(screen.queryByRole('button', { name: kinds.calibrate_tip })).not.toBeInTheDocument();
    rerender(seen(withResult()));
    choose(de.probing.apply);
    await act(async () => undefined);
    expect(sendCommand).toHaveBeenLastCalledWith(
      'probe.apply',
      expect.objectContaining({ wcs: 'g54' }),
    );
    expect(onZero).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it('sagt auf der Taste und im Dialog, wenn es an dieser Maschine keinen Taster gibt', () => {
    const probing = { ...baseStatus.probing, probe: null };
    const { rerender } = render(view(available, { ...baseStatus, probing }));
    expect(button(/^Antasten/)).toHaveTextContent(de.probing.missing);
    choose('Antasten' + de.probing.missing);
    expect(screen.getByRole('dialog')).toHaveTextContent(de.probing.why.noProbe);
    choose(de.dialog.close);
    // SAFETY: Ist er nicht zu lesen, weiß das niemand.
    rerender(view(available, withoutField('probing')));
    expect(button('Antasten')).toBeDisabled();
  });

  it('SAFETY: joggt mit dem Taster nicht schneller, als auf dem Schirm steht', () => {
    render(view(available, probeStatus));
    const speeds = () =>
      [...document.querySelectorAll('.jog__speeds dd')].map((value) => value.textContent);
    // 10 % von 6000 und 3000 mm/min liegen darunter.
    expect(speeds().slice(0, 3)).toEqual(['600', '600', '300']);
    choose('100 %');
    expect(speeds()).toEqual(['1860', '1860', '1860', de.technology.feedUnit]);
    expect(screen.getByText('Mit dem Taster höchstens 1860 mm/min')).toBeVisible();
    fireEvent.click(jogKey('X', 'plus'));
    expect(sendCommand).toHaveBeenLastCalledWith(
      'jog.increment',
      expect.objectContaining({ axis: 'x', velocity_mm_min: 1860 }),
    );
    cleanup();
    render(view());
    choose('100 %');
    expect(speeds()).toEqual(['6000', '6000', '3000', de.technology.feedUnit]);
    expect(screen.queryByText(/Mit dem Taster/)).toBeNull();
  });

  /** Der Taster liegt ausgesteckt im Schrank, und auch am Messtaster meldet sich etwas. */
  const bothTripped = {
    ...baseStatus.probing,
    probe: { ...baseStatus.probing.probe, tripped: true },
    toolsetter: { ...baseStatus.probing.toolsetter, tripped: true },
  } as StatusFields['probing'];
  it.each(['probe', 'toolsetter'] as const)(
    'SAFETY: sagt beim Joggen, wer gegen etwas drückt (%s)',
    (touching) => {
      // Zwölf Schritte weiter gingen 12 mm in das Teil, und nichts auf dem Schirm verriet es
      // (B-364). Und drückte T1 auf den Messtaster, hieß es „Taster berührt etwas“ (B-380).
      const probing = { ...bothTripped, jog_limit_mm_min: 120, touching };
      const { rerender } = render(view(available, { ...baseStatus, probing }));
      const other = touching === 'probe' ? 'toolsetter' : 'probe';
      expect(screen.getByText(de.setup.touches[touching])).toBeVisible();
      expect(screen.queryByText(de.setup.touches[other])).toBeNull();
      expect(screen.getByText('So lange höchstens 120 mm/min')).toBeVisible();
      rerender(view(available, { ...baseStatus, probing: bothTripped }));
      expect(screen.queryByText(de.setup.touches[touching])).toBeNull();
      expect(screen.queryByText(/höchstens/)).toBeNull();
    },
  );

  it.each([
    [99, 'Bis jemand den Taster antippt, höchstens 120 mm/min'],
    // Nach einem Neustart zählt Antippen erst, wenn jemand gesagt hat, dass er steckt (B-380).
    [0, 'Bis feststeht, was steckt, höchstens 120 mm/min'],
  ])('SAFETY: sagt, was fehlt, solange er nur kriecht (T%d)', (number, says) => {
    const untapped = { ...baseStatus.probing.probe, proven: false };
    const probing = { ...baseStatus.probing, jog_limit_mm_min: 120, probe: untapped };
    const tool = { ...baseStatus.tool, number };
    render(view(available, { ...baseStatus, probing: probing as StatusFields['probing'], tool }));
    expect(screen.getByText(says)).toBeVisible();
  });

  it('misst eine Strecke ab hier und lässt die Istwerte sie zeigen', async () => {
    const onMeasure = vi.fn();
    render(<View availability={available} onMeasure={onMeasure} status={baseStatus} />);
    sendCommand.mockResolvedValueOnce(rejectedResponse('x', 'busy'));
    choose('Strecke messen');
    await act(async () => undefined);
    expect(onMeasure).not.toHaveBeenCalled();
    // Ohne die Stelle weiß niemand, welche Strecke gemeint ist.
    choose('Strecke messen');
    await act(async () => undefined);
    expect(onMeasure).not.toHaveBeenCalled();
    const from = { x: 10, y: 20, z: -5 };
    sendCommand.mockResolvedValueOnce({ ...(await acceptedCommand()), data: from });
    choose('Strecke messen');
    await act(async () => undefined);
    expect(onMeasure).toHaveBeenCalledExactlyOnceWith(from);
    expect(actions()).toEqual(Array(3).fill('position.measure_from_here'));
  });

  it('schaltet ein und beim Drücken schon aus', () => {
    render(view());
    choose(de.setup.enable);
    fireEvent.mouseDown(button(de.setup.disable));
    expect(actions()).toEqual(['machine.enable', 'machine.disable']);
  });
});
