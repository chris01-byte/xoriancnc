import { de } from '../i18n/de';
import { TouchButton } from './touch-button';

export type ViewId = 'setup' | 'execute' | 'tools' | 'program' | 'diagnostics' | 'configuration';

interface NavigationProps {
  activeView: ViewId;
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

/** Lokale Ansichtsumschaltung für den dauerhaften Bedienrahmen. */
export function Navigation({ activeView, onChange }: NavigationProps) {
  return (
    <nav aria-label={de.appName} className="navigation">
      {views.map((view) => (
        <TouchButton
          aria-current={activeView === view ? 'page' : undefined}
          className="navigation__button"
          key={view}
          onClick={() => onChange(view)}
        >
          {de.navigation[view]}
        </TouchButton>
      ))}
    </nav>
  );
}
