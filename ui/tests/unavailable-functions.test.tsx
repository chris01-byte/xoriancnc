import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { parseServerDocument, type StatusFields } from '../src/api/protocol';
import type { CommandSender } from '../src/features/setup/use-continuous-jog';
import { commandReasonText, de } from '../src/i18n/de';
import { isFunctionUnavailable } from '../src/state/action-availability';
import { ExecuteView } from '../src/views/execute-view';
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
const locked: StatusFields = { ...loaded, unavailable_functions: ['dry_run'] };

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

  it('reads the list from the contract and names the rejection reason', () => {
    const parsed = parseServerDocument(fullStatus(locked));
    expect(parsed).toMatchObject({ data: { unavailable_functions: ['dry_run'] } });

    // SAFETY: Lässt sich die Liste nicht lesen, bietet die Oberfläche nichts davon an.
    const { unavailable_functions, ...unknown } = locked;
    expect(unavailable_functions).toEqual(['dry_run']);
    expect(isFunctionUnavailable(unknown, 'dry_run')).toBe(true);
    expect(isFunctionUnavailable(loaded, 'dry_run')).toBe(false);
    expect(commandReasonText('not_available')).toBe(de.commandReasons.not_available);
  });
});
