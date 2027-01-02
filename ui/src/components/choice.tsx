import type { ReactNode } from 'react';

import { TouchButton } from './touch-button';

interface ChoiceProps<Value extends number | string | null> {
  className?: string;
  disabled?: boolean;
  label: string;
  onChoose: (value: Value) => void;
  options: readonly (readonly [value: Value, text: ReactNode])[];
  /** Ob die Beschriftung darüber zu lesen ist oder nur vorgelesen wird. */
  showsLabel?: boolean;
  /** Was gerade gilt, `undefined`, wenn es nicht zu lesen ist. */
  value: Value | undefined;
}

/**
 * Eines von mehreren, jedes mit eigener Taste.
 *
 * SAFETY: Never a list of the browser. While one is open, the next press only closes it, even when it
 * was meant for „Stopp“.
 */
export function Choice<Value extends number | string | null>({
  className,
  disabled = false,
  label,
  onChoose,
  options,
  showsLabel = false,
  value,
}: ChoiceProps<Value>) {
  return (
    <fieldset aria-label={label} className={['choice', className].filter(Boolean).join(' ')}>
      {showsLabel ? <legend>{label}</legend> : null}
      {options.map(([option, text]) => (
        <TouchButton
          aria-pressed={option === value}
          disabled={disabled}
          key={option}
          onClick={() => onChoose(option)}
        >
          {text}
        </TouchButton>
      ))}
    </fieldset>
  );
}
