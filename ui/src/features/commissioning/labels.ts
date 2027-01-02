import type { ProofEntry } from '../../api/commissioning';
import type { Axis, RunningProof } from '../../api/protocol';
import { de, interpolate } from '../../i18n/de';

/** Nennt die Achse eines Punkts, `null`, wenn er keine hat. */
export function axisOf(id: string): Axis | null {
  const axis = id.split('.')[1];
  return axis === 'x' || axis === 'y' || axis === 'z' ? axis : null;
}

/** Zerlegt `switch.x.min` in das, was für jede Achse gleich heißt, und die Achse. */
function general(id: string): string {
  const axis = axisOf(id);
  if (axis !== null) return id.replace(`.${axis}`, '.*');
  return id.startsWith('wire.') ? 'wire.*' : id;
}

/** So heißt ein Punkt, etwa „Endschalter X minus“. */
export function itemLabel(id: string): string {
  const texts: Readonly<Record<string, string>> = de.commissioning.items;
  const axis = axisOf(id);
  return interpolate(texts[general(id)] ?? id, {
    axis: axis === null ? '' : de.axis[axis],
    number: id.split('.')[1] ?? '',
  });
}

/** Was jetzt zu tun ist: groß der Auftrag, klein, worauf es ankommt. */
export interface Instruction {
  task: string;
  detail: string | null;
}

/**
 * Sagt, was der Bediener als Nächstes tun soll. Was der Service gerade erwartet, nennt `step`. Die
 * Worte hängen daran, worum es geht: Ein Endschalter wird gedrückt, ein Not-Aus auch entriegelt.
 */
export function instructionFor(running: RunningProof, item: ProofEntry | undefined): Instruction {
  const { proof, step } = running;
  const texts = de.commissioning.tasks;
  const kind = proof === null ? 'wires' : (proof.split('.')[0] ?? '');
  const special = (texts as Readonly<Record<string, Readonly<Record<string, string>>>>)[kind];
  const axis = proof === null ? null : axisOf(proof);
  const values = {
    item: proof === null ? '' : itemLabel(proof),
    axis: axis === null ? '' : de.axis[axis],
    terminal: item?.terminals[0] ?? '',
  };
  const fill = (text: string | undefined) =>
    text === undefined ? null : interpolate(text, values);
  // War etwas schon vorher ausgelöst, gibt es nichts loszulassen. Woran es liegt, sagt der Hinweis.
  const isAlready = step === 'clear' && running.hint !== null;
  return {
    task:
      (isAlready ? fill(special?.clear_already) : null) ??
      fill(special?.[step]) ??
      fill(texts.any[step]) ??
      '',
    detail: fill(special?.[`${step}_detail`]),
  };
}
