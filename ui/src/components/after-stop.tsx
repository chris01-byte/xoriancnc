import type { Activity } from '../api/protocol';
import { de, interpolate } from '../i18n/de';
import { useSettled } from '../state/press-guard';
import { StopPanel } from './stop-panel';
import { TouchButton } from './touch-button';

interface AfterStopProps {
  /** `undefined`, wenn sie gerade nicht zu lesen ist. */
  activity: Activity | undefined;
  onClose: () => void;
  onStop: () => void;
}

/**
 * Folgt auf „Stopp“, wenn der Knopf sonst verschwände: auf der Tafel, im Dialog oder im Hinweis.
 *
 * SAFETY: Whoever presses „Stopp“ in fright goes on pressing, maybe only once a second. In the trial
 * the next press started a homing run. The button that goes back lies far from every „Stopp“. All the
 * rest of the panel stops, too, until the operator has calmed down: The button in the dialog was
 * somewhere else.
 */
export function AfterStop({ activity, onClose, onStop }: AfterStopProps) {
  const isSettled = useSettled('');
  const isCalm = useSettled('', 'calmMs');
  return (
    <StopPanel
      footer={
        <TouchButton className="after-stop__close" disabled={!isSettled} onClick={onClose}>
          {de.afterStop.close}
        </TouchButton>
      }
      onStop={onStop}
      role="dialog"
      stopsEverywhere={!isCalm}
      title={de.afterStop.title}
    >
      <p className="after-stop__state">
        {interpolate(de.afterStop.state, {
          activity: activity === undefined ? de.common.unknown : de.activity[activity],
        })}
      </p>
      <p className="stop-panel__hint">{de.afterStop.hint}</p>
    </StopPanel>
  );
}
