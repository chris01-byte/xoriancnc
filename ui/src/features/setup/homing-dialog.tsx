import { useState } from 'react';

import type { Axis, StatusFields } from '../../api/protocol';
import { Choice } from '../../components/choice';
import { ConfirmDialog } from '../../components/confirm-dialog';
import { de, interpolate } from '../../i18n/de';
import { axesOnSwitch, homingSteps, homingTargets, type HomingTarget } from './homing-steps';

interface HomingDialogProps {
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
export function HomingDialog({ io, onCancel, onConfirm, setup }: HomingDialogProps) {
  const [target, setTarget] = useState<HomingTarget>('all');
  const [checked, setChecked] = useState<readonly Axis[]>([]);
  const onSwitch = io === undefined ? [] : axesOnSwitch(io, target);
  const isKnown = io !== undefined && setup !== undefined;
  return (
    <ConfirmDialog
      canConfirm={isKnown && onSwitch.every((axis) => checked.includes(axis))}
      confirmLabel={de.homing.start}
      content={`${target} ${onSwitch.join('')}`}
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
      {isKnown ? (
        <ol className="homing-steps">
          {homingSteps(setup, target, onSwitch).map((step) => (
            <li key={step}>{step}</li>
          ))}
        </ol>
      ) : (
        <p className="note" data-tone="danger">
          {setup === undefined ? de.homing.unknown : de.homing.switchesUnknown}
        </p>
      )}
      {onSwitch.length === 0 ? null : (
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
