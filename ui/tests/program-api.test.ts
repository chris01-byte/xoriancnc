import { describe, expect, it, vi } from 'vitest';

import { createProgramApi } from '../src/api/program-api';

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

    await expect(api.preview('fehler.ngc')).rejects.toMatchObject({
      reason: 'program_invalid',
      line: 7,
      status: 422,
    });
  });
});
