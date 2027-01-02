import { Choice } from '../../components/choice';
import { de } from '../../i18n/de';
import type { useSystemChoice } from './use-system-choice';

/** Die Frage danach. Ist nur eines in Benutzung, gibt es nichts zu fragen. */
export function SystemChoice({
  choose,
  chosen,
  inUse,
  systems,
}: Pick<ReturnType<typeof useSystemChoice>, 'choose' | 'chosen' | 'inUse' | 'systems'>) {
  if (systems.length === 1) return null;
  return (
    <Choice
      className="choice--named"
      label={de.setup.zeroWhich}
      onChoose={choose}
      options={systems.map((name) => [
        name,
        <span key={name}>
          {name.toUpperCase()}
          <LastProgram name={inUse.find((system) => system.wcs === name)?.program} />
        </span>,
      ])}
      showsLabel
      value={chosen}
    />
  );
}

/** Woran man das Nullpunktsystem erkennt: an dem Programm, das zuletzt darin lief. */
function LastProgram({ name }: { name: string | null | undefined }) {
  return typeof name === 'string' ? <small>{name}</small> : null;
}
