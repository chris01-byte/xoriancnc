import type { CommandResponse, StatusData } from '../api/protocol';
import { de } from '../i18n/de';

type OverrideTarget = keyof StatusData['overrides'];

interface OverrideControlsProps {
  disabled: boolean;
  overrides: StatusData['overrides'] | null;
  onSet: (target: OverrideTarget, value: number) => Promise<CommandResponse>;
}

const overrideTargets: readonly OverrideTarget[] = ['feed', 'rapid', 'spindle'];

/** Rendert die vom Service gemeldeten Overrides und sendet nur Bedienabsichten. */
export function OverrideControls({ disabled, overrides, onSet }: OverrideControlsProps) {
  return (
    <section aria-label={de.status.overrides} className="override-controls">
      <h2>{de.status.overrides}</h2>
      <div className="override-controls__sliders">
        {overrideTargets.map((target) => {
          const value = overrides?.[target] ?? 0;
          const maximum = target === 'rapid' ? 100 : 200;
          return (
            <label className="override-slider" key={target}>
              <span>{de.status[target]}</span>
              <output>{overrides === null ? de.common.unknown : `${value.toFixed(0)} %`}</output>
              <input
                aria-label={de.status[target]}
                disabled={disabled}
                max={maximum}
                min="0"
                onChange={(event) => {
                  const nextValue = Number(event.currentTarget.value);
                  void onSet(target, nextValue).catch(() => undefined);
                }}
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
