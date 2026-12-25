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
        sendCommand={sendCommand}
        status={locked}
      />,
    );
    expect(screen.getByText(de.execute.dryRunUnavailable)).toBeInTheDocument();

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
    render(<ToolsView isOnline messages={[]} sendCommand={sendCommand} status={locked} />);

    await screen.findByText('Schaftfräser 6 mm');
    expect(screen.getByRole('button', { name: de.tools.measureLength })).toBeDisabled();
    expect(screen.getByText(de.tools.measureLengthUnavailable)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: de.tools.create })).toBeEnabled();
  });

  it('offers everything again once the service no longer lists a lock', async () => {
    render(<ToolsView isOnline messages={[]} sendCommand={toolTable} status={loaded} />);

    await screen.findByText('Schaftfräser 6 mm');
    expect(screen.getByRole('button', { name: de.tools.measureLength })).toBeEnabled();
    expect(screen.queryByText(de.tools.measureLengthUnavailable)).not.toBeInTheDocument();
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
  jog: true,
  step: true,
  jogStop: true,
  wcs: true,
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
