import { describe, expect, it, vi } from 'vitest';

import { createProgramApi } from '../src/api/program-api';
import { preview } from './fixtures';

function jsonResponse(document: unknown, status = 200): Response {
  return new Response(JSON.stringify(document), {
    status,
    headers: { 'content-type': 'application/json' },
  });
}

describe('ProgramApi', () => {
  it('lädt Text per HTTP-Fake hoch und URL-kodiert den Programmnamen', async () => {
    const fetchFn = vi.fn<typeof fetch>().mockResolvedValue(
      jsonResponse({
        v: 1,
        program: { name: 'nut.ngc', size_bytes: 12, modified_at: '2026-07-10T12:00:00Z' },
      }),
    );
    const api = createProgramApi({ baseUrl: 'http://service.test', fetchFn });

    await expect(api.upload('nut/ngc', 'G0 X0')).resolves.toMatchObject({ name: 'nut.ngc' });
    expect(fetchFn).toHaveBeenCalledWith(
      'http://service.test/api/v1/programs/nut%2Fngc',
      expect.objectContaining({
        method: 'PUT',
        body: 'G0 X0',
        headers: { 'content-type': 'text/plain; charset=utf-8' },
      }),
    );
  });

  it('macht den vertraglichen HTTP-Fehler inklusive Satz sichtbar', async () => {
    const fetchFn = vi.fn<typeof fetch>().mockResolvedValue(
      jsonResponse(
        {
          error: 'program_invalid',
          reason: 'program_invalid',
          message: 'Unbekannter G-Code.',
          line: 7,
        },
        422,
      ),
    );
    const api = createProgramApi({ baseUrl: 'http://service.test', fetchFn });

    await expect(api.loadedPreview()).rejects.toMatchObject({
      reason: 'program_invalid',
      line: 7,
      status: 422,
    });
  });

  it('prüft einen Entwurf mit POST und speichert ihn nicht', async () => {
    const fetchFn = vi.fn<typeof fetch>().mockResolvedValue(jsonResponse(preview));
    const api = createProgramApi({ baseUrl: 'http://service.test', fetchFn });

    await api.checkDraft('nut.ngc', 'G0 X0');

    expect(fetchFn.mock.calls).toEqual([
      [
        'http://service.test/api/v1/programs/nut.ngc/preview',
        expect.objectContaining({ method: 'POST', body: 'G0 X0' }),
      ],
    ]);
  });

  it('liest Text und Vorschau der Laufkopie', async () => {
    const fetchFn = vi
      .fn<typeof fetch>()
      .mockResolvedValueOnce(new Response('G21\n'))
      .mockResolvedValueOnce(jsonResponse(preview))
      .mockResolvedValueOnce(jsonResponse({ ...preview, bounds: null }));
    const api = createProgramApi({
      baseUrl: 'http://service.test',
      fetchFn,
      accessToken: () => 'secret',
    });

    await expect(api.readLoaded()).resolves.toBe('G21\n');
    await expect(api.loadedPreview()).resolves.toEqual(preview);
    await expect(api.loadedPreview()).rejects.toMatchObject({ reason: 'internal_error' });
    expect(fetchFn.mock.calls.map(([url]) => url)).toEqual([
      'http://service.test/api/v1/loaded-program',
      'http://service.test/api/v1/loaded-program/preview',
      'http://service.test/api/v1/loaded-program/preview',
    ]);
    expect(fetchFn.mock.calls[0]?.[1]?.headers).toEqual({ 'X-Xorian-Access': 'secret' });
  });
});
