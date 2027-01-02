import { mesaBoards, type MesaBoard, type ProfileValues } from '../../api/profile-api';
import { isRecord } from '../../api/protocol';
import { formatMillimetres } from '../../i18n/format';

/** Liest eine Angabe, `undefined`, wenn sie fehlt. */
export function valueAt(values: ProfileValues, path: string): unknown {
  return path
    .split('.')
    .reduce<unknown>((at, name) => (isRecord(at) ? at[name] : undefined), values);
}

/** So steht eine Zahl im Feld. Zeiten stehen im Profil in Nanosekunden, im Feld in Mikrosekunden. */
export function numberText(value: unknown, perUnit = 1): string {
  return typeof value === 'number' ? formatMillimetres(value / perUnit) : '';
}

/** Ein Eingang oder Ausgang mit dem, was sonst noch dazu gehört. */
export interface Terminal {
  /** Eine Nummer, oder der Name einer Klemme für die Spindel. */
  number: number | string;
  contact?: 'normally_closed' | 'normally_open';
  inverted?: boolean;
}

/** Liest einen Eingang oder Ausgang, `null`, wenn dort nichts angeschlossen ist. */
export function terminalAt(values: ProfileValues, path: string): Terminal | null {
  const found = valueAt(values, path);
  if (!isRecord(found)) return null;
  const number = found.input ?? found.output;
  if (typeof number !== 'number' && typeof number !== 'string') return null;
  const { contact, inverted } = found;
  return {
    number,
    ...(contact === 'normally_closed' || contact === 'normally_open' ? { contact } : {}),
    ...(typeof inverted === 'boolean' ? { inverted } : {}),
  };
}

/** Ob das Profil eine echte Karte beschreibt. Dann gehören Klemmen und Antriebe dazu. */
export function hasCard(values: ProfileValues): boolean {
  return valueAt(values, 'controller.type') === 'mesa';
}

export function boardOf(values: ProfileValues): MesaBoard | null {
  const board = valueAt(values, 'controller.board');
  return mesaBoards.find((known) => known === board) ?? null;
}

/** Diese Ausgänge haben auf der Karte einen Namen statt einer Nummer. */
export const namedOutputs: Partial<Record<MesaBoard, readonly string[]>> = {
  '7i76e': ['spinena', 'spindir'],
};
