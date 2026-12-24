import { statusFieldNames, type StatusData } from '../api/protocol';
import { de, interpolate } from '../i18n/de';
import { unreadableFields } from '../state/action-availability';

/** Nennt, was gerade nicht zu lesen ist. Es steht am unteren Rand und verschiebt keinen Knopf. */
export function UnreadableNotice({ status }: { status: StatusData | null }) {
  const missing = unreadableFields(status);
  if (missing.length === 0) {
    return null;
  }
  const names = missing.map((name) => de.statusField[name]).join(', ');
  const nothingLeft = missing.length === statusFieldNames.length - 1; // Die Rolle steht immer da.
  const blind = missing.includes('activity') || missing.includes('link');
  return (
    <section className="unreadable-notice" role="alert">
      <strong>
        {nothingLeft
          ? de.unreadable.everything
          : interpolate(de.unreadable.title, { fields: names })}
      </strong>
      <span>{blind ? de.unreadable.blind : de.unreadable.hint}</span>
    </section>
  );
}
