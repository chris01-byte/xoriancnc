import { useState } from 'react';

import type { Axis, StatusFields, Wcs } from '../../api/protocol';
import { ConfirmDialog } from '../../components/confirm-dialog';
import { DialogNote } from '../../components/dialog-note';
import { NumberField } from '../../components/number-field';
import { de, interpolate } from '../../i18n/de';
import { formatMillimetres, parseNumber } from '../../i18n/format';
import { useStandingStill } from '../../state/use-standing-still';
import { SystemChoice } from './system-choice';
import { useSystemChoice } from './use-system-choice';

interface ZeroDialogProps {
  /** Dort steht die Achse, in Maschinenkoordinaten. `undefined`, solange das nicht zu lesen ist. */
  at: number | undefined;
  axis: Axis;
  /** `false`, sobald es laut Status gerade nicht geht. */
  canZero: boolean;
  onCancel: () => void;
  onConfirm: (zero: { axis: Axis; wcs: Wcs; position_mm: number }) => void;
  origins: StatusFields['origins'] | undefined;
}

/** Weiter weg ist an keiner Maschine etwas. Der Service nimmt auch nicht mehr an. */
export const farthest = 10_000;

/** Setzt den Nullpunkt einer Achse auf die jetzige Stelle, oder so, dass sie dort eine Zahl hat. */
export function ZeroDialog({ at, axis, canZero, onCancel, onConfirm, origins }: ZeroDialogProps) {
  const here = useStandingStill(at);
  const system = useSystemChoice(origins);
  const [text, setText] = useState('0');
  const { wcs } = system;
  const position_mm = parseNumber(text);
  const isNumber = Math.abs(position_mm) <= farthest;
  const name = de.axis[axis];
  return (
    <ConfirmDialog
      canConfirm={canZero && wcs !== undefined && isNumber}
      confirmLabel={de.setup.zeroConfirm}
      content={`${wcs} ${text} ${here.at}`}
      onCancel={onCancel}
      onConfirm={() => {
        if (wcs !== undefined) onConfirm({ axis, wcs, position_mm });
      }}
      title={de.setup.zeroTitle}
    >
      <SystemChoice {...system} />
      <NumberField
        label={interpolate(de.setup.zeroHere, { axis: name })}
        onChange={setText}
        value={text}
      />
      <p>
        {!canZero
          ? de.setup.zeroNotNow
          : !isNumber
            ? de.setup.zeroNoNumber
            : wcs === undefined
              ? system.missing
              : interpolate(de.setup.zeroText, {
                  axis: name,
                  value: formatMillimetres(position_mm),
                  wcs: wcs.toUpperCase(),
                })}
      </p>
      {here.hasMoved ? (
        <DialogNote key={here.at} tone="caution">
          {interpolate(de.setup.zeroMoved, { axis: name })}
        </DialogNote>
      ) : null}
    </ConfirmDialog>
  );
}
