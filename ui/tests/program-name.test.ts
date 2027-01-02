import { describe, expect, it } from 'vitest';

import commonSchema from '../../docs/api/common.schema.json';
import { toProgramName } from '../src/features/program/program-name';

describe('Name eines Programms', () => {
  const allowed = new RegExp(commonSchema.$defs.program_name.pattern);

  it.each([
    ['teil.ngc', 'teil.ngc'],
    ['1001.nc', '1001.nc'],
    ['op10-.nc', 'op10-.nc'],
    ['teil-', 'teil-'],
    ['Halter oben.nc', 'Halter-oben.nc'],
    ['Größe Ö-Ring (neu).ngc', 'Groesse-Oe-Ring-neu.ngc'],
    ['café  №5.ngc', 'cafe-5.ngc'],
    ['.versteckt.ngc', 'versteckt.ngc'],
    // Am Tablet hängt oft ein Leerzeichen daran, und das Programm endete auf „.nc-“.
    ['Halter.nc ', 'Halter.nc'],
    ['Halter (neu)', 'Halter-neu'],
    ['../../etc/passwd', 'etc-passwd'],
    ['---', 'programm'],
    ['', 'programm'],
    ['äöü', 'aeoeue'],
    ['部品.ngc', 'ngc'],
    [`${'a'.repeat(200)}.ngc`, `${'a'.repeat(124)}.ngc`],
  ])('macht aus „%s“ einen, den der Service nimmt', (fileName, name) => {
    expect(toProgramName(fileName)).toBe(name);
    expect(name).toMatch(allowed);
    // Ein guter bleibt, wie er ist.
    expect(toProgramName(name)).toBe(name);
  });
});
