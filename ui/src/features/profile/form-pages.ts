import type { ProfileValidationError } from '../../api/profile-api';
import { de } from '../../i18n/de';
import { missing, type ProfileForm } from './use-profile-form';
import { hasCard } from './values';

/** Die Seiten zum Ausfüllen, in ihrer Reihenfolge. */
export const formPages = [
  'machine',
  'axes',
  'drives',
  'switches',
  'homing',
  'spindle',
  'feelers',
  'extras',
] as const;
export type FormPageId = (typeof formPages)[number];

/** Zu welcher Seite eine Stelle im Profil gehört. */
export function pageOf(path: string): FormPageId {
  const [section, , part] = path.split('.');
  switch (section) {
    case 'axes':
      if (part === 'drive') return 'drives';
      if (part === 'switches') return 'switches';
      return part === 'homing' ? 'homing' : 'axes';
    case 'spindle':
      return 'spindle';
    case 'probe':
    case 'toolsetter':
      return 'feelers';
    case 'coolant':
    case 'parking':
      return 'extras';
    default:
      return 'machine';
  }
}

/** Ob eine Seite fertig ist. Ohne Karte gibt es weder Antriebe noch Schalter. */
export function stateOfPage(
  form: ProfileForm,
  page: FormPageId,
): keyof typeof de.profile.pageState {
  const isUnused = (page === 'drives' || page === 'switches') && !hasCard(form.values);
  if (isUnused) return 'unused';
  const here = form.problems.filter((problem) => pageOf(problem.path) === page);
  if (here.length === 0) return 'done';
  return here.every(isMissing) ? 'missing' : 'wrong';
}

export const isMissing = (problem: ProfileValidationError) => problem.found === missing;
