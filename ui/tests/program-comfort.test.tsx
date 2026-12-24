import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { ProgramApiError } from '../src/api/program-api';
import { ExecuteView } from '../src/views/execute-view';
import { ProgramView } from '../src/views/program-view';
import type { CommandSender } from '../src/features/setup/use-continuous-jog';
import { de } from '../src/i18n/de';
import { baseStatus } from './fixtures';

vi.mock('../src/viz/preview-canvas', () => ({
  PreviewCanvas: () => <div data-testid="preview-canvas" />,
}));

afterEach(cleanup);

describe('program comfort', () => {
  it('requires an explicit dry-run selection and resets it after start', async () => {
    const send = vi.fn<CommandSender>().mockImplementation(accepted);
    render(
      <ExecuteView
        api={api()}
        availability={{
          connected: true,
          load: true,
          start: true,
          pause: false,
          resume: false,
          stop: true,
          singleBlock: true,
          mdi: true,
        }}
        sendCommand={send}
        status={{
          ...baseStatus,
          program: { ...baseStatus.program, state: 'loaded', name: 'part.ngc', total_lines: 10 },
        }}
      />,
    );
    fireEvent.click(screen.getByLabelText(de.execute.dryRun));
    fireEvent.click(screen.getByRole('button', { name: de.execute.start }));
    expect(screen.getByText(de.execute.dryRunConfirmationText)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: de.execute.startConfirm }));
    await waitFor(() => expect(send).toHaveBeenCalledWith('program.start', { dry_run: true }));
    expect(screen.getByLabelText(de.execute.dryRun)).not.toBeChecked();
  });

  it.each(['loaded', 'finished', 'aborted', 'failed'] as const)(
    'names the last outcome and warns before a new start after %s',
    (state) => {
      const endedEarly = state === 'aborted' || state === 'failed';
      render(
        <ExecuteView
          api={api()}
          availability={{
            connected: true,
            load: true,
            start: true,
            pause: false,
            resume: false,
            stop: true,
            singleBlock: true,
            mdi: true,
          }}
          sendCommand={vi.fn<CommandSender>().mockImplementation(accepted)}
          status={{ ...baseStatus, program: { ...baseStatus.program, state, name: 'part.ngc' } }}
        />,
      );

      expect(screen.getByText(de.programState[state])).toBeInTheDocument();
      fireEvent.click(screen.getByRole('button', { name: de.execute.start }));
      expect(
        screen.getByText(endedEarly ? de.execute.startAgainText : de.execute.startConfirmationText),
      ).toBeInTheDocument();
    },
  );

  it('shows observers the preview without machine controls', () => {
    const executeView = render(
      <ExecuteView
        api={api()}
        availability={{
          connected: true,
          load: true,
          start: true,
          pause: true,
          resume: true,
          stop: true,
          singleBlock: true,
          mdi: true,
        }}
        readOnly
        sendCommand={vi.fn<CommandSender>().mockImplementation(accepted)}
        status={baseStatus}
      />,
    );

    expect(executeView.getByText(de.access.observerHint)).toBeInTheDocument();
    expect(executeView.queryByRole('button', { name: de.execute.start })).not.toBeInTheDocument();
    expect(executeView.queryByLabelText(de.execute.dryRun)).not.toBeInTheDocument();
  });

  it('shows paused remaining runtime as an estimate', () => {
    render(
      <ExecuteView
        api={api()}
        availability={{
          connected: true,
          load: true,
          start: true,
          pause: false,
          resume: false,
          stop: true,
          singleBlock: true,
          mdi: true,
        }}
        sendCommand={vi.fn<CommandSender>().mockImplementation(accepted)}
        status={{
          ...baseStatus,
          program: {
            ...baseStatus.program,
            remaining_seconds: 120,
            remaining_paused: true,
          },
        }}
      />,
    );

    expect(screen.getByText(`~2 min · ${de.execute.remainingPaused}`)).toBeInTheDocument();
  });

  it('creates a working copy and marks the service-reported validation line', async () => {
    const programApi = {
      list: vi
        .fn()
        .mockResolvedValue([
          { name: 'part.ngc', size_bytes: 10, modified_at: '2026-07-11T00:00:00Z' },
        ]),
      upload: vi.fn().mockResolvedValue({
        name: 'part-arbeitskopie.ngc',
        size_bytes: 10,
        modified_at: '2026-07-11T00:00:00Z',
      }),
      read: vi.fn().mockResolvedValue('G21\nG999\nM2'),
      remove: vi.fn().mockResolvedValue(undefined),
      preview: vi.fn().mockRejectedValue(
        new ProgramApiError({
          message: 'Unbekannter G-Code.',
          reason: 'program_invalid',
          line: 2,
          status: 422,
        }),
      ),
    };
    render(
      <ProgramView
        api={programApi}
        availability={{
          connected: true,
          load: true,
          start: true,
          pause: false,
          resume: false,
          stop: true,
          singleBlock: true,
          mdi: true,
        }}
        sendCommand={vi.fn<CommandSender>().mockImplementation(accepted)}
        status={{
          ...baseStatus,
          program: { ...baseStatus.program, state: 'loaded', name: 'part.ngc' },
        }}
      />,
    );

    await screen.findByText('G999');
    fireEvent.click(screen.getByRole('button', { name: de.program.edit }));
    await waitFor(() =>
      expect(programApi.upload).toHaveBeenCalledWith('part-arbeitskopie.ngc', 'G21\nG999\nM2'),
    );
    expect(screen.getByText(de.program.workingCopy)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: de.program.check }));
    expect(await screen.findByText(/Zeile 2/)).toBeInTheDocument();
  });
});

function accepted() {
  return Promise.resolve({
    v: 1 as const,
    type: 'command.response' as const,
    id: 'm11',
    status: 'accepted' as const,
  });
}

function api() {
  return {
    list: async () => [],
    upload: async () => ({ name: 'part.ngc', size_bytes: 1, modified_at: '2026-07-11T00:00:00Z' }),
    read: async () => '',
    remove: async () => undefined,
    preview: async () => ({
      v: 1 as const,
      program: 'part.ngc',
      units: 'mm' as const,
      generated_at: '2026-07-11T00:00:00Z',
      max_deviation_mm: 0.05,
      bounds: {
        min: [0, 0, 0] as [number, number, number],
        max: [1, 1, 1] as [number, number, number],
      },
      stats: { length_feed_mm: 0, length_rapid_mm: 0, path_count: 0 },
      tools: [],
      paths: [],
    }),
  };
}
