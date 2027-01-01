import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import programSchema from '../../docs/api/program.schema.json';
import type { Finding, ProgramCheck } from '../src/api/program-check';
import type { CommandResponse, StatusData } from '../src/api/protocol';
import { StartDialog } from '../src/components/start-dialog';
import type { CommandSender } from '../src/features/setup/use-continuous-jog';
import { commandReasonText, de, interpolate } from '../src/i18n/de';
import { formatMoment } from '../src/i18n/format';
import { pressGuard } from '../src/state/press-guard';
import { acceptedResponse, programCheck, rejectedResponse, withProgram } from './fixtures';
import { expectTextFocused } from './focus';

const block: Finding = {
  code: 'travel_exceeded',
  severity: 'block',
  message: 'Achse X fährt bis 402 mm.',
  line: 2,
};
const noLength: Finding = {
  code: 'tool_length_zero',
  severity: 'confirm',
  message: 'Werkzeug T3 hat die Länge 0.',
  line: 4,
};
const otherWcs: Finding = {
  code: 'wcs_changed',
  severity: 'confirm',
  message: 'Zuletzt galt G55, jetzt gilt G54.',
  line: null,
};

let sendCommand: ReturnType<typeof vi.fn<CommandSender>>;
let onClose: ReturnType<typeof vi.fn<() => void>>;

beforeEach(() => {
  sendCommand = vi.fn<CommandSender>();
  onClose = vi.fn<() => void>();
});
afterEach(cleanup);

/** Was der Service auf die nächste Prüfung antwortet. Einen Start nimmt er an. */
function answer(check: Partial<ProgramCheck>) {
  sendCommand.mockImplementation((action) =>
    Promise.resolve(
      action === 'program.check'
        ? { ...acceptedResponse('check'), data: { ...programCheck, ...check } }
        : acceptedResponse('start'),
    ),
  );
}

function dialog(program: Partial<StatusData['program']> = {}, canStart = true) {
  return (
    <StartDialog
      canStart={canStart}
      onClose={onClose}
      program={withProgram(program).program}
      sendCommand={sendCommand}
    />
  );
}

const startButton = () => screen.getByRole('button', { name: de.start.confirm.normal });
const pressStart = async () => {
  await waitFor(() => expect(startButton()).toBeEnabled());
  fireEvent.click(startButton());
};

describe('StartDialog', () => {
  it('prüft zuerst und startet dann genau das Geprüfte', async () => {
    answer({});
    render(dialog());
    expect(screen.getByText(de.start.checking)).toBeInTheDocument();
    expect(startButton()).toBeDisabled();

    expect(await screen.findByText(de.start.nothingFound)).toBeInTheDocument();
    await pressStart();

    await waitFor(() => expect(onClose).toHaveBeenCalled());
    expect(sendCommand.mock.calls).toEqual([
      ['program.check', { mode: 'normal' }],
      ['program.start', { check_id: 'check-1', mode: 'normal', confirmed: [] }],
    ]);
  });

  it('SAFETY: startet nicht mit dem zweiten Druck eines Doppelklicks', async () => {
    pressGuard.quietMs = 700;
    answer({});
    render(dialog());
    await screen.findByText(de.start.nothingFound);

    await new Promise((resolve) => setTimeout(resolve, 300));
    expect(startButton()).toBeDisabled();
    await pressStart();
    await waitFor(() => expect(onClose).toHaveBeenCalled());
  });

  it('SAFETY: startet nicht, bevor das Ergebnis der Prüfung zu lesen war', async () => {
    pressGuard.quietMs = 700;
    let finish: (response: CommandResponse) => void = () => undefined;
    sendCommand.mockReturnValue(new Promise((resolve) => (finish = resolve)));
    render(dialog());
    // Der Dialog steht längst da, der Befund erst seit eben.
    await new Promise((resolve) => setTimeout(resolve, 900));
    finish({ ...acceptedResponse('check'), data: { ...programCheck } });
    await screen.findByText(de.start.nothingFound);
    await new Promise((resolve) => setTimeout(resolve, 300));
    expect(startButton()).toBeDisabled();
    await waitFor(() => expect(startButton()).toBeEnabled());
  });

  it('zeigt Fahrbereich, Nullpunkt, Werkzeuge und Dauer in Zahlen', async () => {
    const changed_at = '2026-07-11T08:15:00.000Z';
    // Ob er es selbst war, sagt erst, wodurch er sich geändert hat.
    const changed_by = { kind: 'program' as const, detail: 'platte.ngc' };
    answer({ origin: { ...programCheck.origin, changed_at, changed_by, rotation_deg: 7.5 } });
    render(dialog());
    await screen.findByRole('row', { name: /^Z/ });

    // SAFETY: Vertauscht sähe jedes zu große Programm aus, als passte es.
    const table = screen
      .getAllByRole('row')
      .map((row) => [...row.children].map(({ textContent }) => textContent));
    expect(table[0]).toEqual(['Achse', 'Programm fährt', 'Erlaubt']);
    expect(table.at(-1)).toEqual(['Z', '-30,25 bis 0 mm', '-120 bis 0 mm']);
    expect(screen.getByText(/^G54 bei X 12,5, Y 20, Z -60/)).toHaveTextContent(
      `zuletzt geändert ${formatMoment(changed_at)}, vom Programm platte.ngc, um 7,5° gedreht`,
    );
    expect(screen.getByText('T5 (50 mm lang), T9 (nicht in der Tabelle)')).toBeInTheDocument();
    expect(screen.getByText('etwa 13 min')).toBeInTheDocument();
  });

  it('SAFETY: lässt sich bei einem sperrenden Befund nicht starten, auch nicht bestätigt', async () => {
    answer({ findings: [block, noLength] });
    render(dialog());

    expect(await screen.findByText('Zeile 2: Achse X fährt bis 402 mm.')).toBeInTheDocument();
    expect(screen.queryByText(de.start.nothingFound)).not.toBeInTheDocument();
    // Zu bestätigen gibt es nur die Warnung.
    fireEvent.click(screen.getByRole('checkbox'));
    expect(startButton()).toBeDisabled();
  });

  it('SAFETY: verlangt für jede Warnung einen eigenen Haken und nennt sie beim Start', async () => {
    answer({ findings: [noLength, { ...noLength, message: 'Werkzeug T4 …' }, otherWcs] });
    render(dialog());

    const boxes = await screen.findAllByRole('checkbox');
    expect(boxes).toHaveLength(3);
    for (const box of boxes) {
      expect(startButton()).toBeDisabled();
      fireEvent.click(box);
    }
    expect(startButton()).toBeEnabled();
    fireEvent.click(boxes[0]!);
    expect(startButton()).toBeDisabled();
    fireEvent.click(boxes[0]!);
    await pressStart();

    await waitFor(() =>
      expect(sendCommand).toHaveBeenLastCalledWith('program.start', {
        check_id: 'check-1',
        mode: 'normal',
        confirmed: ['tool_length_zero', 'wcs_changed'],
      }),
    );
  });

  it('SAFETY: macht für keinen Befund des Vertrags eine Ausnahme', async () => {
    const codes = programSchema.$defs.finding_code.enum;
    const severity = 'confirm';
    answer({ findings: codes.map((code) => ({ code, severity, message: code, line: null })) });
    render(dialog());

    const boxes = await screen.findAllByRole('checkbox');
    expect(boxes).toHaveLength(codes.length);
    for (const box of boxes) fireEvent.click(box);
    for (const box of boxes) {
      expect(startButton()).toBeEnabled();
      fireEvent.click(box);
      expect(startButton(), box.closest('label')!.textContent!).toBeDisabled();
      fireEvent.click(box);
    }
  });

  it('zeigt einen Hinweis, ohne dafür eine Bestätigung zu verlangen', async () => {
    const note: Finding = {
      code: 'corners_rounded',
      severity: 'note',
      message: 'Ab hier gilt keine Bahntoleranz.',
      line: 1,
    };
    answer({ findings: [note] });
    render(dialog());

    const hint = await screen.findByText('Zeile 1: Ab hier gilt keine Bahntoleranz.');
    expect(hint.closest('section')).toHaveTextContent(de.start.notes);
    expect(screen.queryByRole('checkbox')).not.toBeInTheDocument();
    // Gefunden wurde nichts, was den Start betrifft. Das steht weiter da.
    expect(screen.getByText(de.start.nothingFound)).toBeInTheDocument();
    await pressStart();

    await waitFor(() => expect(onClose).toHaveBeenCalled());
    expect(sendCommand).toHaveBeenLastCalledWith('program.start', {
      check_id: 'check-1',
      mode: 'normal',
      confirmed: [],
    });
  });

  it('SAFETY: lässt sich mit keiner Taste starten, die noch vom Startknopf gedrückt ist', async () => {
    answer({});
    render(<button>Start</button>);
    screen.getByRole('button', { name: 'Start' }).focus();
    render(dialog());

    await screen.findByText(de.start.nothingFound);
    expectTextFocused(screen.getByRole('dialog'));
    fireEvent.keyDown(document.activeElement!, { key: 'Enter' });
    expect(sendCommand).toHaveBeenCalledTimes(1);
  });

  it('prüft neu, wenn der Service den Start ablehnt', async () => {
    const message = 'Seit der Startprüfung hat sich etwas geändert.';
    answer({ findings: [otherWcs] });
    render(dialog());
    fireEvent.click(await screen.findByRole('checkbox'));
    sendCommand.mockResolvedValueOnce(rejectedResponse('start', 'check_outdated', message));
    await pressStart();

    expect(await screen.findByRole('alert')).toHaveTextContent(message);
    expect(onClose).not.toHaveBeenCalled();
    expect(startButton()).toBeDisabled();
    const again = screen.getByRole('button', { name: de.start.checkAgain });
    act(() => again.focus());
    fireEvent.click(again);
    // SAFETY: Sonst startete die Taste, die noch gedrückt ist, nach der neuen Prüfung.
    expectTextFocused(screen.getByRole('dialog'));

    // SAFETY: Eine Bestätigung gilt nur für die Prüfung, zu der sie gehört.
    expect(await screen.findByRole('checkbox')).not.toBeChecked();
    expect(startButton()).toBeDisabled();
  });

  it.each<[string, () => Promise<CommandResponse>, string]>([
    [
      'einer Ablehnung',
      () => Promise.resolve(rejectedResponse('check', 'not_homed')),
      commandReasonText('not_homed'),
    ],
    [
      'einer unlesbaren Antwort',
      () =>
        Promise.resolve({
          ...acceptedResponse('check'),
          data: { ...programCheck, findings: [{ ...block, severity: 'fatal' }] },
        }),
      de.localErrors.invalidServiceResponse,
    ],
    [
      'unterbrochener Verbindung',
      () => Promise.reject(new Error('gone')),
      de.localErrors.connectionLost,
    ],
  ])('startet nichts nach %s', async (_case, reply, text) => {
    sendCommand.mockImplementation(reply);
    render(dialog());

    expect(await screen.findByRole('alert')).toHaveTextContent(text);
    expect(startButton()).toBeDisabled();
    expect(screen.getByRole('button', { name: de.start.checkAgain })).toBeEnabled();
  });

  it('SAFETY: gibt nach einem Abbruch der Verbindung nicht vor, dass nichts läuft', async () => {
    // Das Kommando kam noch an, die Achsen fuhren, und hier stand nur „unterbrochen“.
    answer({});
    render(dialog());
    await screen.findByText(de.start.nothingFound);
    sendCommand.mockRejectedValueOnce(new Error('gone'));

    await pressStart();

    expect(await screen.findByRole('alert')).toHaveTextContent(de.start.unclear);
    expect(startButton()).toBeDisabled();
  });

  it('nennt das geprüfte Programm, auch wenn ein anderes Gerät inzwischen eines lädt', async () => {
    answer({ program: 'part.ngc' });
    const rendered = render(dialog());
    await screen.findByText(de.start.nothingFound);

    rendered.rerender(dialog({ name: 'other.ngc' }));

    const title = interpolate(de.start.titleOf, { program: 'part.ngc' });
    expect(screen.getByRole('heading', { name: title })).toBeInTheDocument();
  });

  it('sagt vorher, wie oft es auf ein Werkzeug wartet und dass das nicht mitzählt', async () => {
    answer({ tool_changes: 3, estimated_seconds: 754 });
    render(dialog());

    expect(await screen.findByText('3-mal, das Programm wartet dann')).toBeInTheDocument();
    expect(screen.getByText('etwa 13 min ohne die Werkzeugwechsel')).toBeInTheDocument();
  });

  it('zählt auch einen einzigen Wechsel', async () => {
    answer({ tool_changes: 1, estimated_seconds: 754 });
    render(dialog());

    expect(await screen.findByText(/^1-mal,/)).toBeInTheDocument();
    expect(screen.getByText('etwa 13 min ohne die Werkzeugwechsel')).toBeInTheDocument();
  });

  it.each([0, null])(
    'schweigt davon, wenn es nie wartet oder niemand es weiß: %s',
    async (count) => {
      answer({ tool_changes: count, estimated_seconds: 754 });
      render(dialog());

      expect(await screen.findByText('etwa 13 min')).toBeInTheDocument();
      expect(screen.queryByText(de.start.toolChanges)).not.toBeInTheDocument();
    },
  );

  it('sagt, wenn ein Programm gar nichts bewegt', async () => {
    answer({ estimated_seconds: 0 });
    render(dialog());

    expect(await screen.findByText(de.start.nothingMoves)).toBeInTheDocument();
  });

  it('schließt sich mit Escape, außer während des Starts', async () => {
    answer({});
    render(dialog());
    await screen.findByText(de.start.nothingFound);
    // Lag die Tafel „Keine Verbindung“ darüber, hat der Dialog den Fokus nicht mehr.
    fireEvent.keyDown(document.body, { key: 'Escape' });
    expect(onClose).toHaveBeenCalledTimes(1);

    sendCommand.mockReturnValueOnce(new Promise(() => undefined));
    await pressStart();
    fireEvent.keyDown(screen.getByRole('dialog'), { key: 'Escape' });
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it('SAFETY: lässt sich nicht mehr abbrechen, sobald der Start unterwegs ist', async () => {
    // Der Dialog ging zu, und das Programm lief trotzdem an.
    answer({});
    render(dialog());
    await screen.findByText(de.start.nothingFound);
    const cancel = () => screen.getByRole('button', { name: de.common.cancel });
    expect(cancel()).toBeEnabled();
    let refuse: (response: CommandResponse) => void = () => undefined;
    sendCommand.mockReturnValueOnce(new Promise((done) => (refuse = done)));
    await pressStart();
    expect(cancel()).toBeDisabled();
    fireEvent.click(cancel());
    expect(onClose).not.toHaveBeenCalled();
    await act(async () => refuse(rejectedResponse('start', 'busy')));
    expect(cancel()).toBeEnabled();
  });

  it('sendet den Start auch bei schnellem Doppelklick nur einmal', async () => {
    answer({});
    render(dialog());
    await screen.findByText(de.start.nothingFound);

    await pressStart();
    fireEvent.click(startButton());

    await waitFor(() => expect(onClose).toHaveBeenCalled());
    expect(sendCommand).toHaveBeenCalledTimes(2);
  });

  it('graut den Start aus, sobald ihn der Status nicht mehr zulässt', async () => {
    answer({});
    const rendered = render(dialog());
    await screen.findByText(de.start.nothingFound);

    rendered.rerender(dialog({}, false));

    expect(startButton()).toBeDisabled();
  });

  it('vergisst eine Prüfung, die nach dem Schließen ankommt', async () => {
    let arrive: (response: CommandResponse) => void = () => undefined;
    sendCommand.mockReturnValue(new Promise((resolve) => (arrive = resolve)));
    const rendered = render(dialog());
    fireEvent.click(screen.getByRole('button', { name: de.common.cancel }));
    expect(onClose).toHaveBeenCalled();
    rendered.unmount();

    await act(async () => arrive({ ...acceptedResponse('check'), data: { ...programCheck } }));
    expect(sendCommand).toHaveBeenCalledTimes(1);
  });

  it('erinnert an ein halbes Teil und an ein geändertes Original', async () => {
    answer({});
    const loaded_at = '2026-07-11T10:02:00.000Z';
    const rendered = render(dialog({ state: 'aborted', source: 'changed', loaded_at }));

    expect(screen.getByText(de.start.endedEarly)).toBeInTheDocument();
    expect(
      screen.getByText(interpolate(de.source.changed, { moment: formatMoment(loaded_at) })),
    ).toBeInTheDocument();

    rendered.rerender(dialog({ state: 'finished' }));
    expect(screen.queryByText(de.start.endedEarly)).not.toBeInTheDocument();
    await screen.findByText(de.start.nothingFound);
  });
});
