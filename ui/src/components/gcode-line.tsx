/** LinuxCNC liest keine Zeile über 252 Zeichen. */
const drawnCharacters = 300;
const comment = /^(\([^)]*\)|;)/;
const command = /^[GMN]/i;
const word = /^[XYZABCUVWFIJKRSPTLHDOQ]/i;
const parts =
  /(\([^)]*\)|;.*$|\b[GMN][+-]?\d+(?:\.\d+)?\b|\b[XYZABCUVWFIJKRSPTLHDOQ][+-]?\d*(?:\.\d+)?\b)/i;

interface GCodeLineProps {
  number: number;
  /** `undefined`, wenn es die Zeile nicht gibt. Der Platz bleibt dann leer. */
  text: string | undefined;
}

/**
 * Eine Programmzeile mit ihrer Nummer, unverändert. Hervorgehoben sind nur bekannte Schreibweisen,
 * das bewertet nichts. Geprüft wird ein Programm nur vom Service.
 */
export function GCodeLine({ number, text }: GCodeLineProps) {
  if (text === undefined) return <code className="gcode"> </code>;
  return (
    <>
      <span className="gcode__number">{number}</span>
      <code className="gcode">
        {text.slice(0, drawnCharacters).split(parts).map(highlight)}
        {text.length > drawnCharacters ? '…' : null}
      </code>
    </>
  );
}

function highlight(part: string, index: number) {
  const kind = comment.test(part)
    ? 'comment'
    : command.test(part)
      ? 'command'
      : word.test(part)
        ? 'word'
        : null;
  return kind === null ? (
    part
  ) : (
    <span className={`gcode__${kind}`} key={index}>
      {part}
    </span>
  );
}
