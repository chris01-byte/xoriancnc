import { useState } from 'react';

import type { Axis, StatusFields } from '../../api/protocol';
import { Choice } from '../../components/choice';
import { ConfirmDialog } from '../../components/confirm-dialog';
import { de, interpolate } from '../../i18n/de';
import {
  axesByHand,
  axesOnSwitch,
  homingAxes,
  homingSteps,
  homingTargets,
  type HomingTarget,
} from './homing-steps';

interface HomingDialogProps {
  /** Ob gerade überhaupt jemand referenzieren kann. */
  canHome: boolean;
  /** `undefined`, wenn nicht zu lesen ist, welche Schalter ausgelöst sind. */
  io: StatusFields['io'] | undefined;
  onCancel: () => void;
  /**
   * `onSwitch` nennt die Achsen, bei denen jemand nachgesehen hat, `atMark` die ohne Schalter, die
   * jemand an ihre Marke gestellt hat.
   */
  onConfirm: (target: HomingTarget, onSwitch: readonly Axis[], atMark: readonly Axis[]) => void;
  /** `undefined`, wenn nicht zu lesen ist, was das Profil festlegt. */
  setup: StatusFields['axes'] | undefined;
}

/**
 * Rückfrage vor der Referenzfahrt.
 *
 * SAFETY: The axes move by themselves and over their whole travel. „Alle Achsen referenzieren“ used
 * to start right away, with a clamp or a hand in the way (B-43).
 */
export function HomingDialog({ canHome, io, onCancel, onConfirm, setup }: HomingDialogProps) {
  const [target, setTarget] = useState<HomingTarget>('all');
  const [checked, setChecked] = useState<readonly Axis[]>([]);
  const [placed, setPlaced] = useState<readonly Axis[]>([]);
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
  const onSwitch = io === undefined ? [] : axesOnSwitch(io, target);
  const byHand = setup === undefined ? [] : axesByHand(setup, target);
  const loose = homingAxes(target).filter((axis) => unsteady.includes(axis));
  let problem: string | null = null;
  if (!canHome) problem = de.homing.notNow;
  else if (setup === undefined) problem = de.homing.unknown;
  else if (io === undefined) problem = de.homing.switchesUnknown;
  else if (loose.length > 0) {
    const names = loose.map((axis) => de.axis[axis]).join(', ');
    problem = interpolate(de.homing.loose, { axes: names });
  }
  return (
    <ConfirmDialog
      canConfirm={
        problem === null &&
        onSwitch.every((axis) => checked.includes(axis)) &&
        byHand.every((axis) => placed.includes(axis))
      }
      confirmLabel={de.homing.start}
      // Löst inzwischen ein Schalter aus, ist ohnehin erst ein Haken zu setzen.
      content={target}
      onCancel={onCancel}
      onConfirm={() => onConfirm(target, onSwitch, byHand)}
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
          <AxisChecks
            axes={onSwitch}
            checked={checked}
            onChange={setChecked}
            text={de.homing.onSwitchChecked}
          />
        </fieldset>
      )}
      {byHand.length === 0 || problem !== null ? null : (
        // SAFETY: LinuxCNC takes her for referenced wherever she stands. Her travel and every zero
        // point would be off by the distance to her mark.
        <fieldset className="note" data-tone="danger">
          <legend>{de.homing.withoutSwitch}</legend>
          <p>{de.homing.withoutSwitchHint}</p>
          <AxisChecks
            axes={byHand}
            checked={placed}
            onChange={setPlaced}
            text={de.homing.atMarkChecked}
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

/** Ein Haken je Achse. */
function AxisChecks({
  axes,
  checked,
  onChange,
  text,
}: {
  axes: readonly Axis[];
  checked: readonly Axis[];
  onChange: (update: (before: readonly Axis[]) => readonly Axis[]) => void;
  text: string;
}) {
  return axes.map((axis) => (
    <label className="check" key={axis}>
      <input
        checked={checked.includes(axis)}
        onChange={() =>
          onChange((before) =>
            before.includes(axis) ? before.filter((other) => other !== axis) : [...before, axis],
          )
        }
        type="checkbox"
      />
      <span>{interpolate(text, { axis: de.axis[axis] })}</span>
    </label>
  ));
}
