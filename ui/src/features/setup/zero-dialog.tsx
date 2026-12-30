import { useState } from 'react';

import type { Axis, StatusFields, Wcs } from '../../api/protocol';
import { Choice } from '../../components/choice';
import { ConfirmDialog } from '../../components/confirm-dialog';
import { de, interpolate } from '../../i18n/de';
import { formatMillimetres, parseNumber } from '../../i18n/format';

interface ZeroDialogProps {
  axis: Axis;
  /** `false`, sobald es laut Status gerade nicht geht. */
  canZero: boolean;
  onCancel: () => void;
  onConfirm: (zero: { axis: Axis; wcs: Wcs; position_mm: number }) => void;
  /** `undefined`, solange sie sich nicht lesen lassen. Dann weiß niemand, welches gemeint ist. */
  origins: StatusFields['origins'] | undefined;
}

/** Weiter weg ist an keiner Maschine etwas. Der Service nimmt auch nicht mehr an. */
const farthest = 10_000;

/**
 * Setzt den Nullpunkt einer Achse auf die jetzige Stelle, oder so, dass sie dort eine Zahl hat.
 *
 * SAFETY: After every program G54 counts. Whoever zeroed for the part in G55 and forgot to choose it
 * moved G54, and nobody could tell (B-176). So with several in use there is a question every time,
 * and none of them is chosen beforehand.
 */
export function ZeroDialog({ axis, canZero, onCancel, onConfirm, origins }: ZeroDialogProps) {
  const systems = origins?.systems ?? [];
  const [chosen, setChosen] = useState<Wcs>();
  const [text, setText] = useState('0');
  const wcs = systems.length === 1 ? systems[0]?.wcs : chosen;
  const position_mm = parseNumber(text);
  const isNumber = Math.abs(position_mm) <= farthest;
  const name = de.axis[axis];
  return (
    <ConfirmDialog
      canConfirm={canZero && wcs !== undefined && isNumber}
      confirmLabel={de.setup.zeroConfirm}
      content={`${wcs} ${text}`}
      onCancel={onCancel}
      onConfirm={() => {
        if (wcs !== undefined) onConfirm({ axis, wcs, position_mm });
      }}
      title={de.setup.zeroTitle}
    >
      {systems.length === 1 ? null : (
        <Choice
          className="choice--named"
          label={de.setup.zeroWhich}
          onChoose={setChosen}
          options={systems.map((system) => [
            system.wcs,
            <span key={system.wcs}>
              {system.wcs.toUpperCase()}
              {system.program === null ? null : <small>{system.program}</small>}
            </span>,
          ])}
          showsLabel
          value={chosen}
        />
      )}
      <label className="field">
        <span>{interpolate(de.setup.zeroHere, { axis: name })}</span>
        <input
          inputMode="decimal"
          onChange={(event) => setText(event.currentTarget.value)}
          value={text}
        />
      </label>
      <p>
        {!isNumber
          ? de.setup.zeroNoNumber
          : wcs === undefined
            ? origins === undefined
              ? de.setup.zeroUnknown
              : de.setup.zeroChoose
            : interpolate(de.setup.zeroText, {
                axis: name,
                value: formatMillimetres(position_mm),
                wcs: wcs.toUpperCase(),
              })}
      </p>
    </ConfirmDialog>
  );
}
