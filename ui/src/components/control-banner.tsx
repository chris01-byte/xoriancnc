import { useState } from 'react';

import type { StatusData } from '../api/protocol';
import type { CommandSender } from '../features/setup/use-continuous-jog';
import { de } from '../i18n/de';
import { TouchButton } from './touch-button';

interface ControlBannerProps {
  status: StatusData | null;
  sendCommand: CommandSender;
  readOnly?: boolean;
}

/** Sagt über jeder Ansicht, dass die Steuerung fehlt, warum, und wie es weitergeht. */
export function ControlBanner({ status, sendCommand, readOnly = false }: ControlBannerProps) {
  const [requested, setRequested] = useState(false);

  const link = status?.link;
  if (link === undefined || link.linuxcnc === 'connected') {
    return null;
  }
  if (link.linuxcnc === 'starting') {
    return (
      <section className="control-banner control-banner--starting" role="status">
        <h2>{de.control.startingTitle}</h2>
        <p>{de.control.startingHint}</p>
      </section>
    );
  }

  const failure = link.linuxcnc_failure;
  const restart = async () => {
    setRequested(true);
    try {
      await sendCommand('control.restart', {});
    } catch {
      // Eine unterbrochene Verbindung zeigt schon die Statusleiste.
    } finally {
      setRequested(false);
    }
  };

  // SAFETY: Der Hinweis auf den Not-Aus steht immer da. Die Oberfläche weiß nicht, ob alles steht.
  return (
    <section className="control-banner control-banner--failed" role="alert">
      <h2>{de.control.failedTitle}</h2>
      {failure === null ? null : <p className="control-banner__cause">{failure.cause}</p>}
      <p>{de.control.failedHint[failure?.during ?? 'operation']}</p>
      {failure === null || failure.output.length === 0 ? null : (
        <details>
          <summary>{de.control.output}</summary>
          <pre>{failure.output.join('\n')}</pre>
        </details>
      )}
      {readOnly ? null : (
        <TouchButton disabled={requested} tone="primary" onClick={() => void restart()}>
          {de.control.restart}
        </TouchButton>
      )}
    </section>
  );
}
