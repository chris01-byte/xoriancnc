import { useMemo } from 'react';

import { GCodeLine } from './gcode-line';

interface BlockDisplayProps {
  /** Die Zeile, die gerade fährt. Vor dem ersten Lauf gibt es keine. */
  activeLine: number | null;
  source: string;
}

/** So viele Zeilen davor und danach. Mehr passt auf keinen Bildschirm. */
const around = 40;

/**
 * Zeigt den Satz, der gerade fährt, in der Mitte und davor und danach seine Nachbarn. Zum Blättern
 * gibt es die Ansicht „Programm“.
 */
export function BlockDisplay({ activeLine, source }: BlockDisplayProps) {
  const lines = useMemo(() => source.split(/\r?\n/), [source]);
  const first = activeLine === null ? 1 : activeLine - around;
  const numbers = Array.from({ length: 2 * around + 1 }, (_, index) => first + index);
  return (
    <ol className="blocks" data-centred={activeLine !== null || undefined}>
      {numbers.map((number) => (
        <li aria-current={number === activeLine || undefined} key={number}>
          <GCodeLine number={number} text={lines[number - 1]} />
        </li>
      ))}
    </ol>
  );
}
