import { axes, type Axis } from '../../api/protocol';
import { de } from '../../i18n/de';

/** So heißt eine Stelle im Profil für jemanden, der das Dateiformat nicht kennt. */
export function labelOf(path: string): string {
  const [section = '', axis = ''] = path.split('.');
  const isAxis = section === 'axes' && axes.some((known) => known === axis);
  const general = isAxis ? path.replace(/^axes\.[xyz]/, 'axes.*') : path;
  const names: Readonly<Record<string, string>> = de.profile.fields;
  // Nennt die Prüfung etwas darunter, etwa den Kontakt eines Eingangs, gehört es zu diesem Feld.
  let known = general;
  while (names[known] === undefined && known.includes('.')) {
    known = known.slice(0, known.lastIndexOf('.'));
  }
  const name = names[known] ?? path;
  // „Gibt nach um“ gibt es beim Taster und beim Messtaster.
  const [, place] =
    Object.entries(de.profile.places).find(([at]) => known.startsWith(`${at}.`)) ?? [];
  const owner = isAxis ? de.axis[axis as Axis] : place;
  return owner === undefined ? name : `${owner}: ${name}`;
}
