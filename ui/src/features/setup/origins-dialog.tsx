import { useState } from 'react';

import { axes, type StatusFields, type Wcs, type ZeroValues } from '../../api/protocol';
import { movedAxes, type ZeroChange } from '../../api/zero-history';
import { ConfirmDialog } from '../../components/confirm-dialog';
import { Dialog } from '../../components/dialog';
import { TouchButton } from '../../components/touch-button';
import { causeText, de, interpolate, rejectionText } from '../../i18n/de';
import { formatMillimetres, formatMoment } from '../../i18n/format';
import { useZeroHistory } from '../../state/use-zero-history';
import type { CommandSender } from './use-continuous-jog';

interface OriginsDialogProps {
  active: Wcs | undefined;
  /** `false`, sobald sich laut Status gerade nichts zurücknehmen lässt. */
  canTakeBack: boolean;
  onClose: () => void;
  origins: StatusFields['origins'] | undefined;
  sendCommand: CommandSender;
}

/** Welche Nullpunkte es gibt, wodurch sie sich zuletzt geändert haben, und wie es zurückgeht. */
export function OriginsDialog({
  active,
  canTakeBack,
  onClose,
  origins,
  sendCommand,
}: OriginsDialogProps) {
  const { error, history } = useZeroHistory(sendCommand, origins?.history_checksum);
  const [doubted, setDoubted] = useState<ZeroChange | null>(null);
  /** Warum das letzte Zurücknehmen nicht ging. */
  const [refusal, setRefusal] = useState<string | null>(null);
  const takeBack = async ({ id }: ZeroChange) => {
    setDoubted(null);
    setRefusal(null);
    try {
      const response = await sendCommand('wcs.take_back', { change: id });
      if (response.status === 'rejected') setRefusal(rejectionText(response));
    } catch {
      setRefusal(de.localErrors.connectionLost);
    }
  };
  const problem = refusal ?? error ?? history?.problem ?? null;
  return (
    <>
      <Dialog className="origins" onCancel={onClose} title={de.origins.title}>
        <table className="ranges">
          <thead>
            <tr>
              <th scope="col">{de.origins.system}</th>
              {axes.map((axis) => (
                <th key={axis} scope="col">
                  {de.axis[axis]}
                </th>
              ))}
              <th scope="col">{de.origins.program}</th>
            </tr>
          </thead>
          <tbody>
            {origins?.systems.map(({ program, wcs, zero }) => (
              <tr key={wcs}>
                <th scope="row">
                  {wcs.toUpperCase()}
                  {wcs === active ? <em>{de.origins.active}</em> : null}
                </th>
                {axes.map((axis) => (
                  <td key={axis}>{formatMillimetres(zero[axis])}</td>
                ))}
                <td>
                  {program ?? de.origins.noProgram}
                  {rotationText(zero)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {origins === undefined ? <p>{de.setup.zeroUnknown}</p> : null}
        {problem === null ? null : (
          <p className="note" data-tone="danger" role="alert">
            {problem}
          </p>
        )}
        <h3>{de.origins.history}</h3>
        {history === null ? null : history.changes.length === 0 ? (
          <p className="hint">{de.origins.nothing}</p>
        ) : (
          <ol className="origins__history">
            {history.changes.map((change) => (
              <li key={change.id}>
                <p>
                  <strong>{change.place.toUpperCase()}</strong> {changeText(change)}
                  <small>
                    {formatMoment(change.at)}, {causeText(change.cause)}
                  </small>
                </p>
                {change.can_be_taken_back ? (
                  <TouchButton disabled={!canTakeBack} onClick={() => setDoubted(change)}>
                    {de.origins.takeBack}
                  </TouchButton>
                ) : null}
              </li>
            ))}
          </ol>
        )}
        <div className="dialog__actions">
          <TouchButton onClick={onClose}>{de.dialog.close}</TouchButton>
        </div>
      </Dialog>
      {doubted === null ? null : (
        <ConfirmDialog
          canConfirm={canTakeBack}
          confirmLabel={de.origins.takeBackConfirm}
          onCancel={() => setDoubted(null)}
          onConfirm={() => void takeBack(doubted)}
          text={interpolate(de.origins.takeBackText, {
            place: doubted.place.toUpperCase(),
            values: whatComesBack(doubted),
          })}
          title={de.origins.takeBack}
        />
      )}
    </>
  );
}

/** Nur, was sich geändert hat. */
function changeText(change: ZeroChange): string {
  const { after, before } = change;
  const parts = movedAxes(change).map((axis) =>
    interpolate(de.origins.moved, {
      axis: de.axis[axis],
      before: formatMillimetres(before[axis]),
      after: formatMillimetres(after[axis]),
    }),
  );
  if (isTurned(change)) {
    parts.push(
      interpolate(de.origins.turned, {
        before: formatMillimetres(before.rotation_deg ?? 0),
        after: formatMillimetres(after.rotation_deg ?? 0),
      }),
    );
  }
  return parts.join(', ');
}

/**
 * SAFETY: Only what this change has moved comes back. Whatever somebody has set since then in the other
 * axes stays, so their old values do not belong here.
 */
function whatComesBack(change: ZeroChange): string {
  const { before } = change;
  const parts = movedAxes(change).map(
    (axis) => `${de.axis[axis]} ${formatMillimetres(before[axis])}`,
  );
  if (isTurned(change)) {
    const angle = formatMillimetres(before.rotation_deg ?? 0);
    parts.push(interpolate(de.origins.angle, { angle }));
  }
  return parts.join(', ');
}

function isTurned({ after, before }: ZeroChange): boolean {
  return (before.rotation_deg ?? 0) !== (after.rotation_deg ?? 0);
}

function rotationText({ rotation_deg = 0 }: ZeroValues): string {
  if (rotation_deg === 0) return '';
  return `, ${interpolate(de.start.originRotated, { angle: formatMillimetres(rotation_deg) })}`;
}
