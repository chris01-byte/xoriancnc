import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import type { ProgramApi } from '../src/api/program-api';
import { parseServerDocument, type StatusData } from '../src/api/protocol';
import type { CommandSender } from '../src/features/setup/use-continuous-jog';
import { commandReasonText, de } from '../src/i18n/de';
import type {
  ProgramActionAvailability,
  SetupActionAvailability,
} from '../src/state/action-availability';
import { ExecuteView } from '../src/views/execute-view';
import { SetupView } from '../src/views/setup-view';
import { ToolsView } from '../src/views/tools-view';
import { baseStatus, fullStatus } from './fixtures';

vi.mock('../src/viz/preview-canvas', () => ({
  PreviewCanvas: () => <div data-testid="preview-canvas" />,
}));

afterEach(() => cleanup());

const loaded: StatusData = {
  ...baseStatus,
  program: { ...baseStatus.program, state: 'loaded', name: 'part.ngc', total_lines: 10 },
};
const locked: StatusData = { ...loaded, unavailable_functions: ['dry_run', 'probe'] };

describe('functions the service declares unavailable', () => {
  it('greys out the dry run, says why, and starts normally', async () => {
    const sendCommand = vi.fn<CommandSender>().mockImplementation(accepted);
    const api = programApi();
    render(executeView(api, sendCommand, locked));

    const dryRun = screen.getByLabelText(de.execute.dryRun);
    expect(dryRun).toBeDisabled();
    expect(dryRun).toHaveAccessibleDescription(de.execute.dryRunUnavailable);
    fireEvent.click(screen.getByRole('button', { name: de.execute.start }));
    expect(screen.getByText(de.execute.startConfirmationText)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: de.execute.startConfirm }));

    await waitFor(() =>
      expect(sendCommand).toHaveBeenCalledWith('program.start', { dry_run: false }),
    );
  });

  it('drops an earlier dry-run selection as soon as the service locks it', async () => {
    const sendCommand = vi.fn<CommandSender>().mockImplementation(accepted);
    const api = programApi();
    const rendered = render(executeView(api, sendCommand, loaded));
    fireEvent.click(screen.getByLabelText(de.execute.dryRun));
    expect(screen.getByLabelText(de.execute.dryRun)).toBeChecked();

    rendered.rerender(executeView(api, sendCommand, locked));

    expect(screen.getByLabelText(de.execute.dryRun)).not.toBeChecked();
    fireEvent.click(screen.getByRole('button', { name: de.execute.start }));
    fireEvent.click(screen.getByRole('button', { name: de.execute.startConfirm }));
    await waitFor(() =>
      expect(sendCommand).toHaveBeenCalledWith('program.start', { dry_run: false }),
    );
    expect(api.preview).toHaveBeenLastCalledWith(
      'part.ngc',
      expect.objectContaining({ dryRun: false }),
    );
  });

  it('never turns a confirmed dry run into a real start', async () => {
    const sendCommand = vi.fn<CommandSender>().mockImplementation(accepted);
    const api = programApi();
    const rendered = render(executeView(api, sendCommand, loaded));
    fireEvent.click(screen.getByLabelText(de.execute.dryRun));
    fireEvent.click(screen.getByRole('button', { name: de.execute.start }));
    expect(screen.getByText(de.execute.dryRunConfirmationText)).toBeInTheDocument();

    // Die Sperre trifft ein, während der Dialog offen ist.
    rendered.rerender(executeView(api, sendCommand, locked));

    expect(screen.getByText(de.execute.dryRunConfirmationText)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: de.execute.startConfirm }));
    await waitFor(() => expect(sendCommand).toHaveBeenCalled());
    expect(sendCommand.mock.calls).toEqual([['program.start', { dry_run: true }]]);
  });

  it('greys out every probing cycle in the setup view and says why', () => {
    render(
      <SetupView
        availability={setupAvailability}
        sendCommand={vi.fn<CommandSender>().mockImplementation(accepted)}
        status={locked}
      />,
    );

    for (const name of [de.probe.edge, de.probe.corner, de.probe.bore]) {
      expect(screen.getByRole('button', { name })).toBeDisabled();
    }
    expect(screen.getByText(de.probe.unavailable)).toBeInTheDocument();
    expect(screen.queryByText(de.setup.probeHint)).not.toBeInTheDocument();
  });

  it('greys out the guided length measurement but keeps the tool table usable', async () => {
    const sendCommand = vi.fn<CommandSender>().mockImplementation(toolTable);
    render(<ToolsView events={[]} sendCommand={sendCommand} status={locked} />);

    await screen.findByText('Schaftfräser 6 mm');
    expect(screen.getByRole('button', { name: de.tools.measureLength })).toBeDisabled();
    expect(screen.getByText(de.tools.measureLengthUnavailable)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: de.tools.create })).toBeEnabled();
  });

  it('offers everything again once the service no longer lists a lock', async () => {
    render(<ToolsView events={[]} sendCommand={toolTable} status={loaded} />);

    await screen.findByText('Schaftfräser 6 mm');
    expect(screen.getByRole('button', { name: de.tools.measureLength })).toBeEnabled();
    expect(screen.queryByText(de.tools.measureLengthUnavailable)).not.toBeInTheDocument();
  });

  it('reads the list from the contract and names the rejection reason', () => {
    const parsed = parseServerDocument(fullStatus(0, locked));
    expect(parsed).toMatchObject({ data: { unavailable_functions: ['dry_run', 'probe'] } });

    const incomplete = fullStatus(0, locked);
    delete (incomplete.data as Partial<StatusData>).unavailable_functions;
    expect(parseServerDocument(incomplete)).toBeNull();
    expect(commandReasonText('not_available')).toBe(de.commandReasons.not_available);
  });
});

const setupAvailability: SetupActionAvailability = {
  connected: true,
  enable: true,
  disable: true,
  home: true,
  jog: true,
  step: true,
  jogStop: true,
  wcs: true,
  override: true,
};

const programAvailability: ProgramActionAvailability = {
  connected: true,
  load: true,
  start: true,
  pause: false,
  resume: false,
  stop: true,
  singleBlock: true,
  mdi: true,
};

function executeView(api: ProgramApi, sendCommand: CommandSender, status: StatusData) {
  return (
    <ExecuteView
      api={api}
      availability={programAvailability}
      sendCommand={sendCommand}
      status={status}
    />
  );
}

function accepted() {
  return Promise.resolve({
    v: 1 as const,
    type: 'command.response' as const,
    id: 'unavailable',
    status: 'accepted' as const,
  });
}

function toolTable() {
  return Promise.resolve({
    v: 1 as const,
    type: 'command.response' as const,
    id: 'tool-table',
    status: 'accepted' as const,
    data: {
      revision: 1,
      tools: [
        {
          tool: 1,
          pocket: 1,
          type: 'end_mill',
          length_mm: 12.5,
          diameter_mm: 6,
          comment: 'Schaftfräser 6 mm',
        },
      ],
    },
  });
}

function programApi(): ProgramApi & { preview: ReturnType<typeof vi.fn> } {
  return {
    list: vi.fn(),
    upload: vi.fn(),
    read: vi.fn(),
    remove: vi.fn(),
    preview: vi.fn().mockRejectedValue(new Error('Keine Vorschau im Test.')),
  };
}
