import { useRef } from 'react';

interface NumberFieldProps {
  /** Nur ganze Zahlen, etwa eine Nummer. */
  isWhole?: boolean;
  label: string;
  onChange: (text: string) => void;
  required?: boolean;
  value: string;
}

/**
 * Feld für eine Zahl.
 *
 * SAFETY: The first tap selects what is in it, so that typing replaces it. Whoever tapped beside a 0
 * and typed „-3“ got „-30“, and could confirm it.
 */
export function NumberField({
  isWhole = false,
  label,
  onChange,
  required = false,
  value,
}: NumberFieldProps) {
  const wasActive = useRef(false);
  return (
    <label className="field">
      <span>{label}</span>
      <input
        inputMode={isWhole ? 'numeric' : 'decimal'}
        onChange={(event) => onChange(event.currentTarget.value)}
        onClick={(event) => {
          if (!wasActive.current) event.currentTarget.select();
          wasActive.current = true;
        }}
        onBlur={() => {
          wasActive.current = false;
        }}
        required={required}
        value={value}
      />
    </label>
  );
}
