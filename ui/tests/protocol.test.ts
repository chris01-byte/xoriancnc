import { describe, expect, it } from 'vitest';

import { parseProgramCheck } from '../src/api/program-check';
import { parseServerDocument } from '../src/api/protocol';
import { fullStatus, programCheck, withProgram } from './fixtures';

describe('Vertrag', () => {
  it.each([
    ['path_index', -1],
    ['path_index', undefined],
    ['checksum', undefined],
    ['loaded_at', 5],
    ['source', 'gone'],
    ['progress', 1.5],
  ])('nimmt keinen Status mit program.%s = %s', (name, value) => {
    const status = withProgram({ path_index: 3 });
    expect(parseServerDocument(fullStatus(0, status))).not.toBeNull();

    const broken = { ...status, program: { ...status.program, [name]: value } };
    expect(parseServerDocument(fullStatus(0, broken))).toBeNull();
  });

  it.each<[string, object]>([
    ['ohne Kennung', { check_id: undefined }],
    [
      'mit unbekanntem Schweregrad',
      { findings: [{ code: 'x', severity: 'x', message: '', line: null }] },
    ],
    ['mit halbem Fahrbereich', { axes: { x: programCheck.axes?.x } }],
    ['ohne Nullpunkt', { origin: { ...programCheck.origin, wcs: 'g60' } }],
    ['mit unlesbarer Werkzeugliste', { tools: [{ tool: 1 }] }],
    ['mit unendlicher Dauer', { estimated_seconds: Infinity }],
  ])('SAFETY: nimmt keine Startprüfung %s', (_case, change) => {
    expect(parseProgramCheck(programCheck)).toEqual(programCheck);
    expect(
      parseProgramCheck({ ...programCheck, axes: null, estimated_seconds: null }),
    ).not.toBeNull();

    expect(parseProgramCheck({ ...programCheck, ...change })).toBeNull();
  });
});
