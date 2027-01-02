import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import type { Correction, ProofEntry } from '../src/api/commissioning';
import {
  commissioningPages,
  commissioningSteps,
  type CommissioningPage,
  type CommissioningStatus,
  type RunningProof,
  type StatusData,
} from '../src/api/protocol';
import { Commissioning } from '../src/features/commissioning/commissioning';
import { instructionFor, itemLabel } from '../src/features/commissioning/labels';
import type { CommandSender } from '../src/features/setup/use-continuous-jog';
import { de, interpolate } from '../src/i18n/de';
import { cardStatus } from './fixtures';
import { pointer } from './pointer';

const texts = de.commissioning;
const by = 'CB';

/** Was der Service zu jedem Kommando sagt. Die Nachweise nennt `proofs`. */
const sendCommand = vi.fn<CommandSender>();
let proofs: ProofEntry[] = [];
let corrections: Correction[] = [];

beforeEach(() => {
  localStorage.clear();
  localStorage.setItem('xorian.commissioning.by', by);
  proofs = [];
  corrections = [];
  sendCommand.mockReset();
  sendCommand.mockImplementation(async (action) => ({
    v: 1,
    type: 'command.response',
    id: 'test',
    status: 'accepted',
    ...(action === 'commissioning.get'
      ? { data: { revision: 1, machine: 'Meine Fräse', proofs, corrections } }
      : {}),
  }));
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

describe('Seiten der Inbetriebnahme', () => {
  it('stehen alle da, mit ihrem Stand als Wort, und die erste offene ist schon gewählt', async () => {
    proofs = [proof('card', 'proven'), proof('cable', 'proven'), proof('estop', 'open')];
    await opened({ pages: { card: 'done', probes: 'absent' }, next: 'estop' });
    const keys = pageKeys();
    expect(keys).toHaveLength(commissioningPages.length);
    expect(keys.map((key) => key.getAttribute('aria-label'))).toContain(
      `${texts.pages.card}, ${texts.pageState.done}`,
    );
    expect(pageKey('estop')).toHaveAttribute('aria-current', 'page');
    expect(pageKey('probes')).toBeDisabled();
    expect(screen.getByText('0 von 1 nachgewiesen')).toBeInTheDocument();
    fireEvent.click(pageKey('card'));
    expect(screen.getByText('2 von 2 nachgewiesen')).toBeInTheDocument();
    expect(screen.getByText(texts.intro.card)).toBeInTheDocument();
  });

  it('SAFETY: folgen dem Service, solange er auf etwas wartet', async () => {
    // Wer inzwischen auf einer anderen Seite stünde, sähe nicht, was die Maschine gerade erwartet.
    proofs = [proof('estop', 'open')];
    const { show } = await opened({ next: 'estop' });
    fireEvent.click(pageKey('direction'));
    expect(pageKey('direction')).toHaveAttribute('aria-current', 'page');
    show({ running: running({ page: 'estop', proof: 'estop', step: 'trip' }) });
    expect(pageKey('estop')).toHaveAttribute('aria-current', 'page');
    for (const key of pageKeys()) expect(key).toBeDisabled();
  });

  it.each<[CommissioningPage, Partial<CommissioningStatus['pages']>, boolean, string | null]>([
    ['card', {}, false, null],
    ['card', {}, true, texts.mustBeOff],
    ['estop', {}, false, null],
    ['estop', { card: 'open' }, false, 'Zuerst kommt die Seite „Karte“.'],
    ['switches', {}, true, texts.mustBeOff],
    ['drives', {}, false, null],
    ['direction', {}, false, texts.mustBeOn],
    ['direction', {}, true, null],
    ['scale', {}, false, texts.mustBeOn],
    ['homing', {}, false, null],
    ['spindle', {}, false, texts.mustBeOn],
    ['spindle', { homing: 'open', drives: 'open' }, true, 'Zuerst kommt die Seite „Antriebe“.'],
    ['probes', {}, true, texts.mustBeOff],
  ])('%s: sagt vorher, warum es noch nicht geht (%#)', async (page, open, isOn, reason) => {
    const done = Object.fromEntries(commissioningPages.map((id) => [id, 'done'])) as Pages;
    proofs = [{ ...proof('estop', 'open'), page }];
    await opened({ next: page, pages: { ...done, [page]: 'open', ...open } }, { isOn });
    expect(beginKey().disabled).toBe(reason !== null);
    if (reason !== null) expect(screen.getByText(reason)).toBeInTheDocument();
  });

  it('beginnen nicht, solange die Steuerung noch startet', async () => {
    // Nach jedem Aktivieren dauert das einige Sekunden. Abgelehnt hätte es der Service ohnehin.
    proofs = [proof('estop', 'open')];
    const { change } = await opened({ next: 'estop', pages: { card: 'done' } });
    expect(beginKey()).toBeEnabled();
    change({ activity: 'starting', link: { ...cardStatus.link, linuxcnc: 'starting' } });
    expect(beginKey()).toBeDisabled();
    expect(screen.getByText(texts.notReady)).toBeInTheDocument();
  });

  it('SAFETY: beginnen erst, wenn dasteht, wer prüft, und merken es sich auf diesem Gerät', async () => {
    localStorage.clear();
    proofs = [proof('estop', 'open')];
    await opened({ next: 'estop', pages: { card: 'done' } });
    expect(beginKey()).toBeDisabled();
    expect(screen.getByText(texts.whoHint)).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText(texts.who), { target: { value: ' MM ' } });
    fireEvent.click(beginKey());
    expect(sent()).toEqual([['commissioning.begin', { page: 'estop', by: 'MM' }]]);
    cleanup();
    await opened({ next: 'estop', pages: { card: 'done' } });
    expect(screen.getByLabelText(texts.who)).toHaveValue(' MM ');
  });

  it('führen weiter, wenn alles darauf nachgewiesen ist, und sagen am Ende, dass nichts fehlt', async () => {
    const drive = { ...proof('drive.x', 'open'), page: 'drives' as const };
    proofs = [proof('estop', 'open'), drive];
    const { show } = await opened({ next: 'estop', pages: { card: 'done' } });
    fireEvent.click(beginKey());
    show({ running: running({ page: 'estop', proof: 'estop', step: 'trip' }) });
    proofs = [proof('estop', 'proven'), drive];
    show({
      next: 'drives',
      pages: { card: 'done', estop: 'done' },
      revision: 2,
      running: null,
    });
    // Die fertige Seite bleibt stehen. Sonst sähe niemand, was dabei herauskam.
    expect(pageKey('estop')).toHaveAttribute('aria-current', 'page');
    fireEvent.click(await screen.findByRole('button', { name: 'Weiter mit „Antriebe“' }));
    expect(pageKey('drives')).toHaveAttribute('aria-current', 'page');
    expect(beginKey()).toBeInTheDocument();
    show({ next: null });
    expect(screen.getByRole('status')).toHaveTextContent(texts.allDone);
  });

  it.each([
    [false, 'estop', texts.practice],
    [true, 'estop', texts.neededForPower],
    [true, 'drives', texts.neededForPrograms],
  ] as const)('sagen, was daran hängt (%s, %s)', async (required, next, text) => {
    const pages = { ...openPages, card: 'done', ...(next === 'drives' ? donePower : {}) } as Pages;
    await opened({ next, pages, required });
    expect(screen.getByText(text)).toBeInTheDocument();
  });

  it('sagen ohne Status, dass nichts zu lesen ist, statt leer zu sein', () => {
    render(
      <Commissioning isBusy={false} onCorrect={vi.fn()} sendCommand={sendCommand} status={null} />,
    );
    expect(screen.getByText(texts.unavailable)).toBeInTheDocument();
  });
});

describe('SAFETY: Der Auftrag', () => {
  it('hat keine Taste für „erledigt“, solange der Service auf ein Signal wartet', async () => {
    // Ein Häkchen beweist nichts. Weiter geht es erst, wenn sich wirklich etwas meldet (ADR-0042).
    const waiting = ['unplug', 'trip', 'clear', 'pull_wire', 'reconnect', 'pull_wires'] as const;
    const moving = ['switch_on', 'drive', 'home', 'stop_it'] as const;
    for (const step of [...waiting, ...moving]) {
      proofs = [proof('switch.x.min', 'open')];
      await opened({
        next: 'switches',
        running: running({ page: 'switches', proof: 'switch.x.min', step }),
      });
      expect(within(task()).queryAllByRole('button'), step).toEqual([]);
      cleanup();
    }
  });

  it('nennt zu jedem Schritt, was zu tun ist, mit Achse und Klemme', () => {
    const { clear, trip, unplug } = { unplug: 'cable', trip: 'switch.y.max', clear: 'estop' };
    const instruction = (id: string | null, step: RunningProof['step']) =>
      instructionFor(running({ proof: id, step }), { ...proof('estop', 'open'), terminals: [7] });
    expect(instruction(unplug, 'unplug').task).toBe('Netzwerkkabel der Karte abziehen');
    expect(instruction(trip, 'trip')).toEqual({
      task: 'Endschalter Y plus: jetzt betätigen',
      detail:
        'Von Hand, an der Maschine. Erwartet wird Eingang 7. Jeder andere Schalter zählt nicht.',
    });
    expect(instruction(clear, 'clear').task).toBe('Not-Aus wieder entriegeln');
    // War er schon vorher ausgelöst, gibt es nichts loszulassen.
    const already = running({ proof: 'switch.x.min', step: 'clear', hint: 'Steht sie darauf?' });
    expect(instructionFor(already, undefined).task).toBe('Endschalter X minus meldet sich schon');
    expect(instruction('direction.z', 'answer').task).toBe('Wohin ist Z gefahren?');
    expect(instruction(null, 'pull_wires').task).toContain('jeden Draht');
    const ids = ['cable', 'estop', 'switch.x.home', 'wire.3', 'drive.x', 'rest.z', 'direction.y'];
    const more = ['scale.x', 'stop.z', 'reference.y', 'spindle.ccw', 'fault.x', 'fault.spindle'];
    for (const id of [...ids, ...more]) {
      // Kein Name fehlt, und keine Lücke steht im Text.
      expect(itemLabel(id)).not.toMatch(/[.{}]/);
      for (const step of commissioningSteps) {
        const { detail, task: order } = instruction(id, step);
        expect(`${order} ${detail}`).not.toMatch(/[{}]/);
        expect(order).not.toBe('');
      }
    }
  });

  it('zeigt das Signal, auf das es ankommt, und was im Weg steht', async () => {
    proofs = [proof('switch.x.min', 'open')];
    const at = { page: 'switches', proof: 'switch.x.min', step: 'trip' } as const;
    const { show } = await opened({
      next: 'switches',
      running: running({ ...at, tripped: false }),
    });
    expect(task()).toHaveTextContent('Endschalter X minus: frei');
    const hint = 'Er meldet sich schon, bevor ihn jemand betätigt.';
    show({ running: running({ ...at, tripped: true, hint }) });
    expect(task()).toHaveTextContent('Endschalter X minus: meldet sich');
    expect(task()).toHaveTextContent(hint);
    show({ running: running({ page: 'estop', proof: 'estop', step: 'clear', tripped: true }) });
    expect(task()).toHaveTextContent(texts.estopChain.open);
    show({ running: running({ page: 'direction', proof: 'direction.x', moved_mm: -0.1 }) });
    expect(task()).toHaveTextContent('Gefahren: -0,1 mm');
  });

  it('fragt nach, wenn sich eine andere Klemme meldet, und nennt beide', async () => {
    // Sonst ginge der falsche Eingang ins Profil, sobald sich jemand an einen anderen Schalter lehnt.
    proofs = [proof('switch.x.min', 'open')];
    const at = { page: 'switches', proof: 'switch.x.min', step: 'trip' } as const;
    await opened({ next: 'switches', running: running({ ...at, other_terminal: 5 }) });
    expect(task()).toHaveTextContent('Gemeldet hat sich stattdessen Eingang 5.');
    expect(sent()).toEqual([]);
    fireEvent.click(key('Das war Endschalter X minus: Eingang 5 ins Profil'));
    expect(sent()).toEqual([
      ['commissioning.answer', { proof: 'switch.x.min', answer: 'this_switch' }],
    ]);
  });

  it('lässt bei einem Schalter, der sich schon meldet, von vorn beginnen oder ihn umkehren', async () => {
    proofs = [proof('switch.x.min', 'open')];
    const at = { page: 'switches', proof: 'switch.x.min', step: 'answer' } as const;
    await opened({ next: 'switches', running: running({ ...at, tripped: true }) });
    fireEvent.click(key(texts.beginAgain));
    fireEvent.click(key(texts.isInverted));
    expect(sent()).toEqual([
      ['commissioning.begin', { page: 'switches', by, proof: 'switch.x.min' }],
      ['commissioning.answer', { proof: 'switch.x.min', answer: 'inverted' }],
    ]);
  });

  it('nimmt den Vergleich mit dem Datenblatt nur als Antwort eines Menschen', async () => {
    proofs = [{ ...proof('drive.x', 'open'), page: 'drives', about: '320 Schritte je mm' }];
    await opened({
      next: 'drives',
      running: running({ page: 'drives', proof: 'drive.x', step: 'compare' }),
    });
    expect(screen.getByRole('table')).toHaveTextContent('320 Schritte je mm');
    fireEvent.click(key(texts.compared));
    expect(sent()).toEqual([['commissioning.answer', { proof: 'drive.x', answer: 'compared' }]]);
  });

  it.each([
    ['x', 0.1, 'X plus'],
    ['x', -0.1, 'X minus'],
    ['y', 0.1, 'Y plus'],
    ['z', -1, 'Z minus'],
  ] as const)(
    'zeigt den Pfeil so, wie %s zuletzt fahren sollte (%s)',
    async (axis, moved_mm, label) => {
      // Der Pfeil zeigte sonst immer nach plus, und „wie der Pfeil“ hieße bei minus das Gegenteil.
      const id = `direction.${axis}`;
      proofs = [{ ...proof(id, 'open'), page: 'direction' }];
      await opened(
        {
          next: 'direction',
          running: running({ page: 'direction', proof: id, step: 'answer', moved_mm }),
        },
        { isOn: true },
      );
      expect(screen.getByRole('img', { name: label })).toBeInTheDocument();
      expect(task()).toHaveTextContent(texts.wayOf[axis][moved_mm < 0 ? 'minus' : 'plus']);
      for (const name of [texts.asShown, texts.reversed, texts.didNotMove]) {
        fireEvent.click(key(name));
      }
      expect(sent().map(([, params]) => params)).toEqual([
        { proof: id, answer: 'as_shown' },
        { proof: id, answer: 'reversed' },
        { proof: id, answer: 'did_not_move' },
      ]);
    },
  );

  it.each([
    ['x', 'plus', 0],
    ['x', 'minus', 180],
    ['y', 'plus', -90],
    ['y', 'minus', 90],
    ['z', 'plus', -90],
    ['z', 'minus', 90],
  ] as const)('dreht den Pfeil für %s %s um %i Grad', async (axis, direction, degrees) => {
    const id = `direction.${axis}`;
    proofs = [{ ...proof(id, 'open'), page: 'direction' }];
    const moved_mm = direction === 'plus' ? 1 : -1;
    await opened(
      {
        next: 'direction',
        running: running({ page: 'direction', proof: id, step: 'answer', moved_mm }),
      },
      { isOn: true },
    );
    const transform = screen.getByRole('img').querySelector('g')!.getAttribute('transform');
    expect(transform).toContain(`rotate(${degrees})`);
  });

  it('nimmt eine gemessene Länge mit Komma, aber nichts, was keine ist', async () => {
    proofs = [{ ...proof('scale.x', 'open'), page: 'scale' }];
    await opened(
      {
        next: 'scale',
        running: running({ page: 'scale', proof: 'scale.x', step: 'measure', moved_mm: 10 }),
      },
      { isOn: true },
    );
    const value = screen.getByLabelText(texts.measured);
    for (const wrong of ['', 'zehn', '-3', '1,2,3']) {
      fireEvent.change(value, { target: { value: wrong } });
      expect(key(texts.take), wrong).toBeDisabled();
    }
    fireEvent.change(value, { target: { value: '9,98' } });
    fireEvent.click(key(texts.take));
    expect(sent()).toEqual([['commissioning.answer', { proof: 'scale.x', measured_mm: 9.98 }]]);
    expect(value).toHaveValue('');
  });

  it('lässt die Spindel nur laufen, solange es jemand hält, in der gefragten Richtung', async () => {
    vi.useFakeTimers();
    proofs = [{ ...proof('spindle.ccw', 'open'), page: 'spindle' }];
    const at = { page: 'spindle', proof: 'spindle.ccw', step: 'run' } as const;
    const { show } = await opened({ next: 'spindle', running: running(at) }, { isOn: true });
    const run = () => key(new RegExp(`^${texts.runNow}`));
    fireEvent.change(screen.getByLabelText(texts.speed), { target: { value: '' } });
    expect(run()).toBeDisabled();
    expect(screen.getByText(texts.needsSpeed)).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText(texts.speed), { target: { value: '6000' } });
    expect(screen.queryByText(texts.needsSpeed)).not.toBeInTheDocument();
    fireEvent.click(run());
    hold(run(), 300);
    expect(sent()).toEqual([]);
    hold(run(), 1200);
    expect(sent()).toEqual([['spindle.try', { direction: 'ccw', rpm: 6000 }]]);
    // Wie herum sie lief, fragt er danach. Noch einmal laufen lassen geht weiter.
    show({ running: running({ ...at, step: 'answer' }) });
    for (const name of [texts.rightWay, texts.wrongWay, texts.didNotTurn]) {
      fireEvent.click(key(name));
    }
    expect(
      sent()
        .slice(1)
        .map(([, params]) => params),
    ).toEqual([
      { proof: 'spindle.ccw', answer: 'right_way' },
      { proof: 'spindle.ccw', answer: 'wrong_way' },
      { proof: 'spindle.ccw', answer: 'did_not_turn' },
    ]);
    fireEvent.change(screen.getByLabelText(texts.speed), { target: { value: '0' } });
    expect(run()).toBeDisabled();
  });
});

describe('Die Tasten der Achse', () => {
  const at = { page: 'direction', proof: 'direction.y', step: 'drive' } as const;
  const inSetup = (moving: 'y' | null = null) => ({
    activity: 'setup' as const,
    setup: { moving, moved_mm: { x: 0, y: 0, z: 0 } },
  });
  beforeEach(() => {
    proofs = [
      { ...proof('direction.x', 'proven'), page: 'direction' },
      { ...proof('direction.y', 'open'), page: 'direction' },
    ];
  });
  const steps = () => within(screen.getByRole('region', { name: de.setup.setupMode }));

  it('SAFETY: fahren nur die, um die es geht, und nur im Einrichtbetrieb', async () => {
    const { change } = await opened({ next: 'direction', running: running(at) }, { isOn: true });
    // Da sind sie immer. Was erst auf einen Druck erscheint, träfe der zweite.
    expect(key('Y plus, 0,1 mm')).toBeDisabled();
    expect(screen.queryByRole('button', { name: /^[XZ] (plus|minus)/ })).not.toBeInTheDocument();
    fireEvent.click(steps().getByRole('button', { name: de.setup.setupMode }));
    change(inSetup());
    fireEvent.click(key('1 mm'));
    fireEvent.click(key('Y minus, 1 mm'));
    expect(sent()).toEqual([
      ['setup.enter', {}],
      ['setup.step', { axis: 'y', direction: 'minus', distance_mm: 1 }],
    ]);
    change(inSetup('y'));
    expect(key('Y plus, 1 mm')).toBeDisabled();
    change(inSetup());
    fireEvent.click(steps().getByRole('button', { name: de.setup.setupMode, pressed: true }));
    expect(sent().at(-1)).toEqual(['setup.leave', {}]);
  });

  it('SAFETY: nehmen vor dem Beginn schon die Achse, die als Nächste dran ist', async () => {
    // Beim Maßstab sind vorher zwei Schritte zu fahren, damit das Spiel heraus ist.
    await opened({ next: 'direction' }, { isOn: true });
    expect(key('Y plus, 0,1 mm')).toBeInTheDocument();
  });

  it('SAFETY: beenden den Einrichtbetrieb, sobald jemand weggeht', async () => {
    const { change } = await opened({ next: 'direction', running: running(at) }, { isOn: true });
    change(inSetup());
    sendCommand.mockClear();
    cleanup();
    expect(sent()).toEqual([['setup.leave', {}]]);
  });

  it('gibt es nur, wo jemand im Einrichtbetrieb fährt', async () => {
    proofs = [proof('estop', 'open')];
    await opened({ next: 'estop', pages: { card: 'done' } });
    expect(screen.queryByRole('region', { name: de.setup.setupMode })).not.toBeInTheDocument();
    cleanup();
    proofs = [{ ...proof('drive.x', 'open'), page: 'drives' }];
    await opened({ next: 'drives', pages: donePower }, { isOn: true });
    expect(screen.queryByRole('region', { name: de.setup.setupMode })).not.toBeInTheDocument();
  });
});

describe('Die Ergebnisse', () => {
  const row = (id: string) =>
    screen.getByRole('rowheader', { name: new RegExp(itemLabel(id)) }).closest('tr')!;

  it('nennen, was gesehen wurde, von wem und wann, und was veraltet ist', async () => {
    proofs = [
      { ...proof('switch.x.min', 'proven'), about: 'Eingang 1, Öffner', result: 'Gesehen.' },
      { ...proof('switch.x.max', 'outdated'), result: 'Gesehen.' },
      { ...proof('fault.x', 'skipped'), result: 'Meldet nichts.' },
      // Was offen ist, hat kein Ergebnis, auch wenn einmal eines dastand.
      { ...proof('switch.y.min', 'open'), result: 'Von davor.' },
    ];
    await opened({ next: 'switches', pages: donePower });
    expect(row('switch.x.min')).toHaveTextContent('Eingang 1, Öffner');
    expect(row('switch.x.min')).toHaveTextContent(/nachgewiesenGesehen\.MM, .*10:15/);
    expect(row('switch.x.max')).toHaveTextContent(texts.outdatedHint);
    expect(row('fault.x')).toHaveTextContent('Meldet nichts.');
    expect(row('switch.y.min')).not.toHaveTextContent('Von davor.');
    // Übergangenes zählt, Veraltetes nicht.
    expect(screen.getByText('2 von 4 nachgewiesen')).toBeInTheDocument();
  });

  it('lassen sich einzeln noch einmal prüfen, die Karte nicht', async () => {
    proofs = [proof('card', 'proven'), proof('cable', 'proven')];
    await opened({ next: 'estop', pages: { card: 'done' } });
    fireEvent.click(pageKey('card'));
    expect(within(row('card')).queryByRole('button')).not.toBeInTheDocument();
    fireEvent.click(within(row('cable')).getByRole('button'));
    expect(sent()).toEqual([['commissioning.begin', { page: 'card', by, proof: 'cable' }]]);
  });

  it('SAFETY: lassen nur übergehen, was der Service erlaubt, und nur mit Grund', async () => {
    proofs = [proof('switch.x.min', 'open'), { ...proof('fault.x', 'open'), can_skip: true }];
    await opened({ next: 'switches', pages: donePower });
    expect(within(row('switch.x.min')).queryByRole('button')).not.toBeInTheDocument();
    fireEvent.click(within(row('fault.x')).getByRole('button'));
    const dialog = within(screen.getByRole('dialog', { name: 'Störungsmeldung X übergehen' }));
    const confirm = () => dialog.getByRole('button', { name: texts.skipConfirm });
    for (const reason of ['', '  x  ']) {
      fireEvent.change(dialog.getByRole('textbox'), { target: { value: reason } });
      expect(confirm()).toBeDisabled();
    }
    fireEvent.change(dialog.getByRole('textbox'), { target: { value: ' Meldet keine. ' } });
    fireEvent.click(confirm());
    expect(sent()).toEqual([
      ['commissioning.skip', { proof: 'fault.x', by, reason: 'Meldet keine.' }],
    ]);
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it('SAFETY: kommen neu, sobald sich etwas daran ändert, und nur dann', async () => {
    proofs = [proof('estop', 'open')];
    const { change, show } = await opened({ next: 'estop', pages: { card: 'done' } });
    const asked = () => sendCommand.mock.calls.filter(([name]) => name === 'commissioning.get');
    expect(asked()).toHaveLength(1);
    change({ feed_rate_set: 5 });
    await act(async () => undefined);
    expect(asked()).toHaveLength(1);
    proofs = [proof('estop', 'proven')];
    show({ revision: 2 });
    await waitFor(() => expect(row('estop')).toHaveTextContent(texts.states.proven));
    expect(asked()).toHaveLength(2);
  });

  it('SAFETY: nehmen keine alte Antwort, die erst nach der neuen kommt', async () => {
    proofs = [proof('estop', 'open')];
    const { show } = await opened({ next: 'estop', pages: { card: 'done' } });
    let late: () => void = () => undefined;
    const answer = sendCommand.getMockImplementation()!;
    sendCommand.mockImplementationOnce(async (...command) => {
      const old = await answer(...command);
      await new Promise<void>((resolve) => (late = resolve));
      return old;
    });
    show({ revision: 2 });
    proofs = [proof('estop', 'proven')];
    show({ revision: 3 });
    await waitFor(() => expect(row('estop')).toHaveTextContent(texts.states.proven));
    await act(async () => late());
    expect(row('estop')).toHaveTextContent(texts.states.proven);
  });
});

describe('Was im Profil zu berichtigen ist', () => {
  it('steht im Klartext da und wird auf einen Druck ein Entwurf', async () => {
    const text = 'Endschalter X minus hängt an Eingang 5 und nicht an 1.';
    corrections = [
      { proof: 'switch.x.min', path: 'axes.x.switches.min.input', value: 5, before: 1, text },
      {
        proof: 'direction.x',
        path: 'axes.x.drive.reverse',
        value: true,
        before: false,
        text: 'X läuft andersherum.',
      },
    ];
    proofs = [proof('switch.x.min', 'open')];
    const onCorrect = vi.fn();
    const { rerender } = await opened({ next: 'switches', pages: donePower }, { onCorrect });
    const list = screen.getByRole('region', { name: texts.corrections });
    expect(list).toHaveTextContent(text);
    fireEvent.click(key(texts.correct));
    expect(onCorrect).toHaveBeenCalledExactlyOnceWith([
      { path: 'axes.x.switches.min.input', value: 5 },
      { path: 'axes.x.drive.reverse', value: true },
    ]);
    rerender({ isBusy: true });
    expect(key(texts.correct)).toBeDisabled();
  });
});

describe('Neben der Inbetriebnahme', () => {
  it('SAFETY: lässt sich die Maschine immer ausschalten und erst mit den Nachweisen einschalten', async () => {
    proofs = [proof('estop', 'open')];
    const { show } = await opened({ next: 'estop', pages: { card: 'done' } });
    const enable = () => key(new RegExp(`^${de.setup.enable}`));
    expect(enable()).toBeDisabled();
    expect(enable()).toHaveTextContent(de.setup.needsProofs);
    fireEvent.mouseDown(key(de.setup.disable));
    show({ next: 'drives', pages: donePower });
    expect(enable()).toBeEnabled();
    fireEvent.click(enable());
    expect(sent().map(([name]) => name)).toEqual(['machine.disable', 'machine.enable']);
  });

  it('SAFETY: schlägt für die Referenzfahrt die Achse vor, um die es geht, statt alle', async () => {
    proofs = [{ ...proof('stop.z', 'open'), page: 'homing' }];
    const pages = { ...donePower, drives: 'done', direction: 'done', scale: 'done' } as Pages;
    await opened(
      {
        next: 'homing',
        pages,
        running: running({ page: 'homing', proof: 'stop.z', step: 'home' }),
      },
      { isOn: true },
    );
    fireEvent.click(key(de.setup.home));
    const chosen = within(screen.getByRole('dialog')).getAllByRole('button', { pressed: true });
    expect(chosen[0]).toHaveTextContent('Z');
    fireEvent.click(key(de.homing.start));
    expect(sent()).toEqual([['axis.home', { axis: 'z' }]]);
  });

  it('bleibt der Auftrag zum Netzwerkkabel stehen, während die Steuerung ausfällt', async () => {
    // Genau das soll sie dabei. Ohne den Text wüsste niemand, wie es weitergeht.
    proofs = [proof('card', 'proven'), { ...proof('cable', 'open'), can_skip: true }];
    const { change } = await opened({
      next: 'card',
      running: running({ page: 'card', proof: 'cable', step: 'unplug' }),
    });
    change({ activity: 'failed', link: { ...cardStatus.link, linuxcnc: 'failed' } });
    expect(task()).toHaveTextContent('Netzwerkkabel der Karte abziehen');
    expect(task()).toHaveTextContent('Steuerung neu starten');
  });
});

type Pages = CommissioningStatus['pages'];
const openPages = Object.fromEntries(commissioningPages.map((id) => [id, 'open'])) as Pages;
/** Damit lässt sich die Maschine einschalten. */
const donePower = { card: 'done', estop: 'done', switches: 'done' } as const;

function proof(id: string, state: ProofEntry['state']): ProofEntry {
  const page = { card: 'card', cable: 'card', estop: 'estop' }[id] ?? 'switches';
  const isShown = state !== 'open';
  return {
    id,
    page: page as CommissioningPage,
    state,
    can_skip: false,
    terminals: [1],
    about: null,
    result: isShown ? 'Gesehen.' : null,
    by: isShown ? 'MM' : null,
    at: isShown ? '2027-01-01T10:15:00Z' : null,
  };
}

const running = (changes: Partial<RunningProof>): RunningProof => ({
  page: 'switches',
  proof: null,
  by,
  step: 'drive',
  tripped: null,
  other_terminal: null,
  moved_mm: null,
  hint: null,
  ...changes,
});

/** Öffnet die Inbetriebnahme an einer Karte. Nicht genannte Seiten sind noch offen. */
async function opened(
  state: Partial<Omit<CommissioningStatus, 'pages'>> & { pages?: Partial<Pages> },
  { isOn = false, onCorrect = vi.fn() }: { isOn?: boolean; onCorrect?: () => void } = {},
) {
  let isBusy = false;
  let status: StatusData = {
    ...cardStatus,
    activity: isOn ? 'idle' : 'off',
    machine_state: isOn ? 'on' : 'off',
    commissioning: {
      revision: 1,
      next: null,
      running: null,
      required: true,
      directions_unproven: [],
      ...state,
      pages: { ...openPages, ...state.pages },
    },
  };
  const view = () => (
    <Commissioning
      isBusy={isBusy}
      onCorrect={onCorrect}
      sendCommand={sendCommand}
      status={status}
    />
  );
  const rendered = render(view());
  await act(async () => undefined);
  const change = (changes: Partial<StatusData>) => {
    status = { ...status, ...changes };
    rendered.rerender(view());
  };
  return {
    change,
    rerender: (changes: { isBusy: boolean }) => {
      isBusy = changes.isBusy;
      rendered.rerender(view());
    },
    show: (changes: typeof state) =>
      change({
        commissioning: {
          ...status.commissioning!,
          ...changes,
          pages: { ...status.commissioning!.pages, ...changes.pages },
        },
      }),
  };
}

const key = (name: string | RegExp) => screen.getByRole<HTMLButtonElement>('button', { name });
const beginKey = () => key(new RegExp(`^(${texts.begin}|${texts.goOn})$`));
const pageKeys = () =>
  within(screen.getByRole('navigation', { name: texts.title })).getAllByRole('button');
const pageKey = (page: CommissioningPage) =>
  screen.getByRole('button', { name: new RegExp(`^${interpolate(texts.pages[page], {})}, `) });
const task = () => document.querySelector<HTMLElement>('.task')!;

/** Was der Bediener verlangt hat. Das Lesen der Nachweise zählt nicht. */
const sent = () => sendCommand.mock.calls.filter(([name]) => name !== 'commissioning.get');

/** Hält eine Taste so lange. */
function hold(target: HTMLElement, milliseconds: number): void {
  pointer('pointerDown', { button: 0 }, target);
  act(() => vi.advanceTimersByTime(milliseconds));
  pointer('pointerUp', { button: 0 }, target);
}
