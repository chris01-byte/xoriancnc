const spelledOut: Readonly<Record<string, string>> = { ä: 'ae', ö: 'oe', ü: 'ue', ß: 'ss' };

/** So lang darf ein Name nach `common.schema.json#/$defs/program_name` sein. */
const longest = 128;

/** Solche nimmt der Service (`program_name` im Vertrag). */
const accepted = /^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$/;

/**
 * Macht aus dem Namen einer Datei einen, den der Service nimmt. Ein solcher bleibt, wie er ist.
 *
 * „Halter oben.nc“ heißt es im CAM oft, und der Service lehnt Leerzeichen und Umlaute ab.
 */
export function toProgramName(fileName: string): string {
  if (accepted.test(fileName)) return fileName;
  const name = fileName
    .trim()
    .normalize('NFC')
    .replace(/[äöüß]/g, (letter) => spelledOut[letter] ?? '')
    .replace(/[ÄÖÜ]/g, (letter) => {
      const [first = '', rest = ''] = spelledOut[letter.toLowerCase()] ?? '';
      return first.toUpperCase() + rest;
    })
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '')
    .replace(/[^A-Za-z0-9._-]+/g, '-')
    .replace(/^[._-]+/, '')
    .replace(/-+(?=\.|$)/g, '');
  const [, stem = '', ending = ''] = /^(.*?)(\.[^.]*)?$/.exec(name) ?? [];
  return `${stem.slice(0, longest - ending.length) || 'programm'}${ending}`;
}
