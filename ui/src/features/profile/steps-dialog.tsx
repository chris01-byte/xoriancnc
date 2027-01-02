import { useState } from 'react';

import type { Axis } from '../../api/protocol';
import { Dialog } from '../../components/dialog';
import { NumberField } from '../../components/number-field';
import { TouchButton } from '../../components/touch-button';
import { de, interpolate } from '../../i18n/de';
import { formatMillimetres, isAmbiguous, parseNumber } from '../../i18n/format';

interface StepsDialogProps {
  axis: Axis;
  onClose: () => void;
  onTake: (stepsPerMm: number) => void;
}

/** Rechnet aus Antrieb, Übersetzung und Steigung die Schritte je Millimeter aus. */
export function StepsDialog({ axis, onClose, onTake }: StepsDialogProps) {
  const [pulses, setPulses] = useState('');
  const [ratio, setRatio] = useState('1');
  const [pitch, setPitch] = useState('');
  const texts = de.profile.stepsDialog;
  const steps =
    Math.round(((parseNumber(pulses) * parseNumber(ratio)) / parseNumber(pitch)) * 1e6) / 1e6;
  const unclear = [pulses, ratio, pitch].find(isAmbiguous);
  const isUsable = unclear === undefined && Number.isFinite(steps) && steps > 0;
  return (
    <Dialog onCancel={onClose} title={interpolate(texts.title, { axis: de.axis[axis] })}>
      <div className="fields">
        <NumberField label={texts.pulses} onChange={setPulses} value={pulses} />
        <p className="hint">{texts.pulsesHint}</p>
        <NumberField label={texts.ratio} onChange={setRatio} value={ratio} />
        <p className="hint">{texts.ratioHint}</p>
        <NumberField label={texts.pitch} onChange={setPitch} value={pitch} />
        <p className="hint">{texts.pitchHint}</p>
      </div>
      <p className="note" role="status">
        {unclear !== undefined
          ? interpolate(de.profile.ambiguous, { text: unclear })
          : isUsable
            ? interpolate(texts.result, { steps: formatMillimetres(steps) })
            : de.common.unknown}
      </p>
      <div className="dialog__actions">
        <TouchButton onClick={onClose}>{de.common.cancel}</TouchButton>
        <TouchButton disabled={!isUsable} onClick={() => onTake(steps)} tone="primary">
          {texts.take}
        </TouchButton>
      </div>
    </Dialog>
  );
}
