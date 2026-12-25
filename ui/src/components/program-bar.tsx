import type { StatusFields } from '../api/protocol';
import { de } from '../i18n/de';
import { formatDuration } from '../i18n/format';

/** Das geladene Programm und wie weit es ist. Steht in jeder Ansicht in der Kopfzeile. */
export function ProgramBar({ program }: { program: StatusFields['program'] | null }) {
  const { line, name, progress, remaining_paused, remaining_seconds, single_block, total_lines } =
    program ?? {};
  const percent = progress == null ? null : Math.round(progress * 100);
  return (
    <div className="program-bar">
      <strong className="program-bar__name">
        {program === null ? de.common.unknown : (name ?? de.execute.noProgram)}
      </strong>
      {single_block === true ? (
        <span className="program-bar__mode">{de.execute.singleBlock}</span>
      ) : null}
      {program === null || name == null ? null : (
        <dl>
          <div>
            <dt>{de.execute.state}</dt>
            <dd>{de.programState[program.state]}</dd>
          </div>
          <div>
            <dt>{de.execute.line}</dt>
            <dd>
              {line == null || total_lines == null ? de.common.unknown : `${line} / ${total_lines}`}
            </dd>
          </div>
          <div>
            <dt>{remaining_paused === true ? de.execute.remainingPaused : de.execute.remaining}</dt>
            <dd>
              {remaining_seconds == null ? de.common.unknown : formatDuration(remaining_seconds)}
            </dd>
          </div>
          <div>
            <dt>{de.execute.progress}</dt>
            <dd>{percent === null ? de.common.unknown : `${percent} %`}</dd>
          </div>
        </dl>
      )}
      <progress aria-label={de.execute.progress} max={1} value={progress ?? 0} />
    </div>
  );
}
