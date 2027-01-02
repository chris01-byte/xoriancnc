import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { useState } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { ProgramApiError, type ProgramDescriptor } from '../src/api/program-api';
import type { StatusData } from '../src/api/protocol';
import type { ProgramDraft } from '../src/features/program/draft';
import { mostEditableLines } from '../src/features/program/editable';
import { useMdi } from '../src/features/program/use-mdi';
import type { CommandSender } from '../src/features/setup/use-continuous-jog';
import { de, interpolate } from '../src/i18n/de';
import type { ProgramActionAvailability } from '../src/state/action-availability';
import { ProgramView } from '../src/views/program-view';
import { fakeStorage } from './fake-storage';
import {
  acceptedResponse,
  everythingAllowed,
  fakeProgramApi,
  rejectedResponse,
  withProgram,
} from './fixtures';
import { refusedProgram, Shelf, stored, versionOf } from './stored';

const original = 'G21\nG999\nM2';

let api: ReturnType<typeof fakeProgramApi>;
/** Was auf der Maschine gespeichert ist. */
let shelf: Shelf;

beforeEach(() => {
  shelf = new Shelf(
    [
      ['part.ngc', original],
      ['other.ngc', 'G0 X99\nM2'],
    ],
    refusedProgram,
  );
  api = fakeProgramApi(shelf);
  const descriptor = (name: string) => ({
    name,
    size_bytes: 1,
    modified_at: '2026-07-11T00:00:00Z',
  });
  api.list.mockImplementation(async () => shelf.names.map(descriptor));
  api.read.mockImplementation((name) => {
    const text = shelf.text(name);
    return text === undefined
      ? Promise.reject(new ProgramApiError({ message: 'Fehlt.', reason: 'not_found', status: 404 }))
      : // Nicht sofort, wie im Netz. Sonst fällt nicht auf, wenn ein Test zu früh drückt.
        new Promise((done) => setTimeout(() => done(stored(text)), 5));
  });
});
afterEach(cleanup);

let sendCommand: ReturnType<typeof vi.fn<CommandSender>>;
let onFailure: ReturnType<typeof vi.fn<(message: string) => void>>;
beforeEach(() => {
  sendCommand = vi.fn<CommandSender>().mockResolvedValue(acceptedResponse('command'));
  onFailure = vi.fn<(message: string) => void>();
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
      onFailure={onFailure}
      sendCommand={sendCommand}
      status={status}
      storage={fakeStorage()}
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
/** Löschen geht erst, wenn die Liste da ist und zu sehen ist, was. */
async function pressDelete(): Promise<void> {
  await waitFor(() =>
    expect(screen.getByRole('button', { name: de.program.delete })).toBeEnabled(),
  );
  press(de.program.delete);
}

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
    expect(api.save).not.toHaveBeenCalled();

    fireEvent.change(screen.getByRole('textbox', { name: de.program.code }), {
      target: { value: 'G21\nM2' },
    });
    fireEvent.click(screen.getByRole('button', { name: de.program.save }));

    await waitFor(() =>
      expect(api.save.mock.calls).toEqual([['part.ngc', 'G21\nM2', versionOf(original)]]),
    );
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
    expect(await screen.findByText(new RegExp(de.program.checkValid))).toBeInTheDocument();

    // Geändert ist nichts, also fragt es auch nicht.
    fireEvent.click(screen.getByRole('button', { name: de.program.discard }));
    expect(screen.getByRole('button', { name: de.program.edit })).toBeInTheDocument();
    expect(api.save).not.toHaveBeenCalled();
  });

  it('SAFETY: nennt nur den Text geprüft, der auch geprüft wurde', async () => {
    // „Keine Interpreterfehler gefunden“ stand noch da, als die Zeile längst geändert war.
    render(view(withProgram()));
    await edit('G21\nM2');
    press(de.program.check);
    expect(await screen.findByText(new RegExp(de.program.checkValid))).toBeInTheDocument();
    const code = screen.getByRole('textbox', { name: de.program.code });
    fireEvent.change(code, { target: { value: 'G21\nG999\nM2' } });
    expect(screen.queryByText(new RegExp(de.program.checkValid))).not.toBeInTheDocument();

    // Auch wenn die Antwort erst kommt, während schon wieder jemand tippt.
    let answer: () => void = () => undefined;
    api.checkDraft.mockReturnValueOnce(new Promise((done) => (answer = () => done(null))));
    press(de.program.check);
    fireEvent.change(code, { target: { value: 'G21\nG998\nM2' } });
    await act(async () => answer());
    expect(screen.queryByText(new RegExp(de.program.checkValid))).not.toBeInTheDocument();
  });

  it('verliert nichts, was jemand während des Speicherns tippt', async () => {
    let answer: () => void = () => undefined;
    api.save.mockImplementationOnce((name, text, seen) => {
      const version = shelf.save(name, text, seen);
      return new Promise((done) => (answer = () => done(version)));
    });
    render(view(withProgram()));
    await edit('G21\nM2');
    press(de.program.save);
    await waitFor(() => expect(api.save).toHaveBeenCalledOnce());
    const code = () => screen.getByRole('textbox', { name: de.program.code });
    fireEvent.change(code(), { target: { value: 'G21\nG0 X1\nM2' } });
    await act(async () => answer());
    expect(code()).toHaveValue('G21\nG0 X1\nM2');
    // In der Datei steht jetzt der gespeicherte Text, nicht mehr der vom Anfang.
    fireEvent.change(code(), { target: { value: original } });
    press(de.program.discard);
    expect(screen.getByRole('dialog', { name: de.program.discardTitle })).toBeInTheDocument();
    press(de.common.cancel);
    fireEvent.change(code(), { target: { value: 'G21\nG0 X1\nM2' } });

    // Weiter gespeichert wird von dem aus, was jetzt in der Datei steht: keine fremde Änderung.
    press(de.program.save);
    await waitFor(() => expect(shelf.text('part.ngc')).toBe('G21\nG0 X1\nM2'));
    expect(screen.queryByText(de.program.overwriteTitle)).not.toBeInTheDocument();
    expect(await screen.findByRole('button', { name: de.program.edit })).toBeInTheDocument();
  });

  /** Der nächste Upload ist gleich gespeichert, die Antwort darauf kommt aber erst auf Zuruf. */
  function slowUpload() {
    let answer: () => void = () => undefined;
    api.save.mockImplementationOnce((name, text, seen) => {
      const version = shelf.save(name, text, seen);
      return new Promise((done) => (answer = () => done(version)));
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
    await waitFor(() => expect(api.save).toHaveBeenCalledOnce());
    press(de.program.discard);
    press(de.program.discardConfirm);
    press('other.ngc');
    await edit('G0 X1\nM2');
    await answer();
    expect(isChosen('other.ngc')).toBe(true);
    expect(screen.getByRole('textbox', { name: de.program.code })).toHaveValue('G0 X1\nM2');
    press(de.program.save);
    await waitFor(() => expect(shelf.text('other.ngc')).toBe('G0 X1\nM2'));
    expect(shelf.text('part.ngc')).toBe('G21\nM2');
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
      await waitFor(() => expect(api.save).toHaveBeenCalledOnce());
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
    await waitFor(() => expect(api.save).toHaveBeenCalledOnce());
    press(de.program.discard);
    press(de.program.discardConfirm);
    await answer();
    expect(await screen.findByText('X77')).toBeInTheDocument();
  });

  it('fragt nicht mehr nach, wenn der Entwurf inzwischen verworfen ist', async () => {
    let refuse: () => void = () => undefined;
    render(view(withProgram()));
    await edit('G21\nM2');
    api.save.mockImplementationOnce(
      () => new Promise((_, reject) => (refuse = () => reject(refusedProgram('"neu"')))),
    );
    press(de.program.save);
    press(de.program.discard);
    press(de.program.discardConfirm);
    await act(async () => refuse());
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
    await waitFor(() => expect(api.save).toHaveBeenCalledOnce());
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
    await waitFor(() => expect(api.save).toHaveBeenCalledOnce());
    await startEditing();
    await late();
    await screen.findByRole('button', { name: 'neu.ngc' });
    press(de.program.discard);
    expect(isChosen('part.ngc')).toBe(true);
  });

  it('verwirft Änderungen erst nach einer Rückfrage', async () => {
    render(view(withProgram()));
    const unsaved = interpolate(de.program.unsaved, { name: 'part.ngc' });
    await startEditing();
    // Noch ist nichts geändert, also steht auch nicht da, dass etwas nicht gespeichert ist.
    expect(screen.queryByText(unsaved)).not.toBeInTheDocument();
    fireEvent.change(screen.getByRole('textbox', { name: de.program.code }), {
      target: { value: 'G21\nM2' },
    });
    expect(screen.getByText(unsaved)).toBeInTheDocument();
    press(de.program.discard);
    expect(screen.getByRole('dialog', { name: de.program.discardTitle })).toHaveTextContent(
      'part.ngc',
    );
    press(de.common.cancel);
    expect(screen.getByRole('textbox', { name: de.program.code })).toHaveValue('G21\nM2');
    press(de.program.discard);
    press(de.program.discardConfirm);
    expect(screen.queryByRole('textbox', { name: de.program.code })).not.toBeInTheDocument();
    expect(api.save).not.toHaveBeenCalled();
  });

  it('lässt ein zu großes Programm nicht bearbeiten und sagt, warum', async () => {
    shelf.becomes('part.ngc', 'G1 X1\n'.repeat(mostEditableLines + 1));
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
    // Erst wenn zu sehen ist, was gelöscht wird.
    expect(screen.getByRole('button', { name: de.program.delete })).toBeDisabled();
    await screen.findByText('X99');
    await pressDelete();
    expect(api.remove).not.toHaveBeenCalled();
    expect(screen.getByRole('dialog')).toHaveTextContent('other.ngc');
    press(de.program.deleteConfirm);
    await waitFor(() =>
      expect(api.remove).toHaveBeenCalledExactlyOnceWith('other.ngc', versionOf('G0 X99\nM2')),
    );
    expect(shelf.names).toEqual(['part.ngc']);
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
    shelf.becomes('part.ngc', 'G21\nG1 Z-25\nM2');

    rendered.rerender(view(withProgram({ state: 'active', line: 2, checksum: 'b' })));

    await waitFor(() => expect(activeLine()).toBe('G1 Z-25'));
  });

  /** Wählt eine Datei am Rechner. */
  const choose = (name: string, text: string) =>
    fireEvent.change(screen.getByLabelText(de.program.upload), {
      target: { files: { item: () => new File([text], name, { type: 'text/plain' }) } },
    });
  /** Bestätigen lässt sich eine Rückfrage erst, wenn sie zu lesen war. */
  const confirm = async (name: string) => {
    const key = await screen.findByRole('button', { name });
    await waitFor(() => expect(key).toBeEnabled());
    fireEvent.click(key);
  };

  it('ersetzt auch beim Hochladen kein Programm ohne Rückfrage', async () => {
    // Im CAM heißt alles „1001.nc“, und eine Stunde Arbeit von der Maschine war still weg (B-40).
    render(view(withProgram()));
    await screen.findByText('G999');
    choose('part.ngc', 'G0 X42\nM2');
    const dialog = await screen.findByRole('dialog', { name: de.program.overwriteTitle });
    expect(dialog).toHaveTextContent('„part.ngc“ gibt es schon.');
    expect(shelf.text('part.ngc')).toBe(original);
    press(de.common.cancel);
    expect(shelf.text('part.ngc')).toBe(original);

    choose('part.ngc', 'G0 X42\nM2');
    await confirm(de.program.overwriteConfirm);
    // Und danach steht dort der neue Text.
    expect(await screen.findByText('X42')).toBeInTheDocument();
    expect(shelf.text('part.ngc')).toBe('G0 X42\nM2');
  });

  it('SAFETY: ersetzt genau das, wonach es gefragt hat, und fragt sonst noch einmal', async () => {
    render(view(withProgram()));
    await screen.findByText('G999');
    choose('other.ngc', 'G0 X42\nM2');
    await screen.findByText(interpolate(de.program.nameTaken, { name: 'other.ngc' }));
    shelf.becomes('other.ngc', '(eben am anderen Gerät)');
    await confirm(de.program.overwriteConfirm);
    await waitFor(() => expect(api.save).toHaveBeenCalledTimes(2));
    await screen.findByText(interpolate(de.program.nameTaken, { name: 'other.ngc' }));
    expect(shelf.text('other.ngc')).toBe('(eben am anderen Gerät)');
    await confirm(de.program.overwriteConfirm);
    await waitFor(() => expect(shelf.text('other.ngc')).toBe('G0 X42\nM2'));
  });

  it('legt eine Datei, deren Name hier nicht geht, unter einem anderen ab', async () => {
    // So heißen sie aus dem CAM. Bisher stand dort nur „Der Programmname ist ungültig“.
    render(view(withProgram()));
    await screen.findByText('G999');
    choose('Halter für Ö-Ring 2.nc', 'G0 X42\nM2');
    const dialog = await screen.findByRole('dialog', { name: de.program.saveAs });
    expect(dialog).toHaveTextContent('„Halter für Ö-Ring 2.nc“ geht hier nicht');
    expect(within(dialog).getByRole('textbox')).toHaveValue('Halter-fuer-Oe-Ring-2.nc');
    expect(api.save).not.toHaveBeenCalled();
    fireEvent.click(within(dialog).getByRole('button', { name: de.program.save }));
    await waitFor(() => expect(shelf.text('Halter-fuer-Oe-Ring-2.nc')).toBe('G0 X42\nM2'));
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it('löscht nur, was auf dem Bildschirm stand', async () => {
    // Inzwischen hat jemand eine Stunde Arbeit darunter gespeichert.
    render(view(withProgram()));
    await screen.findByText('G999');
    shelf.becomes('part.ngc', 'G0 X42\n(eine Stunde Arbeit)\nM2');
    await pressDelete();
    await confirm(de.program.deleteConfirm);
    const question = interpolate(de.program.deleteChanged, { name: 'part.ngc' });
    expect(await screen.findByText(question)).toBeInTheDocument();
    expect(shelf.names).toContain('part.ngc');
    // Wer jetzt abbricht, sieht, was dort steht.
    press(de.common.cancel);
    expect(await screen.findByText('X42')).toBeInTheDocument();
    await pressDelete();
    await confirm(de.program.deleteConfirm);
    await waitFor(() => expect(shelf.names).not.toContain('part.ngc'));
  });

  it('speichert wieder, was inzwischen jemand gelöscht hat, ohne zu fragen', async () => {
    render(view(withProgram()));
    await edit('G21\nM2');
    shelf.becomes('part.ngc', null);
    press(de.program.save);
    await waitFor(() => expect(shelf.text('part.ngc')).toBe('G21\nM2'));
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('speichert nicht noch einmal, solange das erste Mal unterwegs ist', async () => {
    // „Wurde geändert, seit das Bearbeiten begann“, stand dann da, und das war er selbst.
    const answer = slowUpload();
    render(view(withProgram()));
    await edit('G21\nM2');
    press(de.program.save);
    await waitFor(() => expect(api.save).toHaveBeenCalledOnce());
    fireEvent.change(screen.getByRole('textbox', { name: de.program.code }), {
      target: { value: 'G21\nG0 X1\nM2' },
    });
    const save = screen.getByRole('button', { name: de.program.save });
    expect(save).toBeDisabled();
    expect(screen.getByRole('button', { name: de.program.saveAs })).toBeDisabled();
    await answer();
    await waitFor(() => expect(save).toBeEnabled());
    fireEvent.click(save);
    await waitFor(() => expect(shelf.text('part.ngc')).toBe('G21\nG0 X1\nM2'));
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it.each([
    ['den Namen gibt es schon', refusedProgram('"fremd"'), de.program.takenThere],
    [
      'eine Zeile ist gesperrt',
      new ProgramApiError({ message: 'Gesperrt.', reason: 'program_invalid', status: 422 }),
      'Gesperrt.',
    ],
  ])(
    'SAFETY: sagt auch in einer anderen Ansicht, dass nichts gespeichert ist: %s',
    async (_what, cause, message) => {
      // Niemand erfuhr davon, und „Neu laden“ nahm das alte Programm.
      let refuse: () => void = () => undefined;
      const isRefusedLater = () =>
        api.save.mockImplementationOnce(
          () => new Promise((_, reject) => (refuse = () => reject(cause))),
        );
      const rendered = render(view(withProgram()));
      await screen.findByText('G999');
      const leaveAndRefuse = async (name: string) => {
        await waitFor(() => expect(api.save).toHaveBeenCalledOnce());
        rendered.rerender(<View isShown={false} status={withProgram()} />);
        await act(async () => refuse());
        const text = interpolate(de.program.notStored, { message, name });
        expect(onFailure).toHaveBeenCalledExactlyOnceWith(text);
      };
      isRefusedLater();
      choose('1001.nc', 'G0 X42');
      await leaveAndRefuse('1001.nc');

      rendered.rerender(view(withProgram()));
      api.save.mockClear();
      onFailure.mockClear();
      await edit('G21\nM2');
      isRefusedLater();
      press(de.program.save);
      await leaveAndRefuse('part.ngc');
      // Der Entwurf ist noch da.
      rendered.rerender(view(withProgram()));
      expect(screen.getByRole('textbox', { name: de.program.code })).toHaveValue('G21\nM2');
    },
  );

  it.each([
    ['es inzwischen anders lautet', refusedProgram('"fremd"'), de.program.changedThere],
    [
      'der Service nicht antwortet',
      new ProgramApiError({ message: 'Keine Antwort.', reason: 'internal_error', status: 0 }),
      'Keine Antwort.',
    ],
  ])(
    'sagt auch in einer anderen Ansicht, dass nichts gelöscht ist, weil %s',
    async (_, cause, why) => {
      let refuse: () => void = () => undefined;
      api.remove.mockImplementationOnce(
        () => new Promise((_done, reject) => (refuse = () => reject(cause))),
      );
      const rendered = render(view(withProgram()));
      await screen.findByText('G999');
      await pressDelete();
      await confirm(de.program.deleteConfirm);
      rendered.rerender(<View isShown={false} status={withProgram()} />);
      await act(async () => refuse());
      const text = interpolate(de.program.notDeleted, { message: why, name: 'part.ngc' });
      expect(onFailure).toHaveBeenCalledExactlyOnceWith(text);
    },
  );

  it('hält nicht für eine fremde Änderung, was es selbst geschickt hat', async () => {
    // Nur die Antwort ging verloren. „Wurde geändert, seit das Bearbeiten begann“, stand dann da.
    const noAnswer = new ProgramApiError({
      message: 'Keine Antwort.',
      reason: 'internal_error',
      status: 0,
    });
    const losesTheAnswer = () =>
      api.save.mockImplementationOnce(async (name, text, seen) => {
        shelf.save(name, text, seen);
        throw noAnswer;
      });
    losesTheAnswer();
    render(view(withProgram()));
    await edit('G21\nM2');
    press(de.program.save);
    expect(await screen.findByRole('alert')).toHaveTextContent('Keine Antwort.');
    const type = (value: string) =>
      fireEvent.change(screen.getByRole('textbox', { name: de.program.code }), {
        target: { value },
      });
    type('G21\nG0 X1\nM2');
    press(de.program.save);
    await waitFor(() => expect(shelf.text('part.ngc')).toBe('G21\nG0 X1\nM2'));
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();

    // Hat danach doch noch jemand anderes etwas geändert, fragt es wie immer.
    await edit('G21\nG0 X2\nM2');
    losesTheAnswer();
    press(de.program.save);
    expect(await screen.findByRole('alert')).toHaveTextContent('Keine Antwort.');
    shelf.becomes('part.ngc', '(fremd)');
    type('G21\nG0 X3\nM2');
    press(de.program.save);
    expect(await screen.findByRole('dialog')).toHaveTextContent('part.ngc');
    expect(shelf.text('part.ngc')).toBe('(fremd)');
  });

  it('wartet mit der Taste nicht auf die Liste', async () => {
    // Blieb nur sie aus, ließ sich danach auch das nächste Programm nicht speichern.
    render(view(withProgram()));
    await edit('G21\nM2');
    api.list.mockReturnValue(new Promise(() => undefined));
    press(de.program.save);
    await waitFor(() => expect(shelf.text('part.ngc')).toBe('G21\nM2'));
    choose('neu.ngc', 'G0 X42');
    await waitFor(() => expect(shelf.text('neu.ngc')).toBe('G0 X42'));
    await waitFor(() =>
      expect(screen.getByRole('button', { name: de.program.upload })).toBeEnabled(),
    );
    await edit('G21\nG0 X1\nM2');
    expect(screen.getByRole('button', { name: de.program.save })).toBeEnabled();
  });

  it('zeigt beim Speichern eine gesperrte Zeile und behält den Entwurf', async () => {
    const reason = 'Diese Zeile ist gesperrt. Ist es nur ein Kommentar, hilft ein Wort.';
    api.save.mockRejectedValueOnce(
      new ProgramApiError({ message: reason, reason: 'program_invalid', line: 2, status: 422 }),
    );
    render(view(withProgram()));
    await edit('G21\n(Vorschub so < 500)\nM2');
    press(de.program.save);
    expect(await screen.findByRole('alert')).toHaveTextContent(`Fehler in Zeile 2: ${reason}`);
    expect(document.querySelector('[data-faulty]')).toHaveTextContent('2');
    expect(screen.getByRole('textbox', { name: de.program.code })).toBeInTheDocument();
    expect(shelf.text('part.ngc')).toBe(original);
  });

  it('nennt beim Hochladen die gesperrte Zeile', async () => {
    const message = 'Diese Zeile ist gesperrt.';
    api.save.mockRejectedValueOnce(
      new ProgramApiError({ message, reason: 'program_invalid', line: 7, status: 422 }),
    );
    render(view(withProgram()));
    await screen.findByText('G999');
    choose('neu.ngc', '(LOGOPEN,x)');
    expect(await screen.findByRole('alert')).toHaveTextContent(`Zeile 7: ${message}`);
  });

  it('zeigt nach dem Prüfen, wo es zum ersten Mal schneidet', async () => {
    api.checkDraft.mockResolvedValue({ line: 40, wcs: 'g55', x_mm: 12.5, y_mm: -3 });
    render(view(withProgram()));
    await edit(`${'(weit oben)\n'.repeat(39)}G1 Z-1 F100\nM2`);
    const code = screen.getByRole('textbox', { name: de.program.code });
    press(de.program.check);
    const note = await screen.findByRole('status');
    expect(note).toHaveTextContent('in Zeile 40, bei X 12,5 und Y -3 mm (G55).');
    expect(document.querySelector('[data-marked]')).toHaveTextContent('40');
    // Von selbst springt es nicht dorthin: Wer prüft, schreibt meist gerade woanders.
    expect(code.scrollTop).toBe(0);
    press(interpolate(de.program.showLine, { line: 40 }));
    expect(code.scrollTop).toBeGreaterThan(0);
    // Auch noch einmal, nachdem jemand weitergerollt ist.
    code.scrollTop = 0;
    press(interpolate(de.program.showLine, { line: 40 }));
    expect(code.scrollTop).toBeGreaterThan(0);
  });

  it('sagt, wenn es nirgends schneidet', async () => {
    render(view(withProgram()));
    await startEditing();
    press(de.program.check);
    expect(await screen.findByRole('status')).toHaveTextContent(de.program.noCut);
    expect(screen.queryByRole('button', { name: /Zeile \d+ zeigen/ })).not.toBeInTheDocument();
  });

  it('SAFETY: wechselt nach einem späten Löschen nicht das gewählte Programm', async () => {
    let answer: () => void = () => undefined;
    api.remove.mockImplementationOnce(
      (name) => new Promise((done) => (answer = () => done(void shelf.becomes(name, null)))),
    );
    render(view(withProgram()));
    await screen.findByText('G999');
    choose('neu.ngc', 'G0 X42');
    await waitFor(() => expect(isChosen('neu.ngc')).toBe(true));
    await screen.findByText('X42');
    await pressDelete();
    await confirm(de.program.deleteConfirm);
    press('other.ngc');
    await act(async () => answer());
    await waitFor(() => expect(screen.queryByText('neu.ngc')).not.toBeInTheDocument());
    expect(isChosen('other.ngc')).toBe(true);
  });

  it('löscht nichts, solange niemand weiß, was dort steht', async () => {
    // Die Verbindung war kurz weg, und „Löschen“ nahm danach, was auch immer dort stand.
    api.read.mockRejectedValue(
      new ProgramApiError({ message: 'Keine Verbindung.', reason: 'internal_error', status: 0 }),
    );
    render(view(withProgram()));
    expect(await screen.findByRole('alert')).toHaveTextContent('Keine Verbindung.');
    expect(screen.getByRole('button', { name: de.program.delete })).toBeDisabled();
  });

  it('nimmt aus der Liste, was es nicht mehr gibt', async () => {
    render(view(withProgram({ name: 'other.ngc' })));
    fireEvent.click(await screen.findByRole('button', { name: 'part.ngc' }));
    await screen.findByText('G999');
    api.list.mockResolvedValue([]);
    api.remove.mockRejectedValueOnce(
      new ProgramApiError({ message: 'Fehlt.', reason: 'not_found', status: 404 }),
    );
    await pressDelete();
    await confirm(de.program.deleteConfirm);
    await waitFor(() => expect(screen.queryByText('part.ngc')).not.toBeInTheDocument());
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('löscht auch, was sich nicht lesen lässt', async () => {
    // Jemand hat die Datei am Rechner in den Ordner kopiert, in einer anderen Kodierung.
    const version = versionOf(original);
    const refusal = { message: 'Kein UTF-8.', reason: 'invalid_params', status: 400, version };
    api.read.mockRejectedValue(new ProgramApiError(refusal));
    render(view(withProgram()));
    expect(await screen.findByRole('alert')).toHaveTextContent('Kein UTF-8.');
    await pressDelete();
    await confirm(de.program.deleteConfirm);
    await waitFor(() => expect(shelf.names).toEqual(['other.ngc']));
  });

  it('sagt weiter, warum der Text fehlt, auch wenn danach die Liste kommt', async () => {
    // Kam sie eine Spur später, war der Grund gleich wieder weg, und da stand nur eine leere Fläche.
    let arrive: (programs: ProgramDescriptor[]) => void = () => undefined;
    api.list.mockReturnValueOnce(new Promise((done) => (arrive = done)));
    api.read.mockRejectedValue(
      new ProgramApiError({ message: 'Kein UTF-8.', reason: 'invalid_params', status: 400 }),
    );
    render(view(withProgram()));
    expect(await screen.findByRole('alert')).toHaveTextContent('Kein UTF-8.');
    await waitFor(() => expect(api.list).toHaveBeenCalledOnce());
    await act(async () => arrive([]));
    expect(screen.getByRole('alert')).toHaveTextContent('Kein UTF-8.');
  });

  it('sagt das nicht auch noch über dem nächsten Programm', async () => {
    api.read.mockRejectedValueOnce(
      new ProgramApiError({ message: 'Kein UTF-8.', reason: 'invalid_params', status: 400 }),
    );
    render(view(withProgram()));
    expect(await screen.findByRole('alert')).toHaveTextContent('Kein UTF-8.');
    fireEvent.click(await screen.findByRole('button', { name: 'other.ngc' }));
    await waitFor(() => expect(screen.queryByRole('alert')).not.toBeInTheDocument());
    expect(api.read).toHaveBeenLastCalledWith('other.ngc', expect.anything());
  });

  it('sagt weiter, dass nichts gespeichert ist, auch wenn danach noch ein Text kommt', async () => {
    render(view(withProgram()));
    await edit('G21\nM2');
    // Nach dem Speichern liest es den Text neu, und das dauert diesmal.
    let arrive: () => void = () => undefined;
    api.read.mockImplementationOnce(
      (name) =>
        new Promise((done) => (arrive = () => done({ text: shelf.text(name)!, version: null }))),
    );
    press(de.program.save);
    await waitFor(() => expect(shelf.text('part.ngc')).toBe('G21\nM2'));
    api.save.mockRejectedValueOnce(
      new ProgramApiError({ message: 'Keine Antwort.', reason: 'internal_error', status: 0 }),
    );
    choose('neu.ngc', 'G0 X42');
    expect(await screen.findByRole('alert')).toHaveTextContent('Keine Antwort.');
    await act(async () => arrive());
    expect(screen.getByRole('alert')).toHaveTextContent('Keine Antwort.');
    // Wer ein anderes wählt, hat es gelesen.
    press('other.ngc');
    await waitFor(() => expect(screen.queryByRole('alert')).not.toBeInTheDocument());
  });

  it('sagt, warum die Liste fehlt, bis sie wieder kommt', async () => {
    api.list.mockRejectedValueOnce(
      new ProgramApiError({ message: 'Keine Antwort.', reason: 'internal_error', status: 0 }),
    );
    render(view(withProgram()));
    expect(await screen.findByRole('alert')).toHaveTextContent('Keine Antwort.');
    choose('neu.ngc', 'G0 X42');
    await waitFor(() => expect(shelf.text('neu.ngc')).toBe('G0 X42'));
    await waitFor(() => expect(screen.queryByRole('alert')).not.toBeInTheDocument());
  });

  it('zeigt keinen alten Text, wenn sich der neue nicht lesen lässt', async () => {
    const rendered = render(view(withProgram({ checksum: 'a' })));
    await screen.findByText('G999');
    shelf.becomes('part.ngc', null);

    rendered.rerender(view(withProgram({ checksum: 'b' })));

    expect(await screen.findByRole('alert')).toBeInTheDocument();
    expect(screen.queryByText('G999')).not.toBeInTheDocument();
  });

  it('überschreibt keine fremde Änderung ohne Rückfrage', async () => {
    render(view(withProgram()));
    await edit('G21\nM2');
    shelf.becomes('part.ngc', 'G21\n(vom zweiten Gerät)\nM2');

    press(de.program.save);
    expect(
      await screen.findByText(interpolate(de.program.changedMeanwhile, { name: 'part.ngc' })),
    ).toBeInTheDocument();
    expect(shelf.text('part.ngc')).toBe('G21\n(vom zweiten Gerät)\nM2');
    press(de.common.cancel);
    expect(screen.getByRole('textbox', { name: de.program.code })).toHaveValue('G21\nM2');

    press(de.program.save);
    const overwrite = await screen.findByRole('button', { name: de.program.overwriteConfirm });
    await waitFor(() => expect(overwrite).toBeEnabled());
    fireEvent.click(overwrite);
    await waitFor(() => expect(shelf.text('part.ngc')).toBe('G21\nM2'));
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
    expect(shelf.text('other.ngc')).toBe('G0 X99\nM2');
    press(de.common.cancel);

    // Unter dem alten Namen ersetzt er, was er vor sich hat. Danach fragt niemand.
    saveAs('part.ngc');
    await waitFor(() => expect(shelf.text('part.ngc')).toBe('G21\nM2'));
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    await edit('G21\nM2');

    // Was der Service nicht nimmt, wird beim Tippen schon zu etwas, das er nimmt.
    press(de.program.saveAs);
    const dialog = within(screen.getByRole('dialog', { name: de.program.saveAs }));
    fireEvent.change(dialog.getByRole('textbox'), { target: { value: 'Halter für Ring.nc' } });
    const stored = interpolate(de.program.storedAs, { name: 'Halter-fuer-Ring.nc' });
    expect(dialog.getByRole('status')).toHaveTextContent(stored);
    fireEvent.change(dialog.getByRole('textbox'), { target: { value: 'ring.nc' } });
    expect(dialog.queryByRole('status')).not.toBeInTheDocument();
    fireEvent.change(dialog.getByRole('textbox'), { target: { value: 'Ring 2.nc' } });
    fireEvent.click(dialog.getByRole('button', { name: de.program.save }));
    await waitFor(() => expect(shelf.text('Ring-2.nc')).toBe('G21\nM2'));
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

    await waitFor(() => expect(shelf.text('part.ngc')).toBe('G21\nM2'));
    expect(shelf.text('other.ngc')).toBe('G0 X99\nM2');
    expect(screen.getByRole('button', { name: 'other.ngc' })).toBeEnabled();
  });

  it('zeigt von einem gelöschten Original die geladene Fassung', async () => {
    render(view(withProgram({ state: 'active', line: 2, source: 'deleted' })));

    expect(await screen.findByText(de.program.showsLoaded)).toBeInTheDocument();
    // Der Hinweis steht schon da, bevor der Text kommt.
    await waitFor(() => expect(activeLine()).toBe('G0 X7'));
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
