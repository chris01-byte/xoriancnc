import { useState } from 'react';

import type { StatusFields } from '../../api/protocol';
import { ConfirmDialog } from '../../components/confirm-dialog';
import { TouchButton } from '../../components/touch-button';
import { de } from '../../i18n/de';
import { homingSteps, homingTargets, type HomingTarget } from './homing-steps';

interface HomingDialogProps {
  onCancel: () => void;
  onConfirm: (target: HomingTarget) => void;
  /** `undefined`, wenn nicht zu lesen ist, was das Profil festlegt. */
  setup: StatusFields['axes'] | undefined;
}

/**
 * Rückfrage vor der Referenzfahrt.
 *
 * SAFETY: The axes move by themselves and over their whole travel. „Alle Achsen referenzieren“ used
 * to start right away, with a clamp or a hand in the way (B-43).
 */
export function HomingDialog({ onCancel, onConfirm, setup }: HomingDialogProps) {
  const [target, setTarget] = useState<HomingTarget>('all');
  const steps = setup === undefined ? null : homingSteps(setup, target);
  return (
    <ConfirmDialog
      confirmLabel={de.homing.start}
      content={target}
      onCancel={onCancel}
      onConfirm={() => onConfirm(target)}
      title={de.homing.title}
    >
      <div aria-label={de.homing.which} className="choice" role="group">
        {homingTargets.map((name) => (
          <TouchButton aria-pressed={target === name} key={name} onClick={() => setTarget(name)}>
            {name === 'all' ? de.homing.all : de.axis[name]}
          </TouchButton>
        ))}
      </div>
      {steps === null ? (
        <p>{de.homing.unknown}</p>
      ) : (
        <ol className="homing-steps">
          {steps.map((step) => (
            <li key={step}>{step}</li>
          ))}
        </ol>
      )}
      <p className="note" data-tone="caution">
        {de.homing.warning}
      </p>
    </ConfirmDialog>
  );
}
