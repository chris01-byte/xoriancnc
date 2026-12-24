import { useMemo, useState } from 'react';

const lineHeightPx = 22;
/** Gezeichnet wird in Schritten von so vielen Zeilen, damit nicht jedes Scrollen neu zeichnet. */
const step = 20;
const linesBefore = 30;
/** Mehr, als in die höchste Anzeige passen, samt Rand in beide Richtungen. */
const drawnLines = 100;
/** LinuxCNC liest keine Zeile über 252 Zeichen. */
const drawnCharacters = 300;

/**
 * Rendert den unveränderten Text mit seinen physischen Zeilennummern.
 *
 * SAFETY: Only the visible part exists in the page, of long lines only the beginning. A program of
 * 1 MiB otherwise froze the browser for minutes, and with it the stop button (B-44).
 */
export function ProgramSource({
  activeLine,
  source,
}: {
  activeLine: number | null;
  source: string;
}) {
  const lines = useMemo(() => source.split(/\r?\n/), [source]);
  const [top, setTop] = useState(0);
  const first = Math.max(0, Math.min(top - linesBefore, lines.length - drawnLines));
  const drawn = lines.slice(first, first + drawnLines);
  const after = lines.length - first - drawn.length;

  return (
    <div
      className="program-source__lines"
      onScroll={({ currentTarget }) =>
        setTop(Math.floor(currentTarget.scrollTop / lineHeightPx / step) * step)
      }
    >
      <ol
        start={first + 1}
        style={{
          lineHeight: `${lineHeightPx}px`,
          paddingTop: first * lineHeightPx,
          paddingBottom: after * lineHeightPx,
        }}
      >
        {drawn.map((line, index) => {
          const number = first + index + 1;
          return (
            <li
              className={number === activeLine ? 'program-source__line--active' : undefined}
              key={number}
              style={{ height: lineHeightPx }}
            >
              <code>
                <HighlightedGCode line={line.slice(0, drawnCharacters) || ' '} />
                {line.length > drawnCharacters ? '…' : null}
              </code>
            </li>
          );
        })}
      </ol>
    </div>
  );
}

/**
 * Hebt ausschließlich bekannte Schreibweisen hervor. Diese Darstellung
 * bewertet keinen G-Code; die verbindliche Prüfung bleibt beim Service.
 */
function HighlightedGCode({ line }: { line: string }) {
  const parts = line.split(
    /(\([^)]*\)|;.*$|\b[GMN][+-]?\d+(?:\.\d+)?\b|\b[XYZABCUVWFIJKRSPTLHDOQ][+-]?\d*(?:\.\d+)?\b)/i,
  );
  return parts.map((part, index) => {
    if (/^(\([^)]*\)|;)/.test(part)) {
      return (
        <span className="gcode-token gcode-token--comment" key={index}>
          {part}
        </span>
      );
    }
    if (/^[GMN]/i.test(part)) {
      return (
        <span className="gcode-token gcode-token--command" key={index}>
          {part}
        </span>
      );
    }
    if (/^[XYZABCUVWFIJKRSPTLHDOQ]/i.test(part)) {
      return (
        <span className="gcode-token gcode-token--word" key={index}>
          {part}
        </span>
      );
    }
    return part;
  });
}
