import type { StatusData } from '../api/protocol';
import { de } from '../i18n/de';
import { Pane } from './pane';

/** Diese beiden ändern, wohin dieselbe Zeile fährt. */
const surprising: Record<string, string> = {
  G20: de.program.inches,
  G91: de.program.relative,
};

/** Welche G-Funktionen gerade gelten. Zoll und relative Maße fallen auf. */
export function ModesPanel({ gcodes }: { gcodes: StatusData['active_gcodes'] }) {
  return (
    <Pane className="modes" title={de.program.modes}>
      <p>
        {gcodes === undefined || gcodes.length === 0
          ? de.common.unknown
          : gcodes.map((code) =>
              surprising[code] === undefined ? (
                <span key={code}>{code}</span>
              ) : (
                <mark key={code} title={surprising[code]}>
                  {code}
                </mark>
              ),
            )}
      </p>
    </Pane>
  );
}
