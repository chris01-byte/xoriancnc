import { describe, expect, it } from 'vitest';

import { readFields, writeField } from '../src/state/profile-text';

const card = `[machine]
name = "Fräse"

[controller]
type = "mesa"
board = "7i95"
ip = "192.168.1.50"
`;

describe('Felder des Assistenten', () => {
  it.each([
    ['wie in der Vorlage', card],
    ['mit Zeilenenden von Windows', card.replaceAll('\n', '\r\n')],
    [
      'eingerückt, mit Kommentaren',
      card.replace('[controller]', '  [ controller ]  # Karte').replace('"mesa"', "'mesa' # 7i95"),
    ],
  ])('stehen im Text: %s', (_name, text) => {
    expect(readFields(text)).toEqual({
      machineName: 'Fräse',
      controller: 'mesa',
      mesaBoard: '7i95',
      mesaIp: '192.168.1.50',
    });
  });

  // Alles gültiges TOML für eine Karte. Der Assistent zeigte dazu „Simulator“ (B-217).
  it.each([
    ['Tabelle in einer Zeile', 'controller = { type = "mesa" }\n[machine]\nname = "F"\n'],
    ['Punkt im Namen', 'controller.type = "mesa"\n[machine]\nname = "F"\n'],
    ['Punkt nach Anführungszeichen', '"controller".type = "mesa"\n[machine]\nname = "F"\n'],
    ['Maschine in einer Zeile', 'machine = { name = "F" }\n[controller]\ntype = "mesa"\n'],
    ['Abschnitt in Anführungszeichen', card.replace('[controller]', '["controller"]')],
    ['Abschnitt in einfachen', card.replace('[controller]', "[ 'controller' ]")],
    ['Art in Anführungszeichen', card.replace('type =', '"type" =')],
    ['Karte in Anführungszeichen', card.replace('board =', "'board' =")],
    ['Name in Anführungszeichen', card.replace('name =', '"name" =')],
    ['dreifache Anführungszeichen', card.replace('"mesa"', '"""mesa"""')],
    ['Abschnitt in einem Text', `text = '''\n[controller]\ntype = "sim"\n'''\n${card}`],
    ['Zeichen, die nur TOML so schreibt', card.replace('Fräse', 'Fr\\U000000e4se')],
  ])('SAFETY: sagt, was es nicht lesen kann: %s', (_name, text) => {
    expect(readFields(text)).toBeNull();
  });

  it.each([
    ['nichts', ''],
    ['unbekannte Karte', '[controller]\nboard = "7i76"\n'],
    ['unbekannte Art', '[controller]\ntype = "mesaa"\nip = ""\n'],
    ['nur im Kommentar', '# controller = { type = "mesa" }\n[axes.x]\n"type" = "mesa"\n'],
  ])('SAFETY: rät nicht: %s', (_name, text) => {
    expect(readFields(text)).toEqual({
      machineName: '',
      controller: null,
      mesaBoard: null,
      mesaIp: '',
    });
  });

  it('SAFETY: macht aus einer 7i95 nie still eine 7i76E', () => {
    // „Simulator“ und zurück auf „Mesa“ trug die erste Karte der Liste und 192.168.1.121 ein.
    const back = writeField(writeField(card, 'controller', 'sim'), 'controller', 'mesa');
    expect(readFields(back)).toEqual({
      machineName: 'Fräse',
      controller: 'mesa',
      mesaBoard: null,
      mesaIp: '',
    });
    const chosen = writeField(writeField(back, 'mesaBoard', '7i96s'), 'mesaIp', '10.10.10.10');
    expect(readFields(chosen)).toMatchObject({ mesaBoard: '7i96s', mesaIp: '10.10.10.10' });
    expect(readFields(writeField(chosen, 'machineName', 'Neu'))?.machineName).toBe('Neu');
  });

  it('lassen beim Ändern den Kommentar in der Zeile stehen', () => {
    // Dort steht zum Beispiel, welche Karte im Schrank steckt.
    const noted = card
      .replace('"7i95"', '"7i95"  # Seriennummer 12')
      .replace('"Fräse"', "'Fräse #2'\t# die alte")
      .replace('"192.168.1.50"', '');
    const written = (
      [
        ['mesaBoard', '7i96s'],
        ['machineName', 'Fräse "3" $&'],
        ['mesaIp', '10.0.0.5'],
      ] as const
    ).reduce((text, [name, value]) => writeField(text, name, value), noted);
    expect(written).toBe(`[machine]
name = "Fräse \\"3\\" $&"\t# die alte

[controller]
type = "mesa"
board = "7i96s"  # Seriennummer 12
ip = "10.0.0.5"
`);
  });

  it('nehmen ein „TODO“ mit, denn hier hat gerade jemand gewählt', () => {
    // Sonst sperrte die Prüfung das Profil aus der Vorlage weiter, ohne dass noch etwas fehlte.
    const template = card.replace('"7i95"', '"7i95" # TODO 7i76e, 7i95 oder 7i96s\r');
    expect(writeField(template, 'mesaBoard', '7i76e')).toContain('board = "7i76e"\r\nip');
  });
});
