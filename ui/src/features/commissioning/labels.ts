import type { ProofEntry } from '../../api/commissioning';
import type { Axis, Direction, RunningProof } from '../../api/protocol';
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

/** So heißt der Schalter, um den es geht, auch wenn die Achse erst auf ihn fahren soll. */
export function switchLabel(id: string): string {
  return itemLabel(id.replace(/^stop\./, 'switch.'));
}

/** Ob die Achse dafür in Schritten auf einen ihrer Schalter fährt. */
export function isDriveOntoSwitch(id: string): boolean {
  return id.startsWith('stop.');
}

/** In diese Richtung fährt die Achse zu dem Ende, um das es geht. */
function directionTo(side: 'min' | 'max'): Direction {
  return side === 'min' ? 'minus' : 'plus';
}

/** Was jetzt zu tun ist: groß der Auftrag, klein, worauf es ankommt. */
export interface Instruction {
  task: string;
  detail: string | null;
}

/**
 * Sagt, was der Bediener als Nächstes tun soll. Was der Service gerade erwartet, nennt `step`. Die
 * Worte hängen daran, worum es geht: Ein Endschalter wird gedrückt, ein Not-Aus auch entriegelt.
 * `byHand`: Diese Achse sucht keinen Schalter, jemand stellt sie an ihre Marke.
 */
export function instructionFor(
  running: RunningProof,
  item: ProofEntry | undefined,
  byHand = false,
): Instruction {
  const { proof, step } = running;
  const texts = de.commissioning.tasks;
  const [special, axis] = [textsFor(proof, byHand), proof === null ? null : axisOf(proof)];
  const side = item?.side ?? null;
  const name = axis === null ? '' : de.axis[axis];
  const values = {
    item: proof === null ? '' : itemLabel(proof),
    axis: name,
    terminal: item?.terminals[0] ?? '',
    switch: proof === null ? '' : switchLabel(proof),
    key: side === null ? '' : interpolate(de.setup.jogShort[directionTo(side)], { axis: name }),
  };
  const fill = (text: string | undefined) =>
    text === undefined ? null : interpolate(text, values);
  // War etwas schon vorher ausgelöst, gibt es nichts loszulassen. Woran es liegt, sagt der Hinweis.
  const isAlready = step === 'clear' && running.hint !== null;
  // SAFETY: „X minus“ alone tells nobody which of the two to press. Taken for the other one, he is
  // wired the wrong way round in the profile, and the way off it leads further onto it (B-405).
  const where = axis === null || side === null ? null : de.commissioning.ends[axis][side];
  const detail = fill(special?.[`${step}_detail`]);
  const names = step === 'trip' || step === 'drive';
  return {
    task:
      (isAlready ? fill(special?.clear_already) : null) ??
      fill(special?.[step]) ??
      fill(texts.any[step]) ??
      '',
    detail: names && where !== null ? [where, detail].filter(Boolean).join(' ') : detail,
  };
}

/** Findet die Worte für diesen Punkt. Wofür es keine eigenen gibt, das sagen die für alle. */
function textsFor(
  proof: string | null,
  byHand: boolean,
): Readonly<Record<string, string>> | undefined {
  const texts = de.commissioning.tasks as Readonly<
    Record<string, Readonly<Record<string, string>>>
  >;
  if (proof === null) return texts.wires;
  const kind = proof.split('.')[0] ?? '';
  if (kind === 'reference' && byHand) return texts.mark;
  return proof.endsWith('.home') && kind === 'stop' ? texts.stopHome : texts[kind];
}
