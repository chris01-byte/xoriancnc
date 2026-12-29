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
}

/**
 * Fährt eine Achse von ihrem Endschalter weg.
 *
 * SAFETY: The machine switches itself on for it, and somebody is probably looking at that switch
 * right now. So the button has to be held, and the dialog stays open and says what is tripped.
 */
export function LeaveLimitDialog({ canLeave, io, onClose, onLeave }: LeaveLimitDialogProps) {
  const stuck = axesOnLimit(io);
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
          {stuck.map(({ axis, ways }) => (
            <section className="leave-limit" key={axis}>
              <p>
                {interpolate(ways.length > 1 ? de.leaveLimit.either : de.leaveLimit.one, {
                  axis: de.axis[axis],
                })}
              </p>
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
          <p className="note" data-tone="caution">
            {de.leaveLimit.warning}
          </p>
        </>
      )}
      <div className="dialog__actions">
        <TouchButton onClick={onClose}>{de.dialog.close}</TouchButton>
      </div>
    </Dialog>
  );
}
