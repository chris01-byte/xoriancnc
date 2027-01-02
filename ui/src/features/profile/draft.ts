import { isCount, isRecord } from '../../api/protocol';
import { formPages, type FormPageId } from './form-pages';

/**
 * Was die Ansicht zeigt: die Liste, das Profil im Editor auf drei Arten, die Inbetriebnahme oder die
 * Sicherung.
 */
const pages = ['list', 'form', 'expert', 'check', 'commissioning', 'backup'] as const;
export type Page = (typeof pages)[number];

/** Das Profil im Editor. */
export interface ProfileDraft {
  page: Page;
  formPage: FormPageId;
  name: string;
  /** Wie viele schon geöffnet waren. Eine späte Antwort gehört vielleicht zu einem davor. */
  opened: number;
  /** Was davon beim Service liegt, und unter welchem Namen, wenn es ein Entwurf ist. */
  stored: Stored;
  /** Was die Seite davon gespeichert hat, auch wenn die Antwort noch aussteht oder verloren ging. */
  sent: readonly Stored[];
  text: string;
}

export interface Stored {
  name: string | null;
  text: string;
}

/** Ob das ein Entwurf ist, so wie ihn diese Fassung der Oberfläche versteht. */
export function isProfileDraft(value: unknown): value is ProfileDraft {
  return (
    isRecord(value) &&
    pages.includes(value.page as Page) &&
    formPages.includes(value.formPage as FormPageId) &&
    typeof value.name === 'string' &&
    isCount(value.opened) &&
    isStored(value.stored) &&
    Array.isArray(value.sent) &&
    value.sent.every(isStored) &&
    typeof value.text === 'string'
  );
}

function isStored(value: unknown): value is Stored {
  return (
    isRecord(value) &&
    (value.name === null || typeof value.name === 'string') &&
    typeof value.text === 'string'
  );
}
