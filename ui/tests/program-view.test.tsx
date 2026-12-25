import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { ProgramApiError } from '../src/api/program-api';
import type { StatusData } from '../src/api/protocol';
import type { CommandSender } from '../src/features/setup/use-continuous-jog';
import { de, interpolate } from '../src/i18n/de';
import { ProgramView } from '../src/views/program-view';
import { acceptedResponse, everythingAllowed, fakeProgramApi, withProgram } from './fixtures';

let api: ReturnType<typeof fakeProgramApi>;
/** Was auf der Maschine gespeichert ist. */
let stored: Map<string, string>;

beforeEach(() => {
  api = fakeProgramApi();
  stored = new Map([
    ['part.ngc', 'G21\nG999\nM2'],
    ['other.ngc', 'G0 X99\nM2'],
  ]);
  const descriptor = (name: string) => ({
    name,
    size_bytes: 1,
    modified_at: '2026-07-11T00:00:00Z',
  });
  api.list.mockImplementation(() => Promise.resolve([...stored.keys()].map(descriptor)));
  api.read.mockImplementation((name) => {
    const text = stored.get(name);
    return text === undefined
      ? Promise.reject(new ProgramApiError({ message: 'Fehlt.', reason: 'not_found', status: 404 }))
      : Promise.resolve(text);
  });
  api.upload.mockImplementation((name, text) => {
    stored.set(name, text);
    return Promise.resolve(descriptor(name));
  });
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

async function edit(text: string) {
  fireEvent.click(await screen.findByRole('button', { name: de.program.edit }));
  fireEvent.change(screen.getByRole('textbox', { name: de.program.code }), {
    target: { value: text },
  });
}

const press = (name: string) => fireEvent.click(screen.getByRole('button', { name }));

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

  it('SAFETY: liest neu, sobald etwas anderes geladen ist', async () => {
    // Hervorgehoben war „G1 X90 (Tiefe 5)“, gefahren wurde Tiefe 25.
    const rendered = render(view(withProgram({ state: 'loaded', checksum: 'a' })));
    await screen.findByText('G999');
    stored.set('part.ngc', 'G21\nG1 Z-25\nM2');

    rendered.rerender(view(withProgram({ state: 'active', line: 2, checksum: 'b' })));

    await waitFor(() => expect(activeLine()).toBe('G1 Z-25'));
  });

  it('zeigt nach einem Upload unter demselben Namen den neuen Text', async () => {
    render(view(withProgram()));
    await screen.findByText('G999');

    const file = new File(['G0 X42\nM2'], 'part.ngc', { type: 'text/plain' });
    fireEvent.change(screen.getByLabelText(de.program.upload), {
      target: { files: { item: () => file } },
    });

    expect(await screen.findByText('X42')).toBeInTheDocument();
  });

  it('zeigt keinen alten Text, wenn sich der neue nicht lesen lässt', async () => {
    const rendered = render(view(withProgram({ checksum: 'a' })));
    await screen.findByText('G999');
    stored.clear();

    rendered.rerender(view(withProgram({ checksum: 'b' })));

    expect(await screen.findByRole('alert')).toBeInTheDocument();
    expect(screen.queryByText('G999')).not.toBeInTheDocument();
  });

  it('überschreibt keine fremde Änderung ohne Rückfrage', async () => {
    render(view(withProgram()));
    await edit('G21\nM2');
    stored.set('part.ngc', 'G21\n(vom zweiten Gerät)\nM2');

    press(de.program.save);
    expect(
      await screen.findByText(interpolate(de.program.changedMeanwhile, { name: 'part.ngc' })),
    ).toBeInTheDocument();
    expect(api.upload).not.toHaveBeenCalled();
    press(de.setup.cancel);
    expect(screen.getByRole('textbox', { name: de.program.code })).toHaveValue('G21\nM2');

    press(de.program.save);
    const overwrite = await screen.findByRole('button', { name: de.program.overwriteConfirm });
    await waitFor(() => expect(overwrite).toBeEnabled());
    fireEvent.click(overwrite);
    await waitFor(() => expect(stored.get('part.ngc')).toBe('G21\nM2'));
  });

  it('ersetzt unter einem anderen Namen nichts ohne Rückfrage', async () => {
    render(view(withProgram()));
    await edit('G21\nM2');
    const name = screen.getByRole('textbox', { name: de.program.saveName });

    fireEvent.change(name, { target: { value: 'other.ngc' } });
    press(de.program.saveAs);
    expect(
      await screen.findByText(interpolate(de.program.nameTaken, { name: 'other.ngc' })),
    ).toBeInTheDocument();
    expect(api.upload).not.toHaveBeenCalled();
    press(de.setup.cancel);

    fireEvent.change(name, { target: { value: 'new.ngc' } });
    press(de.program.saveAs);
    await waitFor(() => expect(stored.get('new.ngc')).toBe('G21\nM2'));
  });

  it('speichert einen Entwurf nie in ein anderes Programm', async () => {
    // Ein Tippen in die Liste genügte, und der Entwurf stand danach in other.ngc.
    const rendered = render(view(withProgram()));
    await edit('G21\nM2');

    expect(screen.getByRole('button', { name: 'other.ngc' })).toBeDisabled();
    expect(screen.getByRole('button', { name: de.program.load })).toBeDisabled();
    expect(screen.getByText(de.program.finishEditing)).toBeInTheDocument();
    // Auch nicht, wenn inzwischen ein anderes Gerät eines lädt.
    rendered.rerender(view(withProgram({ name: 'other.ngc', checksum: 'b' })));
    expect(screen.getByRole('button', { name: 'part.ngc' })).toHaveAttribute(
      'aria-pressed',
      'true',
    );
    press(de.program.save);

    await waitFor(() => expect(stored.get('part.ngc')).toBe('G21\nM2'));
    expect(stored.get('other.ngc')).toBe('G0 X99\nM2');
    expect(screen.getByRole('button', { name: 'other.ngc' })).toBeEnabled();
  });

  it('zeigt von einem gelöschten Original die geladene Fassung', async () => {
    render(view(withProgram({ state: 'active', line: 2, source: 'deleted' })));

    expect(await screen.findByText(de.program.showsLoaded)).toBeInTheDocument();
    expect(activeLine()).toBe('G0 X7');
    expect(api.read).not.toHaveBeenCalled();
  });
});

describe('MDI', () => {
  const panel = () => screen.getByRole('region', { name: de.program.mdi });

  it('zeigt, was für die nächste Zeile gilt, und warnt vor Zoll und relativen Wegen', () => {
    const { rerender } = render(view(withProgram({}, { active_gcodes: ['G0', 'G21', 'G90'] })));
    expect(panel()).toHaveTextContent('G0 G21 G90');
    expect(panel()).not.toHaveTextContent(de.program.inches);
    expect(panel()).not.toHaveTextContent(de.program.relative);

    rerender(view(withProgram({}, { active_gcodes: ['G0', 'G20', 'G91'] })));
    expect(panel()).toHaveTextContent(de.program.inches);
    expect(panel()).toHaveTextContent(de.program.relative);

    const { active_gcodes, ...unreadable } = withProgram();
    expect(active_gcodes).toBeDefined();
    rerender(view(unreadable));
    expect(panel()).toHaveTextContent(`${de.program.modes}: ${de.common.unknown}`);
  });
});
