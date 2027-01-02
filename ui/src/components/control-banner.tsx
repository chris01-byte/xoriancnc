import { useState, type ReactNode } from 'react';

import type { StatusData } from '../api/protocol';
import type { CommandSender } from '../features/setup/use-continuous-jog';
import { de } from '../i18n/de';
import { useCover } from '../state/press-guard';
import { TouchButton } from './touch-button';

interface ControlBannerProps {
  /** Jemand hat die Ursache gelesen und startet neu. */
  onRestart?: () => void;
  status: StatusData | null;
  sendCommand: CommandSender;
  readOnly?: boolean;
}

/** Sagt über jeder Ansicht, dass die Steuerung fehlt, warum, und wie es weitergeht. */
export function ControlBanner({
  onRestart,
  status,
  sendCommand,
  readOnly = false,
}: ControlBannerProps) {
  const [requested, setRequested] = useState(false);

  const link = status?.link;
  if (link === undefined || link.linuxcnc === 'connected') {
    return null;
  }
  if (link.linuxcnc === 'starting') {
    return (
      <Banner role="status" tone="action">
        <h2>{de.control.startingTitle}</h2>
        <p>{de.control.startingHint}</p>
      </Banner>
    );
  }

  const failure = link.linuxcnc_failure;
  const restart = async () => {
    setRequested(true);
    onRestart?.();
    try {
      await sendCommand('control.restart', {});
    } catch {
      // Eine unterbrochene Verbindung zeigt schon das Zustandsfeld.
    } finally {
      setRequested(false);
    }
  };

  // SAFETY: Der Hinweis auf den Not-Aus steht immer da. Die Oberfläche weiß nicht, ob alles steht.
  return (
    <Banner role="alert" tone="danger">
      <h2>{de.control.failedTitle}</h2>
      {failure === null ? null : <p className="banner__cause">{failure.cause}</p>}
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
    </Banner>
  );
}

interface BannerProps {
  children: ReactNode;
  role: 'alert' | 'status';
  tone: 'action' | 'danger';
}

/**
 * SAFETY: On a phone every key below moves up when this goes away by itself. A finger that is on its
 * way would switch the machine on instead of what it aimed at.
 */
function Banner({ children, role, tone }: BannerProps) {
  const surface = useCover<HTMLElement>(true);
  return (
    <section className="banner" data-tone={tone} ref={surface} role={role}>
      {children}
    </section>
  );
}
