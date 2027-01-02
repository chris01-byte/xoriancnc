import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { createLogApi, type LogApi, type LogDocument } from '../src/api/log-api';
import { LogPanel } from '../src/components/log-panel';
import { de } from '../src/i18n/de';
import { fakeStorage } from './fake-storage';

const december: LogDocument = {
  months: ['2026-12', '2026-11'],
  month: '2026-12',
  entries: [
    {
      time: '2026-12-23T19:00:01.250Z',
      kind: 'control',
      severity: 'error',
      text: 'milltask hat sich beendet.',
      data: { output: ['Starting LinuxCNC...', 'task: Segmentation fault'] },
    },
    {
      time: '2026-12-23T19:00:00.000Z',
      kind: 'command',
      severity: 'info',
      text: 'program.start angenommen',
      data: { action: 'program.start', duration_ms: 12 },
    },
  ],
};

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe('LogPanel', () => {
  it('zeigt die Einträge, lädt bei Neuigkeiten nach und wechselt den Monat', async () => {
    const api = fakeApi();
    const { rerender } = render(<LogPanel api={api} refreshKey="1" storage={fakeStorage()} />);

    const entry = (await screen.findByText('milltask hat sich beendet.')).closest('li');
    expect(entry).toHaveAttribute('data-severity', 'error');
    expect(screen.getAllByRole('listitem')).toHaveLength(2);
    // Einzelheiten gibt es nur, wo LinuxCNC oder ein Fehler etwas hinterlassen hat.
    expect(screen.getAllByText(de.diagnostics.logDetails)).toHaveLength(1);
    expect(entry).toHaveTextContent('task: Segmentation fault');

    rerender(<LogPanel api={api} refreshKey="2" storage={fakeStorage()} />);
    await waitFor(() => expect(api.read).toHaveBeenCalledTimes(2));

    const month = (name: string) => screen.getByRole('button', { name });
    expect(screen.getByText('2026-12')).toBeInTheDocument();
    expect(month(de.diagnostics.logNewer)).toBeDisabled();
    fireEvent.click(month(de.diagnostics.logOlder));
    await waitFor(() => expect(api.read).toHaveBeenLastCalledWith('2026-11', expect.anything()));
    expect(await screen.findByText(de.diagnostics.noLog)).toBeInTheDocument();
    expect(month(de.diagnostics.logOlder)).toBeDisabled();
    fireEvent.click(month(de.diagnostics.logNewer));
    await waitFor(() => expect(api.read).toHaveBeenLastCalledWith('2026-12', expect.anything()));
  });

  it('speichert den angezeigten Monat als Datei', async () => {
    const api = fakeApi();
    const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {});
    vi.stubGlobal('URL', { createObjectURL: () => 'blob:log', revokeObjectURL: vi.fn() });
    render(<LogPanel api={api} storage={fakeStorage()} />);
    await screen.findByText('program.start angenommen');

    fireEvent.click(screen.getByRole('button', { name: de.diagnostics.logSave }));

    await waitFor(() => expect(click).toHaveBeenCalled());
    expect(api.download).toHaveBeenCalledWith('2026-12');
    click.mockRestore();
  });

  it('nennt den Grund, wenn das Protokoll nicht lesbar ist', async () => {
    const api = fakeApi();
    api.read.mockRejectedValue(new Error('Das Protokoll ist nicht verfügbar.'));
    render(<LogPanel api={api} storage={fakeStorage()} />);

    expect(await screen.findByRole('alert')).toHaveTextContent('nicht verfügbar');
  });
});

describe('createLogApi', () => {
  it('sendet das Zugriffstoken und prüft die Antwort', async () => {
    const fetchFn = vi
      .fn<typeof fetch>()
      .mockResolvedValue(new Response(JSON.stringify({ v: 1, ...december })));
    const api = createLogApi({ baseUrl: 'http://host', fetchFn, accessToken: () => 'token' });

    await expect(api.read('2026-12')).resolves.toMatchObject({ month: '2026-12' });

    const [address, init] = fetchFn.mock.calls[0] ?? [];
    expect(address).toBe('http://host/api/v1/log?month=2026-12');
    expect(new Headers(init?.headers).get('X-Xorian-Access')).toBe('token');
  });

  it.each([
    [new Response('{"message":"Kein Zugriff."}', { status: 403 }), 'Kein Zugriff.'],
    [new Response('kaputt', { status: 500 }), de.localErrors.invalidServiceResponse],
    [new Response('{"v":1,"entries":[{}]}'), de.localErrors.invalidServiceResponse],
  ])('übersetzt Fehler in einen deutschen Text', async (response, message) => {
    const fetchFn = vi.fn<typeof fetch>().mockResolvedValue(response);
    const api = createLogApi({ baseUrl: 'http://host', fetchFn });

    await expect(api.read()).rejects.toThrow(message);
  });
});

function fakeApi() {
  return {
    read: vi
      .fn<LogApi['read']>()
      .mockImplementation(async (month) =>
        month === '2026-11' ? { ...december, month, entries: [] } : december,
      ),
    download: vi.fn<LogApi['download']>().mockResolvedValue(new Blob(['{}'])),
  };
}
