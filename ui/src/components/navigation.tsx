import { useEffect } from 'react';

import { de } from '../i18n/de';
import { TouchButton } from './touch-button';

export type ViewId = 'setup' | 'execute' | 'tools' | 'program' | 'diagnostics' | 'configuration';

interface NavigationProps {
  activeView: ViewId;
  /** Solange ein Dialog offen ist oder keine Werte kommen, wechselt auch keine Taste die Ansicht. */
  isBlocked: boolean;
  onChange: (view: ViewId) => void;
}

const views: readonly ViewId[] = [
  'setup',
  'execute',
  'tools',
  'program',
  'diagnostics',
  'configuration',
];
const keyOf = (index: number) => `F${index + 1}`;

/** Die waagerechte Tastenreihe unten: die sechs Ansichten, auch mit F1 bis F6 (ADR-0035). */
export function Navigation({ activeView, isBlocked, onChange }: NavigationProps) {
  useEffect(() => {
    const press = (event: KeyboardEvent) => {
      const view = views[views.findIndex((_view, index) => keyOf(index) === event.key)];
      if (view === undefined || event.ctrlKey || event.altKey || event.metaKey || event.shiftKey) {
        return;
      }
      // Sonst lädt F5 die Seite neu und F1 öffnet die Hilfe des Browsers.
      event.preventDefault();
      if (!isBlocked && !event.repeat) onChange(view);
    };
    window.addEventListener('keydown', press);
    return () => window.removeEventListener('keydown', press);
  }, [isBlocked, onChange]);

  return (
    <nav aria-label={de.navigation.title} className="views">
      {views.map((view, index) => (
        <TouchButton
          aria-current={activeView === view ? 'page' : undefined}
          aria-keyshortcuts={keyOf(index)}
          key={view}
          onClick={() => onChange(view)}
        >
          <small aria-hidden="true">{keyOf(index)}</small>
          {de.navigation[view]}
        </TouchButton>
      ))}
    </nav>
  );
}
