import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { ProgramApiError } from '../src/api/program-api';
import type { CommandResponse, StatusData } from '../src/api/protocol';
import type { CommandSender } from '../src/features/setup/use-continuous-jog';
import { de, interpolate } from '../src/i18n/de';
import { formatMoment } from '../src/i18n/format';
import { ExecuteView } from '../src/views/execute-view';
import {
  acceptedResponse,
  baseStatus,
  everythingAllowed,
  fakeProgramApi,
  withProgram,
} from './fixtures';
import { pointer } from './pointer';

vi.mock('../src/viz/preview-canvas', () => ({
  PreviewCanvas: ({ pathIndex }: { pathIndex: number | null }) => (
    <div data-testid="preview-canvas">{String(pathIndex)}</div>
  ),
}));

let api: ReturnType<typeof fakeProgramApi>;
let sendCommand: ReturnType<typeof vi.fn<CommandSender>>;
const onChooseProgram = vi.fn();

beforeEach(() => {
  api = fakeProgramApi();
  sendCommand = vi.fn<CommandSender>().mockResolvedValue(acceptedResponse('command'));
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

interface ViewOptions {
  load?: boolean;
  pause?: boolean;
  readOnly?: boolean;
  resume?: boolean;
}

function view(status: StatusData | null, options: ViewOptions = {}) {
  return (
    <ExecuteView
      api={api}
      availability={{
        ...everythingAllowed,
        load: options.load ?? true,
        pause: options.pause ?? true,
        resume: options.resume ?? true,
      }}
      onChooseProgram={onChooseProgram}
      readOnly={options.readOnly}
      sendCommand={sendCommand}
      status={status}
    />
  );
}
const button = (name: string | RegExp) => screen.getByRole('button', { name });
/** Darunter steht, wie lange sie zu halten ist. */
const resumeKey = new RegExp(`^${de.execute.resume}`);
const activeBlock = () => document.querySelector('.blocks [aria-current]')?.textContent ?? null;

describe('ExecuteView: Vorschau', () => {
  it('zeigt die Laufkopie und lädt sie neu, sobald der Service eine andere Nummer nennt', async () => {
    const rendered = render(view(withProgram({ path_index: 4 })));
    expect(await screen.findByTestId('preview-canvas')).toHaveTextContent('4');
    expect(api.loadedPreview).toHaveBeenCalledTimes(1);

    // Was sich im Lauf ändert, gehört zur selben Vorschau.
    rendered.rerender(
      view(withProgram({ path_index: 5, line: 7 }, { active_wcs: 'g55', tool: tool(5) })),
    );
    expect(screen.getByTestId('preview-canvas')).toHaveTextContent('5');
    expect(api.loadedPreview).toHaveBeenCalledTimes(1);

    rendered.rerender(view(withProgram({ path_index: 0 }, { preview_revision: 1 })));
    // SAFETY: Der Zeiger zählt die Pfade der neuen Vorschau. Auf der alten zeigte er Falsches.
    expect(screen.queryByTestId('preview-canvas')).not.toBeInTheDocument();
    expect(await screen.findByTestId('preview-canvas')).toHaveTextContent('0');
    expect(api.loadedPreview).toHaveBeenCalledTimes(2);

    rendered.rerender(view(withProgram({ checksum: 'b'.repeat(64) }, { preview_revision: 1 })));
    expect(screen.queryByTestId('preview-canvas')).not.toBeInTheDocument();
    await waitFor(() => expect(api.loadedPreview).toHaveBeenCalledTimes(3));
  });

  it('fragt ohne geladenes Programm nach nichts', () => {
    render(view(baseStatus));

    expect(screen.getByText(de.execute.noProgram)).toBeInTheDocument();
    expect(api.loadedPreview).not.toHaveBeenCalled();
    expect(api.readLoaded).not.toHaveBeenCalled();
  });

  it('nennt Grund und Zeile, wenn es keine Vorschau gibt', async () => {
    api.loadedPreview.mockRejectedValue(
      new ProgramApiError({
        message: 'Unbekannt.',
        reason: 'program_invalid',
        line: 2,
        status: 422,
      }),
    );
    render(view(withProgram()));

    expect(await screen.findByRole('alert')).toHaveTextContent(
      interpolate(de.execute.previewErrorLine, { line: 2, message: 'Unbekannt.' }),
    );
    expect(button(de.execute.start)).toBeEnabled();
  });
});

describe('ExecuteView: Sätze', () => {
  it('SAFETY: zeigt den Satz, der gerade fährt, aus der geladenen Fassung', async () => {
    const rendered = render(view(withProgram({ state: 'active', line: 2, checksum: 'a' })));
    await waitFor(() => expect(activeBlock()).toBe('2G0 X7'));
    expect(api.read).not.toHaveBeenCalled();
    rendered.rerender(view(withProgram({ state: 'active', line: 3, checksum: 'a' })));
    expect(activeBlock()).toBe('3M2');

    // Ist etwas anderes geladen, steht der alte Text nicht mehr da.
    api.readLoaded.mockResolvedValue('G1 X1\nG1 X2\nG1 X3');
    rendered.rerender(view(withProgram({ state: 'active', line: 3, checksum: 'b' })));
    expect(activeBlock()).toBeNull();
    await waitFor(() => expect(activeBlock()).toBe('3G1 X3'));
  });

  it('beginnt vor dem ersten Lauf oben und hebt nichts hervor', async () => {
    render(view(withProgram()));
    expect(await screen.findByText('G21')).toBeInTheDocument();
    expect(activeBlock()).toBeNull();
    expect(document.querySelector('.blocks')).not.toHaveAttribute('data-centred');
    expect(document.querySelector('.blocks li')).toHaveTextContent('1G21');
  });
});

describe('ExecuteView: geladene Fassung', () => {
  const loaded_at = '2026-07-11T10:02:00.000Z';

  it('sagt, dass das Original anders ist, und lädt es nur auf Wunsch', () => {
    const rendered = render(view(withProgram()));
    expect(button(de.execute.reload)).toBeDisabled();

    rendered.rerender(view(withProgram({ source: 'changed', loaded_at })));
    expect(
      screen.getByText(interpolate(de.source.changed, { moment: formatMoment(loaded_at) })),
    ).toBeInTheDocument();
    expect(sendCommand).not.toHaveBeenCalled();
    fireEvent.click(button(de.execute.reload));
    expect(sendCommand).toHaveBeenCalledWith('program.load', { name: 'part.ngc' });

    rendered.rerender(view(withProgram({ source: 'changed', loaded_at }), { load: false }));
    expect(button(de.execute.reload)).toBeDisabled();
  });

  it('bietet ein gelöschtes Original nicht zum Laden an', () => {
    render(view(withProgram({ source: 'deleted', loaded_at })));

    expect(
      screen.getByText(interpolate(de.source.deleted, { moment: formatMoment(loaded_at) })),
    ).toBeInTheDocument();
    expect(button(de.execute.reload)).toBeDisabled();
  });
});

describe('ExecuteView: Bedienung', () => {
  it('startet nie ohne Prüfung', async () => {
    render(view(withProgram()));
    fireEvent.click(button(de.execute.start));

    expect(screen.getByRole('dialog', { name: 'part.ngc starten' })).toBeInTheDocument();
    await waitFor(() => expect(sendCommand).toHaveBeenCalled());
    expect(sendCommand.mock.calls).toEqual([['program.check', { mode: 'normal' }]]);
  });

  it('SAFETY: fragt nicht mehr nach dem Start, sobald ein Programm läuft', async () => {
    // Gestartet hat es ein anderes Gerät, oder die Antwort ging mit der Verbindung verloren.
    const rendered = render(view(withProgram()));
    fireEvent.click(button(de.execute.start));
    await waitFor(() => expect(sendCommand).toHaveBeenCalled());

    rendered.rerender(view(withProgram({ state: 'active' }, { activity: 'program' })));
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();

    // Und nach dem Lauf geht der alte Dialog nicht wieder auf.
    rendered.rerender(view(withProgram({ state: 'finished' })));
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it('lässt nur ein laufendes Programm pausieren, und zwar schon beim Drücken', () => {
    const rendered = render(view(withProgram(), { pause: false }));
    expect(button(de.execute.pause)).toBeDisabled();

    rendered.rerender(view(withProgram({ state: 'active' }, { activity: 'program' })));
    // Das sieht nicht aus wie „Stopp“.
    expect(button(de.execute.pause)).not.toHaveClass('touch-button--danger');
    fireEvent.mouseDown(button(de.execute.pause), { button: 0 });
    expect(sendCommand.mock.calls).toEqual([['program.pause', {}]]);
  });

  it('schaltet Einzelsatz um', () => {
    const singleBlock = () => button(new RegExp(de.execute.singleBlock));
    const rendered = render(view(withProgram({ single_block: false })));
    expect(singleBlock()).toHaveAttribute('aria-pressed', 'false');
    fireEvent.click(singleBlock());
    rendered.rerender(view(withProgram({ single_block: true })));
    expect(singleBlock()).toHaveAttribute('aria-pressed', 'true');
    fireEvent.click(singleBlock());
    expect(sendCommand.mock.calls).toEqual([
      ['program.set_single_block', { enabled: true }],
      ['program.set_single_block', { enabled: false }],
    ]);
  });

  it('SAFETY: setzt erst fort, wenn jemand die Taste eine Sekunde lang hält', () => {
    // Ein Antippen genügte, und Achsen und Spindel liefen ohne Rückfrage weiter.
    vi.useFakeTimers();
    render(view(withProgram()));
    const resume = button(resumeKey);
    expect(resume).toHaveTextContent(de.hold.long);
    fireEvent.click(resume);
    pointer('pointerDown', { buttons: 1 }, resume);
    act(() => vi.advanceTimersByTime(900));
    pointer('pointerUp', {}, resume);
    expect(sendCommand).not.toHaveBeenCalled();

    pointer('pointerDown', { buttons: 1 }, resume);
    act(() => vi.advanceTimersByTime(1100));
    expect(sendCommand).toHaveBeenCalledExactlyOnceWith('program.resume', {});
    pointer('pointerUp', {}, resume);
  });

  it('SAFETY: setzt auf einer langsamen Leitung nur einmal fort und sagt es', async () => {
    // Nichts tat sich, jemand hielt noch einmal, und das zweite Kommando lief über das nächste M0.
    vi.useFakeTimers();
    let answer: (response: CommandResponse) => void = () => undefined;
    sendCommand.mockImplementationOnce(() => new Promise((resolve) => (answer = resolve)));
    render(view(withProgram()));
    const hold = () => {
      pointer('pointerDown', { buttons: 1 }, button(resumeKey));
      act(() => vi.advanceTimersByTime(1100));
      pointer('pointerUp', {}, button(resumeKey));
    };
    hold();
    expect(button(resumeKey)).toBeDisabled();
    expect(button(resumeKey)).toHaveTextContent(de.execute.resuming);
    hold();
    expect(sendCommand).toHaveBeenCalledTimes(1);
    await act(async () => answer(acceptedResponse('x')));
    expect(button(resumeKey)).toBeEnabled();
    expect(button(resumeKey)).not.toHaveTextContent(de.execute.resuming);

    sendCommand.mockRejectedValueOnce(new Error('Verbindung weg'));
    hold();
    await act(async () => undefined);
    expect(button(resumeKey)).toBeEnabled();
  });

  it('lässt sich nur fortsetzen, wenn die Regeln es erlauben', () => {
    const rendered = render(view(withProgram()));
    expect(button(resumeKey)).toBeEnabled();
    rendered.rerender(view(withProgram(), { resume: false }));
    expect(button(resumeKey)).toBeDisabled();
  });

  it('SAFETY: sagt nicht „kein Einzelsatz“, wenn es das nicht weiß', () => {
    const { program, ...unreadable } = withProgram({ state: 'active' });
    expect(program.state).toBe('active');
    render(view(unreadable));
    const singleBlock = button(new RegExp(de.execute.singleBlock));
    expect(singleBlock).toHaveTextContent(de.common.unknown);
    expect(singleBlock).not.toHaveAttribute('aria-pressed');
    expect(singleBlock).toBeDisabled();
    expect(screen.queryByText(de.execute.noProgram)).not.toBeInTheDocument();
  });

  it('führt zur Auswahl eines Programms', () => {
    render(view(baseStatus));
    fireEvent.click(button(de.execute.choose));
    expect(onChooseProgram).toHaveBeenCalledOnce();
  });

  it('zeigt Beobachtern die Vorschau, aber keine Taste', async () => {
    render(view(withProgram({ source: 'changed' }), { readOnly: true }));

    expect(await screen.findByTestId('preview-canvas')).toBeInTheDocument();
    expect(screen.queryByRole('button')).not.toBeInTheDocument();
  });
});

function tool(number: number): StatusData['tool'] {
  const offset = { length_offset_active: true, length_offset_mm: 50 };
  return { ...baseStatus.tool, ...offset, number };
}
