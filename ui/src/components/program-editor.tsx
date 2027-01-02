import { useEffect, useRef, useState } from 'react';

import { countLines } from '../features/program/editable';
import { de } from '../i18n/de';
import { lineHeightPx } from './program-source';
import { TouchButton } from './touch-button';

/** Mehr Nummern sieht niemand auf einmal, samt Rand in beide Richtungen. */
const drawnNumbers = 120;
const numbersBefore = 30;
/** So viele Zeilen bleiben höchstens über einer Stelle zu sehen, zu der gesprungen wird. */
const contextLines = 4;

interface ProgramEditorProps {
  /** Die Zeile, in der die Prüfung einen Fehler fand. */
  faultyLine: number | null;
  /** Dorthin springt es. Ein neues Objekt mit derselben Zeile springt noch einmal. */
  jump?: { line: number } | null;
  label: string;
  /** Hervorgehoben, ohne dorthin zu springen: Wer gerade woanders schreibt, soll dort bleiben. */
  markedLine?: number | null;
  onChange: (text: string) => void;
  showsSearch: boolean;
  text: string;
}

/**
 * Textfeld mit Zeilennummern, für Programme bis zur Größe in `editable.ts` und für Profile.
 *
 * SAFETY: Only the numbers in sight exist in the page, and nothing else follows the text while
 * somebody types. Each key otherwise holds the page, and with it „Stopp“.
 */
export function ProgramEditor({
  faultyLine,
  jump = null,
  label,
  markedLine = null,
  onChange,
  showsSearch,
  text,
}: ProgramEditorProps) {
  const [top, setTop] = useState(0);
  const numbers = useRef<HTMLDivElement>(null);
  const field = useRef<HTMLTextAreaElement>(null);
  const count = countLines(text);
  const first = Math.max(0, Math.min(top - numbersBefore, count - drawnNumbers));
  const drawn = Array.from(
    { length: Math.min(drawnNumbers, count) },
    (_, index) => first + index + 1,
  );

  useEffect(() => {
    if (faultyLine !== null && field.current !== null) showLine(field.current, faultyLine);
  }, [faultyLine]);

  useEffect(() => {
    if (jump !== null && field.current !== null) showLine(field.current, jump.line);
  }, [jump]);

  const findNext = (search: string) => {
    const area = field.current;
    if (area === null) return;
    const next = text.indexOf(search, area.selectionEnd);
    const found = next < 0 ? text.indexOf(search) : next;
    if (found < 0) return;
    area.focus();
    area.setSelectionRange(found, found + search.length);
    showLine(area, countLines(text.slice(0, found)));
  };

  return (
    <div className="editor">
      {showsSearch ? (
        <SearchBar
          onFind={findNext}
          onReplace={(search, replacement) => onChange(text.split(search).join(replacement))}
        />
      ) : null}
      <div className="editor__text">
        <div aria-hidden="true" className="editor__numbers" ref={numbers}>
          <ol style={{ paddingTop: first * lineHeightPx, height: (count + 2) * lineHeightPx }}>
            {drawn.map((number) => (
              <li
                data-faulty={number === faultyLine || undefined}
                data-marked={number === markedLine || undefined}
                key={number}
              >
                {number}
              </li>
            ))}
          </ol>
        </div>
        <textarea
          aria-label={label}
          onChange={(event) => onChange(event.currentTarget.value)}
          onScroll={({ currentTarget: { scrollTop } }) => {
            if (numbers.current !== null) numbers.current.scrollTop = scrollTop;
            setTop(Math.floor(scrollTop / lineHeightPx / 20) * 20);
          }}
          ref={field}
          spellCheck={false}
          value={text}
          wrap="off"
        />
      </div>
    </div>
  );
}

interface SearchBarProps {
  onFind: (search: string) => void;
  onReplace: (search: string, replacement: string) => void;
}

function SearchBar({ onFind, onReplace }: SearchBarProps) {
  const [search, setSearch] = useState('');
  const [replacement, setReplacement] = useState('');
  const field = useRef<HTMLInputElement>(null);
  // Auf einem Telefon geht die Suche weit über der Taste auf, und niemand sah sie.
  useEffect(() => {
    field.current?.focus();
  }, []);
  return (
    <form
      className="editor__search"
      onSubmit={(event) => {
        event.preventDefault();
        if (search.length > 0) onFind(search);
      }}
    >
      <div>
        <label>
          <span>{de.program.search}</span>
          <input
            onChange={(event) => setSearch(event.currentTarget.value)}
            ref={field}
            value={search}
          />
        </label>
        <TouchButton disabled={search.length === 0} type="submit">
          {de.program.findNext}
        </TouchButton>
      </div>
      <div>
        <label>
          <span>{de.program.replace}</span>
          <input
            onChange={(event) => setReplacement(event.currentTarget.value)}
            value={replacement}
          />
        </label>
        <TouchButton disabled={search.length === 0} onClick={() => onReplace(search, replacement)}>
          {de.program.replaceAll}
        </TouchButton>
      </div>
    </form>
  );
}

function showLine(area: HTMLTextAreaElement, line: number): void {
  // Auf einem quer gehaltenen Telefon sind nur vier Zeilen zu sehen, und sie lag darunter.
  const inSight = Math.floor(area.clientHeight / lineHeightPx);
  const above = Math.min(contextLines, Math.floor(inSight / 2));
  area.scrollTop = Math.max(0, line - 1 - above) * lineHeightPx;
  // Passt nicht alles auf den Bildschirm, liegt der Text selbst vielleicht außerhalb.
  area.scrollIntoView({ block: 'nearest' });
}
