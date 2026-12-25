import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { useState } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { ProgramApiError } from '../src/api/program-api';
import type { StatusData } from '../src/api/protocol';
import { mostEditableLines } from '../src/features/program/editable';
import { useMdi } from '../src/features/program/use-mdi';
import type { CommandSender } from '../src/features/setup/use-continuous-jog';
import { de, interpolate } from '../src/i18n/de';
import type { ProgramActionAvailability } from '../src/state/action-availability';
import { ProgramView, type ProgramDraft } from '../src/views/program-view';
import {
  acceptedResponse,
  everythingAllowed,
  fakeProgramApi,
  rejectedResponse,
  withProgram,
} from './fixtures';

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
      : // Nicht sofort, wie im Netz. Sonst fällt nicht auf, wenn ein Test zu früh drückt.
        new Promise((done) => setTimeout(() => done(text), 5));
  });
  api.upload.mockImplementation((name, text) => {
    stored.set(name, text);
    return Promise.resolve(descriptor(name));
  });
});
afterEach(cleanup);

let sendCommand: ReturnType<typeof vi.fn<CommandSender>>;
beforeEach(() => {
  sendCommand = vi.fn<CommandSender>().mockResolvedValue(acceptedResponse('command'));
});

/** Die Ansicht mit ihrem Entwurf, den die App verwahrt. Mit `isShown` lässt sie sich verlassen. */
function View({
  allowed = {},
  isShown = true,
  status,
}: {
  allowed?: Partial<ProgramActionAvailability>;
  isShown?: boolean;
  status: StatusData;
}) {
  const [draft, setDraft] = useState<ProgramDraft | null>(null);
  const mdi = useMdi(sendCommand);
  if (!isShown) return null;
  return (
    <ProgramView
      api={api}
      availability={{ ...everythingAllowed, ...allowed }}
      draft={draft}
      mdi={mdi}
      onDraft={setDraft}
      sendCommand={sendCommand}
      status={status}
    />
  );
}
const view = (status: StatusData) => <View status={status} />;

/** Bearbeiten lässt sich ein Programm erst, wenn sein Text da ist. */
async function startEditing() {
  const key = await screen.findByRole('button', { name: de.program.edit });
  await waitFor(() => expect(key).toBeEnabled());
  fireEvent.click(key);
}

async function edit(text: string) {
  await startEditing();
  fireEvent.change(screen.getByRole('textbox', { name: de.program.code }), {
    target: { value: text },
  });
}

const press = (name: string) => fireEvent.click(screen.getByRole('button', { name }));

/** Text der hervorgehobenen Zeile. */
function activeLine(): string | null {
  return document.querySelector('[aria-current] code')?.textContent ?? null;
}

describe('ProgramView', () => {
  it('bearbeitet auch das geladene Programm im Original', async () => {
    // LinuxCNC hat die Laufkopie offen. Früher musste dafür eine Arbeitskopie her.
    render(view(withProgram()));
    await startEditing();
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
    await startEditing();
    fireEvent.click(screen.getByRole('button', { name: de.program.check }));

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Fehler in Zeile 2: Unbekannter G-Code.',
    );
    expect(api.checkDraft).toHaveBeenCalledWith('part.ngc', 'G21\nG999\nM2');
    fireEvent.click(screen.getByRole('button', { name: de.program.check }));
    expect(await screen.findByText(de.program.checkValid)).toBeInTheDocument();

    // Geändert ist nichts, also fragt es auch nicht.
    fireEvent.click(screen.getByRole('button', { name: de.program.discard }));
    expect(screen.getByRole('button', { name: de.program.edit })).toBeInTheDocument();
    expect(api.upload).not.toHaveBeenCalled();
  });

  it('SAFETY: nennt nur den Text geprüft, der auch geprüft wurde', async () => {
    // „Keine Interpreterfehler gefunden“ stand noch da, als die Zeile längst geändert war.
    render(view(withProgram()));
    await edit('G21\nM2');
    press(de.program.check);
    expect(await screen.findByText(de.program.checkValid)).toBeInTheDocument();
    const code = screen.getByRole('textbox', { name: de.program.code });
    fireEvent.change(code, { target: { value: 'G21\nG999\nM2' } });
    expect(screen.queryByText(de.program.checkValid)).not.toBeInTheDocument();

    // Auch wenn die Antwort erst kommt, während schon wieder jemand tippt.
    let answer: () => void = () => undefined;
    api.checkDraft.mockReturnValueOnce(new Promise<void>((done) => (answer = done)));
    press(de.program.check);
    fireEvent.change(code, { target: { value: 'G21\nG998\nM2' } });
    await act(async () => answer());
    expect(screen.queryByText(de.program.checkValid)).not.toBeInTheDocument();
  });

  it('verliert nichts, was jemand während des Speicherns tippt', async () => {
    let answer: () => void = () => undefined;
    api.upload.mockImplementationOnce((name, text) => {
      stored.set(name, text);
      const saved = { name, size_bytes: 1, modified_at: '2026-07-11T00:00:00Z' };
      return new Promise((done) => (answer = () => done(saved)));
    });
    render(view(withProgram()));
    await edit('G21\nM2');
    press(de.program.save);
    await waitFor(() => expect(api.upload).toHaveBeenCalledOnce());
    const code = () => screen.getByRole('textbox', { name: de.program.code });
    fireEvent.change(code(), { target: { value: 'G21\nG0 X1\nM2' } });
    await act(async () => answer());
    expect(code()).toHaveValue('G21\nG0 X1\nM2');

    // Weiter gespeichert wird von dem aus, was jetzt in der Datei steht: keine fremde Änderung.
    press(de.program.save);
    await waitFor(() => expect(stored.get('part.ngc')).toBe('G21\nG0 X1\nM2'));
    expect(screen.queryByText(de.program.overwriteTitle)).not.toBeInTheDocument();
    expect(await screen.findByRole('button', { name: de.program.edit })).toBeInTheDocument();
  });

  /** Der nächste Upload ist gleich gespeichert, die Antwort darauf kommt aber erst auf Zuruf. */
  function slowUpload() {
    let answer: () => void = () => undefined;
    api.upload.mockImplementationOnce((name, text) => {
      stored.set(name, text);
      const saved = { name, size_bytes: 1, modified_at: '2026-07-11T00:00:00Z' };
      return new Promise((done) => (answer = () => done(saved)));
    });
    return () => act(async () => answer());
  }
  const isChosen = (name: string) =>
    screen.getByRole('button', { name }).getAttribute('aria-pressed') === 'true';

  it('SAFETY: tauscht nach einem späten Speichern kein Programm unter der Hand aus', async () => {
    // Aus dem Entwurf von other.ngc wurde einer von part.ngc, und „Speichern“ überschrieb es damit.
    const answer = slowUpload();
    render(view(withProgram()));
    await edit('G21\nM2');
    press(de.program.save);
    await waitFor(() => expect(api.upload).toHaveBeenCalledOnce());
    press(de.program.discard);
    press(de.program.discardConfirm);
    press('other.ngc');
    await edit('G0 X1\nM2');
    await answer();
    expect(isChosen('other.ngc')).toBe(true);
    expect(screen.getByRole('textbox', { name: de.program.code })).toHaveValue('G0 X1\nM2');
    press(de.program.save);
    await waitFor(() => expect(stored.get('other.ngc')).toBe('G0 X1\nM2'));
    expect(stored.get('part.ngc')).toBe('G21\nM2');
  });

  it.each([
    ['weitertippt', 'G21\nM2 (neu)'],
    ['nichts mehr tippt', null],
  ])(
    'SAFETY: ein spätes Speichern verwirft nichts, wenn jemand die Ansicht wechselt und danach %s',
    async (_what, typed) => {
      const answer = slowUpload();
      const status = withProgram();
      const rendered = render(view(status));
      await edit('G21\nM2');
      press(de.program.save);
      await waitFor(() => expect(api.upload).toHaveBeenCalledOnce());
      rendered.rerender(<View isShown={false} status={status} />);
      rendered.rerender(view(status));
      const editor = () => screen.queryByRole('textbox', { name: de.program.code });
      if (typed !== null) fireEvent.change(editor()!, { target: { value: typed } });
      await answer();
      if (typed === null) expect(editor()).not.toBeInTheDocument();
      else expect(editor()).toHaveValue(typed);
    },
  );

  it('zeigt nach einem späten Speichern, was jetzt in der Datei steht', async () => {
    const answer = slowUpload();
    render(view(withProgram()));
    await edit('G0 X77\nM2');
    press(de.program.save);
    await waitFor(() => expect(api.upload).toHaveBeenCalledOnce());
    press(de.program.discard);
    press(de.program.discardConfirm);
    await answer();
    expect(await screen.findByText('X77')).toBeInTheDocument();
  });

  it('fragt nicht mehr nach, wenn der Entwurf inzwischen verworfen ist', async () => {
    let read: (text: string) => void = () => undefined;
    render(view(withProgram()));
    await edit('G21\nM2');
    api.read.mockImplementationOnce(() => new Promise((done) => (read = done)));
    press(de.program.save);
    press(de.program.discard);
    press(de.program.discardConfirm);
    await act(async () => read('(vom zweiten Gerät)'));
    expect(screen.queryByText(de.program.overwriteTitle)).not.toBeInTheDocument();
  });

  it('SAFETY: wählt eine hochgeladene Datei nur, wenn niemand inzwischen eine andere gewählt hat', async () => {
    const upload = () =>
      fireEvent.change(screen.getByLabelText(de.program.upload), {
        target: { files: { item: () => new File(['G0 X42'], 'neu.ngc') } },
      });
    const late = slowUpload();
    render(view(withProgram()));
    await screen.findByText('G999');
    upload();
    await waitFor(() => expect(api.upload).toHaveBeenCalledOnce());
    press('other.ngc');
    await late();
    expect(await screen.findByRole('button', { name: 'neu.ngc' })).toBeInTheDocument();
    expect(isChosen('other.ngc')).toBe(true);
    press(de.program.load);
    expect(sendCommand).toHaveBeenCalledExactlyOnceWith('program.load', { name: 'other.ngc' });

    upload();
    await waitFor(() => expect(isChosen('neu.ngc')).toBe(true));
  });

  it('SAFETY: wählt sie auch nicht, wenn inzwischen jemand ein Programm bearbeitet', async () => {
    const late = slowUpload();
    render(view(withProgram()));
    await screen.findByText('G999');
    fireEvent.change(screen.getByLabelText(de.program.upload), {
      target: { files: { item: () => new File(['G0 X42'], 'neu.ngc') } },
    });
    await waitFor(() => expect(api.upload).toHaveBeenCalledOnce());
    await startEditing();
    await late();
    await screen.findByRole('button', { name: 'neu.ngc' });
    press(de.program.discard);
    expect(isChosen('part.ngc')).toBe(true);
  });

  it('verwirft Änderungen erst nach einer Rückfrage', async () => {
    render(view(withProgram()));
    await edit('G21\nM2');
    press(de.program.discard);
    expect(screen.getByRole('dialog', { name: de.program.discardTitle })).toHaveTextContent(
      'part.ngc',
    );
    press(de.common.cancel);
    expect(screen.getByRole('textbox', { name: de.program.code })).toHaveValue('G21\nM2');
    press(de.program.discard);
    press(de.program.discardConfirm);
    expect(screen.queryByRole('textbox', { name: de.program.code })).not.toBeInTheDocument();
    expect(api.upload).not.toHaveBeenCalled();
  });

  it('lässt ein zu großes Programm nicht bearbeiten und sagt, warum', async () => {
    stored.set('part.ngc', 'G1 X1\n'.repeat(mostEditableLines + 1));
    render(view(withProgram()));
    await startEditing();
    expect(screen.queryByRole('textbox', { name: de.program.code })).not.toBeInTheDocument();
    expect(screen.getByRole('dialog')).toHaveTextContent('20000 Zeilen');
    press(de.dialog.close);
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it('lädt das gewählte Programm in die Maschine und löscht es erst nach einer Rückfrage', async () => {
    render(view(withProgram()));
    fireEvent.click(await screen.findByRole('button', { name: 'other.ngc' }));
    press(de.program.load);
    expect(sendCommand).toHaveBeenLastCalledWith('program.load', { name: 'other.ngc' });
    press(de.program.delete);
    expect(api.remove).not.toHaveBeenCalled();
    expect(screen.getByRole('dialog')).toHaveTextContent('other.ngc');
    press(de.program.deleteConfirm);
    await waitFor(() => expect(api.remove).toHaveBeenCalledExactlyOnceWith('other.ngc'));
  });

  it('hebt die laufende Zeile nur hervor, wo sie auch steht', async () => {
    const rendered = render(view(withProgram({ state: 'active', line: 2 })));
    await screen.findByText('G999');
    expect(activeLine()).toBe('G999');

    rendered.rerender(view(withProgram({ state: 'active', line: 2, source: 'changed' })));
    expect(activeLine()).toBeNull();
  });

  it('SAFETY: hebt in einem Programm, das nicht läuft, keine Zeile hervor', async () => {
    render(view(withProgram({ line: 2 })));
    await waitFor(() => expect(activeLine()).toBe('G999'));
    press('other.ngc');
    await waitFor(() => expect(document.querySelector('.blocks')).toHaveTextContent('X99'));
    expect(activeLine()).toBeNull();
  });

  it('lädt nichts, solange es nicht erlaubt ist', async () => {
    const rendered = render(view(withProgram()));
    const load = await screen.findByRole('button', { name: de.program.load });
    await waitFor(() => expect(load).toBeEnabled());
    rendered.rerender(<View allowed={{ load: false }} status={withProgram()} />);
    expect(load).toBeDisabled();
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
    press(de.common.cancel);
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
    const saveAs = (name: string) => {
      press(de.program.saveAs);
      const dialog = within(screen.getByRole('dialog', { name: de.program.saveAs }));
      const field = dialog.getByRole('textbox', { name: de.program.saveName });
      // Vorgeschlagen ist der alte Name.
      expect(field).toHaveValue('part.ngc');
      fireEvent.change(field, { target: { value: name } });
      fireEvent.click(dialog.getByRole('button', { name: de.program.save }));
    };

    saveAs('other.ngc');
    expect(
      await screen.findByText(interpolate(de.program.nameTaken, { name: 'other.ngc' })),
    ).toBeInTheDocument();
    expect(api.upload).not.toHaveBeenCalled();
    press(de.common.cancel);

    saveAs('new.ngc');
    await waitFor(() => expect(stored.get('new.ngc')).toBe('G21\nM2'));
  });

  it('speichert einen Entwurf nie in ein anderes Programm', async () => {
    // Ein Tippen in die Liste genügte, und der Entwurf stand danach in other.ngc.
    const rendered = render(view(withProgram()));
    await edit('G21\nM2');

    expect(screen.getByRole('button', { name: 'other.ngc' })).toBeDisabled();
    expect(screen.getByRole('button', { name: new RegExp(de.program.load) })).toBeDisabled();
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

  it('SAFETY: warnt vor Zoll und relativen Wegen', () => {
    const { rerender } = render(view(withProgram({}, { active_gcodes: ['G0', 'G21', 'G90'] })));
    expect(panel()).not.toHaveTextContent(de.program.inches);
    expect(panel()).not.toHaveTextContent(de.program.relative);

    rerender(view(withProgram({}, { active_gcodes: ['G0', 'G20', 'G91'] })));
    expect(panel()).toHaveTextContent('G20: Alle Maße zählen in Zoll');
    expect(panel()).toHaveTextContent('G91: Alle Wege zählen ab der jetzigen Position');
  });

  it('führt keine Zeile aus, solange es nicht erlaubt ist', () => {
    const rendered = render(view(withProgram()));
    fireEvent.change(screen.getByLabelText(de.program.mdiLabel), { target: { value: 'G0 X1' } });
    const execute = screen.getByRole('button', { name: de.program.mdiExecute });
    expect(execute).toBeEnabled();
    rendered.rerender(<View allowed={{ mdi: false }} status={withProgram()} />);
    expect(execute).toBeDisabled();
  });

  it('führt eine Zeile aus, und erst eine angenommene verschwindet aus dem Feld', async () => {
    sendCommand.mockResolvedValueOnce(rejectedResponse('x', 'busy'));
    render(view(withProgram()));
    const line = () => screen.getByRole('textbox', { name: de.program.mdiLabel });
    const execute = () => screen.getByRole('button', { name: de.program.mdiExecute });
    expect(execute()).toBeDisabled();
    fireEvent.change(line(), { target: { value: ' G0 X1 ' } });
    fireEvent.click(execute());
    expect(sendCommand).toHaveBeenLastCalledWith('mdi.execute', { line: 'G0 X1' });
    await waitFor(() => expect(sendCommand).toHaveBeenCalledTimes(1));
    expect(line()).toHaveValue(' G0 X1 ');
    fireEvent.click(execute());
    await waitFor(() => expect(line()).toHaveValue(''));
  });
});
