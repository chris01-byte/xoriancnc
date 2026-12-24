import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { ProgramApiError } from '../src/api/program-api';
import type { StatusData } from '../src/api/protocol';
import type { CommandSender } from '../src/features/setup/use-continuous-jog';
import { de } from '../src/i18n/de';
import { ProgramView } from '../src/views/program-view';
import { acceptedResponse, everythingAllowed, fakeProgramApi, withProgram } from './fixtures';

let api: ReturnType<typeof fakeProgramApi>;

beforeEach(() => {
  api = fakeProgramApi();
});
afterEach(cleanup);

function view(status: StatusData) {
  return (
    <ProgramView
      api={api}
      availability={everythingAllowed}
      sendCommand={vi.fn<CommandSender>().mockResolvedValue(acceptedResponse('command'))}
      status={status}
    />
  );
}

/** Text der hervorgehobenen Zeile. */
function activeLine(): string | null {
  return document.querySelector('.program-source__line--active')?.textContent ?? null;
}

describe('ProgramView', () => {
  it('bearbeitet auch das geladene Programm im Original', async () => {
    // LinuxCNC hat die Laufkopie offen. Früher musste dafür eine Arbeitskopie her.
    render(view(withProgram()));
    fireEvent.click(await screen.findByRole('button', { name: de.program.edit }));
    expect(screen.getByText(de.program.editingLoaded)).toBeInTheDocument();
    expect(api.upload).not.toHaveBeenCalled();

    fireEvent.change(screen.getByRole('textbox', { name: de.program.code }), {
      target: { value: 'G21\nM2' },
    });
    fireEvent.click(screen.getByRole('button', { name: de.program.save }));

    await waitFor(() => expect(api.upload.mock.calls).toEqual([['part.ngc', 'G21\nM2']]));
  });

  it('prüft einen Entwurf, ohne ihn zu speichern, und nennt die Zeile', async () => {
    api.checkDraft.mockRejectedValueOnce(
      new ProgramApiError({
        message: 'Unbekannter G-Code.',
        reason: 'program_invalid',
        line: 2,
        status: 422,
      }),
    );
    render(view(withProgram()));
    fireEvent.click(await screen.findByRole('button', { name: de.program.edit }));
    fireEvent.click(screen.getByRole('button', { name: de.program.check }));

    expect(await screen.findByText(/^Fehler in Zeile 2: .*Unbekannter G-Code/)).toBeInTheDocument();
    expect(api.checkDraft).toHaveBeenCalledWith('part.ngc', 'G21\nG999\nM2');
    fireEvent.click(screen.getByRole('button', { name: de.program.check }));
    expect(await screen.findByText(de.program.checkValid)).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: de.program.discard }));
    expect(screen.getByRole('button', { name: de.program.edit })).toBeInTheDocument();
    expect(api.upload).not.toHaveBeenCalled();
  });

  it('hebt die laufende Zeile nur hervor, wo sie auch steht', async () => {
    const rendered = render(view(withProgram({ state: 'active', line: 2 })));
    await screen.findByText('G999');
    expect(activeLine()).toBe('G999');

    rendered.rerender(view(withProgram({ state: 'active', line: 2, source: 'changed' })));
    expect(activeLine()).toBeNull();
  });

  it('zeigt von einem gelöschten Original die geladene Fassung', async () => {
    render(view(withProgram({ state: 'active', line: 2, source: 'deleted' })));

    expect(await screen.findByText(de.program.showsLoaded)).toBeInTheDocument();
    expect(activeLine()).toBe('G0 X7');
    expect(api.read).not.toHaveBeenCalled();
  });
});
