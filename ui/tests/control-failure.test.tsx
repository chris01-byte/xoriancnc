import { act, cleanup, fireEvent, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';

import type { ControlFailure, ControlState, StatusFields } from '../src/api/protocol';
import { de } from '../src/i18n/de';
import { pressGuard } from '../src/state/press-guard';
import {
  apiEvent,
  baseStatus,
  pendingToolChange,
  rejectedResponse,
  statusDelta,
  withProgram,
} from './fixtures';
import { pointer } from './pointer';
import { openView, pass, ServiceStub, stop } from './service';

const cause = 'milltask hat sich beendet.';
const output = ['Starting LinuxCNC...', 'task: Segmentation fault'];
const { unknown } = de.common;

/** Die ganze App an einem Service, dessen Steuerung startet, läuft oder ausgefallen ist. */
describe('Steuerung nicht bereit', () => {
  const service = new ServiceStub();
  beforeEach(() => service.install());
  afterEach(() => {
    cleanup();
    service.restore();
  });

  it('SAFETY: zeigt nach einem Ausfall Ursache und Not-Aus-Hinweis, aber keinen Maschinenwert', () => {
    service.open(withProgram());
    expect(positions()).toEqual(['1.000', '2.000', '-0.500']);
    expect(screen.queryByText(de.control.failedTitle)).not.toBeInTheDocument();

    const failed = { link: link('failed'), activity: 'failed', machine_state: 'off' } as const;
    service.receive(statusDelta(1, failed));

    const banner = screen.getByRole('alert');
    expect(banner).toHaveTextContent(de.control.failedTitle);
    expect(banner).toHaveTextContent(cause);
    expect(banner).toHaveTextContent('Not-Aus');
    expect(banner).toHaveTextContent('task: Segmentation fault');
    expect(stateField()).toHaveTextContent(de.machine.failed.title);
    expect(stateField()).toHaveTextContent(cause);
    // Die Platzhalter des Service sehen aus wie echte Werte. Keiner davon darf erscheinen.
    expect(positions()).toEqual([unknown, unknown, unknown]);
    expect(screen.queryByText('part.ngc')).not.toBeInTheDocument();
    expect(screen.queryByText(/^\d+ %$/, { selector: 'output' })).not.toBeInTheDocument();
  });

  it('SAFETY: schützt die Seite, wenn der Balken von selbst verschwindet', async () => {
    // Am Telefon rücken dann alle Tasten nach oben, auch „Maschine einschalten“.
    pressGuard.surpriseMs = 2000;
    service.open({ ...baseStatus, activity: 'starting', link: link('starting') });
    expect(screen.getByText(de.control.startingTitle)).toBeInTheDocument();
    // Auch wenn gerade jemand gedrückt hat: Geschlossen hat er ihn nicht.
    pointer('pointerDown');
    pointer('pointerUp');
    service.receive(statusDelta(1, { activity: 'estop', link: baseStatus.link }));
    expect(screen.queryByText(de.control.startingTitle)).not.toBeInTheDocument();
    expect(document.body.dataset.guarded).toBeDefined();
    await pass(1900);
    expect(document.body.dataset.guarded).toBeDefined();
    await pass(200);
    expect(document.body.dataset.guarded).toBeUndefined();
  });

  it('verspricht keine Freigabekette, wenn die Steuerung nie lief', () => {
    // Vielleicht fährt gerade ein fremdes LinuxCNC. Dann schaltet hier niemand etwas ab.
    service.open({ ...baseStatus, link: link('failed', 'start') });

    const banner = screen.getByRole('alert');
    expect(banner).toHaveTextContent(cause);
    expect(banner).toHaveTextContent('Not-Aus');
    expect(banner).not.toHaveTextContent('Freigabekette');
  });

  it('nimmt nach dem Neustart zurück, was nur zum Ausfall gehörte', async () => {
    service.open();
    service.receive(apiEvent(1, { name: 'control_failed', message: cause, severity: 'error' }));
    service.receive(statusDelta(1, { link: link('failed') }));
    // Ungelesen ginge sie vor.
    fireEvent.click(document.querySelector('.message-line')!);
    fireEvent.click(screen.getByRole('button', { name: 'Schließen' }));
    fireEvent.click(screen.getByRole('button', { name: de.setup.disable }));
    const [command] = service.commands();
    service.receive(rejectedResponse(command!.id, 'control_failed'));
    await pass(0);
    expect(screen.getByText(de.stopNotice.refused['machine.disable'])).toBeInTheDocument();
    expect(messageLine()).toHaveTextContent('Kommando abgelehnt');

    service.receive(statusDelta(2, { link: link('starting') }));
    service.receive(statusDelta(3, { link: link('connected') }));
    expect(screen.queryByText(de.stopNotice.useEstop)).not.toBeInTheDocument();
    // Die Meldung sagt, was war. Ob es noch gilt, sagt nur der Status.
    expect(messageLine()).toHaveTextContent(cause);
    expect(stateField()).toHaveTextContent(de.machine.idle.title);
  });

  it('schließt einen offenen Werkzeugwechsel, der die Steuerung überlebt hätte', () => {
    service.open({ ...baseStatus, pending: [pendingToolChange] });
    expect(screen.getByRole('dialog')).toBeInTheDocument();

    service.receive(statusDelta(1, { link: link('failed') }));
    // Sonst verdeckt er den Neustart, und bestätigen ließe sich nichts mehr.
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    service.receive(statusDelta(2, { link: link('connected'), pending: [] }));
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it('SAFETY: sperrt jede Bewegung, lässt aber Stopp und Ausschalten bedienbar', () => {
    service.open();
    service.receive(statusDelta(1, { link: link('failed') }));

    expect(screen.getByRole('button', { name: de.setup.enable })).toBeDisabled();
    expect(screen.getByRole('button', { name: de.setup.home })).toBeDisabled();
    expect(screen.getByRole('button', { name: /^X plus/ })).toBeDisabled();
    expect(screen.getByRole('button', { name: de.setup.disable })).toBeEnabled();
    openView('execute');
    expect(screen.getByRole('button', { name: de.execute.start })).toBeDisabled();
    expect(stop()).toBeEnabled();
  });

  it('startet die Steuerung erst auf Knopfdruck neu und zeigt den Start an', () => {
    service.open({ ...baseStatus, link: link('failed') });
    expect(service.actions()).toEqual([]);

    const restart = () => screen.getByRole('button', { name: de.control.restart });
    fireEvent.click(restart());
    // Bis der Service antwortet, geht kein zweiter hinaus. Der bräche den ersten ab.
    expect(restart()).toBeDisabled();
    fireEvent.click(restart());
    expect(service.actions()).toEqual(['control.restart']);

    service.receive(statusDelta(1, { link: link('starting'), activity: 'starting' }));
    expect(screen.getByText(de.control.startingTitle)).toBeInTheDocument();
    expect(stateField()).toHaveTextContent(de.machine.starting.title);
    expect(screen.queryByText(cause)).not.toBeInTheDocument();
    expect(positions()).toEqual([unknown, unknown, unknown]);

    service.receive(statusDelta(2, { link: link('connected'), activity: 'idle' }));
    expect(positions()[0]).toBe('1.000');
    expect(screen.queryByText(de.control.startingTitle)).not.toBeInTheDocument();
  });

  it('lässt sich noch einmal neu starten, wenn der Service es ablehnt', async () => {
    service.open({ ...baseStatus, link: link('failed') });
    const restart = () => screen.getByRole('button', { name: de.control.restart });
    fireEvent.click(restart());
    const [command] = service.commands();
    service.receive(rejectedResponse(command!.id, 'busy'));
    await pass(0);
    expect(restart()).toBeEnabled();
  });

  it('erklärt ein abgelehntes Kommando mit dem Ausfall', () => {
    service.open({ ...baseStatus, link: link('failed') });
    fireEvent.click(screen.getByRole('button', { name: de.setup.disable }));
    const [command] = service.commands();
    service.receive(rejectedResponse(command!.id, 'control_failed'));
    expect(messageLine()).toHaveTextContent('Not-Aus drücken');
  });

  it('bietet Beobachtern keinen Neustart an', () => {
    const access = { ...baseStatus.access, role: 'observer' } as const;
    service.open({ ...baseStatus, link: link('failed'), access });

    expect(screen.getAllByText(cause)).not.toHaveLength(0);
    expect(screen.queryByRole('button', { name: de.control.restart })).not.toBeInTheDocument();
  });

  it('SAFETY: zeigt keinen Maschinenwert, wenn der Zustand der Steuerung unbekannt ist', () => {
    service.open();
    act(() =>
      service.socket.receive({
        ...statusDelta(1),
        data: { link: { ...baseStatus.link, linuxcnc: 'disconnected' } },
      }),
    );

    expect(positions()).toEqual([unknown, unknown, unknown]);
    expect(document.querySelector('.state-field')).toHaveTextContent(de.machine.unreadable.detail);
    expect(service.socket.readyState).toBe(1);
  });
});

function link(
  linuxcnc: ControlState,
  during: ControlFailure['during'] = 'operation',
): StatusFields['link'] {
  return {
    ...baseStatus.link,
    linuxcnc,
    linuxcnc_failure: linuxcnc === 'failed' ? { cause, during, output } : null,
  };
}

const stateField = () => document.querySelector('.state-field');
const messageLine = () => document.querySelector('.message-line');
function positions(): (string | null)[] {
  const panel = screen.getByRole('region', { name: de.dro.title });
  return [...panel.querySelectorAll('output')].map((value) => value.textContent);
}
