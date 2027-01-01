import { describe, expect, it } from 'vitest';

import commonSchema from '../../docs/api/common.schema.json';
import eventSchema from '../../docs/api/event.schema.json';
import probeSchema from '../../docs/api/probe.schema.json';
import toolSchema from '../../docs/api/tool.schema.json';
import zeroSchema from '../../docs/api/zero.schema.json';
import { parseProgramCheck } from '../src/api/program-check';
import {
  isToolTable,
  parseServerDocument,
  probingKinds,
  readNetwork,
  runModes,
  statusFieldNames,
  toolTypes,
  type StatusFields,
} from '../src/api/protocol';
import { de } from '../src/i18n/de';
import {
  apiEvent,
  baseStatus,
  fullStatus,
  parsed,
  pendingToolChange,
  programCheck,
  statusDelta,
  withProgram,
  withResult,
} from './fixtures';

describe('Vertrag', () => {
  it.each([
    ['mode', 'dry_run'],
    ['mode', undefined],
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

  it('SAFETY: nimmt eine Werkzeugtabelle nur mit ihrem Stand und allen Abweichungen', () => {
    // Ohne ihren Stand ließe sich nicht mehr sagen, von welcher Tabelle jemand ausging.
    const table = { revision: 1, checksum: 'c', tools: [], deviations: [] };
    expect(isToolTable(table)).toBe(true);
    for (const name of Object.keys(table)) {
      expect(isToolTable({ ...table, [name]: undefined }), name).toBe(false);
    }
  });

  it('kennt für jeden Ablehnungsgrund des Vertrags einen Text', () => {
    for (const reason of commonSchema.$defs.rejection_reason.enum) {
      expect(de.commandReasons).toHaveProperty(reason);
    }
  });

  it('kennt jeden Antastablauf, jede Art von Werkzeug und jede Ursache aus dem Vertrag', () => {
    expect(probingKinds).toEqual(probeSchema.$defs.kind.enum);
    expect(Object.keys(de.probing.kinds).sort()).toEqual([...probingKinds].sort());
    expect([...toolTypes].sort()).toEqual([...toolSchema.$defs.tool_type.enum].sort());
    const causes = Object.keys(de.origins.causes);
    expect(causes.sort()).toEqual([...zeroSchema.$defs.zero_cause.properties.kind.enum].sort());
  });

  it('kennt jede Laufart aus dem Vertrag', () => {
    expect(runModes).toEqual(commonSchema.$defs.run_mode.enum);
    const [held] = commonSchema.$defs.z_lock.anyOf;
    expect(held!.required).toEqual(['machine_mm', 'program_tool']);
  });

  it.each([
    [null, true],
    [{ machine_mm: -0.5, program_tool: 0 }, true],
    [{ machine_mm: 0 }, false],
    [{ machine_mm: null, program_tool: 2 }, false],
    [{ machine_mm: 0, program_tool: 'T2' }, false],
    [false, false],
  ])('SAFETY: weiß sonst nicht, ob Z gesperrt ist (%o)', (z_lock, isReadable) => {
    // „Nicht gesperrt“ wäre geraten.
    const message = parsed(statusDelta(1, { z_lock } as object));
    expect(message.unreadable).toEqual(isReadable ? [] : ['z_lock']);
    expect('z_lock' in message.data).toBe(isReadable);
  });

  it('kennt jedes Feld zum Antasten aus dem Vertrag', () => {
    const { result, state } = probeSchema.$defs;
    const { probing } = withResult();
    expect(Object.keys(probing).sort()).toEqual([...state.required].sort());
    expect(Object.keys(probing.result!).sort()).toEqual([...result.required].sort());
    for (const name of ['probe', 'toolsetter'] as const) {
      const [feeler] = state.properties[name].anyOf;
      expect(Object.keys(probing[name]!).sort()).toEqual([...feeler!.required!].sort());
    }
    expect(parsed(fullStatus(withResult()))).toMatchObject({ data: { probing }, unreadable: [] });
  });

  it.each<[string, (probing: StatusFields['probing']) => object]>([
    ['ein Ergebnis ohne Kennung', ({ result }) => ({ result: { ...result, result_id: 5 } })],
    ['einen Ablauf, den es nicht gibt', ({ result }) => ({ result: { ...result, kind: 'boss' } })],
    ['eine leere Stelle', ({ result }) => ({ result: { ...result, spot: {} } })],
    ['eine Stelle ohne Zahl', ({ result }) => ({ result: { ...result, spot: { x: null } } })],
    ['eine vierte Achse', ({ result }) => ({ result: { ...result, spot: { x: 1, a: 2 } } })],
    ['eine Länge, die keine ist', ({ result }) => ({ result: { ...result, length_mm: '5' } })],
    ['einen Taster ohne Nummer', ({ probe }) => ({ probe: { ...probe, tool: undefined } })],
    ['ein Signal, das keines ist', ({ probe }) => ({ probe: { ...probe, tripped: 'nein' } })],
    ['ungeprüft statt geprüft', ({ probe }) => ({ probe: { ...probe, proven: undefined } })],
    [
      'eine Schneide nach irgendwo',
      ({ toolsetter }) => ({ toolsetter: { ...toolsetter, tooth_direction: 'links' } }),
    ],
    ['eine Grenze, die keine ist', () => ({ jog_limit_mm_min: '1860' })],
    ['einen Finger, der etwas berührt', () => ({ touching: 'finger' })],
    ['niemanden, der etwas berührt', () => ({ touching: undefined })],
    ['eine Richtung, die es nicht gibt', () => ({ directions: { x: 'left' } })],
    ['eine Richtung in Z', () => ({ directions: { z: 'minus' } })],
    ['gar keine Richtungen', () => ({ directions: null })],
  ])('SAFETY: glaubt beim Antasten nicht an %s', (_case, change) => {
    const { probing } = withResult();
    const broken = { ...probing, ...change(probing) };
    expect(parsed(statusDelta(1, { probing: broken } as object)).unreadable).toEqual(['probing']);
  });

  it.each([
    [{ tool: 2, zeroed_length_mm: 50, length_mm: 41 }, true],
    [{ tool: 2, zeroed_length_mm: '50', length_mm: 41 }, false],
    [{ tool: 2, zeroed_length_mm: 50 }, false],
    [{ tool: -2, zeroed_length_mm: 50, length_mm: 41 }, false],
    [undefined, false],
  ])('SAFETY: zeigt keinen Istwert ohne zu wissen, ob er stimmt (%o)', (z_doubt, isReadable) => {
    const position = { ...baseStatus.position, z_doubt };
    const message = parsed(statusDelta(1, { position } as object));
    expect(message.unreadable).toEqual(isReadable ? [] : ['position']);
  });

  it('kennt jedes Feld einer Meldung aus dem Vertrag', () => {
    const event = { ...apiEvent(1), original: 'joint 0 following error', data: { a: 1 } };
    expect(Object.keys(event).sort()).toEqual(Object.keys(eventSchema.properties).sort());
    expect(parseServerDocument(event)).toEqual(event);
    expect(parseServerDocument({ ...event, original: 5 })).toMatchObject({ original: undefined });
  });

  it('kennt für jede Art von Meldung aus dem Vertrag eine Überschrift', () => {
    const names = eventSchema.properties.name.enum.filter((name) => name !== 'message');
    for (const name of names) expect(de.eventName).toHaveProperty(name);
  });

  it('SAFETY: glaubt keinen Achsdaten, mit denen sich nicht rechnen lässt', () => {
    const { x } = baseStatus.axes;
    for (const change of [
      { max_velocity_mm_min: 0 },
      { max_velocity_mm_min: undefined },
      { homing: { sequence: -1, direction: 'plus' } },
      { homing: { sequence: 0, direction: 'links' } },
      { travel_max_mm: null },
    ]) {
      const axes = { ...baseStatus.axes, x: { ...x, ...change } };
      expect(parsed(statusDelta(1, { axes } as object)).unreadable).toEqual(['axes']);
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
    ['mit fremder Rolle', { data: { ...baseStatus, access: { ...baseStatus.access, role: 'x' } } }],
  ])('nimmt keinen ersten Status %s', (_case, change) => {
    expect(parseServerDocument({ ...fullStatus(), ...change })).toBeNull();
  });

  it.each<[string, unknown]>([
    ['einem Zustand, den sie nicht kennt', { state: 'paused', address: null, cause: null }],
    ['einer Adresse, die keine ist', { state: 'open', address: 8443, cause: null }],
    ['einer Ursache, die keine ist', { state: 'failed', address: null, cause: ['x'] }],
    ['nichts über das Netz', undefined],
  ])('SAFETY: behält alle Werte und „Stopp“ bei %s', (_case, network) => {
    // Eine Seite, die ein Update überdauert, verstand sonst keinen Status mehr und begann immer neu.
    const access = { role: 'operator', network } as unknown as StatusFields['access'];
    const status = parsed(fullStatus({ ...baseStatus, access }));
    expect(status.data.position).toEqual(baseStatus.position);
    expect(status.unreadable).toEqual([]);
    expect(readNetwork(access)).toBeNull();
    expect(readNetwork(baseStatus.access)).toEqual(baseStatus.access.network);
  });

  it.each<[string, object]>([
    ['ohne Kennung', { check_id: undefined }],
    ['mit unbekannter Laufart', { mode: 'dry_run' }],
    ['ohne Angabe zum ersten Schnitt', { first_cut: undefined }],
    ['mit halbem ersten Schnitt', { first_cut: { x_mm: 5 } }],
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
