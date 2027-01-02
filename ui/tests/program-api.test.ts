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

    await expect(api.save('nut/ngc', 'G0 X0', null)).resolves.toBeNull();
    expect(fetchFn).toHaveBeenCalledWith(
      'http://service.test/api/v1/programs/nut%2Fngc',
      expect.objectContaining({
        method: 'PUT',
        body: 'G0 X0',
        headers: { 'content-type': 'text/plain; charset=utf-8' },
      }),
    );
  });

  it('SAFETY: nennt beim Ersetzen und Löschen die Fassung, die es gelesen hat', async () => {
    const answered = (version: string) => ({ headers: { etag: version } });
    const program = { name: 'nut.ngc', size_bytes: 12, modified_at: '2026-07-10T12:00:00Z' };
    const fetchFn = vi
      .fn<typeof fetch>()
      .mockResolvedValueOnce(new Response('G21\n', answered('"a"')))
      .mockResolvedValueOnce(Response.json({ v: 1, program }, answered('"b"')))
      .mockResolvedValueOnce(new Response(null, { status: 204 }))
      .mockResolvedValueOnce(new Response(null, { status: 204 }));
    const api = createProgramApi({ baseUrl: 'http://service.test', fetchFn });
    const { text, version } = await api.read('nut.ngc');
    expect([text, version]).toEqual(['G21\n', '"a"']);
    await expect(api.save('nut.ngc', 'M2', version)).resolves.toBe('"b"');
    await api.remove('nut.ngc', '"b"');
    await api.remove('nut.ngc', null);
    const named = fetchFn.mock.calls.map(([, init]) => new Headers(init?.headers).get('if-match'));
    expect(named).toEqual([null, '"a"', '"b"', null]);
  });

  it('nennt zu einer Ablehnung die Fassung, die jetzt dort steht', async () => {
    const refusal = { error: 'text_outdated', reason: 'text_outdated', message: 'Geändert.' };
    const fetchFn = vi
      .fn<typeof fetch>()
      .mockResolvedValueOnce(Response.json(refusal, { status: 412, headers: { etag: '"c"' } }))
      .mockResolvedValueOnce(Response.json(refusal, { status: 412 }));
    const api = createProgramApi({ baseUrl: 'http://service.test', fetchFn });
    for (const version of ['"c"', null]) {
      await expect(api.save('nut.ngc', 'M2', '"a"')).rejects.toMatchObject({
        reason: 'text_outdated',
        version,
      });
    }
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

    await expect(api.checkDraft('nut.ngc', 'G0 X0')).resolves.toEqual(preview.first_cut);

    // Ohne die Bahn: Von einem großen Programm stünde sonst die Seite, und „Stopp“ mit ihr.
    expect(fetchFn.mock.calls).toEqual([
      [
        'http://service.test/api/v1/programs/nut.ngc/preview?paths=false',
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
