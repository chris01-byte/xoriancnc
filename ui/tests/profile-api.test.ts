import { describe, expect, it, vi } from 'vitest';

import { createProfileApi } from '../src/api/profile-api';

function jsonResponse(document: unknown, status = 200): Response {
  return new Response(JSON.stringify(document), {
    status,
    headers: { 'content-type': 'application/json' },
  });
}

describe('ProfileApi', () => {
  it('speichert TOML als text/plain und URL-kodiert den Entwurfsnamen', async () => {
    const fetchFn = vi.fn<typeof fetch>().mockResolvedValue(
      jsonResponse({
        v: 1,
        profile: { name: 'draft-sim', draft: true, active: false },
      }),
    );
    const api = createProfileApi({ baseUrl: 'http://service.test', fetchFn });

    await expect(api.save('draft/sim', '[machine]')).resolves.toMatchObject({ draft: true });
    expect(fetchFn).toHaveBeenCalledWith(
      'http://service.test/api/v1/profiles/draft%2Fsim',
      expect.objectContaining({
        method: 'PUT',
        body: '[machine]',
        headers: { 'content-type': 'text/plain; charset=utf-8' },
      }),
    );
  });

  it('macht eine sichere Aktivierungs-Ablehnung als Ergebnis verfügbar', async () => {
    const fetchFn = vi.fn<typeof fetch>().mockResolvedValue(
      jsonResponse(
        {
          v: 1,
          name: 'draft-sim',
          status: 'rejected',
          reason: 'wrong_mode',
          message: 'Maschine ausschalten.',
          active: false,
          restarted: false,
          rollback: false,
        },
        409,
      ),
    );
    const api = createProfileApi({ baseUrl: 'http://service.test', fetchFn });

    await expect(api.activate('draft-sim')).resolves.toMatchObject({
      status: 'rejected',
      reason: 'wrong_mode',
    });
  });
});
