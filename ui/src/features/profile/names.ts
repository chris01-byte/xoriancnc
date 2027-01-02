import type { ProfileDescriptor } from '../../api/profile-api';

/** Macht aus „Meine Fräse 2“ den Namen meine-fraese-2. Was der Service annimmt, bleibt, wie es ist. */
export function toProfileName(value: string): string {
  if (/^[a-z][a-z0-9-]{0,63}$/.test(value)) return value;
  const name = value
    .normalize()
    .toLowerCase()
    .replace(/[äöüß]/g, (letter) => spelledOut[letter] ?? '')
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-|-$/g, '');
  if (name === '') return 'draft-maschine';
  return (/^[a-z]/.test(name) ? name : `draft-${name}`).slice(0, 64);
}

const spelledOut: Readonly<Record<string, string>> = { ä: 'ae', ö: 'oe', ü: 'ue', ß: 'ss' };

/** Nennt einen freien Namen für einen Entwurf, der aus diesem Profil entsteht. */
export function nextDraftName(
  sourceName: string,
  descriptors: readonly ProfileDescriptor[],
): string {
  const base = toProfileName(`draft-${sourceName.replace(/^draft-(.+?)(?:-\d+)?$/, '$1')}`);
  if (!descriptors.some((descriptor) => descriptor.name === base)) {
    return base;
  }
  for (let counter = 2; counter < 1000; counter += 1) {
    const candidate = toProfileName(`${base}-${counter}`);
    if (!descriptors.some((descriptor) => descriptor.name === candidate)) {
      return candidate;
    }
  }
  return toProfileName(`${base}-neu`);
}
