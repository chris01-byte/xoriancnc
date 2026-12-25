import { statusFieldNames, type StatusData } from '../api/protocol';
import { de, interpolate } from '../i18n/de';
import { unreadableFields } from '../state/action-availability';

/** Nennt alles, was gerade nicht zu lesen ist. Kurz steht es schon im Zustandsfeld. */
export function UnreadableNotice({ status }: { status: StatusData | null }) {
  const missing = unreadableFields(status);
  if (missing.length === 0) {
    return null;
  }
  const names = missing.map((name) => de.statusField[name]).join(', ');
  const nothingLeft = missing.length === statusFieldNames.length - 1; // Die Rolle steht immer da.
  const blind = missing.includes('activity') || missing.includes('link');
  return (
    <section className="banner" data-tone="danger" role="alert">
      <h2>
        {nothingLeft
          ? de.unreadable.everything
          : interpolate(de.unreadable.title, { fields: names })}
      </h2>
      <p>{blind ? de.unreadable.blind : de.unreadable.hint}</p>
    </section>
  );
}
