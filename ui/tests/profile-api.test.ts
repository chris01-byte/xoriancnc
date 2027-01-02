import { describe, expect, it, vi } from 'vitest';

import { createProfileApi, mesaBoards } from '../src/api/profile-api';
import { de } from '../src/i18n/de';

function jsonResponse(document: unknown, status = 200): Response {
  return new Response(JSON.stringify(document), {
    status,
    headers: { 'content-type': 'application/json' },
  });
}

describe('ProfileApi', () => {
  it('löscht einen Entwurf und sagt, warum es nicht ging', async () => {
    const deleted = jsonResponse({ v: 1, deleted: 'alt' });
    const fetchFn = vi.fn<typeof fetch>().mockResolvedValueOnce(deleted);
    const api = createProfileApi({ baseUrl: 'http://service.test', fetchFn });
    await expect(api.remove('alt', '"a"')).resolves.toBeUndefined();
    expect(fetchFn).toHaveBeenCalledWith(
      'http://service.test/api/v1/profiles/alt',
      expect.objectContaining({ method: 'DELETE', headers: { 'if-match': '"a"' } }),
    );
    const refusal = { v: 1, status: 'rejected', reason: 'text_outdated', message: 'Geändert.' };
    fetchFn.mockResolvedValueOnce(
      Response.json(refusal, { status: 412, headers: { etag: '"b"' } }),
    );
    await expect(api.remove('alt', '"a"')).rejects.toMatchObject({ version: '"b"' });
    const message = '„sim“ gilt oder galt schon einmal.';
    fetchFn.mockResolvedValueOnce(
      jsonResponse({ v: 1, status: 'rejected', reason: 'invalid_params', message }, 400),
    );
    await expect(api.remove('sim', null)).rejects.toThrow(message);
  });

  it('liest den aktivierten Text, und „den weiß niemand“ ist kein Fehler', async () => {
    const fetchFn = vi.fn<typeof fetch>().mockResolvedValueOnce(new Response('a = 1\n'));
    const api = createProfileApi({ baseUrl: 'http://service.test', fetchFn });
    await expect(api.readActivated('sim')).resolves.toBe('a = 1\n');
    expect(fetchFn).toHaveBeenCalledWith(
      'http://service.test/api/v1/profiles/sim/activated',
      expect.anything(),
    );
    const answer = (reason: string, status: number) =>
      jsonResponse({ v: 1, status: 'rejected', reason, message: 'Warum.' }, status);
    fetchFn.mockResolvedValueOnce(answer('not_found', 404));
    await expect(api.readActivated('sim')).resolves.toBeNull();
    fetchFn.mockResolvedValueOnce(answer('internal_error', 500));
    await expect(api.readActivated('sim')).rejects.toThrow('Warum.');
  });

  it('speichert TOML als text/plain und URL-kodiert den Entwurfsnamen', async () => {
    const fetchFn = vi.fn<typeof fetch>().mockImplementation(async () =>
      jsonResponse({
        v: 1,
        profile: {
          name: 'draft-sim',
          draft: true,
          active: false,
          changed_by_hand: false,
          file_missing: false,
          version: null,
        },
      }),
    );
    const api = createProfileApi({ baseUrl: 'http://service.test', fetchFn });

    await expect(api.save('draft/sim', '[machine]', null)).resolves.toMatchObject({ draft: true });
    // Ohne Fassung legt er nur an. Mit ihr ersetzt er genau die.
    await api.save('draft/sim', '[machine]', '"a"');
    const named = fetchFn.mock.calls.map(([, init]) => new Headers(init?.headers).get('if-match'));
    expect(named).toEqual([null, '"a"']);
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

    await expect(api.activate('draft-sim', '[x]', ['a:x', 'b:y'])).resolves.toMatchObject({
      status: 'rejected',
      reason: 'wrong_mode',
    });
    const [url, init] = fetchFn.mock.calls[0] ?? [];
    expect(url).toBe('http://service.test/api/v1/profiles/draft-sim/activate');
    const body = '{"v":1,"content":"[x]","confirmed":["a:x","b:y"]}';
    expect(init).toMatchObject({ method: 'POST', body });
  });

  it('SAFETY: nennt dem Service, ob es dieselbe Maschine ist, aber nur, wenn es jemand gesagt hat', async () => {
    const fetchFn = vi
      .fn<typeof fetch>()
      .mockImplementation(async () => jsonResponse({ v: 1, name: 'neu', status: 'accepted' }));
    const api = createProfileApi({ baseUrl: 'http://service.test', fetchFn });
    for (const answer of [true, false, undefined]) {
      await api.activate('neu', '[x]', [], answer);
      const body = JSON.parse(String(fetchFn.mock.lastCall?.[1]?.body)) as Record<string, unknown>;
      expect(body.same_machine).toBe(answer);
      expect('same_machine' in body).toBe(answer !== undefined);
    }
  });

  it('lässt den Service ausrechnen, wie ein Profil mit einer Änderung lautet', async () => {
    const answer = {
      v: 1,
      content: '[machine]\nname = "Fräse"\n',
      values: { machine: { name: 'Fräse' } },
      unreadable: null,
      errors: [
        { path: 'machine.type', expected: '', found: 'nichts', message: 'Fehlt.', line: null },
      ],
    };
    const fetchFn = vi.fn<typeof fetch>().mockImplementation(async () => jsonResponse(answer));
    const api = createProfileApi({
      accessToken: () => 'geheim',
      baseUrl: 'http://service.test',
      fetchFn,
    });
    const changes = [{ path: 'machine.name', value: 'Fräse' }];
    await expect(api.edit(null, changes)).resolves.toMatchObject({ content: answer.content });
    const [url, init] = fetchFn.mock.lastCall ?? [];
    expect(url).toBe('http://service.test/api/v1/profile-edit');
    expect(init).toMatchObject({ method: 'POST', headers: { 'X-Xorian-Access': 'geheim' } });
    expect(JSON.parse(String(init?.body))).toEqual({ v: 1, content: null, changes });
    // SAFETY: Halb gelesen stünden leere Felder da, wo etwas steht.
    for (const broken of [
      { content: null },
      { values: null },
      { unreadable: undefined },
      { errors: [{}] },
    ]) {
      fetchFn.mockResolvedValueOnce(jsonResponse({ ...answer, ...broken }));
      await expect(api.edit(null, changes)).rejects.toThrow();
    }
    const message = 'Unter axes.q gibt es nichts.';
    fetchFn.mockResolvedValueOnce(
      jsonResponse({ v: 1, status: 'rejected', reason: 'invalid_params', message }, 400),
    );
    await expect(api.edit('', changes)).rejects.toThrow(message);
  });

  it('nennt den Grund, wenn der Service beim Aktivieren gerade beschäftigt ist', async () => {
    // Das ist keine Ablehnung in seiner üblichen Form und hieß „ungültige Antwort“.
    const message = 'Gerade wird ein Profil gespeichert.';
    const fetchFn = vi
      .fn<typeof fetch>()
      .mockResolvedValue(jsonResponse({ v: 1, reason: 'busy', message }, 409));
    const api = createProfileApi({ baseUrl: 'http://service.test', fetchFn });

    await expect(api.activate('draft-sim', '', [])).rejects.toMatchObject({
      message,
      reason: 'busy',
    });
  });

  it.each([
    ['gar keine Antwort', () => new Promise<Response>(() => undefined)],
    [
      'nur der Anfang einer Antwort',
      async () => new Response(new ReadableStream({ start: () => undefined })),
    ],
  ])('sagt, wenn der Service nicht antwortet: %s', async (_, answer) => {
    // Klemmt seine Platte, blieb jede Taste grau, und niemand erfuhr, worauf er wartet.
    vi.useFakeTimers();
    try {
      const fetchFn = vi.fn<typeof fetch>().mockImplementation(answer);
      const api = createProfileApi({ baseUrl: 'http://service.test', fetchFn });
      const requests = [
        api.list(),
        api.read('sim'),
        api.activate('sim', 'x', []),
        api.edit('x', []),
      ];
      const failures = requests.map((request) =>
        expect(request).rejects.toThrow(de.localErrors.unanswered),
      );
      await vi.advanceTimersByTimeAsync(15_000);
      await Promise.all(failures);
      // Sechs hängende Anfragen, und der Browser schickte keine siebte.
      const signals = fetchFn.mock.calls.map(([, init]) => init?.signal?.aborted);
      expect(signals).toEqual([true, true, true, true]);
    } finally {
      vi.useRealTimers();
    }
  });

  it('SAFETY: hält ein Profil nicht für geprüft, wenn unklar ist, wovor es warnt', async () => {
    const warnings = [{ id: 'a:x', path: 'x', message: 'Folge', confirmed: false }];
    const machine = { name: 'Meine Fräse', new: false, tools: 12, systems: ['g54'], proofs: 3 };
    const result = { v: 1, name: 'neu', valid: true, errors: [], warnings, machine };
    const fetchFn = vi.fn<typeof fetch>();
    const api = createProfileApi({ baseUrl: 'http://service.test', fetchFn });
    fetchFn.mockResolvedValueOnce(jsonResponse(result));
    await expect(api.validate('neu')).resolves.toMatchObject({ warnings });
    for (const broken of [
      undefined,
      null,
      ['Folge'],
      [{ path: 'x', message: 'Folge', confirmed: false }],
      // Ohne diese Angabe gälte sie als schon bestätigt oder nie.
      [{ id: 'a:x', path: 'x', message: 'Folge' }],
    ]) {
      fetchFn.mockResolvedValueOnce(jsonResponse({ ...result, warnings: broken }));
      await expect(api.validate('neu')).rejects.toThrow();
    }
    // Auch nicht, wenn unklar ist, wessen Nullpunkte danach gelten.
    for (const broken of [
      undefined,
      { ...machine, tools: '12' },
      { ...machine, systems: ['g53'] },
      { ...machine, proofs: undefined },
    ]) {
      fetchFn.mockResolvedValueOnce(jsonResponse({ ...result, machine: broken }));
      await expect(api.validate('neu')).rejects.toThrow();
    }
  });

  it('versteht jede Karte, die der Service erkennt', async () => {
    const fetchFn = vi.fn<typeof fetch>();
    const api = createProfileApi({ baseUrl: 'http://service.test', fetchFn });
    const detect = (board: unknown, matches: unknown = true) => {
      const controller = { type: 'mesa', board, card: '7I96S', matches, message: 'Da.' };
      const document = { v: 1, action: 'controller.detect', name: 'neu', controller };
      fetchFn.mockResolvedValueOnce(jsonResponse(document));
      return api.detect('neu');
    };
    for (const board of [...mesaBoards, null]) {
      await expect(detect(board)).resolves.toMatchObject({ controller: { board } });
    }
    await expect(detect('7i80')).rejects.toThrow();
    await expect(detect('7i95', 'ja')).rejects.toThrow();
  });
});
