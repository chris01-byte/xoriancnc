import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import type { RestorePlan, StorageApi } from '../src/api/storage-api';
import { BackupPage } from '../src/features/backup/backup-page';
import { de, interpolate } from '../src/i18n/de';
import { fakeStorage, plan, type FakeStorage } from './fake-storage';

afterEach(cleanup);

const texts = de.backup;
const button = (name: string) => screen.getByRole('button', { name });

function open(api: FakeStorage, isBusy = false) {
  const onFailure = vi.fn<(message: string) => void>();
  const ask = async (work: () => Promise<void>) => {
    await work().catch((cause: unknown) => onFailure((cause as Error).message));
  };
  render(<BackupPage api={api} ask={ask} isBusy={isBusy} />);
  return onFailure;
}

const file = new File(['x'], 'Fraese.xoriancnc.tar.gz');
const choose = () =>
  fireEvent.change(screen.getByLabelText(texts.restore, { selector: 'input' }), {
    target: { files: { item: () => file } },
  });

/** Öffnet die Rückfrage zu diesem Plan. */
async function ask(changes: Partial<RestorePlan> = {}, api = fakeStorage()) {
  api.check.mockResolvedValue({ ...plan, ...changes });
  const onFailure = open(api);
  choose();
  const dialog = await screen.findByRole('dialog', { name: texts.planTitle });
  return { dialog, onFailure };
}

describe('BackupPage', () => {
  it('speichert eine Sicherung unter ihrem Namen', async () => {
    const names: string[] = [];
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (
      this: HTMLAnchorElement,
    ) {
      names.push(this.download);
    });
    URL.createObjectURL = () => 'blob:datei';
    URL.revokeObjectURL = () => undefined;
    open(fakeStorage({ backup: vi.fn<StorageApi['backup']>(() => Promise.resolve(file)) }));

    fireEvent.click(button(texts.save));

    await waitFor(() => expect(names).toEqual(['Fraese.xoriancnc.tar.gz']));
  });

  it('zeigt zuerst, was sich ändert, und ändert nichts ohne Bestätigung', async () => {
    const api = fakeStorage();
    const { dialog } = await ask({}, api);

    expect(api.check).toHaveBeenCalledWith(file);
    for (const text of [
      'Maschine „Fräse“, gesichert am 31.12.2026, ',
      'von Version 0.15.0-a1b2c3d4',
      'danach anders: G54',
      'danach weg: G55',
      'neu: platte.ngc',
      texts.proofs.kept,
      texts.asksAgain,
      texts.keeps,
    ])
      expect(dialog).toHaveTextContent(text);
    expect(dialog).not.toHaveTextContent(texts.otherMachine);
    expect(dialog).not.toHaveTextContent('Statt des Profils');
    expect(dialog).not.toHaveTextContent(texts.halLines);
    fireEvent.click(within(dialog).getByRole('button', { name: de.common.cancel }));
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(api.restore).not.toHaveBeenCalled();
  });

  it('warnt, wenn danach eine andere Maschine gilt', async () => {
    const { dialog } = await ask({
      active_profile: { before: null, after: 'router' },
      changes: [],
      has_other_hal_lines: true,
      is_this_machine: false,
      proofs: 'missing',
    });

    for (const text of [
      texts.otherMachine,
      'Statt des Profils „keines“ gilt danach „router“.',
      texts.nothing,
      texts.proofs.missing,
      texts.halLines,
    ])
      expect(dialog).toHaveTextContent(text);
  });

  it('zählt, was nicht mehr in eine Zeile passt', async () => {
    const gone = Array.from({ length: 20 }, (_, number) => `teil-${number}.ngc`);
    const { dialog } = await ask({ changes: [{ area: 'programs', new: [], changed: [], gone }] });

    expect(dialog).toHaveTextContent('teil-11.ngc und 8 weitere');
    expect(dialog).not.toHaveTextContent('teil-12.ngc');
  });

  it('führt genau den gezeigten Plan aus und sagt, wo der Stand von eben liegt', async () => {
    const api = fakeStorage({
      restore: vi.fn<StorageApi['restore']>(() => Promise.resolve('davor.xoriancnc.tar.gz')),
    });
    const { dialog } = await ask({}, api);
    const confirm = within(dialog).getByRole('button', { name: texts.confirm });
    await waitFor(() => expect(confirm).toBeEnabled());

    fireEvent.click(confirm);

    const told = interpolate(texts.restarting, { name: 'davor.xoriancnc.tar.gz' });
    expect(await screen.findByText(told)).toBeVisible();
    expect(api.restore).toHaveBeenCalledExactlyOnceWith('plan-1');
    expect(screen.queryByRole('dialog')).toBeNull();
  });

  it('sagt, woran es scheitert', async () => {
    const api = fakeStorage({
      check: vi.fn<StorageApi['check']>(() =>
        Promise.reject(new Error('Die Prüfsummen passen nicht.')),
      ),
    });
    const onFailure = open(api);

    choose();

    await waitFor(() => expect(onFailure).toHaveBeenCalledWith('Die Prüfsummen passen nicht.'));
    expect(screen.queryByRole('dialog')).toBeNull();
  });

  it('nimmt nichts Neues an, solange noch etwas läuft', () => {
    open(fakeStorage(), true);

    expect(button(texts.save)).toBeDisabled();
    expect(button(texts.restore)).toBeDisabled();
    expect(screen.getByRole('status')).toHaveTextContent(texts.working);
  });
});
