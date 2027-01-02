import { useMemo, useState } from 'react';

import { GCodeLine } from './gcode-line';

/** Dieselbe Höhe hat eine Zeile im Editor, siehe `--code-line` in tokens.css. */
export const lineHeightPx = 26;
/** Gezeichnet wird in Schritten von so vielen Zeilen, damit nicht jedes Rollen neu zeichnet. */
const step = 20;
const linesBefore = 30;
/** Mehr, als in die höchste Anzeige passen, samt Rand in beide Richtungen. */
const drawnLines = 100;

interface ProgramSourceProps {
  activeLine: number | null;
  source: string;
}

/**
 * Zeigt den unveränderten Text mit seinen Zeilennummern.
 *
 * SAFETY: Only the visible part exists in the page, of long lines only the beginning. A program of
 * 1 MiB otherwise froze the browser for minutes, and with it the stop button (B-44).
 */
export function ProgramSource({ activeLine, source }: ProgramSourceProps) {
  const lines = useMemo(() => source.split(/\r?\n/), [source]);
  const [top, setTop] = useState(0);
  const first = Math.max(0, Math.min(top - linesBefore, lines.length - drawnLines));
  const drawn = lines.slice(first, first + drawnLines);
  const after = lines.length - first - drawn.length;

  return (
    <div
      className="code-listing"
      onScroll={({ currentTarget }) =>
        setTop(Math.floor(currentTarget.scrollTop / lineHeightPx / step) * step)
      }
    >
      <ol
        className="blocks"
        style={{ paddingTop: first * lineHeightPx, paddingBottom: after * lineHeightPx }}
      >
        {drawn.map((line, index) => {
          const number = first + index + 1;
          return (
            <li aria-current={number === activeLine || undefined} key={number}>
              <GCodeLine number={number} text={line} />
            </li>
          );
        })}
      </ol>
    </div>
  );
}
