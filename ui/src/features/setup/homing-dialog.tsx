import { useState } from 'react';

import type { Axis, StatusFields } from '../../api/protocol';
import { Choice } from '../../components/choice';
import { ConfirmDialog } from '../../components/confirm-dialog';
import { de, interpolate } from '../../i18n/de';
import {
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
  /** `onSwitch` nennt die Achsen, bei denen jemand nachgesehen hat. */
  onConfirm: (target: HomingTarget, onSwitch: readonly Axis[]) => void;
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
      canConfirm={problem === null && onSwitch.every((axis) => checked.includes(axis))}
      confirmLabel={de.homing.start}
      // Löst inzwischen ein Schalter aus, ist ohnehin erst ein Haken zu setzen.
      content={target}
      onCancel={onCancel}
      onConfirm={() => onConfirm(target, onSwitch)}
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
          {onSwitch.map((axis) => (
            <label className="check" key={axis}>
              <input
                checked={checked.includes(axis)}
                onChange={() =>
                  setChecked((before) =>
                    before.includes(axis)
                      ? before.filter((other) => other !== axis)
                      : [...before, axis],
                  )
                }
                type="checkbox"
              />
              <span>{interpolate(de.homing.onSwitchChecked, { axis: de.axis[axis] })}</span>
            </label>
          ))}
        </fieldset>
      )}
      <p className="note" data-tone="caution">
        {de.homing.warning}
      </p>
    </ConfirmDialog>
  );
}
