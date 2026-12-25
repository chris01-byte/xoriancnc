import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { App } from '../src/app';
import type { StatusFields } from '../src/api/protocol';
import { de } from '../src/i18n/de';
import { pressGuard } from '../src/state/press-guard';
import { FakeWebSocket } from './fake-websocket';
import {
  acceptedResponse,
  apiEvent,
  baseStatus,
  fullStatus,
  pendingToolChange,
  toolChangeStatus,
  rejectedResponse,
  statusDelta,
} from './fixtures';
import { pointer } from './pointer';

/** Die ganze App an einem Service, der verstummt, ausfällt oder nicht alles lesen kann. */
describe('Verbindung und Werte', () => {
  let sockets: FakeWebSocket[];

  beforeEach(() => {
    vi.useFakeTimers();
    sockets = [];
    vi.stubGlobal(
      'WebSocket',
      vi.fn(function open() {
        const socket = new FakeWebSocket();
        sockets.push(socket);
        return socket;
      }),
    );
    vi.stubGlobal('fetch', vi.fn().mockReturnValue(new Promise(() => undefined)));
  });

  afterEach(() => {
    cleanup();
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  const socket = (): FakeWebSocket => {
    const latest = sockets.at(-1);
    if (latest === undefined) throw new Error('Die App hat keine Verbindung geöffnet.');
    return latest;
  };
  const pass = (milliseconds: number) => act(() => vi.advanceTimersByTimeAsync(milliseconds));
  const receive = (document: object) => act(() => socket().receive(document));
  const connect = (status: StatusFields = baseStatus) => {
    act(() => {
      socket().open();
      socket().receive(fullStatus(status));
    });
  };
  const open = (status: StatusFields = baseStatus) => {
    render(<App />);
    connect(status);
  };
  const lost = () => screen.queryByRole('alertdialog', { name: de.connectionLost.title });
  const dro = () => {
    const panel = screen.getByRole('region', { name: de.dro.title, hidden: true });
    return [...panel.querySelectorAll('output')].map((value) => value.textContent);
  };
  const actions = () =>
    sockets
      .flatMap((each) => each.sentDocuments() as { action: string }[])
      .map(({ action }) => action);
  const unknown = [de.common.unknown, de.common.unknown, de.common.unknown];

  it('SAFETY: zeigt Werte erst grau und nach zwei Sekunden gar nicht mehr', async () => {
    open();
    expect(dro()).toEqual(['10.000', '20.000', '-5.000']);
    expect(screen.getByRole('main')).toHaveAttribute('data-freshness', 'fresh');

    await pass(700);
    expect(screen.getByRole('main')).toHaveAttribute('data-freshness', 'stale');
    expect(screen.getByText(de.connection.outdated)).toBeInTheDocument();
    expect(dro()).toEqual(['10.000', '20.000', '-5.000']);
    expect(lost()).not.toBeInTheDocument();

    await pass(1500);
    expect(lost()).toHaveTextContent('Not-Aus');
    expect(lost()).toHaveTextContent('Seit 2 Sekunden');
    expect(dro()).toEqual(unknown);
    await pass(4000);
    expect(lost()).toHaveTextContent('Seit 6 Sekunden');
  });

  it('SAFETY: sperrt unter der Tafel alles außer Stopp und macht danach weiter', async () => {
    open();
    await pass(2200);

    const enable = screen.getByRole('button', { name: de.setup.enable, hidden: true });
    expect(enable.closest('[inert]')).not.toBeNull();
    expect(enable).toBeDisabled();
    // Auch für Vorlesehilfen liegt sie über allem anderen.
    expect(lost()).toHaveAttribute('aria-modal', 'true');
    expect(lost()).toHaveAccessibleDescription(/Not-Aus/);
    expect(within(lost()!).getAllByRole('button')).toHaveLength(1);
    expect(actions()).toEqual([]);

    pressGuard.surpriseMs = 2000;
    receive(statusDelta(1, {}));
    expect(lost()).not.toBeInTheDocument();
    // Der Finger kann schon unterwegs sein. Er darf nichts treffen, was darunter lag.
    expect(document.body.dataset.guarded).toBe('true');
    expect(dro()).toEqual(['10.000', '20.000', '-5.000']);
    expect(screen.getByRole('button', { name: de.setup.homeAll })).toBeEnabled();
  });

  /**
   * Drücke „Stopp“ auf etwas, das gleich verschwindet, und lass es verschwinden. Zurück kommt die
   * Nummer des letzten Status.
   */
  const stopOn: Record<string, () => Promise<number>> = {
    'der Tafel': async () => {
      open();
      await pass(2200);
      fireEvent.click(within(lost()!).getByRole('button', { name: de.execute.stop }));
      receive(statusDelta(1, {}));
      expect(lost()).not.toBeInTheDocument();
      return 1;
    },
    'dem Werkzeugwechsel': async () => {
      open(toolChangeStatus);
      fireEvent.click(screen.getByRole('button', { name: de.toolChange.stop }));
      receive(statusDelta(1, { activity: 'idle', pending: [] }));
      expect(screen.queryByRole('dialog', { name: de.toolChange.title })).not.toBeInTheDocument();
      return 1;
    },
    'dem Hinweis': async () => {
      open();
      act(() => socket().disconnect());
      fireEvent.click(screen.getByRole('button', { name: de.setup.disable }));
      await pass(0);
      const again = { name: de.stopNotice.again['machine.disable'] };
      fireEvent.click(within(screen.getByRole('alert')).getByRole('button', again));
      await pass(300);
      connect();
      return 0;
    },
  };

  it.each(Object.keys(stopOn))(
    'SAFETY: nach „Stopp“ auf %s liegt dort weiter ein „Stopp“, bis jemand zurückgeht',
    async (place) => {
      // Wer nur jede Sekunde einmal drückte, löste danach eine Referenzfahrt aus.
      const seq = await stopOn[place]!();
      const dialog = () => screen.queryByRole('dialog', { name: de.afterStop.title });
      const home = screen.getByRole('button', { name: de.setup.homeAll, hidden: true });
      await pass(0);
      receive(statusDelta(seq + 1, { activity: 'homing' }));
      expect(dialog()).toHaveTextContent('Referenzfahrt');
      expect(home.closest('[inert]')).not.toBeNull();

      const stops = actions().length;
      fireEvent.click(within(dialog()!).getByRole('button', { name: de.execute.stop }));
      // Ein Ausschalten, das noch läuft, bleibt eines.
      const expected = place === 'dem Hinweis' ? 'machine.disable' : 'program.stop';
      expect(actions().slice(stops)).toEqual([expected]);
      expect(dialog()).toBeInTheDocument();

      fireEvent.click(within(dialog()!).getByRole('button', { name: de.afterStop.close }));
      expect(dialog()).not.toBeInTheDocument();
      expect(home.closest('[inert]')).toBeNull();
    },
  );

  describe('Mit der Tastatur', () => {
    const lostStop = () => within(lost()!).getByRole('button', { name: de.execute.stop });
    const pageStop = () => screen.getByRole('button', { name: de.setup.disable });
    const enter = () => fireEvent.keyDown(document.activeElement!, { key: 'Enter' });

    it('SAFETY: bleibt der Fokus auf „Stopp“, welche Tafel auch kommt und geht', async () => {
      // Die Seite darunter verliert ihn. Die nächsten Drücke verpufften, und das Programm fuhr weiter.
      open();
      act(() => pageStop().focus());
      await pass(2200);
      expect(lostStop()).toHaveFocus();
      receive(statusDelta(1, {}));
      expect(pageStop()).toHaveFocus();

      await pass(2200);
      enter();
      expect(actions()).toEqual(['program.stop']);
      receive(statusDelta(2, {}));
      const after = screen.getByRole('dialog', { name: de.afterStop.title });
      expect(within(after).getByRole('button', { name: de.execute.stop })).toHaveFocus();
      enter();
      expect(actions()).toEqual(['program.stop', 'program.stop']);
    });

    it('SAFETY: geht er auch auf den Werkzeugwechsel mit und danach zurück', () => {
      open();
      act(() => pageStop().focus());
      const { activity, pending, program } = toolChangeStatus;
      receive(statusDelta(1, { activity, pending, program }));
      expect(screen.getByRole('button', { name: de.toolChange.stop })).toHaveFocus();
      receive(statusDelta(2, { activity: 'program', pending: [] }));
      expect(pageStop()).toHaveFocus();
    });

    it('SAFETY: findet er auch nach zwei Wechseln gleich nacheinander auf die Seite zurück', () => {
      // Der zweite Dialog nahm ihn vom ersten, und den gab es danach nicht mehr.
      open();
      act(() => pageStop().focus());
      const { activity, pending, program } = toolChangeStatus;
      const next = pending.map((change, index) => ({ ...change, event_id: `next-${index}` }));
      receive(statusDelta(1, { activity, pending, program }));
      receive(statusDelta(2, { pending: next }));
      const dialog = within(screen.getByRole('dialog', { name: de.toolChange.title }));
      expect(dialog.getByRole('button', { name: de.toolChange.stop })).toHaveFocus();
      receive(statusDelta(3, { activity: 'program', pending: [] }));
      expect(pageStop()).toHaveFocus();
    });

    it('nimmt auch ein Dialog ohne „Stopp“ ihn nur, solange er da ist', () => {
      // Die nächste Taste darf nichts bestätigen, und danach hält sie wieder an.
      open();
      act(() => pageStop().focus());
      fireEvent.click(screen.getByRole('button', { name: de.navigation.configuration }));
      expect(screen.getByRole('dialog')).toHaveFocus();
      fireEvent.click(screen.getByRole('button', { name: de.setup.cancel }));
      expect(pageStop()).toHaveFocus();
    });

    it.each([
      ['die Seite rollt', () => document.body],
      ['einen anderen Knopf meint', () => screen.getByRole('button', { name: 'Diagnose' })],
      ['einen Text tippt', () => screen.getByRole('textbox', { name: de.program.mdiLabel })],
    ])('SAFETY: bricht er nichts ab, wenn jemand gerade %s', async (_case, find) => {
      // Zwei Sekunden Funkloch, und die Leertaste brach das laufende Programm ab.
      open();
      fireEvent.click(screen.getByRole('button', { name: de.navigation.program }));
      act(() => find().focus());
      await pass(2200);
      expect(lostStop()).not.toHaveFocus();
    });
  });

  it('SAFETY: auf jeder Tafel ist „Stopp“ der Knopf, den die Stilvorlage in die Mitte legt', async () => {
    open();
    await pass(2200);
    const inTheMiddle = () => document.querySelector('.stop-panel > .stop-panel__stop');
    const stop = within(lost()!).getByRole('button', { name: de.execute.stop });
    expect(inTheMiddle()).toBe(stop);
    fireEvent.click(stop);
    receive(statusDelta(1, {}));
    const after = screen.getByRole('dialog', { name: de.afterStop.title });
    expect(inTheMiddle()).toBe(within(after).getByRole('button', { name: de.execute.stop }));
  });

  it('SAFETY: zeigt nach „Stopp“ wieder „Keine Verbindung“, wenn sie noch einmal abreißt', async () => {
    await stopOn['der Tafel']!();
    expect(screen.getByRole('dialog', { name: de.afterStop.title })).toHaveTextContent('Not-Aus');
    await pass(2200);
    expect(lost()).toBeInTheDocument();
    expect(screen.queryByRole('dialog', { name: de.afterStop.title })).not.toBeInTheDocument();
  });

  it('SAFETY: der Hinweis behält sein „Stopp“, auch unter der Tafel und nach dem Druck', async () => {
    // Sonst läge nach dem ersten Druck „Gelesen“ unter dem Finger, oder gar nichts.
    open();
    fireEvent.click(screen.getByRole('button', { name: de.setup.disable }));
    await pass(1100);
    const own = () =>
      within(screen.getByText(de.stopNotice.useEstop).closest('section')!).getByRole('button', {
        name: de.stopNotice.again['machine.disable'],
      });
    const button = own();
    // Daran erkennt ihn die Stilvorlage und lässt ihn in der Ecke.
    expect(button).toHaveClass('stop-notice__stop');
    fireEvent.click(button);
    await pass(1300);
    expect(lost()).toBeInTheDocument();
    expect(own()).toBe(button);
    fireEvent.click(button);
    expect(actions()).toEqual(['machine.disable', 'machine.disable', 'machine.disable']);
  });

  it('SAFETY: „Maschine ausschalten“ im Hinweis schaltet aus und hält nicht nur an', async () => {
    open();
    fireEvent.click(screen.getByRole('button', { name: de.setup.disable }));
    const [command] = socket().sentDocuments() as { id: string }[];
    receive(rejectedResponse(command?.id ?? '', 'control_failed'));
    await pass(0);
    const notice = screen.getByText(de.stopNotice.useEstop).closest('section')!;
    const again = { name: de.stopNotice.again['machine.disable'] };
    fireEvent.click(within(notice).getByRole('button', again));
    expect(actions()).toEqual(['machine.disable', 'machine.disable']);
  });

  it('SAFETY: holt einen Stopp auch nach, wenn jemand die Seite neu lädt', async () => {
    open();
    act(() => socket().disconnect());
    fireEvent.click(screen.getByRole('button', { name: de.setup.disable }));
    await pass(0);
    cleanup();
    sockets = [];
    render(<App />);
    // Der Hinweis steht sofort wieder da, auch über einer Anmeldung.
    expect(screen.getByRole('alert')).toHaveTextContent('Ausschalten nicht zugestellt');
    act(() => {
      socket().open();
      socket().receive({ v: 1, type: 'access.required' });
    });
    expect(screen.getByText(de.access.textForStop)).toBeInTheDocument();
    connect();
    expect(socket().sentDocuments()).toMatchObject([{ action: 'machine.disable', resent: true }]);
  });

  it('SAFETY: lässt sich auch mit dem Touchpad nicht vergrößern, rollen aber schon', () => {
    open();
    expect(fireEvent.wheel(document.body, { ctrlKey: true })).toBe(false);
    expect(fireEvent.wheel(document.body)).toBe(true);
  });

  it('SAFETY: derselbe Werkzeugwechsel ist nach einer Lücke wieder neu zu lesen', async () => {
    const waiting: StatusFields = { ...baseStatus, activity: 'tool_change' };
    const goOn = () => screen.getByRole('button', { name: /^T2 ist eingesetzt/ });
    pressGuard.surpriseMs = 2000;
    open({ ...waiting, pending: [pendingToolChange] });
    // Hier wartet eine MDI-Zeile. Ein Programm, das zu stoppen wäre, läuft nicht.
    expect(screen.queryByRole('button', { name: de.toolChange.stop })).not.toBeInTheDocument();
    await pass(1900);
    expect(goOn()).toBeDisabled();
    receive(statusDelta(1, {}));
    await pass(150);
    expect(goOn()).toBeEnabled();

    receive(statusDelta(2, { invalid: ['pending'] }));
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    await pass(1900);
    receive(statusDelta(3, {}));
    await pass(300);
    receive(statusDelta(4, { invalid: [], pending: [pendingToolChange] }));
    expect(goOn()).toBeDisabled();
  });

  it('SAFETY: öffnet kein Menü des Browsers, hinter dem der nächste Druck verpufft', () => {
    open();
    const opensMenu = (target: Element) => fireEvent.contextMenu(target);
    expect(opensMenu(screen.getByRole('main'))).toBe(false);
    expect(opensMenu(screen.getByRole('button', { name: de.setup.disable }))).toBe(false);
    // Text einfügen geht dort weiter.
    fireEvent.click(screen.getByRole('button', { name: de.navigation.program }));
    expect(opensMenu(screen.getByRole('textbox', { name: de.program.mdiLabel }))).toBe(true);
  });

  it('SAFETY: liest die Werkzeugtabelle nach einem Abriss neu, statt mit der alten zu speichern', async () => {
    open();
    fireEvent.click(screen.getByRole('button', { name: de.navigation.tools }));
    const requested = () => actions().filter((action) => action === 'tool.table.get').length;
    await pass(0);
    expect(requested()).toBe(1);
    act(() => socket().disconnect());
    await pass(300);
    connect();
    await pass(0);
    expect(requested()).toBe(2);
  });

  it.each([
    ['Ausführen', 'program.stop', () => screen.getByRole('button', { name: de.execute.stop })],
    ['Einrichten', 'machine.disable', () => screen.getByRole('button', { name: de.setup.disable })],
    [
      'Werkzeugwechsel',
      'program.stop',
      () => screen.getByRole('button', { name: de.toolChange.stop }),
    ],
    ['Tafel', 'program.stop', () => within(lost()!).getByRole('button', { name: de.execute.stop })],
  ])(
    'SAFETY: hält schon beim Drücken an, nicht erst beim Loslassen: %s',
    async (place, action, find) => {
      const isWaiting = place === 'Werkzeugwechsel';
      open(isWaiting ? toolChangeStatus : baseStatus);
      if (place === 'Ausführen') {
        fireEvent.click(screen.getByRole('button', { name: de.navigation.execute }));
      }
      if (place === 'Tafel') await pass(2200);

      fireEvent.mouseDown(find(), { button: 0 });
      expect(actions()).toEqual([action]);
    },
  );

  it('SAFETY: zeigt auch in Diagnose und Hinweisen nichts, was zu alt ist', async () => {
    open();
    fireEvent.click(screen.getByRole('button', { name: de.navigation.diagnostics }));
    expect(screen.getByText('2,4 A')).toBeInTheDocument();
    await pass(2200);
    expect(screen.queryByText('2,4 A')).not.toBeInTheDocument();
    expect(screen.getByText(new RegExp(de.diagnostics.noStatus))).toBeInTheDocument();
    cleanup();

    open({
      ...baseStatus,
      activity: 'failed',
      link: {
        ...baseStatus.link,
        linuxcnc: 'failed',
        linuxcnc_failure: { cause: 'milltask hat sich beendet.', output: [], during: 'operation' },
      },
    });
    expect(screen.getByText('milltask hat sich beendet.')).toBeInTheDocument();
    await pass(2200);
    // Vielleicht hat inzwischen jemand neu gestartet.
    expect(screen.queryByText('milltask hat sich beendet.')).not.toBeInTheDocument();
  });

  it('SAFETY: lässt ohne Verbindung keinen Regler bewegen', () => {
    open();
    for (const slider of screen.getAllByRole('slider')) expect(slider).toBeEnabled();
    act(() => socket().disconnect());
    for (const slider of screen.getAllByRole('slider')) expect(slider).toBeDisabled();
  });

  it('SAFETY: sagt nach einem Funkloch auch bei der Anmeldung, dass nur Not-Aus hilft', async () => {
    open({ ...baseStatus, access: { role: 'operator', lan_enabled: true } });
    act(() => socket().disconnect());
    fireEvent.click(screen.getByRole('button', { name: de.setup.disable }));
    await pass(300);
    act(() => {
      socket().open();
      socket().receive({ v: 1, type: 'access.required' });
    });

    const login = screen.getByRole('dialog', { name: de.access.title });
    expect(login).toHaveTextContent(de.connectionLost.hint);
    expect(login).toHaveTextContent(de.access.textForStop);
    expect(screen.getByText(de.stopNotice.retryingAfterLogin)).toBeInTheDocument();
    expect(actions()).toEqual([]);

    // Kein Knopf tut hier so, als hielte er etwas an.
    expect(screen.getByText(de.setup.title, { selector: 'h1' }).closest('[inert]')).not.toBeNull();
    const notice = screen.getByText(de.stopNotice.useEstop).closest('section')!;
    expect(within(notice).queryByRole('button')).not.toBeInTheDocument();
    connect();
    expect(actions()).toEqual(['machine.disable']);
  });

  it('lässt die Rolle wieder wählen, wenn der Stopp bei der Anmeldung längst verfallen ist', async () => {
    open({ ...baseStatus, access: { role: 'operator', lan_enabled: true } });
    act(() => socket().disconnect());
    fireEvent.click(screen.getByRole('button', { name: de.setup.disable }));
    await pass(61_000);
    act(() => {
      socket().open();
      socket().receive({ v: 1, type: 'access.required' });
    });
    expect(screen.getByRole('radio', { name: de.access.observer })).toBeInTheDocument();
    expect(screen.queryByText(de.access.textForStop)).not.toBeInTheDocument();
    // Dass er fehlte, steht trotzdem noch da.
    expect(screen.getByText(de.stopNotice.useEstop)).toBeInTheDocument();
  });

  it('SAFETY: die Anmeldung löst den Dialog nach „Stopp“ ab und bringt ihn nicht wieder', async () => {
    open({ ...baseStatus, access: { role: 'operator', lan_enabled: true } });
    await pass(2200);
    fireEvent.click(within(lost()!).getByRole('button', { name: de.execute.stop }));
    act(() => socket().disconnect());
    await pass(300);
    act(() => {
      socket().open();
      socket().receive({ v: 1, type: 'access.required' });
    });
    expect(screen.getByRole('dialog', { name: de.access.title })).toBeInTheDocument();
    connect();
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(actions()).toEqual(['program.stop', 'program.stop']);
  });

  it('SAFETY: beendet einen gehaltenen Jog, wenn die Anzeige stehen bleibt', async () => {
    open();
    fireEvent.click(screen.getByRole('button', { name: de.setup.keyJogOff }));
    fireEvent.keyDown(document.activeElement!, { key: 'ArrowRight', code: 'ArrowRight' });
    await pass(1900);
    expect(actions().at(-1)).toBe('jog.renew');

    await pass(400);
    // Die Taste ist noch gedrückt. Weiter erneuert wird trotzdem nicht.
    const count = actions().length;
    expect(actions().at(-1)).toBe('jog.stop');
    await pass(1000);
    expect(actions()).toHaveLength(count);
  });

  it('SAFETY: sagt groß, dass ein Stopp nicht ankam, und holt ihn nach', async () => {
    open();
    fireEvent.click(screen.getByRole('button', { name: de.navigation.execute }));
    act(() => socket().disconnect());
    // Auch ohne Verbindung lässt sich Stopp drücken. Alles andere ist gesperrt.
    expect(screen.getByRole('button', { name: de.execute.start })).toBeDisabled();
    fireEvent.click(screen.getByRole('button', { name: de.execute.stop }));
    await pass(0);
    expect(screen.getByRole('alert')).toHaveTextContent('Stopp nicht zugestellt');
    expect(screen.getByRole('alert')).toHaveTextContent('Not-Aus benutzen');

    await pass(300);
    connect();
    const [stop] = socket().sentDocuments() as { action: string; id: string }[];
    expect(stop?.action).toBe('program.stop');
    receive(acceptedResponse(stop?.id ?? ''));
    await pass(0);
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('nennt den Grund, wenn der Service nicht anhalten konnte', async () => {
    open();
    fireEvent.click(screen.getByRole('button', { name: de.setup.disable }));
    const [command] = socket().sentDocuments() as { id: string }[];
    receive(rejectedResponse(command?.id ?? '', 'control_failed', 'milltask hat sich beendet.'));
    await pass(0);

    const notice = screen.getByText(de.stopNotice.refused['machine.disable']).closest('section');
    expect(notice).toHaveTextContent('milltask hat sich beendet.');
    const read = within(notice as HTMLElement).getByRole('button', { name: de.stopNotice.dismiss });
    expect(read).toHaveClass('stop-notice__dismiss');
    fireEvent.click(read);
    expect(screen.queryByText(de.stopNotice.refused['machine.disable'])).not.toBeInTheDocument();
  });

  it('flackert bei einer kurzen Unterbrechung nicht', async () => {
    open();
    act(() => socket().disconnect());
    expect(dro()).toEqual(['10.000', '20.000', '-5.000']);
    expect(screen.getByRole('button', { name: de.setup.homeAll })).toBeDisabled();
    await pass(300);
    connect();

    expect(lost()).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: de.setup.homeAll })).toBeEnabled();
  });

  it('SAFETY: nennt sofort, was nicht lesbar ist, und zeigt dort keinen alten Wert', () => {
    open();
    receive(statusDelta(1, { invalid: ['position', 'spindle'], feed_rate_set: 1 }));

    const notice = screen.getByRole('alert');
    expect(notice).toHaveTextContent('Nicht lesbar: Position, Spindel');
    expect(notice).toHaveTextContent('Alle anderen Angaben stimmen');
    expect(dro()).toEqual(unknown);
    // Der Rest geht weiter, auch die Bedienung.
    expect(screen.getByText('T1')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: de.setup.homeAll })).toBeEnabled();

    const { position, spindle } = baseStatus;
    receive(statusDelta(2, { invalid: [], position, spindle }));
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    expect(dro()).toEqual(['10.000', '20.000', '-5.000']);
  });

  it('zählt nicht alles einzeln auf, wenn gar nichts lesbar ist', () => {
    open();
    receive(statusDelta(1, { invalid: Object.keys(baseStatus) }));

    expect(screen.getByRole('alert')).toHaveTextContent(de.unreadable.everything);
    expect(screen.getByRole('alert')).not.toHaveTextContent('WCS');
    expect(screen.getByRole('button', { name: de.setup.disable })).toBeEnabled();
  });

  it.each(['activity', 'link', 'homed'])('SAFETY: sperrt das Fahren ohne lesbares %s', (name) => {
    open();
    receive(statusDelta(1, { invalid: [name] }));

    for (const button of screen.getAllByRole('button', { name: 'X plus' })) {
      expect(button).toBeDisabled();
    }
    expect(screen.getByRole('button', { name: de.setup.disable })).toBeEnabled();
    expect(screen.getByRole('alert')).toHaveTextContent(
      name === 'homed' ? de.unreadable.hint : de.unreadable.blind,
    );
  });

  describe('„Stopp“ bleibt kurz stehen', () => {
    const change = () => screen.queryByRole('dialog', { name: de.toolChange.title });
    const remaining = () => document.querySelector('.remaining-stop');
    /** Der Wechsel ist bestätigt, das Programm läuft weiter, und der Dialog ist weg. */
    const goOnWith = (seq: number) =>
      receive(statusDelta(seq, { activity: 'program', pending: [] }));
    const goOn = () => goOnWith(1);
    beforeEach(() => {
      pressGuard.quietMs = 700;
      pressGuard.surpriseMs = 2000;
    });
    afterEach(() => void fireEvent.blur(window)); // Kein Finger bleibt liegen.

    it('SAFETY: nach einem bestätigten Werkzeugwechsel', async () => {
      // 50 ms nach der Bestätigung war der Dialog weg, und die Spindel lief an. Von 17 Drücken auf
      // „Programm stoppen“ hielt keiner mehr an.
      open(toolChangeStatus);
      expect(remaining()).not.toBeInTheDocument();
      // Dieser Finger liegt vielleicht noch dort, wo er bestätigt hat.
      pointer('pointerDown', {}, change()!);
      goOn();
      expect(change()).not.toBeInTheDocument();
      expect(document.querySelectorAll('.remaining-stop')).toHaveLength(1);
      expect(remaining()).toHaveTextContent(de.toolChange.stop);

      await pass(1000);
      receive(statusDelta(2, {}));
      await pass(900);
      pointer('pointerDown', { pointerId: 2, isPrimary: false }, remaining()!);
      expect(actions()).toEqual(['program.stop']);
      expect(screen.getByRole('dialog', { name: de.afterStop.title })).toBeInTheDocument();
      await pass(200);
      expect(remaining()).not.toBeInTheDocument();
    });

    it('SAFETY: wenn die Tafel verschwindet, weil die Verbindung wieder steht', async () => {
      open();
      await pass(2200);
      expect(lost()).toBeInTheDocument();
      receive(statusDelta(1, {}));
      expect(lost()).not.toBeInTheDocument();

      pointer('pointerDown', {}, remaining()!);
      expect(actions()).toEqual(['program.stop']);
    });

    it('SAFETY: nicht über einem Werkzeugwechsel, der darunter wartet', async () => {
      // 2 s lang verdeckte es, welches Werkzeug verlangt ist und ob die Spindel steht. Gleich danach
      // ließ sich bestätigen. Der Dialog hat sein eigenes „Stopp“, und solange er da ist, steht alles.
      open(toolChangeStatus);
      await pass(2200);
      expect(lost()).toBeInTheDocument();
      receive(statusDelta(1, {}));
      expect(lost()).not.toBeInTheDocument();
      expect(change()).toBeInTheDocument();
      expect(remaining()).not.toBeInTheDocument();

      goOnWith(2);
      expect(change()).not.toBeInTheDocument();
      expect(remaining()).toHaveTextContent(de.toolChange.stop);
    });

    it('nicht beim ersten Laden der Seite', () => {
      open();
      expect(remaining()).not.toBeInTheDocument();
    });

    it('nicht für Beobachter', async () => {
      const access = { role: 'observer', lan_enabled: true } as const;
      open({ ...toolChangeStatus, access });
      goOn();
      await pass(2200);
      expect(lost()).toBeInTheDocument();
      receive(statusDelta(2, {}));
      expect(lost()).not.toBeInTheDocument();
      expect(remaining()).not.toBeInTheDocument();
    });
  });

  it('SAFETY: eine Bestätigung gilt nur ihrem Wechsel, auch wenn der nächste vor der Antwort kommt', async () => {
    open(toolChangeStatus);
    const inserted = () => screen.queryByRole('button', { name: /^T2 ist eingesetzt/ });
    await pass(50);
    pointer('pointerDown', { buttons: 1 }, inserted()!);
    await pass(1100);
    expect(actions()).toEqual(['tool_change.confirm']);
    expect(screen.getByText(de.toolChange.confirmed)).toBeInTheDocument();

    const next = toolChangeStatus.pending.map((change) => ({ ...change, event_id: 'next' }));
    receive(statusDelta(1, { pending: next }));
    expect(screen.queryByText(de.toolChange.confirmed)).not.toBeInTheDocument();
    expect(screen.getByText(/^T2 ist bestätigt\. Das ist schon der nächste/)).toBeInTheDocument();
    expect(inserted()).toBeInTheDocument();
    pointer('pointerUp', {}, document.body);
  });

  it('SAFETY: der Werkzeugwechsel liegt über jeder Rückfrage der Seite', () => {
    // „Konfiguration öffnen“ verdeckte „Programm stoppen“, als das Programm M6 erreichte.
    open();
    fireEvent.click(screen.getByRole('button', { name: de.navigation.configuration }));
    const question = screen.getByRole('dialog', { name: de.configuration.accessTitle });
    const { activity, pending, program } = toolChangeStatus;
    receive(statusDelta(1, { activity, pending, program }));

    const change = screen.getByRole('dialog', { name: de.toolChange.title });
    expect(question.compareDocumentPosition(change)).toBe(Node.DOCUMENT_POSITION_FOLLOWING);
  });

  it('SAFETY: wer nur beobachtet, bekommt keinen Werkzeugwechsel zu bestätigen', () => {
    open({ ...toolChangeStatus, access: { role: 'observer', lan_enabled: true } });
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it('SAFETY: der Werkzeugwechsel übersteht hundert Meldungen und ein Wiederverbinden', async () => {
    const waiting: StatusFields = {
      ...baseStatus,
      activity: 'tool_change',
      pending: [pendingToolChange],
    };
    open(waiting);
    for (let number = 1; number <= 100; number += 1) receive(apiEvent(number));
    expect(screen.getByRole('dialog', { name: de.toolChange.title })).toBeInTheDocument();

    act(() => socket().disconnect());
    await pass(300);
    connect(waiting);
    expect(screen.getByRole('dialog', { name: de.toolChange.title })).toBeInTheDocument();

    // Bestätigt hat ihn vielleicht ein anderes Gerät.
    receive(statusDelta(1, { activity: 'program', pending: [] }));
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it('verlangt die Anmeldung, sobald der Service sie verlangt, und zeigt dabei keine Tafel', async () => {
    render(<App />);
    act(() => {
      socket().open();
      socket().receive({ v: 1, type: 'access.required' });
    });
    expect(screen.getByRole('dialog', { name: de.access.title })).toBeInTheDocument();

    await pass(10_000);
    expect(lost()).not.toBeInTheDocument();
  });

  it('SAFETY: gibt Beobachtern auf der Tafel und im Hinweis keinen Stopp', async () => {
    open({ ...baseStatus, access: { role: 'operator', lan_enabled: true } });
    act(() => socket().disconnect());
    fireEvent.click(screen.getByRole('button', { name: de.setup.disable }));
    await pass(300);
    connect({ ...baseStatus, access: { role: 'observer', lan_enabled: true } });
    const [command] = socket().sentDocuments() as { id: string }[];
    receive(rejectedResponse(command?.id ?? '', 'forbidden'));
    await pass(0);
    const notice = screen.getByText(de.stopNotice.useEstop).closest('section')!;
    expect(within(notice).getAllByRole('button')).toHaveLength(1);
    expect(within(notice).getByRole('button', { name: de.stopNotice.dismiss })).toBeEnabled();

    await pass(2200);
    expect(lost()).toBeInTheDocument();
    expect(within(lost()!).queryByRole('button')).not.toBeInTheDocument();
  });
});
