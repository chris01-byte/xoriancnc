import { useCallback, useRef } from 'react';

import type { CommandResponse, StatusFields } from '../api/protocol';
import { de } from '../i18n/de';

type OverrideTarget = keyof StatusFields['overrides'];
type OverrideSender = (target: OverrideTarget, value: number) => Promise<CommandResponse>;

interface OverrideControlsProps {
  disabled: boolean;
  overrides: StatusFields['overrides'] | null;
  onSet: OverrideSender;
}

const overrideTargets: readonly OverrideTarget[] = ['feed', 'rapid', 'spindle'];

/** Rendert die vom Service gemeldeten Overrides und sendet nur Bedienabsichten. */
export function OverrideControls({ disabled, overrides, onSet }: OverrideControlsProps) {
  const setLatest = useLatestValue(onSet);
  return (
    <section aria-label={de.status.overrides} className="override-controls">
      <h2>{de.status.overrides}</h2>
      <div className="override-controls__sliders">
        {overrideTargets.map((target) => {
          const value = overrides?.[target] ?? 0;
          const maximum = target === 'rapid' ? 100 : 200;
          return (
            <label
              className={`override-slider${overrides === null ? ' override-slider--unknown' : ''}`}
              key={target}
            >
              <span>{de.status[target]}</span>
              <output>{overrides === null ? de.common.unknown : `${value.toFixed(0)} %`}</output>
              <input
                aria-label={de.status[target]}
                // SAFETY: Without the present value the slider stands somewhere, and the first touch
                // would send that.
                disabled={disabled || overrides === null}
                max={maximum}
                min="0"
                onChange={(event) => setLatest(target, Number(event.currentTarget.value))}
                step="1"
                type="range"
                value={value}
              />
            </label>
          );
        })}
      </div>
    </section>
  );
}

/**
 * Ein gezogener Regler liefert Dutzende Werte je Sekunde, LinuxCNC braucht für jeden 20 ms. Je
 * Regler ist deshalb höchstens ein Kommando unterwegs. Danach folgt der Wert, bei dem er dann steht.
 */
function useLatestValue(onSet: OverrideSender): (target: OverrideTarget, value: number) => void {
  const underway = useRef(new Map<OverrideTarget, number | null>());
  return useCallback(
    (target, value) => {
      const send = async (next: number) => {
        underway.current.set(target, null);
        try {
          await onSet(target, next);
        } catch {
          // Eine unterbrochene Verbindung zeigt schon die Statusleiste.
        }
        const later = underway.current.get(target) ?? null;
        underway.current.delete(target);
        if (later !== null) {
          await send(later);
        }
      };
      if (underway.current.has(target)) {
        underway.current.set(target, value);
      } else {
        void send(value);
      }
    },
    [onSet],
  );
}
