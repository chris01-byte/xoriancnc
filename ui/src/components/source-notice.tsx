import type { StatusData } from '../api/protocol';
import type { CommandSender } from '../features/setup/use-continuous-jog';
import { de, interpolate } from '../i18n/de';
import { formatMoment } from '../i18n/format';
import { TouchButton } from './touch-button';

interface SourceNoticeProps {
  canLoad: boolean;
  program: StatusData['program'] | null;
  sendCommand: CommandSender;
}

/** Sagt, wenn die gespeicherte Datei nicht mehr die ist, die LinuxCNC geöffnet hat. */
export function SourceNotice({ canLoad, program, sendCommand }: SourceNoticeProps) {
  if (program?.name == null || program.loaded_at === null || program.source === null) return null;
  if (program.source === 'unchanged') return null;
  const { loaded_at, name, source } = program;
  return (
    <div className="source-notice" role="status">
      <p>{interpolate(de.source[source], { moment: formatMoment(loaded_at) })}</p>
      {source === 'changed' ? (
        <TouchButton
          disabled={!canLoad}
          // Eine Ablehnung steht bei den Meldungen.
          onClick={() => void sendCommand('program.load', { name }).catch(() => undefined)}
        >
          {de.source.reload}
        </TouchButton>
      ) : null}
    </div>
  );
}
