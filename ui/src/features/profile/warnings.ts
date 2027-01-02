import type { ProfileValidation, ProfileWarning } from '../../api/profile-api';

/** Nennt die Warnungen, zu denen der Bediener noch etwas sagen muss. */
export function openWarnings(
  validation: ProfileValidation,
  read: readonly string[],
  isSameMachine: boolean | null,
): readonly ProfileWarning[] {
  return validation.warnings.filter((warning) =>
    warning.asks_for_identity
      ? isSameMachine === null
      : !warning.confirmed && !read.includes(warning.id),
  );
}

/** Ob ein geprüftes Profil gilt und zu jeder seiner Warnungen etwas gesagt ist. */
export function canActivate(
  validation: ProfileValidation | null,
  read: readonly string[],
  isSameMachine: boolean | null,
): boolean {
  return (
    validation !== null &&
    validation.valid &&
    openWarnings(validation, read, isSameMachine).length === 0
  );
}
