import { isRecord } from '../../api/protocol';

/** Ein Programm, das gerade jemand bearbeitet. */
export interface ProgramDraft {
  name: string;
  /** Womit das Bearbeiten begann. */
  original: string;
  text: string;
  /** In dieser Fassung ist es gespeichert, `null`, wenn gar nicht. Nur sie ersetzt „Speichern“. */
  version: string | null;
}

/** Ob das ein Entwurf ist, so wie ihn diese Fassung der Oberfläche versteht. */
export function isProgramDraft(value: unknown): value is ProgramDraft {
  return (
    isRecord(value) &&
    typeof value.name === 'string' &&
    typeof value.original === 'string' &&
    typeof value.text === 'string' &&
    (value.version === null || typeof value.version === 'string')
  );
}
