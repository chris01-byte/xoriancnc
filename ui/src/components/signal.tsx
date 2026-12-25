import type { ReactNode } from 'react';

export type SignalState = 'normal' | 'notable' | 'fault' | 'unknown';

interface SignalProps {
  label: string;
  state: SignalState;
  children: ReactNode;
}

/**
 * Ein beobachteter Wert mit seinem Wort. Farbe bekommt nur, was auffallen soll. Alles andere ist
 * grau, sonst sieht niemand das eine, auf das es ankommt.
 */
export function Signal({ children, label, state }: SignalProps) {
  return (
    <div className="signal" data-state={state}>
      <dt>{label}</dt>
      <dd>{children}</dd>
    </div>
  );
}
