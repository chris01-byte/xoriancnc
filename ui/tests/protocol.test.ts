import { describe, expect, it } from 'vitest';

import commonSchema from '../../docs/api/common.schema.json';
import { parseProgramCheck } from '../src/api/program-check';
import { parseServerDocument, statusFieldNames, type StatusFields } from '../src/api/protocol';
import { de } from '../src/i18n/de';
import {
  baseStatus,
  fullStatus,
  parsed,
  pendingToolChange,
  programCheck,
  statusDelta,
  withProgram,
} from './fixtures';

describe('Vertrag', () => {
  it.each([
    ['path_index', -1],
    ['path_index', undefined],
    ['checksum', undefined],
    ['loaded_at', 5],
    ['source', 'gone'],
    ['progress', 1.5],
  ])('hält program.%s = %s für unlesbar, den Rest aber nicht', (name, value) => {
    const { program, ...others } = withProgram({ path_index: 3 });
    expect(parsed(fullStatus({ ...others, program }))).toMatchObject({
      data: { ...others, program },
      unreadable: [],
    });

    const broken = { ...others, program: { ...program, [name]: value } };
    const message = parsed(fullStatus(broken as StatusFields));
    expect(message.data).toEqual(others);
    expect(message.unreadable).toEqual(['program']);
  });

  it('SAFETY: findet in keinem Feld etwas, das der Vertrag nicht erlaubt', () => {
    for (const name of statusFieldNames) {
      for (const value of ['x', 5.5, [7], { a: 1 }, true]) {
        if (name === 'feed_rate_set' && value === 5.5) continue;
        if (name === 'tool_table_checksum' && value === 'x') continue;
        const document = statusDelta(1, { [name]: value });
        expect(parsed(document), `${name}: ${JSON.stringify(value)}`).toMatchObject({
          data: {},
          unreadable: [name],
        });
      }
    }
  });

  it('kennt für jeden Ablehnungsgrund des Vertrags einen Text', () => {
    for (const reason of commonSchema.$defs.rejection_reason.enum) {
      expect(de.commandReasons).toHaveProperty(reason);
    }
  });

  it('SAFETY: zeigt keinen Werkzeugwechsel, bei dem offen ist, was für die Spindel gilt', () => {
    const waiting = (change: object) =>
      parsed(statusDelta(1, { pending: [{ ...pendingToolChange, ...change }] })).unreadable;

    expect(waiting({})).toEqual([]);
    expect(waiting({ spindle_at_rest: null })).toEqual([]);
    expect(waiting({ spindle_at_rest: undefined })).toEqual(['pending']);
    expect(waiting({ tool: { tool: 2 } })).toEqual(['pending']);
  });

  it.each<[string, object]>([
    ['ohne Zeit', { sent_at: undefined }],
    ['ohne Nummer', { seq: undefined }],
    ['ohne Rolle', { data: { ...baseStatus, access: undefined } }],
  ])('nimmt keinen ersten Status %s', (_case, change) => {
    expect(parseServerDocument({ ...fullStatus(), ...change })).toBeNull();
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
    ['mit unlesbarer Zahl der Werkzeugwechsel', { tool_changes: '3' }],
    ['mit halben Werkzeugwechseln', { tool_changes: 1.5 }],
    ['mit weniger als keinem Werkzeugwechsel', { tool_changes: -1 }],
  ])('SAFETY: nimmt keine Startprüfung %s', (_case, change) => {
    expect(parseProgramCheck(programCheck)).toEqual(programCheck);
    expect(
      parseProgramCheck({
        ...programCheck,
        axes: null,
        tool_changes: null,
        estimated_seconds: null,
      }),
    ).not.toBeNull();

    expect(parseProgramCheck({ ...programCheck, ...change })).toBeNull();
  });
});
