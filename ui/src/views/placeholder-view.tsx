import { de } from '../i18n/de';
import type { ViewId } from '../components/navigation';

interface PlaceholderViewProps {
  view: Exclude<ViewId, 'setup'>;
}

/** Beschrifteter, bewusst funktionsloser Platzhalter für spätere Ansichten. */
export function PlaceholderView({ view }: PlaceholderViewProps) {
  return (
    <section className="placeholder-view">
      <h2>{de.navigation[view]}</h2>
      <p>{de.placeholder}</p>
    </section>
  );
}
