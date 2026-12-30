import type { ReactNode } from 'react';

interface PaneProps {
  children: ReactNode;
  className?: string;
  /** Was rechts in der Titelleiste steht. */
  aside?: ReactNode;
  /** So heißt das Fenster, wenn sein Titel mehr sagt. */
  label?: string;
  title: string;
}

/** Ein Fenster mit Titelleiste. Aus solchen besteht jede Ansicht (ADR-0036). */
export function Pane({ aside, children, className, label, title }: PaneProps) {
  return (
    <section aria-label={label ?? title} className={['pane', className].filter(Boolean).join(' ')}>
      <header className="pane__title">
        <h2>{title}</h2>
        {aside}
      </header>
      {children}
    </section>
  );
}
