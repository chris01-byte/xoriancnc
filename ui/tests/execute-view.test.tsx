import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { ProgramApiError } from '../src/api/program-api';
import type { StatusData } from '../src/api/protocol';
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

vi.mock('../src/viz/preview-canvas', () => ({
  PreviewCanvas: ({ pathIndex }: { pathIndex: number | null }) => (
    <div data-testid="preview-canvas">{String(pathIndex)}</div>
  ),
}));

let api: ReturnType<typeof fakeProgramApi>;
let sendCommand: ReturnType<typeof vi.fn<CommandSender>>;

beforeEach(() => {
  api = fakeProgramApi();
  sendCommand = vi.fn<CommandSender>().mockResolvedValue(acceptedResponse('command'));
});
afterEach(cleanup);

interface ViewOptions {
  load?: boolean;
  pause?: boolean;
  readOnly?: boolean;
}

function view(status: StatusData | null, options: ViewOptions = {}) {
  return (
    <ExecuteView
      api={api}
      availability={{
        ...everythingAllowed,
        load: options.load ?? true,
        pause: options.pause ?? true,
      }}
      readOnly={options.readOnly}
      sendCommand={sendCommand}
      status={status}
    />
  );
}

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

    expect(screen.getByText(de.execute.previewUnavailable)).toBeInTheDocument();
    expect(api.loadedPreview).not.toHaveBeenCalled();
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
    expect(screen.getByRole('button', { name: de.execute.start })).toBeEnabled();
  });
});

describe('ExecuteView: Fortschritt', () => {
  it.each([
    [40, 'etwa 40 s'],
    [600, 'etwa 10 min'],
    [5430, 'etwa 1:31 h'],
  ])('zeigt %i Sekunden Restzeit als „%s“', (remaining_seconds, text) => {
    render(view(withProgram({ state: 'active', progress: 0.42, remaining_seconds })));

    expect(screen.getByText(text)).toBeInTheDocument();
    expect(screen.getByText('42 %')).toBeInTheDocument();
    expect(screen.getByRole('progressbar', { name: de.execute.progress })).toHaveValue(0.42);
  });

  it('sagt, wenn die Restzeit gerade nicht läuft', () => {
    render(view(withProgram({ state: 'active', remaining_seconds: 120, remaining_paused: true })));

    expect(screen.getByText(`etwa 2 min · ${de.execute.remainingPaused}`)).toBeInTheDocument();
  });

  it('SAFETY: sagt nicht „kein Programm“ und „kein Einzelsatz“, wenn es das nicht weiß', () => {
    const singleBlock = () => screen.getByLabelText<HTMLInputElement>(de.execute.singleBlock);
    const rendered = render(view(withProgram({ state: 'active', single_block: true })));
    expect(singleBlock()).toBeChecked();
    expect(singleBlock().indeterminate).toBe(false);

    const { program, ...unreadable } = withProgram({ state: 'active' });
    expect(program.state).toBe('active');
    rendered.rerender(view(unreadable));
    expect(screen.queryByText(de.execute.noProgram)).not.toBeInTheDocument();
    expect(singleBlock().indeterminate).toBe(true);
    expect(singleBlock()).toBeDisabled();
  });

  it('zeigt einen unbekannten Fortschritt nicht als 0 %', () => {
    render(view(withProgram({ state: 'active', progress: null })));

    // Sein Platz bleibt frei, sonst rückte beim Start alles darunter nach unten.
    expect(screen.getByLabelText(de.execute.progress)).not.toBeVisible();
    expect(screen.queryByText('0 %')).not.toBeInTheDocument();
  });
});

describe('ExecuteView: geladene Fassung', () => {
  const loaded_at = '2026-07-11T10:02:00.000Z';

  it('sagt, dass das Original anders ist, und lädt es nur auf Wunsch', () => {
    const rendered = render(view(withProgram()));
    expect(screen.queryByRole('button', { name: de.source.reload })).not.toBeInTheDocument();

    rendered.rerender(view(withProgram({ source: 'changed', loaded_at })));
    expect(
      screen.getByText(interpolate(de.source.changed, { moment: formatMoment(loaded_at) })),
    ).toBeInTheDocument();
    expect(sendCommand).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: de.source.reload }));
    expect(sendCommand).toHaveBeenCalledWith('program.load', { name: 'part.ngc' });

    rendered.rerender(view(withProgram({ source: 'changed', loaded_at }), { load: false }));
    expect(screen.getByRole('button', { name: de.source.reload })).toBeDisabled();
  });

  it('bietet ein gelöschtes Original nicht zum Laden an', () => {
    render(view(withProgram({ source: 'deleted', loaded_at })));

    expect(
      screen.getByText(interpolate(de.source.deleted, { moment: formatMoment(loaded_at) })),
    ).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: de.source.reload })).not.toBeInTheDocument();
  });
});

describe('ExecuteView: Bedienung', () => {
  it('startet nie ohne Prüfung', async () => {
    render(view(withProgram()));
    fireEvent.click(screen.getByRole('button', { name: de.execute.start }));

    expect(screen.getByRole('dialog', { name: de.start.title })).toBeInTheDocument();
    await waitFor(() => expect(sendCommand).toHaveBeenCalled());
    expect(sendCommand.mock.calls).toEqual([['program.check', {}]]);
  });

  it('SAFETY: verdeckt „Stopp“ nicht mehr, sobald ein Programm läuft', async () => {
    // Gestartet hat es ein anderes Gerät, oder die Antwort ging mit der Verbindung verloren.
    const rendered = render(view(withProgram()));
    fireEvent.click(screen.getByRole('button', { name: de.execute.start }));
    await waitFor(() => expect(sendCommand).toHaveBeenCalled());

    rendered.rerender(view(withProgram({ state: 'active' }, { activity: 'program' })));
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();

    // Und nach dem Lauf geht der alte Dialog nicht wieder auf.
    rendered.rerender(view(withProgram({ state: 'finished' })));
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it('SAFETY: hat über „Stopp“ nichts, was erscheinen oder verschwinden kann', async () => {
    const above = () => {
      const stop = screen.getByRole('button', { name: de.execute.stop });
      const parts = Array.from(stop.closest('.execute-view')!.querySelectorAll('*'));
      return parts
        .slice(0, parts.indexOf(stop))
        .filter((part) => part.children.length === 0)
        .map((part) => part.textContent);
    };
    const rendered = render(view(withProgram()));
    const before = above();
    expect(before[0]).toBe(de.execute.title);

    // Beim Start lud die Vorschau neu, der Fortschritt erschien, und der Knopf sprang 87 Pixel weit.
    api.loadedPreview.mockRejectedValue(new ProgramApiError(previewFault));
    rendered.rerender(
      view(
        withProgram({ state: 'active', progress: 0, source: 'changed' }, { preview_revision: 9 }),
      ),
    );
    expect(await screen.findByText(de.execute.previewError)).toBeInTheDocument();

    expect(above()).toEqual(before);
  });

  it('stoppt sofort und ohne Rückfrage', () => {
    render(view(withProgram({ state: 'active' }, { activity: 'program' })));
    fireEvent.click(screen.getByRole('button', { name: de.execute.stop }));

    expect(sendCommand.mock.calls).toEqual([['program.stop', {}]]);
  });

  it('lässt nur ein laufendes Programm pausieren, und das sieht nicht aus wie „Stopp“', () => {
    const pause = () => screen.getByRole('button', { name: de.execute.pause });
    const rendered = render(view(withProgram(), { pause: false }));
    expect(pause()).toBeDisabled();

    rendered.rerender(view(withProgram({ state: 'active' }, { activity: 'program' })));
    expect(pause()).not.toHaveClass('touch-button--danger');
    fireEvent.mouseDown(pause(), { button: 0 });
    expect(sendCommand.mock.calls).toEqual([['program.pause', {}]]);
  });

  it('zeigt Beobachtern die Vorschau, aber keine Bedienung', async () => {
    render(view(withProgram({ source: 'changed' }), { readOnly: true }));

    expect(await screen.findByTestId('preview-canvas')).toBeInTheDocument();
    expect(screen.getByText(de.access.observerHint)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: de.execute.start })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: de.source.reload })).toBeDisabled();
  });
});

const previewFault = { message: 'Probe', reason: 'internal_error', status: 500 };

function tool(number: number): StatusData['tool'] {
  return { number, length_offset_active: true, length_offset_mm: 50 };
}
