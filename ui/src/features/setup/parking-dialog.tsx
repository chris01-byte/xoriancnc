import type { ParkingPlace } from '../../api/protocol';
import { Dialog } from '../../components/dialog';
import { HoldButton } from '../../components/hold-button';
import { TouchButton } from '../../components/touch-button';
import { de, interpolate } from '../../i18n/de';
import { formatMillimetres } from '../../i18n/format';

interface ParkingDialogProps {
  canPark: boolean;
  /** Ob jemand gesagt hat, was in der Spindel steckt. Ein langes Werkzeug träfe zuerst auf. */
  isToolKnown: boolean;
  onClose: () => void;
  onPark: () => void;
  /** `null`, wenn sie gerade nicht zu lesen ist. */
  place: ParkingPlace | null;
}

/**
 * Sagt, wohin die Achsen fahren, bevor die Maschine ausgeht (ADR-0043).
 *
 * SAFETY: Three moves follow one after the other. So the button has to be held, and nobody finds out
 * only then where they lead.
 */
export function ParkingDialog({
  canPark,
  isToolKnown,
  onClose,
  onPark,
  place,
}: ParkingDialogProps) {
  const { emptyOnly, free, goesDown, goesSideways, goesUp, longest, then, title } = de.parking;
  return (
    <Dialog onCancel={onClose} title={title}>
      {place === null ? (
        <p className="note" data-tone="danger">
          {de.parking.unknown}
        </p>
      ) : (
        <>
          <ol className="parking__way">
            <li>{goesUp}</li>
            {place.x_mm === null || place.y_mm === null ? null : (
              <li>
                {interpolate(goesSideways, {
                  x: formatMillimetres(place.x_mm),
                  y: formatMillimetres(place.y_mm),
                })}
              </li>
            )}
            <li>{interpolate(goesDown, { z: formatMillimetres(place.z_mm) })}</li>
            <li>{then}</li>
          </ol>
          <p className="note" data-tone="caution">
            {free}{' '}
            {place.max_tool_mm === 0
              ? emptyOnly
              : interpolate(longest, { length: formatMillimetres(place.max_tool_mm) })}
          </p>
        </>
      )}
      {isToolKnown ? null : (
        <p className="note" data-tone="danger">
          {de.parking.toolUnknown}
        </p>
      )}
      <div className="dialog__actions">
        <TouchButton onClick={onClose}>{de.common.cancel}</TouchButton>
        <HoldButton
          disabled={!canPark || !isToolKnown || place === null}
          onHeld={() => {
            onPark();
            onClose();
          }}
        >
          {title}
        </HoldButton>
      </div>
    </Dialog>
  );
}
