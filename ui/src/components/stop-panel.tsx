import type { ReactNode } from 'react';

import { de } from '../i18n/de';
import { useCover } from '../state/press-guard';
import { useStopFocus } from '../state/stop-focus';
import { StopButton } from './stop-button';

interface StopPanelProps {
  children: ReactNode;
  /** Verschwindet mit dem Status und nicht mit einem Druck darauf. */
  closesItself?: boolean;
  /** Was unter „Stopp“ steht. */
  footer: ReactNode;
  /** `null`, wenn von hier aus niemand bedienen darf. */
  onStop: (() => void) | null;
  role: 'alertdialog' | 'dialog';
  /** Jeder Druck hält an, der keinem Knopf gilt. */
  stopsEverywhere?: boolean;
  title: string;
}

/**
 * Tafel über der ganzen Seite, mit „Stopp“ in der Mitte.
 *
 * SAFETY: The button lies there whatever is written above and below. So one panel can follow another
 * under the finger of somebody who goes on pressing.
 */
export function StopPanel({
  children,
  closesItself = false,
  footer,
  onStop,
  role,
  stopsEverywhere = false,
  title,
}: StopPanelProps) {
  const surface = useCover<HTMLElement>(closesItself);
  useStopFocus(surface);
  return (
    <section
      aria-describedby="stop-panel-text"
      aria-label={title}
      aria-modal="true"
      className="stop-panel"
      onPointerDown={({ target }) => {
        const isOnButton = target instanceof Element && target.closest('button') !== null;
        if (stopsEverywhere && !isOnButton) onStop?.();
      }}
      ref={surface}
      role={role}
    >
      <div className="stop-panel__text" id="stop-panel-text">
        <h1>{title}</h1>
        {children}
      </div>
      {onStop === null ? null : (
        <StopButton className="stop-panel__stop" onStop={onStop}>
          {de.execute.stop}
        </StopButton>
      )}
      <div className="stop-panel__footer">{footer}</div>
    </section>
  );
}
