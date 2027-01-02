import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import type { Correction, ProofEntry, SpindleSpeeds } from '../src/api/commissioning';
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
import { pressGuard } from '../src/state/press-guard';
import { cardStatus } from './fixtures';
import { pointer } from './pointer';

const texts = de.commissioning;
const by = 'CB';

/** Was der Service zu jedem Kommando sagt. Die Nachweise nennt `proofs`. */
const sendCommand = vi.fn<CommandSender>();
let proofs: ProofEntry[] = [];
let corrections: Correction[] = [];
let spindle: SpindleSpeeds;
/** Warum er das nächste Kommando ablehnt. */
let refusal: string | null = null;

beforeEach(() => {
  localStorage.clear();
  localStorage.setItem('xorian.commissioning.by', by);
  proofs = [];
  corrections = [];
  spindle = { lowest_rpm: 3000, highest_rpm: 24000, is_fixed: false };
  refusal = null;
  sendCommand.mockReset();
  sendCommand.mockImplementation(async (action) => {
    const head = { v: 1, type: 'command.response', id: 'test' } as const;
    if (action === 'commissioning.get')
      return {
        ...head,
        status: 'accepted',
        data: { revision: 1, machine: 'Meine Fräse', proofs, corrections, spindle },
      };
    return refusal === null
      ? { ...head, status: 'accepted' }
      : { ...head, status: 'rejected', reason: 'not_available', message: refusal };
  });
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
    const moving = ['switch_on', 'drive', 'home'] as const;
    const between = ['release_estop', 'wait', 'already', 'done', 'abandoned'] as const;
    for (const step of [...waiting, ...moving, ...between]) {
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
      detail: 'Von Hand, an der Maschine. Erwartet wird Eingang 7, und nur er darf sich melden.',
    });
    // Hängt er an einer anderen Klemme, sieht niemand, dass er schon gedrückt ist.
    expect(instruction('estop', 'trip')).toEqual({
      task: 'Not-Aus drücken',
      detail: 'Ist er noch gedrückt, zuerst entriegeln und dann neu drücken.',
    });
    expect(instruction(clear, 'clear').task).toBe('Not-Aus wieder entriegeln');
    // War er schon vorher ausgelöst, gibt es nichts loszulassen.
    expect(instruction('switch.x.min', 'already').task).toBe(
      'Endschalter X minus meldet sich schon',
    );
    expect(instruction('switch.x.min', 'clear').task).toBe('Endschalter X minus: wieder loslassen');
    expect(instruction('direction.z', 'answer')).toEqual({
      task: 'Wohin ist Z gerade gefahren?',
      detail: 'Gemeint ist nur der letzte Schritt.',
    });
    expect(instruction(null, 'pull_wires').task).toContain('jeden Draht');
    const ids = ['cable', 'estop', 'switch.x.home', 'wire.3', 'drive.x', 'rest.z', 'direction.y'];
    const more = ['scale.x', 'reference.y', 'spindle.ccw', 'fault.x', 'fault.spindle'];
    const ends = ['stop.z.min', 'stop.x.max', 'stop.y.home'];
    for (const id of [...ids, ...more, ...ends]) {
      // Kein Name fehlt, und keine Lücke steht im Text.
      expect(itemLabel(id)).not.toMatch(/[.{}]/);
      for (const step of commissioningSteps) {
        const { detail, task: order } = instruction(id, step);
        expect(`${order} ${detail}`).not.toMatch(/[{}]/);
        expect(order).not.toBe('');
      }
    }
  });

  it.each([
    ['switch.x.min', 'min', 'das Werkzeug ganz links über dem Tisch'],
    ['switch.x.home', 'min', 'das Werkzeug ganz links über dem Tisch'],
    ['switch.x.max', 'max', 'das Werkzeug ganz rechts über dem Tisch'],
    ['switch.y.min', 'min', 'das Werkzeug ganz vorn über dem Tisch'],
    ['switch.z.max', 'max', 'die Spindel ganz oben'],
  ] as const)('SAFETY: sagt bei %s in Worten, welches Ende gemeint ist', (id, side, where) => {
    // „X minus“ allein sagt niemandem, welcher es ist. Verwechselt sind beide im Profil vertauscht,
    // und vom Schalter weg ginge es danach tiefer hinein (B-405).
    const item = { ...proof(id, 'open'), side };
    const { detail } = instructionFor(running({ proof: id, step: 'trip' }), item);
    expect(detail).toMatch(new RegExp(`^Gemeint ist das Ende, an dem ${where} steht`));
    expect(detail).toContain('Fährt der Tisch, steht er dann ganz');
    // Nach dem Drücken geht es nur noch ums Loslassen.
    expect(instructionFor(running({ proof: id, step: 'clear' }), item).detail).toBeNull();
  });

  it.each([
    ['stop.x.min', 'min', 'X−', 'Endschalter X minus', 'die Maschine muss von selbst ausgehen'],
    ['stop.z.max', 'max', 'Z+', 'Endschalter Z plus', 'die Maschine muss von selbst ausgehen'],
    ['stop.x.home', 'min', 'X−', 'Referenzschalter X', 'Die Maschine bleibt dabei an'],
  ] as const)(
    'SAFETY: nennt bei %s die Taste und was geschehen muss',
    (id, side, name, at, what) => {
      const item = { ...proof(id, 'open'), side };
      const drive = instructionFor(running({ proof: id, step: 'drive' }), item);
      expect(drive.task).toBe(`Mit ${name} in Schritten auf ${at} fahren`);
      expect(drive.detail).toContain(what);
      const before = instructionFor(running({ proof: id, step: 'switch_on' }), item);
      expect(before.task).toContain(`kurz vor ${at} stellen`);
      // Auch wer sie von Hand hinschiebt, muss wissen, an welches Ende.
      expect(before.detail).toMatch(/^Gemeint ist das Ende, .* Bei gedrücktem Not-Aus von Hand/);
    },
  );

  it('SAFETY: sagt am Ende, dass die Hände herauskommen, und zeigt dann auf „Prüfen beenden“', async () => {
    // Kaum war der letzte Schalter losgelassen, konnte an einem anderen Gerät jemand einschalten (B-435).
    proofs = [{ ...proof('switch.x.min', 'proven'), can_skip: true }];
    const at = { page: 'switches', proof: 'switch.x.min' } as const;
    const { show } = await opened({ next: 'drives', running: running({ ...at, step: 'trip' }) });
    expect(key(texts.pause)).not.toHaveClass('touch-button--primary');
    expect(key(texts.skip)).toBeInTheDocument();
    show({ running: running({ page: 'switches', proof: null, step: 'done' }) });
    expect(task()).toHaveTextContent('Fertig: alle Hände aus der Maschine nehmen');
    expect(task()).toHaveTextContent('Bis dahin lässt sich die Maschine nicht einschalten.');
    fireEvent.click(key(texts.pause));
    expect(sent()).toEqual([['commissioning.end', {}]]);
    expect(key(texts.pause)).toHaveClass('touch-button--primary');
    // Was sich dann noch meldet, steht dabei.
    const hint = 'Es meldet sich aber noch: Taster.';
    show({ running: running({ page: 'switches', proof: null, step: 'done', hint }) });
    expect(task()).toHaveTextContent(hint);
    expect(within(task()).queryByRole('button')).not.toBeInTheDocument();
  });

  it('SAFETY: lässt nachsehen, wenn das Gerät weg ist, an dem jemand geprüft hat', async () => {
    proofs = [{ ...proof('switch.x.min', 'open'), can_skip: true }];
    const at = { page: 'switches', proof: 'switch.x.min', step: 'abandoned' } as const;
    const { show } = await opened({ next: 'switches', running: running(at) });
    expect(task()).toHaveTextContent('Nachsehen, ob noch jemand in die Maschine fasst');
    expect(task()).toHaveTextContent('Das Gerät, an dem CB hier geprüft hat, ist nicht mehr');
    expect(key(texts.pause)).toHaveClass('touch-button--primary');
    expect(screen.queryByRole('button', { name: texts.skip })).not.toBeInTheDocument();
    // Was noch gefragt war, kann hier niemand beantworten. Gesehen hat es nur der andere.
    const hint = 'Das Signal kam nicht zurück.';
    show({ running: running({ ...at, hint, other_terminal: 7 }) });
    expect(task()).toHaveTextContent(hint);
    expect(within(task()).queryByRole('button')).not.toBeInTheDocument();
  });

  it('nennt nach dem Kabel, wie die Steuerung wieder anläuft, und danach nur noch das Ende', async () => {
    proofs = [proof('cable', 'proven')];
    const at = running({ page: 'card', proof: null, step: 'done' });
    const { change } = await opened({ next: 'estop', running: at });
    expect(task()).toHaveTextContent('Fertig');
    change({ activity: 'failed', link: { ...cardStatus.link, linuxcnc: 'failed' } });
    expect(task()).toHaveTextContent('Bemerkt: Kabel wieder anstecken');
    expect(task()).toHaveTextContent('oben „Steuerung neu starten“');
  });

  it('verlangt zuerst den Not-Aus und dann Geduld, bevor ein Schalter zählt', async () => {
    proofs = [proof('switch.x.min', 'open')];
    const at = { page: 'switches', proof: 'switch.x.min' } as const;
    const { show } = await opened({
      next: 'switches',
      running: running({ ...at, step: 'release_estop' }),
    });
    expect(task()).toHaveTextContent('Not-Aus entriegeln');
    expect(task()).toHaveTextContent('der Draht seiner Rückmeldung ab');
    expect(task()).not.toHaveTextContent('Endschalter');
    show({ running: running({ ...at, step: 'wait' }) });
    expect(task()).toHaveTextContent('Kurz warten, bis die Antriebe wieder laufen');
  });

  it('verlangt von einer Achse ohne Referenzschalter keine Fahrt', async () => {
    proofs = [{ ...proof('reference.x', 'open'), page: 'homing' }];
    const at = running({ page: 'homing', proof: 'reference.x', step: 'home' });
    const { change } = await opened({ next: 'homing', running: at }, { isOn: true });
    expect(task()).toHaveTextContent('Sie sucht ihren Schalter');
    const x = { ...cardStatus.axes!.x, homing: { ...cardStatus.axes!.x.homing } };
    x.homing.method = 'manual';
    change({ axes: { ...cardStatus.axes!, x } });
    expect(task()).toHaveTextContent('Referenz von X setzen');
    expect(task()).toHaveTextContent('Sie fährt dabei nicht.');
  });

  it('kommt auf einem schmalen Bildschirm in Sicht, sobald er beginnt', async () => {
    proofs = [proof('estop', 'open')];
    const { show } = await opened({ next: 'estop', pages: { card: 'done' } });
    const scroll = vi.spyOn(Element.prototype, 'scrollIntoView');
    const at = { page: 'estop', proof: 'estop' } as const;
    show({ running: running({ ...at, step: 'trip' }) });
    expect(scroll.mock.contexts).toEqual([task()]);
    // SAFETY: Danach rollt nichts mehr von selbst. Die Taste unter dem Finger bliebe nicht, wo sie ist.
    show({ running: running({ ...at, step: 'clear' }) });
    expect(scroll).toHaveBeenCalledOnce();
    scroll.mockRestore();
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
    // Auch auf der Fahrt zu ihm geht es um den Schalter.
    const drive = { page: 'homing', proof: 'stop.z.max', step: 'drive', moved_mm: 1 } as const;
    show({ running: running({ ...drive, tripped: false }) });
    expect(screen.getByText('Endschalter Z plus: frei')).toBeInTheDocument();
  });

  it('fragt nach, wenn sich eine andere Klemme meldet, und nennt beide', async () => {
    // Sonst ginge der falsche Eingang ins Profil, sobald sich jemand an einen anderen Schalter lehnt.
    proofs = [proof('switch.x.min', 'open')];
    const at = { page: 'switches', proof: 'switch.x.min', step: 'trip' } as const;
    await opened({ next: 'switches', running: running({ ...at, other_terminal: 5 }) });
    expect(task()).toHaveTextContent('Gemeldet hat sich stattdessen Eingang 5.');
    expect(sent()).toEqual([]);
    fireEvent.click(key('Das war Endschalter X minus: Eingang 5 ins Profil'));
    // SAFETY: Mit der Nummer, die auf der Taste stand. Inzwischen kann es eine andere sein (B-411).
    expect(sent()).toEqual([
      ['commissioning.answer', { proof: 'switch.x.min', answer: 'this_switch', terminal: 5 }],
    ]);
  });

  it('fragt beim Not-Aus nach seinem Draht, denn beim Drücken melden sich auch andere', async () => {
    proofs = [proof('estop', 'open')];
    const at = { page: 'estop', proof: 'estop', step: 'pull_wire', other_terminal: 16 } as const;
    await opened({ next: 'estop', running: running(at) });
    fireEvent.click(key('Das war der Draht am Not-Aus: Eingang 16 ins Profil'));
    expect(sent()[0]![1]).toMatchObject({ terminal: 16 });
  });

  it.each(['switch.x.min', 'estop', 'scale.x', 'fault.x'])(
    'lässt %s von vorn beginnen, wenn etwas dazwischenkam',
    async (id) => {
      proofs = [proof(id, 'open')];
      const at = running({ proof: id, step: 'drive' });
      const { show } = await opened({ next: 'switches', running: at });
      expect(screen.queryByRole('button', { name: texts.beginAgain })).not.toBeInTheDocument();
      show({ running: { ...at, hint: 'Zugleich haben sich Eingang 1 und 3 gemeldet.' } });
      fireEvent.click(key(texts.beginAgain));
      expect(sent()).toEqual([['commissioning.begin', { page: 'switches', by, proof: id }]]);
    },
  );

  it.each([
    ['switch.x.min', false, 'Endschalter X minus ist jetzt frei', /^Jemand betätigt ihn gerade:/],
    ['switch.x.min', true, 'Endschalter X minus meldet sich wieder', /^Niemand betätigt ihn/],
    ['fault.x', false, 'Störungsmeldung X ist jetzt weg', /hat gerade eine Störung:/],
    ['fault.x', true, 'Störungsmeldung X liegt wieder an', /läuft gerade ohne Störung:/],
  ] as const)(
    'SAFETY: fragt bei %s (meldet sich: %s) nach dem, was gerade ist',
    async (id, tripped, order, question) => {
      // Wer zu früh gedrückt hat und wieder drückt, stimmte sonst zu, und aus dem Öffner wurde ein
      // Schließer (B-439).
      proofs = [proof(id, 'open')];
      const at = { page: 'switches', proof: id, step: 'answer' } as const;
      await opened({ next: 'switches', running: running({ ...at, tripped }) });
      expect(task()).toHaveTextContent(order);
      fireEvent.click(key(texts.beginAgain));
      fireEvent.click(key(question));
      expect(within(task()).getAllByRole('button')).toHaveLength(2);
      expect(sent()).toEqual([
        ['commissioning.begin', { page: 'switches', by, proof: id }],
        ['commissioning.answer', { proof: id, answer: 'inverted' }],
      ]);
    },
  );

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

  it('SAFETY: fragt nach der Fahrt, wenn sich der Schalter des anderen Endes meldet', async () => {
    // Eine von zwei Antworten war falsch: wohin sie fährt, oder wo der Schalter sitzt.
    const id = 'stop.y.min';
    proofs = [{ ...proof(id, 'open'), page: 'homing', side: 'min' }];
    const at = { page: 'homing', proof: id, step: 'answer', moved_mm: -0.6 } as const;
    await opened({ next: 'homing', running: running(at) });
    expect(task()).toHaveTextContent('Ist Y gerade so gefahren?');
    // SAFETY: Was sonst noch gemeldet ist, stand dazwischen, und die Antworten lagen außer Sicht.
    expect(task()).not.toHaveTextContent('Gefahren:');
    expect(screen.getByRole('img', { name: 'Y minus' })).toBeInTheDocument();
    fireEvent.click(key(texts.yesAsShown));
    fireEvent.click(key(texts.noReversed));
    expect(sent().map(([, params]) => params)).toEqual([
      { proof: id, answer: 'as_shown' },
      { proof: id, answer: 'reversed' },
    ]);
    expect(screen.queryByRole('button', { name: texts.didNotMove })).not.toBeInTheDocument();
  });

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

  it.each([
    [3000, 24000, '3000'],
    // Kennt das Profil keine kleinste, ist es ein Zehntel der größten.
    [0, 24000, '2400'],
    [0, 400, '100'],
  ])('SAFETY: schlägt die kleinste Drehzahl vor (%i bis %i)', async (lowest, highest, shown) => {
    spindle = { lowest_rpm: lowest, highest_rpm: highest, is_fixed: false };
    proofs = [{ ...proof('spindle.cw', 'open'), page: 'spindle' }];
    const at = running({ page: 'spindle', proof: 'spindle.cw', step: 'run' });
    await opened({ next: 'spindle', running: at }, { isOn: true });
    expect(screen.getByLabelText(texts.speed)).toHaveValue(shown);
  });

  it('SAFETY: sagt bei einer Spindel am Relais, dass sie sofort mit voller Drehzahl läuft', async () => {
    // „Für den Anfang eine kleine“ stand da. 1000 war eingetragen, und sie lief mit 24000 (B-413).
    vi.useFakeTimers();
    spindle = { lowest_rpm: 0, highest_rpm: 24000, is_fixed: true };
    proofs = [{ ...proof('spindle.cw', 'open'), page: 'spindle' }];
    const at = running({ page: 'spindle', proof: 'spindle.cw', step: 'run' });
    await opened({ next: 'spindle', running: at }, { isOn: true });
    expect(screen.queryByLabelText(texts.speed)).not.toBeInTheDocument();
    expect(task()).toHaveTextContent('Sie läuft sofort mit 24000 U/min. Abstand halten.');
    hold(key(new RegExp(`^${texts.runNow}`)), 1200);
    expect(sent()).toEqual([['spindle.try', { direction: 'cw', rpm: 24000 }]]);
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
    // Vorgewählt ist 1 mm: Ein Zehntel sieht kaum jemand, und dann drückt er immer wieder.
    expect(key('Y plus, 1 mm')).toBeDisabled();
    expect(screen.queryByRole('button', { name: /^[XZ] (plus|minus)/ })).not.toBeInTheDocument();
    fireEvent.click(steps().getByRole('button', { name: de.setup.setupMode }));
    change(inSetup());
    fireEvent.click(key('Y minus, 1 mm'));
    fireEvent.click(key('0,1 mm'));
    fireEvent.click(key('Y plus, 0,1 mm'));
    expect(sent()).toEqual([
      ['setup.enter', {}],
      ['setup.step', { axis: 'y', direction: 'minus', distance_mm: 1 }],
      ['setup.step', { axis: 'y', direction: 'plus', distance_mm: 0.1 }],
    ]);
    change(inSetup('y'));
    expect(key('Y plus, 0,1 mm')).toBeDisabled();
    change(inSetup());
    fireEvent.click(steps().getByRole('button', { name: de.setup.setupMode, pressed: true }));
    expect(sent().at(-1)).toEqual(['setup.leave', {}]);
  });

  it('SAFETY: nehmen vor dem Beginn schon die Achse, die als Nächste dran ist', async () => {
    // Beim Maßstab sind vorher zwei Schritte zu fahren, damit das Spiel heraus ist.
    await opened({ next: 'direction' }, { isOn: true });
    expect(key('Y plus, 1 mm')).toBeInTheDocument();
  });

  it('nehmen nicht die Achse, zu der schon eine Berichtigung wartet', async () => {
    proofs = [
      proofs[0]!,
      { ...proofs[1]!, waits: true },
      { ...proof('direction.z', 'open'), page: 'direction' },
    ];
    corrections = [reversedY];
    await opened({ next: 'direction' }, { isOn: true });
    expect(key('Z plus, 1 mm')).toBeInTheDocument();
  });

  it('gibt es auch für die Fahrt auf einen Schalter, aber nicht für die Referenzfahrt', async () => {
    const open = { ...proof('stop.z.max', 'open'), page: 'homing' as const };
    proofs = [open, { ...proof('reference.z', 'open'), page: 'homing' }];
    const pages = { ...donePower, drives: 'done', direction: 'done', scale: 'done' } as Pages;
    const { show } = await opened({ next: 'homing', pages }, { isOn: true });
    expect(key('Z plus, 1 mm')).toBeInTheDocument();
    show({ running: running({ page: 'homing', proof: 'reference.z', step: 'home' }) });
    expect(screen.queryByRole('region', { name: de.setup.setupMode })).not.toBeInTheDocument();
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
    // SAFETY: Das alte Ergebnis ist damit weg, auch wenn jemand gleich wieder aufhört (B-404).
    const question = within(
      screen.getByRole('dialog', { name: 'Netzwerkkabel noch einmal prüfen' }),
    );
    expect(question.getByText(texts.againText)).toBeInTheDocument();
    expect(sent()).toEqual([]);
    fireEvent.click(question.getByRole('button', { name: texts.againConfirm }));
    expect(sent()).toEqual([['commissioning.begin', { page: 'card', by, proof: 'cable' }]]);
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it('fragen nicht, wo ohnehin nichts mehr gilt', async () => {
    proofs = [proof('switch.x.min', 'outdated'), { ...proof('switch.x.max', 'open'), waits: true }];
    corrections = [{ ...reversedY, proof: 'switch.x.max' }];
    await opened({ next: 'switches', pages: donePower });
    for (const id of ['switch.x.min', 'switch.x.max']) {
      fireEvent.click(within(row(id)).getByRole('button'));
      expect(sent().at(-1)).toEqual(['commissioning.begin', { page: 'switches', by, proof: id }]);
    }
    expect(row('switch.x.max')).toHaveTextContent(texts.states.corrected);
  });

  it('sagen, was nur auf eine Berichtigung wartet, und verlangen es nicht', async () => {
    // An Eingang 2 hängt gar nichts. Den Draht dort abzuziehen hat niemand geschafft.
    proofs = [
      { ...proof('switch.x.max', 'open'), waits: true },
      { ...proof('wire.2', 'open'), can_skip: true, waits: true },
      { ...proof('wire.1', 'open'), can_skip: true },
    ];
    corrections = [{ ...reversedY, proof: 'switch.x.max' }];
    await opened({ next: 'switches', pages: donePower });

    expect(row('wire.2')).toHaveTextContent(texts.states.waiting);
    expect(within(row('wire.2')).queryByRole('button')).not.toBeInTheDocument();
    expect(row('wire.1')).toHaveTextContent(texts.states.open);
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
  it('SAFETY: steht nie neben „Alles ist nachgewiesen“', async () => {
    // Grün darüber, und darunter „Not-Aus: Eingang 16 statt 0“ (B-404).
    const pages = Object.fromEntries(commissioningPages.map((id) => [id, 'done'])) as Pages;
    corrections = [reversedY];
    proofs = [proof('estop', 'proven')];
    const { show } = await opened({ next: null, pages });
    expect(screen.queryByText(texts.allDone)).not.toBeInTheDocument();
    corrections = [];
    show({ revision: 2 });
    expect(await screen.findByText(texts.allDone)).toBeInTheDocument();
  });

  it('sagt, wenn auf der Seite nichts anderes mehr fehlt', async () => {
    proofs = [
      { ...proof('direction.x', 'proven'), page: 'direction' },
      { ...proof('direction.y', 'open'), page: 'direction', waits: true },
    ];
    corrections = [reversedY];
    const pages = { ...donePower, drives: 'done' } as Pages;
    const { show } = await opened({ next: 'direction', pages }, { isOn: true });
    expect(beginKey()).toBeDisabled();
    expect(screen.getByText(texts.onlyCorrections)).toBeInTheDocument();
    corrections = [];
    proofs = [proofs[0]!, { ...proofs[1]!, waits: false }];
    show({ revision: 2 });
    await waitFor(() => expect(beginKey()).toBeEnabled());
  });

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

  it('lässt sich verwerfen, alles zu einem Punkt zusammen', async () => {
    // Wer sich bei der Antwort vertan hatte, kam nur über einen falschen Entwurf davon weg.
    const swapped = (kind: string, value: number) => ({
      proof: 'stop.x.min',
      path: `axes.x.switches.${kind}.input`,
      value,
      before: 3 - value,
      text: `Endschalter X ${kind}: Eingang ${value}.`,
    });
    corrections = [swapped('min', 2), reversedY, swapped('max', 1)];
    proofs = [proof('switch.x.min', 'open')];
    await opened({ next: 'switches', pages: donePower });
    const list = within(screen.getByRole('region', { name: texts.corrections }));
    const [ends] = list.getAllByRole('listitem');
    expect(list.getAllByRole('listitem')).toHaveLength(2);
    expect(ends).toHaveTextContent(/Eingang 2\..*Eingang 1\./);
    expect(ends).not.toHaveTextContent(reversedY.text);
    fireEvent.click(list.getByRole('button', { name: 'Verwerfen: Fahrt auf Endschalter X minus' }));
    expect(sent()).toEqual([['commissioning.discard', { proof: 'stop.x.min' }]]);
  });

  it('SAFETY: wird kein Entwurf, solange noch jemand prüft', async () => {
    // Mit einem anderen Profil bedeuten die Ausgänge vielleicht etwas anderes (B-435).
    corrections = [reversedY];
    proofs = [proof('switch.x.min', 'open')];
    const at = running({ page: 'switches', proof: 'switch.x.min', step: 'trip' });
    await opened({ next: 'switches', pages: donePower, running: at });
    expect(key(texts.correct)).toBeDisabled();
    expect(key(new RegExp(`^${texts.discard}:`))).toBeDisabled();
    expect(screen.getByText(texts.correctionsLater)).toBeInTheDocument();
    expect(screen.queryByText(texts.correctionsText)).not.toBeInTheDocument();
  });
});

describe('Was der Service ablehnt', () => {
  it('SAFETY: steht auf der Seite, auch wenn oben noch eine ältere Meldung steht', async () => {
    // Von der ersten Seite an stand dort das abgezogene Kabel. Es geschah nichts, und niemand sah
    // warum (B-422).
    proofs = [{ ...proof('scale.x', 'open'), page: 'scale' }];
    const pages = { ...donePower, drives: 'done', direction: 'done' } as Pages;
    await opened({ next: 'scale', pages }, { isOn: true });
    refusal = 'Bitte zuerst 2 mm in die Richtung fahren, in der gemessen wird.';
    fireEvent.click(beginKey());
    const shown = await screen.findByRole('alert');
    expect(shown).toHaveTextContent(refusal);
    // Ein Druck darauf nimmt es weg, und das nächste Kommando auch.
    fireEvent.click(shown);
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    fireEvent.click(beginKey());
    await screen.findByRole('alert');
    refusal = null;
    fireEvent.click(beginKey());
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('gehört auch zu einem Schritt im Einrichtbetrieb', async () => {
    proofs = [{ ...proof('direction.x', 'open'), page: 'direction' }];
    const { change } = await opened(
      { next: 'direction', pages: { ...donePower, drives: 'done' } },
      { isOn: true },
    );
    change({
      activity: 'setup',
      setup: { moving: null, moved_mm: { x: 0, y: 0, z: 0 } },
    });
    refusal = 'Ein anderes Gerät ist gerade im Einrichtbetrieb.';
    fireEvent.click(key('X plus, 1 mm'));
    expect(await screen.findByRole('alert')).toHaveTextContent(refusal);
  });
});

describe('Neben der Inbetriebnahme', () => {
  it('SAFETY: schaltet niemand ein, solange jemand Schalter und Drähte anfasst', async () => {
    proofs = [proof('switch.x.min', 'open')];
    const at = { page: 'switches', proof: 'switch.x.min', step: 'trip' } as const;
    const { show } = await opened({ next: 'switches', pages: donePower, running: running(at) });
    const enable = () => key(new RegExp(`^${de.setup.enable}`));
    expect(enable()).toBeDisabled();
    expect(enable()).toHaveTextContent(texts.someoneInside);
    expect(screen.getByText(/CB prüft gerade/)).toBeInTheDocument();
    show({ running: running({ page: 'drives', proof: 'rest.z', step: 'switch_on' }) });
    expect(enable()).toBeEnabled();
    show({ running: null });
    expect(enable()).toBeEnabled();
  });

  it('SAFETY: kommt die Achse nach jeder Fahrt auf einen Endschalter wieder herunter', async () => {
    vi.useFakeTimers();
    proofs = [{ ...proof('stop.x.min', 'open'), page: 'homing' }];
    const pages = { ...donePower, drives: 'done', direction: 'done', scale: 'done' } as Pages;
    const { change } = await opened({ next: 'homing', pages, unproven_axes: ['x'] });
    expect(screen.queryByRole('button', { name: de.setup.leaveLimit })).not.toBeInTheDocument();
    const { io } = cardStatus;
    change({ io: { ...io!, limits: { ...io!.limits, x: { ...io!.limits.x, min: true } } } });
    fireEvent.click(key(de.setup.leaveLimit));
    const dialog = within(screen.getByRole('dialog'));
    expect(dialog.getByText(/hat noch niemand nachgewiesen/)).toBeInTheDocument();
    hold(dialog.getByRole('button', { name: /X/ }), 1200);
    expect(sent()).toEqual([['axis.leave_limit', { axis: 'x', direction: 'plus' }]]);
  });

  it('SAFETY: beginnt der zweite Druck eines Doppelklicks nicht gleich die nächste Seite', async () => {
    // „Weiter mit …“ und „Seite beginnen“ liegen an derselben Stelle (B-431).
    const { quietMs } = pressGuard;
    pressGuard.quietMs = 700;
    vi.useFakeTimers();
    try {
      const drive = { ...proof('drive.x', 'open'), page: 'drives' as const };
      proofs = [proof('estop', 'proven'), drive];
      await opened({ next: 'drives', pages: donePower });
      fireEvent.click(pageKey('estop'));
      act(() => vi.advanceTimersByTime(800));
      fireEvent.click(key('Weiter mit „Antriebe“'));
      expect(beginKey()).toBeDisabled();
      fireEvent.click(beginKey());
      expect(sent()).toEqual([]);
      act(() => vi.advanceTimersByTime(800));
      expect(beginKey()).toBeEnabled();
    } finally {
      pressGuard.quietMs = quietMs;
    }
  });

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
    proofs = [{ ...proof('reference.z', 'open'), page: 'homing' }];
    const pages = { ...donePower, drives: 'done', direction: 'done', scale: 'done' } as Pages;
    await opened(
      {
        next: 'homing',
        pages,
        running: running({ page: 'homing', proof: 'reference.z', step: 'home' }),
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
    waits: false,
    can_skip: false,
    terminals: [1],
    side: null,
    about: null,
    result: isShown ? 'Gesehen.' : null,
    by: isShown ? 'MM' : null,
    at: isShown ? '2027-01-01T10:15:00Z' : null,
  };
}

const reversedY: Correction = {
  proof: 'direction.y',
  path: 'axes.y.drive.reverse',
  value: true,
  before: false,
  text: 'Achse Y fährt künftig andersherum.',
};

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
      unproven_axes: [],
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
