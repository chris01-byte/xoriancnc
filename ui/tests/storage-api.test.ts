import { File as RealFile } from 'node:buffer';

import { afterAll, beforeAll, describe, expect, it, vi } from 'vitest';

import { createStorageApi } from '../src/api/storage-api';
import { de } from '../src/i18n/de';
import { plan, stick } from './fake-storage';

function service(answer: Response | Error) {
  const fetchFn = vi.fn<typeof fetch>(() =>
    answer instanceof Error ? Promise.reject(answer) : Promise.resolve(answer),
  );
  const api = createStorageApi({
    accessToken: () => 'token-1',
    baseUrl: 'http://127.0.0.1:8400/',
    fetchFn,
  });
  const asked = () => {
    const [url, request] = fetchFn.mock.calls[0]!;
    return { url, ...request };
  };
  return { api, asked };
}

const json = (document: unknown, status = 200) => Response.json(document, { status });

describe('StorageApi', () => {
  // Der Browser aus jsdom versteht den Inhalt einer Antwort von Node nicht.
  beforeAll(() => void vi.stubGlobal('File', RealFile));
  afterAll(() => void vi.unstubAllGlobals());

  it('lädt eine Sicherung unter dem Namen, den der Service ihr gibt', async () => {
    const name = 'Fraese-2027-01-02-101500.xoriancnc.tar.gz';
    const { api, asked } = service(
      new Response('inhalt', {
        headers: { 'Content-Disposition': `attachment; filename="${name}"` },
      }),
    );

    const file = await api.backup();

    expect(file.name).toBe(name);
    expect(await file.text()).toBe('inhalt');
    expect(asked()).toMatchObject({
      url: 'http://127.0.0.1:8400/api/v1/backup',
      headers: { 'X-Xorian-Access': 'token-1' },
    });
  });

  it('lässt eine Sicherung prüfen und führt genau diesen Plan aus', async () => {
    const check = service(json({ v: 1, ...plan }));
    const file = new File(['x'], 'egal.tar.gz');

    expect(await check.api.check(file)).toMatchObject(plan);
    expect(check.asked()).toMatchObject({ body: file, method: 'POST' });

    const restore = service(json({ v: 1, kept_as: 'davor.xoriancnc.tar.gz' }, 202));
    expect(await restore.api.restore('plan-1')).toBe('davor.xoriancnc.tar.gz');
    expect(restore.asked()).toMatchObject({
      url: 'http://127.0.0.1:8400/api/v1/restore',
      body: '{"v":1,"plan_id":"plan-1"}',
      method: 'POST',
    });
  });

  it('holt eine Datei aus einem Ordner auf dem Stick', async () => {
    const { api, asked } = service(new Response('G0 X0\n'));

    const file = await api.readFromStick('sda1', 'teile für Jan/50 % mehr.ngc');

    expect(file.name).toBe('50 % mehr.ngc');
    expect(asked().url).toBe(
      'http://127.0.0.1:8400/api/v1/sticks/sda1/files/teile%20f%C3%BCr%20Jan/50%20%25%20mehr.ngc',
    );
  });

  it('schreibt eine Datei auf den Stick', async () => {
    const written = { v: 1, file: { path: 'a.jsonl', size_bytes: 1, modified_at: 'x' } };
    const { api, asked } = service(json(written, 201));
    const file = new File(['x'], 'a.jsonl');

    await api.writeToStick('sda1', file);

    expect(asked()).toMatchObject({ body: file, method: 'PUT' });
    expect(asked().url).toBe('http://127.0.0.1:8400/api/v1/sticks/sda1/files/a.jsonl');
  });

  it('liest, was auf den Sticks liegt', async () => {
    expect(await service(json({ v: 1, sticks: [stick] })).api.sticks()).toEqual([stick]);
  });

  it('zeigt den Grund des Service', async () => {
    const refusal = { v: 1, reason: 'wrong_mode', message: 'Die Maschine ist noch eingeschaltet.' };
    const { api } = service(json(refusal, 409));

    await expect(api.restore('plan-1')).rejects.toThrow('Die Maschine ist noch eingeschaltet.');
  });

  it('sagt es, wenn die Verbindung fehlt', async () => {
    const { api } = service(new TypeError('failed'));

    await expect(api.backup()).rejects.toThrow(de.localErrors.connectionLost);
  });

  it.each([
    ['kein JSON', new Response('<html>')],
    ['eine andere Fassung', json({ ...plan, v: 2 })],
    ['ein unbekannter Bereich', json({ v: 1, ...plan, changes: [{ area: 'x', new: [] }] })],
    ['unbekannte Nachweise', json({ v: 1, ...plan, proofs: 'vielleicht' })],
    ['kein Profil', json({ v: 1, ...plan, active_profile: null })],
  ])('zeigt nie einen Plan, den es nicht versteht: %s', async (_, answer) => {
    await expect(service(answer).api.check(new Blob())).rejects.toThrow(
      de.localErrors.invalidServiceResponse,
    );
  });
});
