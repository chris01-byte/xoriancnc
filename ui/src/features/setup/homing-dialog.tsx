import { useState } from 'react';

import type { Axis, Feeler, StatusFields } from '../../api/protocol';
import { Choice } from '../../components/choice';
import { ConfirmDialog } from '../../components/confirm-dialog';
import { de, interpolate } from '../../i18n/de';
import {
  axesByHand,
  axesOnSwitch,
  homingAxes,
  homingSteps,
  homingTargets,
  movesBeforeZIsUp,
  trippedFeelers,
  type HomingTarget,
} from './homing-steps';

/** Was jemand dafür angesehen und bestätigt hat. */
export interface HomingOrder {
  /** Achsen ohne Schalter, die jemand an ihre Marke gestellt hat. */
  atMark: readonly Axis[];
  /** Achsen, die wirklich auf ihrem ausgelösten Schalter stehen. */
  onSwitch: readonly Axis[];
  target: HomingTarget;
  /** Sie sind ausgelöst und berühren trotzdem nichts. */
  untouched: readonly Feeler[];
}

interface HomingDialogProps {
  /** Ob gerade überhaupt jemand referenzieren kann. */
  canHome: boolean;
  /** Was zuerst gewählt ist. */
  first?: HomingTarget;
  /** `undefined`, wenn nicht zu lesen ist, welche Schalter ausgelöst sind. */
  io: StatusFields['io'] | undefined;
  onCancel: () => void;
  onConfirm: (order: HomingOrder) => void;
  /** `undefined`, wenn nicht zu lesen ist, ob der Taster etwas berührt. */
  probing: StatusFields['probing'] | undefined;
  /** `undefined`, wenn nicht zu lesen ist, was das Profil festlegt. */
  setup: StatusFields['axes'] | undefined;
}

/**
 * Rückfrage vor der Referenzfahrt.
 *
 * SAFETY: The axes move by themselves and over their whole travel. „Alle Achsen referenzieren“ used
 * to start right away, with a clamp or a hand in the way (B-43).
 */
export function HomingDialog({
  canHome,
  first = 'all',
  io,
  onCancel,
  onConfirm,
  probing,
  setup,
}: HomingDialogProps) {
  const [target, setTarget] = useState<HomingTarget>(first);
  const [checked, setChecked] = useState<readonly Axis[]>([]);
  const [placed, setPlaced] = useState<readonly Axis[]>([]);
  /** Hier hat jemand nachgesehen, dass nichts dagegen drückt. */
  const [untouched, setUntouched] = useState<readonly Feeler[]>([]);
  /** Hier war der Schalter ausgelöst, seit der Dialog offen ist. */
  const [seen, setSeen] = useState<readonly Axis[]>([]);
  /**
   * Und hier war er es danach nicht mehr, obwohl nichts fuhr.
   *
   * SAFETY: So its wire is loose. An axis that stands on it would drive on into her end stop.
   */
  const [unsteady, setUnsteady] = useState<readonly Axis[]>([]);
  if (!canHome) {
    // Vielleicht fährt gerade jemand anderes. Danach steht jede Achse woanders, aber ein loses Kabel
    // ist noch genauso lose.
    if (seen.length > 0) {
      setSeen([]);
      setChecked([]);
    }
    if (placed.length > 0) setPlaced([]);
  } else if (io === undefined) {
    if (checked.length > 0) setChecked([]);
  } else {
    const tripped = axesOnSwitch(io, 'all');
    const fresh = tripped.filter((axis) => !seen.includes(axis));
    if (fresh.length > 0) setSeen([...seen, ...fresh]);
    const lost = seen.filter((axis) => !tripped.includes(axis) && !unsteady.includes(axis));
    if (lost.length > 0) setUnsteady([...unsteady, ...lost]);
  }
  const tripped = probing === undefined ? [] : trippedFeelers(probing);
  // Was danach wieder auslöst, hat noch niemand angesehen.
  const outdated = untouched.filter((name) => !canHome || !tripped.includes(name));
  if (outdated.length > 0) setUntouched(untouched.filter((name) => !outdated.includes(name)));
  const mayPush = setup !== undefined && movesBeforeZIsUp(setup, target);
  const pressed = mayPush ? tripped : [];
  const onSwitch = io === undefined ? [] : axesOnSwitch(io, target);
  const byHand = setup === undefined ? [] : axesByHand(setup, target);
  const loose = homingAxes(target).filter((axis) => unsteady.includes(axis));
  let problem: string | null = null;
  if (!canHome) problem = de.homing.notNow;
  else if (setup === undefined) problem = de.homing.unknown;
  else if (io === undefined) problem = de.homing.switchesUnknown;
  else if (mayPush && probing === undefined) problem = de.homing.touchingUnknown;
  else if (loose.length > 0) {
    const names = loose.map((axis) => de.axis[axis]).join(', ');
    problem = interpolate(de.homing.loose, { axes: names });
  }
  return (
    <ConfirmDialog
      canConfirm={
        problem === null &&
        onSwitch.every((axis) => checked.includes(axis)) &&
        pressed.every((name) => untouched.includes(name)) &&
        byHand.every((axis) => placed.includes(axis))
      }
      confirmLabel={de.homing.start}
      // Löst inzwischen ein Schalter aus, ist ohnehin erst ein Haken zu setzen.
      content={target}
      onCancel={onCancel}
      onConfirm={() => onConfirm({ atMark: byHand, onSwitch, target, untouched: pressed })}
      title={de.homing.title}
    >
      <Choice
        label={de.homing.which}
        onChoose={setTarget}
        options={homingTargets.map((name) => [
          name,
          name === 'all' ? de.homing.all : de.axis[name],
        ])}
        value={target}
      />
      {problem === null && setup !== undefined ? (
        <ol className="homing-steps">
          {homingSteps(setup, target, onSwitch).map((step) => (
            <li key={step}>{step}</li>
          ))}
        </ol>
      ) : (
        <p className="note" data-tone="danger">
          {problem}
        </p>
      )}
      {onSwitch.length === 0 || problem !== null ? null : (
        // SAFETY: If the switch is jammed or wired the wrong way round, only the end of the axis
        // stops her, after up to twice her travel. LinuxCNC heeds no limit on the way.
        <fieldset className="note" data-tone="danger">
          <legend>{de.homing.onSwitch}</legend>
          <p>{de.homing.onSwitchHint}</p>
          <Checks
            checked={checked}
            onChange={setChecked}
            options={onSwitch.map((axis) => [axis, textFor(de.homing.onSwitchChecked, axis)])}
          />
        </fieldset>
      )}
      {byHand.length === 0 || problem !== null ? null : (
        // SAFETY: LinuxCNC takes her for referenced wherever she stands. Her travel and every zero
        // point would be off by the distance to her mark.
        <fieldset className="note" data-tone="danger">
          <legend>{de.homing.withoutSwitch}</legend>
          <p>{de.homing.withoutSwitchHint}</p>
          <Checks
            checked={placed}
            onChange={setPlaced}
            options={byHand.map((axis) => [axis, textFor(de.homing.atMarkChecked, axis)])}
          />
        </fieldset>
      )}
      {pressed.length === 0 || problem !== null ? null : (
        // SAFETY: LinuxCNC ends homing only where a contact begins. The second try drove the probe
        // 45 mm on along the part.
        <fieldset className="note" data-tone="danger">
          <legend>{de.homing.touching}</legend>
          <p>{de.homing.touchingHint[setup?.z.homing.direction === 'plus' ? 'up' : 'byHand']}</p>
          <Checks
            checked={untouched}
            onChange={setUntouched}
            options={pressed.map((name) => [name, de.homing.untouched[name]])}
          />
        </fieldset>
      )}
      {byHand.length === homingAxes(target).length ? null : (
        <p className="note" data-tone="caution">
          {de.homing.warning}
        </p>
      )}
    </ConfirmDialog>
  );
}

function textFor(text: string, axis: Axis): string {
  return interpolate(text, { axis: de.axis[axis] });
}

/** Ein Haken je Achse oder Taster. */
function Checks<T extends string>({
  checked,
  onChange,
  options,
}: {
  checked: readonly T[];
  onChange: (update: (before: readonly T[]) => readonly T[]) => void;
  options: readonly (readonly [T, string])[];
}) {
  return options.map(([name, text]) => (
    <label className="check" key={name}>
      <input
        checked={checked.includes(name)}
        onChange={() =>
          onChange((before) =>
            before.includes(name) ? before.filter((other) => other !== name) : [...before, name],
          )
        }
        type="checkbox"
      />
      <span>{text}</span>
    </label>
  ));
}
