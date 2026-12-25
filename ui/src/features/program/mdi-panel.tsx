import type { FormEvent } from 'react';

import type { StatusData } from '../../api/protocol';
import { Pane } from '../../components/pane';
import { TouchButton } from '../../components/touch-button';
import { de } from '../../i18n/de';
import type { CommandSender } from '../setup/use-continuous-jog';
import { useMdiHistory } from './use-mdi-history';

interface MdiPanelProps {
  canExecute: boolean;
  gcodes: StatusData['active_gcodes'];
  sendCommand: CommandSender;
}

/** Eine einzelne Zeile G-Code von Hand ausführen. */
export function MdiPanel({ canExecute, gcodes, sendCommand }: MdiPanelProps) {
  const mdi = useMdiHistory();
  const line = mdi.value.trim();
  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (line.length === 0) return;
    void sendCommand('mdi.execute', { line })
      .then((response) => {
        if (response.status === 'accepted') mdi.record(line);
      })
      .catch(() => undefined);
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
        <TouchButton disabled={!canExecute || line.length === 0} tone="primary" type="submit">
          {de.program.mdiExecute}
        </TouchButton>
      </form>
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
