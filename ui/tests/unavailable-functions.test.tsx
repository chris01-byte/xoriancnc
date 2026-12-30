import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { parseServerDocument, type StatusFields } from '../src/api/protocol';
import type { CommandSender } from '../src/features/setup/use-continuous-jog';
import { commandReasonText, de } from '../src/i18n/de';
import {
  isFunctionUnavailable,
  type SetupActionAvailability,
} from '../src/state/action-availability';
import { ExecuteView } from '../src/views/execute-view';
import { SetupView } from '../src/views/setup-view';
import { ToolsView } from '../src/views/tools-view';
import { useToolTable } from '../src/state/use-tool-table';
import {
  acceptedResponse,
  everythingAllowed,
  fakeProgramApi,
  fullStatus,
  programCheck,
  withProgram,
} from './fixtures';

vi.mock('../src/viz/preview-canvas', () => ({
  PreviewCanvas: () => <div data-testid="preview-canvas" />,
}));

afterEach(() => cleanup());

const loaded = withProgram();
const locked: StatusFields = { ...loaded, unavailable_functions: ['dry_run', 'probe'] };

describe('functions the service declares unavailable', () => {
  it('says why there is no dry run, and never sends anything but a normal start', async () => {
    const sendCommand = vi.fn<CommandSender>().mockImplementation((action) =>
      Promise.resolve({
        ...acceptedResponse('command'),
        data: action === 'program.check' ? { ...programCheck } : undefined,
      }),
    );
    render(
      <ExecuteView
        api={fakeProgramApi()}
        availability={everythingAllowed}
        onChooseProgram={vi.fn()}
        sendCommand={sendCommand}
        status={locked}
      />,
    );
    fireEvent.click(screen.getByRole('button', { name: new RegExp(de.execute.dryRun) }));
    expect(screen.getByRole('dialog')).toHaveTextContent(de.execute.dryRunUnavailable);
    fireEvent.click(screen.getByRole('button', { name: de.dialog.close }));
    expect(sendCommand).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole('button', { name: de.execute.start }));
    await screen.findByText(de.start.nothingFound);
    const confirm = screen.getByRole('button', { name: de.start.confirm });
    await waitFor(() => expect(confirm).toBeEnabled());
    fireEvent.click(confirm);

    await waitFor(() =>
      expect(sendCommand).toHaveBeenLastCalledWith(
        'program.start',
        expect.objectContaining({ mode: 'normal' }),
      ),
    );
  });

  const setup = (status: StatusFields) => (
    <SetupView
      availability={setupAvailability}
      choice={{ speed: 10, step: 0.1, setSpeed: vi.fn(), setStep: vi.fn() }}
      sendCommand={vi.fn<CommandSender>().mockImplementation(accepted)}
      status={status}
    />
  );
  const probing = () => screen.getByRole('button', { name: new RegExp(`^${de.setup.probing}`) });

  it('says why there is no probing instead of offering a cycle', () => {
    render(setup(locked));
    expect(probing()).toHaveTextContent(de.locked.short);
    fireEvent.click(probing());
    expect(screen.getByRole('dialog')).toHaveTextContent(de.probe.unavailable);
    for (const name of [de.probe.edge, de.probe.corner, de.probe.bore]) {
      expect(screen.queryByRole('button', { name })).not.toBeInTheDocument();
    }
  });

  it('offers every probing cycle once the service no longer locks it', () => {
    render(setup(loaded));
    expect(probing()).not.toHaveTextContent(de.locked.short);
    for (const name of [de.probe.edge, de.probe.corner, de.probe.bore]) {
      fireEvent.click(probing());
      fireEvent.click(screen.getByRole('button', { name }));
      expect(screen.getByRole('dialog', { name })).toBeInTheDocument();
      fireEvent.click(screen.getByRole('button', { name: de.dialog.close }));
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    }
  });

  function Tools({ status }: { status: StatusFields }) {
    const table = useToolTable(toolTable, { checksum: null, isOnline: true });
    return <ToolsView messages={[]} sendCommand={toolTable} status={status} toolTable={table} />;
  }
  const measure = () =>
    screen.getByRole('button', { name: new RegExp(`^${de.tools.measureLength}`) });

  it('says why there is no guided length measurement but keeps the tool table usable', async () => {
    render(<Tools status={locked} />);
    await screen.findByText('Schaftfräser 6 mm');
    expect(measure()).toHaveTextContent(de.locked.short);
    fireEvent.click(measure());
    expect(screen.getByRole('dialog')).toHaveTextContent(de.tools.measureLengthUnavailable);
    fireEvent.click(screen.getByRole('button', { name: de.dialog.close }));
    expect(screen.getByRole('button', { name: de.tools.create })).toBeEnabled();
  });

  it('offers it again once the service no longer lists a lock', async () => {
    render(<Tools status={loaded} />);
    await screen.findByText('Schaftfräser 6 mm');
    expect(measure()).not.toHaveTextContent(de.locked.short);
    fireEvent.click(measure());
    expect(screen.getByRole('dialog', { name: de.probe.toolLength })).toBeInTheDocument();
  });

  it('reads the list from the contract and names the rejection reason', () => {
    const parsed = parseServerDocument(fullStatus(locked));
    expect(parsed).toMatchObject({ data: { unavailable_functions: ['dry_run', 'probe'] } });

    // SAFETY: Lässt sich die Liste nicht lesen, bietet die Oberfläche nichts davon an.
    const { unavailable_functions, ...unknown } = locked;
    expect(unavailable_functions.every((name) => name === 'dry_run' || name === 'probe')).toBe(
      true,
    );
    expect(isFunctionUnavailable(unknown, 'probe')).toBe(true);
    expect(isFunctionUnavailable(loaded, 'probe')).toBe(false);
    expect(commandReasonText('not_available')).toBe(de.commandReasons.not_available);
  });
});

const setupAvailability: SetupActionAvailability = {
  connected: true,
  enable: true,
  disable: true,
  home: true,
  leaveLimit: false,
  jog: true,
  step: true,
  jogStop: true,
  wcs: true,
  measure: true,
  override: true,
};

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
      checksum: 'c1',
      deviations: [],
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
