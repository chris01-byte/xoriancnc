import type { ReactNode } from 'react';

import { de } from '../i18n/de';
import { useCover } from '../state/press-guard';
import { StopButton } from './stop-button';

interface StopPanelProps {
  children: ReactNode;
  /** Was unter „Stopp“ steht. */
  footer: ReactNode;
  /** `null`, wenn von hier aus niemand bedienen darf. */
  onStop: (() => void) | null;
  role: 'alertdialog' | 'dialog';
  title: string;
}

/**
 * Tafel über der ganzen Seite, mit „Stopp“ in der Mitte.
 *
 * SAFETY: The button lies there whatever is written above and below. So one panel can follow another
 * under the finger of somebody who goes on pressing.
 */
export function StopPanel({ children, footer, onStop, role, title }: StopPanelProps) {
  const surface = useCover<HTMLElement>();
  return (
    <section
      aria-describedby="stop-panel-text"
      aria-label={title}
      aria-modal="true"
      className="stop-panel"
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
