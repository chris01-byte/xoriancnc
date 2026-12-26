import type { StatusFields } from '../api/protocol';
import { de, interpolate } from '../i18n/de';
import { formatMoment } from '../i18n/format';

/** Sagt, wenn die gespeicherte Datei nicht mehr die ist, die LinuxCNC geöffnet hat. */
export function SourceNotice({ program }: { program: StatusFields['program'] | null }) {
  if (program?.name == null || program.loaded_at === null || program.source === null) return null;
  if (program.source === 'unchanged') return null;
  const { loaded_at, source } = program;
  return (
    <p className="note" data-tone="caution" role="status">
      {interpolate(de.source[source], { moment: formatMoment(loaded_at) })}
    </p>
  );
}
