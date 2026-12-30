import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';

import { App } from '../src/app';
import type { StatusFields } from '../src/api/protocol';
import { de } from '../src/i18n/de';
import { pressGuard } from '../src/state/press-guard';
import {
  acceptedResponse,
  apiEvent,
  baseStatus,
  pendingToolChange,
  rejectedResponse,
  statusDelta,
  toolChangeStatus,
} from './fixtures';
import { openAddress } from './address';
import { expectTextFocused } from './focus';
import { pointer } from './pointer';
import { openView, pass, ServiceStub, stop } from './service';

/** Die ganze App an einem Service, der verstummt, ausfällt oder nicht alles lesen kann. */
const service = new ServiceStub();
beforeEach(() => service.install());
afterEach(() => {
  cleanup();
  service.restore();
});

const button = (name: string) => screen.getByRole('button', { name });
const lost = () => screen.queryByRole('alertdialog', { name: de.connectionLost.title });
const stateField = () => document.querySelector<HTMLElement>('.state-field')!;
const notice = () => screen.queryByText(de.stopNotice.useEstop)?.closest('section') ?? null;
const positions = () => {
  const panel = screen.getByRole('region', { name: de.dro.title, hidden: true });
  return [...panel.querySelectorAll('output')].map((value) => value.textContent);
};
const { unknown } = de.common;
const observer = { ...baseStatus.access, role: 'observer' } as const;

describe('Alter der Werte', () => {
  it('SAFETY: zeigt Werte erst grau und nach zwei Sekunden gar nicht mehr', async () => {
    service.open();
    expect(positions()).toEqual(['1.000', '2.000', '-0.500']);
    expect(screen.getByRole('main')).toHaveAttribute('data-freshness', 'fresh');

    await pass(700);
    expect(screen.getByRole('main')).toHaveAttribute('data-freshness', 'stale');
    expect(stateField()).toHaveTextContent(de.connection.outdated);
    expect(positions()).toEqual(['1.000', '2.000', '-0.500']);
    expect(lost()).not.toBeInTheDocument();

    await pass(1500);
    expect(lost()).toHaveTextContent('Not-Aus');
    expect(lost()).toHaveTextContent('Seit 2 Sekunden');
    expect(stateField()).toHaveTextContent(de.machine.lost.title);
    expect(positions()).toEqual([unknown, unknown, unknown]);
    await pass(4000);
    expect(lost()).toHaveTextContent('Seit 6 Sekunden');
  });

  it('SAFETY: sperrt unter der Tafel alles außer Stopp und macht danach weiter', async () => {
    service.open();
    await pass(2200);

    const home = screen.getByRole('button', { name: de.setup.home, hidden: true });
    expect(home.closest('[inert]')).not.toBeNull();
    expect(home).toBeDisabled();
    // Auch für Vorlesehilfen liegt sie über allem anderen.
    expect(lost()).toHaveAttribute('aria-modal', 'true');
    expect(lost()).toHaveAccessibleDescription(/Not-Aus/);
    expect(service.actions()).toEqual([]);

    pressGuard.surpriseMs = 2000;
    service.receive(statusDelta(1));
    expect(lost()).not.toBeInTheDocument();
    // Der Finger kann schon unterwegs sein. Er darf nichts treffen, was darunter lag.
    expect(document.body.dataset.guarded).toBe('true');
    expect(positions()).toEqual(['1.000', '2.000', '-0.500']);
    expect(button(de.setup.home)).toBeEnabled();
  });

  it('flackert bei einer kurzen Unterbrechung nicht', async () => {
    service.open();
    service.disconnect();
    expect(positions()).toEqual(['1.000', '2.000', '-0.500']);
    expect(button(de.setup.home)).toBeDisabled();
    await pass(300);
    service.connect();

    expect(lost()).not.toBeInTheDocument();
    expect(button(de.setup.home)).toBeEnabled();
  });

  it('SAFETY: zeigt auch in Diagnose und Hinweisen nichts, was zu alt ist', async () => {
    service.open();
    openView('diagnostics');
    expect(screen.getByText('2,4 A')).toBeInTheDocument();
    await pass(2200);
    expect(screen.queryByText('2,4 A')).not.toBeInTheDocument();
    cleanup();

    const linuxcnc_failure = {
      cause: 'milltask hat sich beendet.',
      output: [],
      during: 'operation' as const,
    };
    service.open({
      ...baseStatus,
      activity: 'failed',
      link: { ...baseStatus.link, linuxcnc: 'failed', linuxcnc_failure },
    });
    expect(screen.getAllByText('milltask hat sich beendet.')).not.toHaveLength(0);
    await pass(2200);
    // Vielleicht hat inzwischen jemand neu gestartet.
    expect(screen.queryByText('milltask hat sich beendet.')).not.toBeInTheDocument();
  });

  it('SAFETY: beendet einen gehaltenen Jog, wenn die Anzeige stehen bleibt', async () => {
    service.open();
    fireEvent.click(button(de.setup.hold));
    fireEvent.click(button(`${de.setup.keyJog}${de.common.off}`));
    fireEvent.keyDown(document.activeElement!, { key: 'ArrowRight', code: 'ArrowRight' });
    await pass(1900);
    expect(service.actions().at(-1)).toBe('jog.renew');

    await pass(400);
    // Die Taste ist noch gedrückt. Weiter erneuert wird trotzdem nicht.
    const count = service.actions().length;
    expect(service.actions().at(-1)).toBe('jog.stop');
    await pass(1000);
    expect(service.actions()).toHaveLength(count);
  });
});

describe('Das eine „Stopp“', () => {
  it('SAFETY: ist immer derselbe Knopf, was auch kommt und geht, und nie gesperrt', async () => {
    // Früher hatte jede Tafel ein eigenes. Verschwand sie, ging der nächste Druck ins Leere.
    service.open();
    const first = stop();
    const check = () => {
      expect(stop()).toBe(first);
      expect(first).toBeEnabled();
      expect(first.closest('[inert]')).toBeNull();
      const before = service.actions().length;
      fireEvent.click(first);
      expect(service.actions().slice(before)).toEqual(['program.stop']);
    };
    check();
    let seq = 0;
    const show = (data: Partial<StatusFields>) => service.receive(statusDelta((seq += 1), data));
    for (const activity of ['estop', 'off', 'homing', 'program', 'program_paused'] as const) {
      show({ activity });
      check();
    }
    show({ activity: 'tool_change', pending: [pendingToolChange] });
    expect(screen.getByRole('dialog', { name: de.toolChange.title })).toBeInTheDocument();
    check();
    show({ activity: 'idle', pending: [] });
    check();
    fireEvent.click(screen.getByRole('button', { name: de.navigation.configuration }));
    expect(screen.getByRole('dialog')).toBeInTheDocument();
    check();
    await pass(2200);
    expect(lost()).toBeInTheDocument();
    expect(stop()).toBe(first);
    expect(first).toBeEnabled();
    expect(first.closest('[inert]')).toBeNull();
    show({});
    expect(lost()).not.toBeInTheDocument();
    check();
  });

  it('SAFETY: hält schon beim Drücken an, nicht erst beim Loslassen', () => {
    service.open();
    fireEvent.mouseDown(stop(), { button: 0 });
    expect(service.actions()).toEqual(['program.stop']);
  });

  it.each([
    ['auf der Seite', () => document.body],
    ['auf einem Knopf', () => screen.getByRole('button', { name: de.navigation.tools })],
    ['in einem Textfeld', () => screen.getByRole('textbox', { name: de.program.mdiLabel })],
  ])('SAFETY: Esc hält an, auch mit dem Fokus %s', (_case, find) => {
    service.open();
    openView('program');
    act(() => find().focus());
    fireEvent.keyDown(document.activeElement!, { key: 'Escape' });
    expect(service.actions()).toEqual(['program.stop']);
    // Eine gehaltene Taste meldet der Browser immer wieder. Sie ist trotzdem ein Druck.
    fireEvent.keyDown(document.activeElement!, { key: 'Escape', repeat: true });
    expect(service.actions()).toEqual(['program.stop']);
  });

  it('SAFETY: Esc hält auch nach einem angefangenen Akzent an', () => {
    // Der Browser nennt die Taste dann anders, weil sie zum halben Buchstaben gehört.
    service.open();
    const unfinished = { key: 'Process', code: 'Escape', isComposing: true };
    fireEvent.keyDown(document.body, unfinished);
    expect(service.actions()).toEqual(['program.stop']);
  });

  it.each(['pointerDown', 'mouseDown', 'touchStart'] as const)(
    'SAFETY: ein Druck auf seine Fläche zählt, auch wenn der Browser ein anderes Ziel nennt: %s',
    (name) => {
      service.open();
      placeAt(stop().closest('.stop')!, new DOMRect(1080, 0, 200, 100));
      const main = screen.getByRole('main');
      const press = (x: number, y: number) =>
        fireEvent[name](
          main,
          name === 'touchStart'
            ? { changedTouches: [{ clientX: x, clientY: y, identifier: 1, target: main }] }
            : { clientX: x, clientY: y },
        );
      press(1079, 50);
      press(1280, 50);
      press(1100, 100);
      expect(service.actions()).toEqual([]);
      press(1100, 50);
      expect(service.actions()).toEqual(['program.stop']);
    },
  );

  it('SAFETY: zählt einen Druck auf seine Fläche nur einmal, wie viele Ereignisse er auch auslöst', () => {
    service.open();
    placeAt(stop().closest('.stop')!, new DOMRect(1080, 0, 200, 100));
    const main = screen.getByRole('main');
    fireEvent.pointerDown(main, { clientX: 1100, clientY: 50 });
    fireEvent.mouseDown(main, { clientX: 1100, clientY: 50 });
    expect(service.actions()).toEqual(['program.stop']);
  });

  it('SAFETY: danach nimmt die Seite kurz nur an, was anhält', async () => {
    pressGuard.quietMs = 700;
    service.open();
    fireEvent.pointerDown(stop());
    fireEvent.mouseDown(stop());
    fireEvent.pointerUp(stop());
    expect(document.body.dataset.guarded).toBe('true');
    await pass(600);
    expect(document.body.dataset.guarded).toBe('true');
    await pass(200);
    expect(document.body.dataset.guarded).toBeUndefined();
    // Auch nach Esc.
    fireEvent.keyDown(document.body, { key: 'Escape' });
    expect(document.body.dataset.guarded).toBe('true');
    await pass(800);
  });

  it('sagt „Hält an“, bis die Maschine ihn ausgeführt hat', async () => {
    service.open();
    expect(stop()).toHaveTextContent(de.stop.key);
    fireEvent.click(stop());
    expect(stop()).toHaveTextContent(de.stop.underway);
    const [command] = service.commands();
    service.receive({ v: 1, type: 'command.received', id: command!.id });
    expect(stop()).toHaveTextContent(de.stop.underway);
    service.receive(acceptedResponse(command!.id));
    await pass(0);
    expect(stop()).toHaveTextContent(de.stop.key);
  });

  it('SAFETY: fehlt nur, wo er nichts bewirkte, und dort steht, warum', () => {
    service.open({ ...toolChangeStatus, access: observer });
    expect(screen.queryByRole('button', { name: de.stop.label })).not.toBeInTheDocument();
    expect(screen.getByText(de.stop.observer)).toBeInTheDocument();
    fireEvent.keyDown(document.body, { key: 'Escape' });
    expect(service.actions()).toEqual([]);
    cleanup();

    // Am Rechner ist er schon da, bevor der Service geantwortet hat. Er kommt dann später an.
    render(<App />);
    expect(stop()).toBeInTheDocument();
    service.demandLogin();
    expect(screen.queryByRole('button', { name: de.stop.label })).not.toBeInTheDocument();
    // Wörtlich: Vertauscht jemand die beiden Sätze, sucht hier niemand mehr den Not-Aus.
    expect(screen.getByText('Bis zur Anmeldung hält hier nur Not-Aus an.')).toBeInTheDocument();
    cleanup();

    render(<App />);
    service.demandLogin('password');
    // Im Netz gibt es ihn auch nach der Anmeldung nicht.
    expect(screen.getByText('Beobachten: Anhalten geht nur an der Maschine.')).toBeInTheDocument();
  });

  it('SAFETY: fehlt auf einem Gerät im Netz von Anfang an, nicht erst nach der Anmeldung', async () => {
    // Ein Tablet zeigte „Stopp“ und „Maschine ausschalten“, bis der Service geantwortet hatte. Bei
    // einer langsamen Leitung reichte das für einen Druck, und nichts hielt an.
    openAddress('https://fraese.fritz.box:8443/');
    const onlyWatches = () => {
      const buttons = screen.getAllByRole('button', { hidden: true });
      const names = buttons.map((each) => each.getAttribute('aria-label') ?? each.textContent);
      expect(names.filter((name) => name !== de.access.submit)).toEqual([
        expect.stringContaining(de.event.title),
        expect.stringMatching(/^Werkstück /),
        de.dro.modes.machine,
        de.theme.toDark,
      ]);
      expect(screen.getByText(de.stop.observer)).toBeInTheDocument();
    };
    render(<App />);
    onlyWatches();
    service.demandLogin('password');
    onlyWatches();
    // Auch wenn die Verbindung vor der ersten Anmeldung abreißt.
    service.disconnect();
    onlyWatches();
    await pass(3000);
    onlyWatches();
    service.connect({ ...baseStatus, access: observer });
    onlyWatches();

    fireEvent.keyDown(document.body, { key: 'Escape' });
    fireEvent.keyDown(document.body, { key: 'F2' });
    expect(service.actions()).toEqual([]);
  });

  it('nennt dort auch im Zustandsfeld nur, was dort geht', () => {
    openAddress('https://fraese.fritz.box:8443/');
    render(<App />);
    service.connect({ ...baseStatus, access: observer, activity: 'off' });
    expect(stateField()).toHaveTextContent('Einschalten nur an der Maschine');
  });

  it('SAFETY: rät nur im Netz dazu, die Seite neu zu laden', async () => {
    // Hat der Rechner ein neues Zertifikat, verbindet sich eine offene Seite nie wieder. Am Rechner
    // der Maschine ließe das Neuladen dagegen nur eine Fehlerseite ohne „Stopp“ zurück.
    openAddress('https://fraese.fritz.box:8443/');
    const rendered = render(<App />);
    service.connect({ ...baseStatus, access: observer });
    await pass(2200);
    expect(lost()).toHaveTextContent('bitte diese Seite neu laden');
    rendered.unmount();

    openAddress('http://127.0.0.1:8400/');
    service.open();
    await pass(2200);
    expect(lost()).not.toHaveTextContent('neu laden');
  });
});

describe('Ein Stopp, der nicht ankam', () => {
  it('SAFETY: das steht groß da, und er wird nachgeholt', async () => {
    service.open();
    openView('execute');
    service.disconnect();
    // Auch ohne Verbindung lässt sich Stopp drücken. Alles andere ist gesperrt.
    expect(button(de.execute.start)).toBeDisabled();
    fireEvent.click(stop());
    await pass(0);
    expect(screen.getByRole('alert')).toHaveTextContent('Stopp nicht zugestellt');
    expect(screen.getByRole('alert')).toHaveTextContent('Not-Aus benutzen');
    // „Hält an“ wäre gelogen.
    expect(stop()).toHaveTextContent(de.stop.key);

    await pass(300);
    service.connect();
    const [command] = service.commands();
    expect(command).toMatchObject({ action: 'program.stop', resent: true });
    service.receive(acceptedResponse(command!.id));
    await pass(0);
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('SAFETY: der Hinweis liegt über allem, auch über der Tafel', async () => {
    service.open();
    service.disconnect();
    fireEvent.click(stop());
    await pass(2200);
    expect(lost()!.compareDocumentPosition(notice()!)).toBe(Node.DOCUMENT_POSITION_FOLLOWING);
    expect(notice()!.closest('[inert]')).toBeNull();
    // „Stopp“ bleibt daneben bedienbar.
    fireEvent.click(stop());
    expect(notice()).toBeInTheDocument();
  });

  it('nennt den Grund, wenn der Service nicht anhalten konnte', async () => {
    service.open();
    fireEvent.click(button(de.setup.disable));
    const [command] = service.commands();
    const reason = 'milltask hat sich beendet.';
    service.receive(rejectedResponse(command!.id, 'control_failed', reason));
    await pass(0);

    expect(notice()).toHaveTextContent(de.stopNotice.refused['machine.disable']);
    expect(notice()).toHaveTextContent(reason);
    fireEvent.click(button(de.stopNotice.dismiss));
    expect(notice()).not.toBeInTheDocument();
  });

  it('SAFETY: holt ihn auch nach, wenn jemand die Seite neu lädt', async () => {
    service.open();
    service.disconnect();
    fireEvent.click(button(de.setup.disable));
    await pass(0);
    cleanup();
    render(<App />);
    // Der Hinweis steht sofort wieder da, auch über einer Anmeldung.
    expect(screen.getByRole('alert')).toHaveTextContent('Ausschalten nicht zugestellt');
    service.demandLogin();
    expect(notice()).toHaveTextContent(de.stopNotice.retryingAfterLogin);
    service.connect();
    expect(service.commands()).toMatchObject([{ action: 'machine.disable', resent: true }]);
  });

  it('SAFETY: sagt nach einem Funkloch auch bei der Anmeldung, dass nur Not-Aus hilft', async () => {
    service.open();
    service.disconnect();
    fireEvent.click(button(de.setup.disable));
    await pass(300);
    service.demandLogin();

    // Er steht in der Anmeldung. Darüber verdeckte er sie auf einem kleinen Bildschirm.
    const login = screen.getByRole('dialog', { name: de.access.access_key.title });
    expect(login).toContainElement(notice());
    expect(notice()).toHaveTextContent(de.stopNotice.retryingAfterLogin);
    expect(service.actions()).toEqual([]);

    // Kein Knopf tut hier so, als hielte er etwas an.
    const enable = screen.getByRole('button', { name: de.setup.disable, hidden: true });
    expect(enable.closest('[inert]')).not.toBeNull();
    expect(within(notice()!).queryByRole('button')).not.toBeInTheDocument();
    service.connect();
    expect(service.actions()).toEqual(['machine.disable']);
  });

  it('verspricht ihn bei der Anmeldung nicht mehr, wenn er längst verfallen ist', async () => {
    service.open();
    service.disconnect();
    fireEvent.click(button(de.setup.disable));
    await pass(61_000);
    service.demandLogin();
    expect(screen.getByRole('dialog', { name: de.access.access_key.title })).toBeInTheDocument();
    // Dass er fehlte, steht trotzdem noch da.
    expect(notice()).toBeInTheDocument();
    expect(notice()).not.toHaveTextContent(de.stopNotice.retryingAfterLogin);
  });

  it('behält, was jemand schon getippt hat, wenn die Verbindung kurz weg ist', async () => {
    render(<App />);
    service.demandLogin('password');
    const field = () => screen.getByLabelText<HTMLInputElement>(de.access.password.secret);
    fireEvent.change(field(), { target: { value: 'Kühler St' } });
    service.disconnect();
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    await pass(300);
    service.demandLogin('password');
    expect(field()).toHaveValue('Kühler St');
  });

  it('SAFETY: auch einem Beobachter sagt der Hinweis, dass er nicht ankam', async () => {
    service.open();
    service.disconnect();
    fireEvent.click(button(de.setup.disable));
    await pass(300);
    service.connect({ ...baseStatus, access: observer });
    const [command] = service.commands();
    service.receive(rejectedResponse(command!.id, 'forbidden'));
    await pass(0);
    expect(within(notice()!).getAllByRole('button')).toHaveLength(1);
    expect(button(de.stopNotice.dismiss)).toBeEnabled();
  });
});

describe('Mit der Tastatur', () => {
  it('SAFETY: kein Dialog nimmt „Stopp“ den Fokus, die nächste Taste hält wieder an', () => {
    service.open();
    act(() => stop().focus());
    const { activity, pending, program } = toolChangeStatus;
    service.receive(statusDelta(1, { activity, pending, program }));
    expect(screen.getByRole('dialog', { name: de.toolChange.title })).toBeInTheDocument();
    expect(stop()).toHaveFocus();
    fireEvent.keyDown(document.activeElement!, { key: 'Enter' });
    expect(service.actions()).toEqual(['program.stop']);
  });

  it('SAFETY: sonst nimmt ein Dialog ihn der Seite, damit keine Taste etwas dahinter auslöst', () => {
    service.open();
    act(() => button(de.setup.home).focus());
    const { activity, pending, program } = toolChangeStatus;
    service.receive(statusDelta(1, { activity, pending, program }));
    const dialog = screen.getByRole('dialog', { name: de.toolChange.title });
    expectTextFocused(dialog);
    for (const place of ['.frame__body', '.frame__info']) {
      expect(document.querySelector(place)).toHaveAttribute('inert');
    }
    service.receive(statusDelta(2, { activity: 'program', pending: [] }));
    for (const place of ['.frame__body', '.frame__info']) {
      expect(document.querySelector(place)).not.toHaveAttribute('inert');
    }
  });

  it('lässt sich selbst bedienen, auch wenn ihn eine Ansicht öffnet, die dann gesperrt ist', () => {
    service.open();
    fireEvent.click(button(de.setup.home));
    const dialog = screen.getByRole('dialog', { name: de.homing.title });
    expect(document.querySelector('.frame__body')).toHaveAttribute('inert');
    expect(dialog.closest('[inert]')).toBeNull();
  });

  it('SAFETY: lässt sich ohne Verbindung auch mit der Tastatur nicht bedienen', async () => {
    service.open();
    fireEvent.click(button(de.setup.home));
    const dialog = screen.getByRole('dialog', { name: de.homing.title });
    await pass(2200);
    expect(lost()).toBeInTheDocument();
    expect(dialog.closest('[inert]')).not.toBeNull();
  });

  it('SAFETY: von zwei Dialogen lässt sich nur der obere bedienen', () => {
    // „Konfiguration öffnen“ stand offen, als das Programm M6 erreichte.
    service.open();
    fireEvent.click(button(de.navigation.configuration));
    const question = screen.getByRole('dialog', { name: de.configuration.accessTitle });
    expect(question).not.toHaveAttribute('inert');
    const { activity, pending, program } = toolChangeStatus;
    service.receive(statusDelta(1, { activity, pending, program }));

    const change = screen.getByRole('dialog', { name: de.toolChange.title });
    expect(question.compareDocumentPosition(change)).toBe(Node.DOCUMENT_POSITION_FOLLOWING);
    expect(question).toHaveAttribute('inert');
    expect(change).not.toHaveAttribute('inert');
    // Esc hält an, schließt aber nichts, was niemand sieht.
    fireEvent.keyDown(document.body, { key: 'Escape' });
    expect(question).toBeInTheDocument();

    service.receive(statusDelta(2, { activity: 'program', pending: [] }));
    expect(question).not.toHaveAttribute('inert');
    expectTextFocused(question);
  });
});

describe('Werkzeugtabelle', () => {
  it('lädt nach jedem Verbinden neu, auch wenn es beim ersten Mal nicht gelang', async () => {
    const asked = () =>
      (service.socket.sentDocuments() as { action: string }[]).filter(
        ({ action }) => action === 'tool.table.get',
      ).length;
    service.open();
    await pass(100);
    expect(asked()).toBe(1);
    service.disconnect();
    await pass(300);
    service.connect();
    await pass(100);
    // `service.socket` ist jetzt die neue Verbindung.
    expect(asked()).toBe(1);
  });
});

describe('Werkzeugwechsel', () => {
  const waiting: StatusFields = {
    ...baseStatus,
    activity: 'tool_change',
    pending: [pendingToolChange],
  };
  const inserted = () => screen.queryByRole('button', { name: /^T2 ist eingesetzt/ });

  it('SAFETY: derselbe ist nach einer Lücke wieder neu zu lesen', async () => {
    pressGuard.surpriseMs = 2000;
    service.open(waiting);
    await pass(1900);
    expect(inserted()).toBeDisabled();
    service.receive(statusDelta(1));
    await pass(150);
    expect(inserted()).toBeEnabled();

    service.receive(statusDelta(2, { invalid: ['pending'] }));
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    await pass(1900);
    service.receive(statusDelta(3));
    await pass(300);
    service.receive(statusDelta(4, { invalid: [], pending: [pendingToolChange] }));
    expect(inserted()).toBeDisabled();
  });

  it('SAFETY: eine Bestätigung gilt nur ihrem Wechsel, auch wenn der nächste vor der Antwort kommt', async () => {
    service.open(toolChangeStatus);
    await pass(50);
    pointer('pointerDown', { buttons: 1 }, inserted()!);
    await pass(1100);
    expect(service.actions()).toEqual(['tool_change.confirm']);
    expect(screen.getByText(de.toolChange.confirmed)).toBeInTheDocument();

    service.receive(statusDelta(1, { pending: [{ ...pendingToolChange, event_id: 'next' }] }));
    expect(screen.queryByText(de.toolChange.confirmed)).not.toBeInTheDocument();
    expect(screen.getByText(/^T2 ist bestätigt\. Das ist schon der nächste/)).toBeInTheDocument();
    expect(inserted()).toBeInTheDocument();
    pointer('pointerUp', {}, document.body);
  });

  it('SAFETY: übersteht hundert Meldungen und ein Wiederverbinden', async () => {
    service.open(waiting);
    for (let number = 1; number <= 100; number += 1) service.receive(apiEvent(number));
    expect(screen.getByRole('dialog', { name: de.toolChange.title })).toBeInTheDocument();

    service.disconnect();
    await pass(300);
    service.connect(waiting);
    expect(screen.getByRole('dialog', { name: de.toolChange.title })).toBeInTheDocument();

    // Bestätigt hat ihn vielleicht ein anderes Gerät.
    service.receive(statusDelta(1, { activity: 'program', pending: [] }));
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it('SAFETY: wer nur beobachtet, bekommt keinen zu bestätigen', () => {
    service.open({ ...toolChangeStatus, access: observer });
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it('SAFETY: schließt die Meldungsliste, und danach kommt sie nicht von selbst wieder', () => {
    service.open();
    fireEvent.click(screen.getByRole('button', { name: new RegExp(de.event.title) }));
    expect(screen.getByRole('dialog', { name: de.event.title })).toBeInTheDocument();
    service.receive(statusDelta(1, { activity: 'tool_change', pending: [pendingToolChange] }));
    expect(screen.queryByRole('dialog', { name: de.event.title })).not.toBeInTheDocument();
    service.receive(statusDelta(2, { activity: 'program', pending: [] }));
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });
});

describe('Nicht lesbar', () => {
  it('SAFETY: sagt es sofort im Zustandsfeld und zeigt dort keinen alten Wert', () => {
    service.open();
    service.receive(statusDelta(1, { invalid: ['position', 'spindle'], feed_rate_set: 1 }));

    expect(stateField()).toHaveTextContent('Nicht lesbar: Position, Spindel');
    expect(stateField()).toHaveAttribute('data-tone', 'caution');
    expect(positions()).toEqual([unknown, unknown, unknown]);
    // Der Rest geht weiter, auch die Bedienung.
    expect(screen.getByRole('status', { name: de.technology.tool })).toHaveTextContent('1');
    expect(button(de.setup.home)).toBeEnabled();

    const { position, spindle } = baseStatus;
    service.receive(statusDelta(2, { invalid: [], position, spindle }));
    expect(stateField()).toHaveTextContent('Achsen stehen, Spindel steht');
    expect(positions()).toEqual(['1.000', '2.000', '-0.500']);
  });

  it('SAFETY: schiebt dabei keine Taste an einen anderen Platz', () => {
    // Am Telefon lag „Z minus“ dort, wo eben noch „Z plus“ war, als der Balken von selbst verschwand.
    service.open();
    const before = document.querySelector('.frame__body')!.outerHTML;
    service.receive(statusDelta(1, { invalid: ['preview_revision'] }));
    expect(stateField()).toHaveTextContent('Nicht lesbar: Vorschau');
    expect(document.querySelector('.frame__body')!.outerHTML).toBe(before);
  });

  it('nennt alles in der Diagnose', () => {
    service.open();
    openView('diagnostics');
    service.receive(statusDelta(1, { invalid: ['position', 'spindle', 'io'] }));
    expect(stateField()).toHaveTextContent('3 Angaben nicht lesbar, siehe Diagnose');
    const alert = screen.getByRole('alert');
    expect(alert).toHaveTextContent('Nicht lesbar: Position, Spindel, I/O-Signale');
    expect(alert).toHaveTextContent('Alle anderen Angaben stimmen');
  });

  it('zählt nicht alles einzeln auf, wenn gar nichts lesbar ist', () => {
    service.open();
    openView('diagnostics');
    service.receive(statusDelta(1, { invalid: Object.keys(baseStatus) }));

    expect(stateField()).toHaveTextContent(de.machine.unreadable.detail);
    expect(screen.getByRole('alert')).toHaveTextContent(de.unreadable.everything);
    expect(screen.getByRole('alert')).not.toHaveTextContent('WCS');
    openView('setup');
    expect(button(de.setup.disable)).toBeEnabled();
  });

  it.each([
    ['activity', de.machine.unreadable.detail],
    // Ohne sie weiß niemand, ob die Werte überhaupt gemessen sind.
    ['link', de.machine.unreadable.detail],
    ['homed', de.machine.unknown_reference.detail],
    ['axes', 'Nicht lesbar: Achsen im Profil'],
  ])('SAFETY: sperrt das Fahren ohne %s', (name, detail) => {
    service.open();
    service.receive(statusDelta(1, { invalid: [name] }));

    expect(screen.getByRole('button', { name: /^X plus/ })).toBeDisabled();
    expect(button(de.setup.disable)).toBeEnabled();
    expect(stateField()).toHaveTextContent(detail);
    const isBlind = name === 'activity' || name === 'link';
    expect(stateField()).toHaveAttribute('data-tone', isBlind ? 'danger' : 'caution');
    openView('diagnostics');
    expect(screen.getByRole('alert')).toHaveTextContent(
      isBlind ? de.unreadable.blind : de.unreadable.hint,
    );
  });

  it('SAFETY: setzt keinen Nullpunkt, solange niemand weiß, in welchem Koordinatensystem', () => {
    service.open();
    expect(button('X auf 0 setzen')).toBeEnabled();
    service.receive(statusDelta(1, { invalid: ['active_wcs'] }));
    expect(button('X auf 0 setzen')).toBeDisabled();
    expect(button('G54')).toBeDisabled();
  });
});

describe('Die Seite im Browser', () => {
  it('SAFETY: lässt sich auch mit dem Touchpad nicht vergrößern, rollen aber schon', () => {
    service.open();
    expect(fireEvent.wheel(document.body, { ctrlKey: true })).toBe(false);
    expect(fireEvent.wheel(document.body)).toBe(true);
  });

  it('SAFETY: öffnet kein Menü des Browsers, hinter dem der nächste Druck verpufft', () => {
    service.open();
    const opensMenu = (target: Element) => fireEvent.contextMenu(target);
    expect(opensMenu(screen.getByRole('main'))).toBe(false);
    expect(opensMenu(stop())).toBe(false);
    openView('program');
    expect(opensMenu(screen.getByRole('textbox', { name: de.program.mdiLabel }))).toBe(false);
  });

  it('SAFETY: lässt eine gehaltene Eingabetaste nur einmal wirken, außer im Programmtext', async () => {
    service.open();
    openView('program');
    const line = screen.getByRole('textbox', { name: de.program.mdiLabel });
    expect(fireEvent.keyDown(line, { key: 'Enter' })).toBe(true);
    expect(fireEvent.keyDown(line, { key: 'Enter', repeat: true })).toBe(false);
    expect(fireEvent.keyDown(line, { key: 'a', repeat: true })).toBe(true);
    expect(fireEvent.keyDown(button(de.program.upload), { key: 'Enter', repeat: true })).toBe(
      false,
    );
    const text = document.createElement('textarea');
    screen.getByRole('main').append(text);
    expect(fireEvent.keyDown(text, { key: 'Enter', repeat: true })).toBe(true);
    text.remove();
  });

  it('SAFETY: lässt ohne Verbindung keinen Regler bewegen', () => {
    service.open();
    for (const slider of screen.getAllByRole('slider')) expect(slider).toBeEnabled();
    service.disconnect();
    for (const slider of screen.getAllByRole('slider')) expect(slider).toBeDisabled();
  });

  it('verlangt die Anmeldung, sobald der Service sie verlangt, und zeigt dabei keine Tafel', async () => {
    render(<App />);
    service.demandLogin();
    expect(screen.getByRole('dialog', { name: de.access.access_key.title })).toBeInTheDocument();
    expect(stateField()).toHaveTextContent(de.machine.login.title);

    await pass(10_000);
    expect(lost()).not.toBeInTheDocument();
  });

  it('SAFETY: warnt bei der Anmeldung nach einer Unterbrechung, dass nur Not-Aus hilft', async () => {
    render(<App />);
    service.demandLogin();
    const login = () => screen.getByRole('dialog', { name: de.access.access_key.title });
    // Beim ersten Öffnen fehlt noch nichts, was jemand gerade gesehen hat.
    expect(login()).not.toHaveTextContent(de.connectionLost.hint);

    service.connect();
    service.disconnect();
    await pass(300);
    service.demandLogin();
    expect(login()).toHaveTextContent(de.connectionLost.hint);
  });

  it('nimmt den Schlüssel an, wenn jemand seine Adresse in genau diesem Fenster öffnet', () => {
    // Am Rest der Adresse ändert sich nichts. Der Browser lädt die Seite deshalb nicht neu.
    render(<App />);
    service.demandLogin();
    window.location.hash = '#key=nachgereicht';
    window.dispatchEvent(new HashChangeEvent('hashchange'));

    expect(service.socket.sentDocuments()).toMatchObject([{ secret: 'nachgereicht' }]);
    expect(window.location.hash).toBe('');
    sessionStorage.clear();
  });
});

function placeAt(element: Element, rectangle: DOMRect): void {
  element.getBoundingClientRect = () => rectangle;
}
