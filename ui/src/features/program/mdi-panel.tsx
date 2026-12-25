import type { FormEvent } from 'react';

import type { StatusData } from '../../api/protocol';
import { Pane } from '../../components/pane';
import { TouchButton } from '../../components/touch-button';
import { de } from '../../i18n/de';
import type { Mdi } from './use-mdi';

interface MdiPanelProps {
  canExecute: boolean;
  gcodes: StatusData['active_gcodes'];
  mdi: Mdi;
}

/** Eine einzelne Zeile G-Code von Hand ausführen. */
export function MdiPanel({ canExecute, gcodes, mdi }: MdiPanelProps) {
  const canSend = canExecute && mdi.canExecute;
  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (canSend) mdi.execute();
  };
  return (
    <Pane className="mdi" title={de.program.mdi}>
      <form onSubmit={submit}>
        <input
          aria-label={de.program.mdiLabel}
          autoCapitalize="characters"
          autoComplete="off"
          maxLength={254}
          onChange={(event) => mdi.updateValue(event.currentTarget.value)}
          onKeyDown={mdi.onKeyDown}
          placeholder={de.program.mdiPlaceholder}
          spellCheck={false}
          value={mdi.value}
        />
        <TouchButton disabled={!canSend} tone="primary" type="submit">
          {de.program.mdiExecute}
        </TouchButton>
      </form>
      {mdi.isUnclear ? (
        <p className="note" data-tone="danger" role="alert">
          {de.program.mdiUnclear}
        </p>
      ) : null}
      {/* SAFETY: In inches or with relative distances the same line moves somewhere else. */}
      {gcodes?.includes('G20') === true ? (
        <p className="note" data-tone="caution">
          {de.program.inches}
        </p>
      ) : null}
      {gcodes?.includes('G91') === true ? (
        <p className="note" data-tone="caution">
          {de.program.relative}
        </p>
      ) : null}
    </Pane>
  );
}
