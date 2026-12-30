import { useState } from 'react';

import { wcsValues, type Axis, type StatusFields, type Wcs } from '../../api/protocol';
import { Choice } from '../../components/choice';
import { ConfirmDialog } from '../../components/confirm-dialog';
import { NumberField } from '../../components/number-field';
import { de, interpolate } from '../../i18n/de';
import { formatMillimetres, parseNumber } from '../../i18n/format';

interface ZeroDialogProps {
  /** Dort steht die Achse, in Maschinenkoordinaten. `undefined`, solange das nicht zu lesen ist. */
  at: number | undefined;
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
/** Weniger ist nur Zittern der Anzeige. */
const movedMm = 0.02;

/**
 * Setzt den Nullpunkt einer Achse auf die jetzige Stelle, oder so, dass sie dort eine Zahl hat.
 *
 * SAFETY: After every program G54 counts. Whoever zeroed for the part in G55 and forgot to choose it
 * moved G54, and nobody could tell (B-176). So with several in use there is a question every time,
 * and none of them is chosen beforehand.
 */
export function ZeroDialog({ at, axis, canZero, onCancel, onConfirm, origins }: ZeroDialogProps) {
  // SAFETY: „Hier“ is where the axis stands when the button is pressed. Another window can drive it
  // away meanwhile, and nothing in this one said so.
  const [here, setHere] = useState({ at, hasMoved: false });
  if (at !== undefined && here.at === undefined) setHere({ at, hasMoved: false });
  else if (at !== undefined && here.at !== undefined && Math.abs(at - here.at) > movedMm) {
    setHere({ at, hasMoved: true });
  }
  const inUse = origins?.systems ?? [];
  // SAFETY: Whatever was there once stays there to be chosen. With an empty G55 chosen, another window
  // went back to G54, and the dialog did too: The next press moved the zero point of the other part.
  const [offered, setOffered] = useState<readonly Wcs[]>([]);
  const missing = inUse.filter(({ wcs }) => !offered.includes(wcs));
  if (missing.length > 0) setOffered([...offered, ...missing.map(({ wcs }) => wcs)]);
  const systems = wcsValues.filter((wcs) => offered.includes(wcs));
  const [chosen, setChosen] = useState<Wcs>();
  const [text, setText] = useState('0');
  const only = systems.length === 1 ? systems[0] : chosen;
  // Sind sie nicht zu lesen, benutzt vielleicht schon jemand ein zweites.
  const wcs = origins === undefined ? undefined : only;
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
      {systems.length === 1 ? null : (
        <Choice
          className="choice--named"
          label={de.setup.zeroWhich}
          onChoose={setChosen}
          options={systems.map((name) => [
            name,
            <span key={name}>
              {name.toUpperCase()}
              <LastProgram name={inUse.find((system) => system.wcs === name)?.program} />
            </span>,
          ])}
          showsLabel
          value={chosen}
        />
      )}
      <NumberField
        label={interpolate(de.setup.zeroHere, { axis: name })}
        onChange={setText}
        value={text}
      />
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
      {here.hasMoved ? (
        <p className="note" data-tone="caution" role="status">
          {interpolate(de.setup.zeroMoved, { axis: name })}
        </p>
      ) : null}
    </ConfirmDialog>
  );
}

/** Woran man das Nullpunktsystem erkennt: an dem Programm, das zuletzt darin lief. */
function LastProgram({ name }: { name: string | null | undefined }) {
  return typeof name === 'string' ? <small>{name}</small> : null;
}
