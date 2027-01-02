import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { createRef } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import type { StorageApi } from '../src/api/storage-api';
import { FilePicker, type FilePickerHandle } from '../src/features/files/file-picker';
import { useFileSaver } from '../src/features/files/use-file-saver';
import { de, interpolate } from '../src/i18n/de';
import { isMachineScreen } from '../src/state/machine-screen';
import { atTheMachine, fakeStorage, stick } from './fake-storage';

afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

const button = (name: RegExp | string) => screen.getByRole('button', { name });

function openPicker(api: StorageApi, kind: 'program' | 'backup' = 'program') {
  const picker = createRef<FilePickerHandle>();
  const onFile = vi.fn<(file: File) => void>();
  render(<FilePicker api={api} kind={kind} label="Programm öffnen" onFile={onFile} ref={picker} />);
  act(() => picker.current!.open());
  return onFile;
}

describe('isMachineScreen', () => {
  it('erkennt nur das Fenster am Rechner der Maschine', () => {
    expect(isMachineScreen('Mozilla/5.0 Chrome/134 XorianScreen')).toBe(true);
    expect(isMachineScreen('Mozilla/5.0 Chrome/134 Safari/537.36')).toBe(false);
    expect(isMachineScreen('Mozilla/5.0 NotXorianScreen')).toBe(false);
  });
});

describe('FilePicker', () => {
  it('nimmt überall sonst die Auswahl des Browsers', () => {
    const click = vi.spyOn(HTMLInputElement.prototype, 'click').mockImplementation(() => {});
    const onFile = openPicker(fakeStorage());

    expect(click).toHaveBeenCalledOnce();
    expect(screen.queryByRole('dialog')).toBeNull();
    const file = new File(['M2'], 'a.ngc');
    fireEvent.change(screen.getByLabelText('Programm öffnen'), {
      target: { files: { item: () => file } },
    });
    expect(onFile).toHaveBeenCalledWith(file);
  });

  describe('am Rechner der Maschine', () => {
    beforeEach(atTheMachine);

    it('zeigt eine eigene Liste und holt, was jemand antippt', async () => {
      const file = new File(['M2'], 'platte.NGC');
      const api = fakeStorage({
        sticks: vi.fn<StorageApi['sticks']>(() => Promise.resolve([stick])),
        readFromStick: vi.fn<StorageApi['readFromStick']>(() => Promise.resolve(file)),
      });
      const onFile = openPicker(api);

      // SAFETY: Die Auswahl des Browsers läge über „Stopp“.
      expect(screen.queryByLabelText('Programm öffnen', { selector: 'input' })).toBeNull();
      expect(await screen.findByText('USB-Stick „WERKSTATT“')).toBeVisible();
      expect(screen.queryByRole('button', { name: /xoriancnc\.tar\.gz/ })).toBeNull();
      fireEvent.click(button(/teile\/platte\.NGC.*12 kB/));

      await waitFor(() => expect(onFile).toHaveBeenCalledWith(file));
      expect(api.readFromStick).toHaveBeenCalledWith('sda1', 'teile/platte.NGC');
      expect(screen.queryByRole('dialog')).toBeNull();
    });

    it('zeigt beim Zurückspielen nur Sicherungen', async () => {
      const api = fakeStorage({
        sticks: vi.fn<StorageApi['sticks']>(() => Promise.resolve([stick])),
      });
      openPicker(api, 'backup');

      expect(await screen.findByRole('button', { name: /^Fraese.*1,6 MB/ })).toBeVisible();
      expect(screen.queryByRole('button', { name: /platte/ })).toBeNull();
    });

    it('wartet auf den Stick und bemerkt ihn von selbst', async () => {
      const sticks = vi.fn<StorageApi['sticks']>(() => Promise.resolve([]));
      vi.useFakeTimers();
      openPicker(fakeStorage({ sticks }));
      await act(() => vi.advanceTimersByTimeAsync(0));
      expect(screen.getByRole('status')).toHaveTextContent(de.sticks.none);

      sticks.mockResolvedValue([{ ...stick, files: [], is_complete: false }]);
      await act(() => vi.advanceTimersByTimeAsync(1000));

      expect(screen.queryByText(de.sticks.none)).toBeNull();
      expect(screen.getByText(de.sticks.nothing.program)).toBeVisible();
      expect(screen.getByText(de.sticks.tooMany)).toBeVisible();
      fireEvent.click(button(de.common.cancel));
      const asked = sticks.mock.calls.length;
      await act(() => vi.advanceTimersByTimeAsync(5000));
      expect(sticks).toHaveBeenCalledTimes(asked);
    });

    it('fragt einen langsamen Stick nie zweimal zugleich', async () => {
      const sticks = vi.fn<StorageApi['sticks']>(() => new Promise(() => undefined));
      vi.useFakeTimers();
      openPicker(fakeStorage({ sticks }));

      await act(() => vi.advanceTimersByTimeAsync(10_000));

      expect(sticks).toHaveBeenCalledOnce();
    });

    it('sagt, woran das Lesen scheitert, und lässt es noch einmal versuchen', async () => {
      const api = fakeStorage({
        sticks: vi.fn<StorageApi['sticks']>(() => Promise.resolve([stick])),
        readFromStick: vi.fn<StorageApi['readFromStick']>(() =>
          Promise.reject(new Error('Dieser Stick steckt nicht mehr.')),
        ),
      });
      const onFile = openPicker(api);
      fireEvent.click(await screen.findByRole('button', { name: /platte/ }));

      expect(await screen.findByRole('alert')).toHaveTextContent('steckt nicht mehr');
      expect(button(/platte/)).toBeEnabled();
      expect(onFile).not.toHaveBeenCalled();
    });
  });
});

describe('useFileSaver', () => {
  const file = new File(['x'.repeat(2000)], 'xoriancnc-2026-12.jsonl');

  function Saver({ api }: { api: StorageApi }) {
    const [save, dialog] = useFileSaver(api);
    return (
      <>
        <button onClick={() => save(file)}>Speichern</button>
        {dialog}
      </>
    );
  }

  it('lädt die Datei überall sonst herunter', () => {
    const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {});
    URL.createObjectURL = () => 'blob:datei';
    URL.revokeObjectURL = () => undefined;
    render(<Saver api={fakeStorage()} />);

    fireEvent.click(button('Speichern'));

    expect(click).toHaveBeenCalledOnce();
    expect(screen.queryByRole('dialog')).toBeNull();
  });

  it('schreibt sie an der Maschine auf den Stick und sagt, wann er heraus darf', async () => {
    atTheMachine();
    let finish: () => void = () => undefined;
    const api = fakeStorage({
      sticks: vi.fn<StorageApi['sticks']>(() => Promise.resolve([stick])),
      writeToStick: vi.fn<StorageApi['writeToStick']>(
        () => new Promise((resolve) => (finish = resolve)),
      ),
    });
    render(<Saver api={api} />);
    fireEvent.click(button('Speichern'));

    fireEvent.click(await screen.findByRole('button', { name: /WERKSTATT.*4 GB frei/ }));

    expect(screen.getByRole('status')).toHaveTextContent(de.sticks.writing);
    expect(button(de.common.cancel)).toBeDisabled();
    fireEvent.keyDown(window, { key: 'Escape' });
    expect(screen.getByRole('dialog')).toBeVisible();
    finish();
    const done = interpolate(de.sticks.saved, { name: file.name });
    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent(done));
    expect(api.writeToStick).toHaveBeenCalledWith('sda1', file);
    fireEvent.click(button(de.sticks.done));
    expect(screen.queryByRole('dialog')).toBeNull();
  });

  it('bietet keinen Stick an, auf den es nicht passt', async () => {
    atTheMachine();
    const sticks = [
      { ...stick, id: 'sda1', label: 'VOLL', free_bytes: 1999 },
      { ...stick, id: 'sdb1', label: 'GESPERRT', is_writable: false },
    ];
    render(
      <Saver
        api={fakeStorage({ sticks: vi.fn<StorageApi['sticks']>(() => Promise.resolve(sticks)) })}
      />,
    );
    fireEvent.click(button('Speichern'));

    expect(await screen.findByRole('button', { name: /VOLL.*zu wenig Platz/ })).toBeDisabled();
    expect(button(/GESPERRT.*schreibgeschützt/)).toBeDisabled();
  });

  it('nennt den Grund, wenn das Schreiben scheitert, und bleibt offen', async () => {
    atTheMachine();
    const reason = 'Auf dem Stick steht schon eine andere Datei „xoriancnc-2026-12.jsonl“.';
    const api = fakeStorage({
      sticks: vi.fn<StorageApi['sticks']>(() => Promise.resolve([stick])),
      writeToStick: vi.fn<StorageApi['writeToStick']>(() => Promise.reject(new Error(reason))),
    });
    render(<Saver api={api} />);
    fireEvent.click(button('Speichern'));
    fireEvent.click(await screen.findByRole('button', { name: /WERKSTATT/ }));

    expect(await screen.findByRole('alert')).toHaveTextContent(reason);
    expect(button(/WERKSTATT/)).toBeEnabled();
  });
});
