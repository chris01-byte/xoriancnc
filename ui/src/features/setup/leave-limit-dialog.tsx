import type { Axis, StatusFields } from '../../api/protocol';
import { Dialog } from '../../components/dialog';
import { HoldButton } from '../../components/hold-button';
import { TouchButton } from '../../components/touch-button';
import { de, interpolate } from '../../i18n/de';
import { axesOnLimit } from '../../state/limits';
import type { JogDirection } from './use-continuous-jog';

interface LeaveLimitDialogProps {
  /** Ob gerade überhaupt jemand wegfahren kann. */
  canLeave: boolean;
  /** `undefined`, wenn nicht zu lesen ist, welche Schalter ausgelöst sind. */
  io: StatusFields['io'] | undefined;
  onClose: () => void;
  onLeave: (axis: Axis, direction: JogDirection) => void;
  /** Von diesen Achsen weiß noch niemand, ob sie in die richtige Richtung fahren. */
  unproven?: readonly Axis[];
}

/**
 * Fährt eine Achse von ihrem Endschalter weg.
 *
 * SAFETY: The machine switches itself on for it, and somebody is probably looking at that switch
 * right now. So the button has to be held, and the dialog stays open and says what is tripped.
 */
export function LeaveLimitDialog({
  canLeave,
  io,
  onClose,
  onLeave,
  unproven = [],
}: LeaveLimitDialogProps) {
  const stuck = axesOnLimit(io);
  // SAFETY: The switches of several axes may hang on one input. Then they all report, and only one
  // of the axes really stands there. Whoever moves another one gets a move nobody wanted.
  const isUncertain = stuck.length > 1;
  const question = (ways: number) => {
    const { either, eitherOfSeveral, one, oneOfSeveral } = de.leaveLimit;
    if (ways > 1) return isUncertain ? eitherOfSeveral : either;
    return isUncertain ? oneOfSeveral : one;
  };
  return (
    <Dialog onCancel={onClose} title={de.leaveLimit.title}>
      {io === undefined ? (
        <p className="note" data-tone="danger">
          {de.leaveLimit.unknown}
        </p>
      ) : stuck.length === 0 ? (
        <p className="note" data-tone="running" role="status">
          {de.leaveLimit.free}
        </p>
      ) : (
        <>
          <p className="note" data-tone="caution">
            {de.leaveLimit.warning}
          </p>
          {isUncertain ? (
            <p className="note" data-tone="danger">
              {interpolate(de.leaveLimit.several, {
                axes: stuck.map(({ axis }) => de.axis[axis]).join(', '),
              })}
            </p>
          ) : null}
          {stuck.map(({ axis, ways }) => (
            <section className="leave-limit" key={axis}>
              <p>{interpolate(question(ways.length), { axis: de.axis[axis] })}</p>
              {unproven.includes(axis) ? (
                <p className="hint">
                  {interpolate(de.leaveLimit.unproven, { axis: de.axis[axis] })}
                </p>
              ) : null}
              <div className="leave-limit__ways">
                {ways.map((direction) => (
                  <HoldButton
                    disabled={!canLeave}
                    key={direction}
                    onHeld={() => onLeave(axis, direction)}
                  >
                    {/* Bei Z weiß jeder, was oben ist. Bei X und Y zählt die Richtung der Achse. */}
                    {interpolate(
                      de.homing.straight[axis === 'z' ? 'vertical' : 'flat'][direction],
                      { axis: de.axis[axis] },
                    )}
                  </HoldButton>
                ))}
              </div>
            </section>
          ))}
        </>
      )}
      <div className="dialog__actions">
        <TouchButton onClick={onClose}>{de.dialog.close}</TouchButton>
      </div>
    </Dialog>
  );
}
