import { describe, expect, it, vi } from 'vitest';

import { createProgramApi } from '../src/api/program-api';
import { de } from '../src/i18n/de';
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

  it('sagt, wenn der Service nicht antwortet', async () => {
    // „Speichern“ blieb sonst grau, auch als die Verbindung wieder da war, und niemand erfuhr, warum.
    vi.useFakeTimers();
    try {
      const fetchFn = vi.fn<typeof fetch>().mockReturnValue(new Promise(() => undefined));
      const api = createProgramApi({ baseUrl: 'http://service.test', fetchFn });
      const requests = [
        api.list(),
        api.save('nut.ngc', 'G21', null),
        api.read('nut.ngc'),
        api.remove('nut.ngc', '"a"'),
        api.readLoaded(),
      ];
      const failures = requests.map((request) =>
        expect(request).rejects.toMatchObject({ message: de.localErrors.unanswered, status: 0 }),
      );
      await vi.advanceTimersByTimeAsync(15_000);
      await Promise.all(failures);
      const signals = fetchFn.mock.calls.map(([, init]) => init?.signal?.aborted);
      expect(signals).toEqual([true, true, true, true, true]);
      // Wie lange der Interpreter für ein großes Programm braucht, weiß vorher niemand.
      void api.checkDraft('nut.ngc', 'G21');
      await vi.advanceTimersByTimeAsync(60_000);
      expect(fetchFn.mock.lastCall?.[1]?.signal?.aborted ?? false).toBe(false);
    } finally {
      vi.useRealTimers();
    }
  });

  it('bricht ab, wenn inzwischen etwas anderes gewählt ist', async () => {
    const fetchFn = vi.fn<typeof fetch>().mockImplementation(
      (_url, init) =>
        new Promise((_done, reject) => {
          const aborted = () => reject(new DOMException('', 'AbortError'));
          if (init?.signal?.aborted === true) aborted();
          init?.signal?.addEventListener('abort', aborted);
        }),
    );
    const api = createProgramApi({ baseUrl: 'http://service.test', fetchFn });
    for (const isAlreadyOver of [false, true]) {
      const controller = new AbortController();
      if (isAlreadyOver) controller.abort();
      const reading = api.read('nut.ngc', controller.signal);
      controller.abort();
      await expect(reading).rejects.toMatchObject({ name: 'AbortError' });
    }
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
