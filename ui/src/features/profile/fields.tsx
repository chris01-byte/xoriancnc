import { createContext, useContext, useId, useRef, type ReactNode } from 'react';

import type { ProfileValue } from '../../api/profile-api';
import { axes, type Axis } from '../../api/protocol';
import { Choice } from '../../components/choice';
import { TouchButton } from '../../components/touch-button';
import { de } from '../../i18n/de';
import { isAmbiguous, parseNumber } from '../../i18n/format';
import type { ProfileForm } from './use-profile-form';
import { numberText, terminalAt, valueAt } from './values';

/** Die Seite, in der die Felder stehen: das Profil dahinter und welches Feld gerade erklärt wird. */
export interface FormPage {
  form: ProfileForm;
  /** Erklärt dieses Feld unten in der Hilfezeile. */
  explain: (path: string) => void;
}

const Page = createContext<FormPage | null>(null);
export const FormPageContext = Page;

function useFormPage(): FormPage {
  const page = useContext(Page);
  if (page === null) throw new Error('Felder gibt es nur auf einer Seite zum Ausfüllen.');
  return page;
}

interface FieldProps {
  /** Steht nichts da, ist es auch gut. */
  isOptional?: boolean;
  /** So heißt das Feld, auch vorgelesen. */
  label: string;
  /** Stelle im Profil. */
  path: string;
}

/** Wie ein Feld aussieht: `missing` fehlt noch, `wrong` stimmt nicht. */
function useFieldState(path: string, isOptional: boolean): 'missing' | 'wrong' | undefined {
  const { form } = useFormPage();
  if (!isOptional && form.isMissing(path)) return 'missing';
  const problem = form.problemAt(path);
  return problem === null ? undefined : 'wrong';
}

interface NumberInputProps extends FieldProps {
  isWhole?: boolean;
  /** So viele Einheiten des Profils sind eine im Feld: 1000 ns sind 1 µs. */
  perUnit?: number;
}

/** Eine Zahl. Sie gilt, sobald jemand das Feld verlässt. */
export function NumberInput({
  isOptional = false,
  isWhole = false,
  label,
  path,
  perUnit = 1,
}: NumberInputProps) {
  const { form } = useFormPage();
  const state = useFieldState(path, isOptional);
  return (
    <TypedInput
      inputMode={isWhole ? 'numeric' : 'decimal'}
      isUsableText={(text) => isUsable(readNumber(text), isWhole)}
      label={label}
      onDone={(text) => {
        const number = readNumber(text);
        if (text.trim() === '') form.apply([{ path, value: null }], [path]);
        else if (isUsable(number, isWhole))
          form.apply(
            [{ path, value: perUnit === 1 ? number : Math.round(number * perUnit) }],
            [path],
          );
      }}
      path={path}
      state={state}
      value={numberText(valueAt(form.values, path), perUnit)}
    />
  );
}

/** Ein kurzer Text, etwa ein Name oder eine Adresse. */
export function TextInput({ isOptional = false, label, path }: FieldProps) {
  const { form } = useFormPage();
  const state = useFieldState(path, isOptional);
  const value = valueAt(form.values, path);
  return (
    <TypedInput
      label={label}
      onDone={(text) =>
        form.apply([{ path, value: text.trim() === '' ? null : text.trim() }], [path])
      }
      path={path}
      state={state}
      value={typeof value === 'string' ? value : ''}
    />
  );
}

/** Liest eine Zahl. Was zweierlei heißen kann, ist keine. */
const readNumber = (text: string) => (isAmbiguous(text) ? Number.NaN : parseNumber(text));
const isUsable = (number: number, isWhole: boolean) =>
  Number.isFinite(number) && (!isWhole || Number.isInteger(number));

interface TypedInputProps {
  /** Unter diesem Namen merkt sich das Formular, was jemand gerade tippt. */
  at?: string;
  inputMode?: 'numeric' | 'decimal' | 'text';
  /** Ob sich mit dem Getippten etwas anfangen lässt. */
  isUsableText?: (text: string) => boolean;
  label: string;
  onDone: (text: string) => void;
  path: string;
  state: 'missing' | 'wrong' | undefined;
  value: string;
}

/**
 * SAFETY: The first tap selects what is in it, so that typing replaces it. Whoever tapped beside a 0
 * and typed „-3“ got „-30“.
 */
function TypedInput({
  at,
  inputMode = 'text',
  isUsableText = () => true,
  label,
  onDone,
  path,
  state,
  value,
}: TypedInputProps) {
  const { explain, form } = useFormPage();
  const wasActive = useRef(false);
  const name = at ?? path;
  const typed = form.typed[name];
  const isUnusable = typed !== undefined && typed.trim() !== '' && !isUsableText(typed);
  const finish = () => {
    if (typed === undefined || isUnusable) return;
    if (typed === value) form.forget(name);
    else onDone(typed);
  };
  return (
    <input
      aria-invalid={state === 'wrong' || isUnusable}
      aria-label={label}
      className="profile-input"
      data-state={isUnusable ? 'wrong' : state}
      inputMode={inputMode}
      onBlur={() => {
        wasActive.current = false;
        finish();
      }}
      onChange={(event) => form.type(name, event.currentTarget.value)}
      onClick={(event) => {
        if (!wasActive.current) event.currentTarget.select();
        wasActive.current = true;
      }}
      onFocus={() => explain(path)}
      onKeyDown={(event) => {
        if (event.key === 'Enter') finish();
      }}
      placeholder={state === 'missing' ? de.profile.stillMissing : undefined}
      value={typed ?? value}
    />
  );
}

interface TerminalInputProps extends FieldProps {
  /** Ein Ausgang mit Umkehrung, etwa die Freigabe eines Antriebs. */
  hasInversion?: boolean;
  kind: 'input' | 'output';
}

/**
 * Eine Klemme der Karte: ihre Nummer, und beim Eingang, ob dort ein Öffner oder ein Schließer hängt.
 * Ein leeres Feld heißt: nicht angeschlossen.
 *
 * SAFETY: A new input begins as a normally closed contact. Only there a torn wire is noticed.
 */
export function TerminalInput({
  hasInversion = false,
  isOptional = false,
  kind,
  label,
  path,
}: TerminalInputProps) {
  const { explain, form } = useFormPage();
  const state = useFieldState(path, isOptional);
  const terminal = terminalAt(form.values, path);
  const at = `${path}.${kind}`;
  const contact = terminal?.contact ?? 'normally_closed';
  const inverted = terminal?.inverted ?? false;
  const write = (change: { number?: number | string; contact?: string; inverted?: boolean }) => {
    const number = change.number ?? terminal?.number;
    if (number === undefined) return;
    const value: ProfileValue =
      kind === 'input'
        ? { input: number, contact: change.contact ?? contact }
        : hasInversion
          ? { output: number, inverted: change.inverted ?? inverted }
          : { output: number };
    form.apply([{ path, value }], [at]);
  };
  const other = contact === 'normally_closed' ? 'normally_open' : 'normally_closed';
  return (
    <div className="terminal-input">
      <TypedInput
        at={at}
        inputMode="numeric"
        isUsableText={(text) => isUsable(readNumber(text), true)}
        label={label}
        onDone={(text) => {
          const number = readNumber(text);
          if (text.trim() === '') form.apply([{ path, value: null }], [at]);
          else if (isUsable(number, true)) write({ number });
        }}
        path={path}
        state={state}
        value={terminal === null ? '' : String(terminal.number)}
      />
      {terminal === null || (kind === 'output' && !hasInversion) ? null : kind === 'input' ? (
        <TouchButton
          aria-label={`${label}, ${de.profile.contacts[contact]}`}
          onClick={() => {
            explain('contact');
            write({ contact: other });
          }}
        >
          {de.profile.contacts[contact]}
        </TouchButton>
      ) : (
        <TouchButton
          aria-label={`${label}, ${inverted ? de.profile.inverted : de.profile.straight}`}
          onClick={() => {
            explain('inverted');
            write({ inverted: !inverted });
          }}
        >
          {inverted ? de.profile.inverted : de.profile.straight}
        </TouchButton>
      )}
    </div>
  );
}

interface SelectionProps<Value extends string | number | boolean> extends FieldProps {
  /** Diese Wahl heißt: keine Angabe. */
  clear?: Value;
  /** Was sonst noch dazu gehört, wenn jemand etwas anderes wählt. */
  along?: (value: Value) => readonly { path: string; value: ProfileValue | null }[];
  options: readonly (readonly [value: Value, text: string])[];
  showsLabel?: boolean;
}

/** Eines von mehreren. Es gilt sofort. */
export function Selection<Value extends string | number | boolean>({
  along,
  clear,
  isOptional = false,
  label,
  options,
  path,
  showsLabel = false,
}: SelectionProps<Value>) {
  const { explain, form } = useFormPage();
  const state = useFieldState(path, isOptional);
  const value = valueAt(form.values, path) ?? clear;
  return (
    <div className="profile-choice" data-state={state}>
      <Choice<string>
        label={label}
        onChoose={(chosen) => {
          explain(path);
          const [next] = options.find(([option]) => String(option) === chosen) ?? [];
          if (next === undefined || chosen === String(value)) return;
          const written = next === clear ? null : typed(next);
          form.apply([{ path, value: written }, ...(along?.(next) ?? [])]);
        }}
        options={options.map(([option, text]) => [String(option), text])}
        showsLabel={showsLabel}
        value={value === undefined ? undefined : String(value)}
      />
    </div>
  );
}

/** „true“ steht nur in der Wahl als Wort. Im Profil ist es ein Wahrheitswert. */
const typed = (value: string | number | boolean) =>
  value === 'true' ? true : value === 'false' ? false : value;

export interface AxisRow {
  /** Ohne Inhalt bleibt die Zelle leer: An dieser Achse gibt es das nicht. */
  cell: (axis: Axis) => ReactNode;
  label: string;
  unit?: string;
}

/**
 * Dieselben Angaben für X, Y und Z nebeneinander, eine Zeile je Angabe. So steht es auch im
 * Datenblatt, und wer drei gleiche Antriebe hat, sieht sofort, wo einer abweicht.
 */
export function AxisTable({ rows }: { rows: readonly AxisRow[] }) {
  const id = useId();
  return (
    <table className="axis-table">
      <thead>
        <tr>
          <th scope="col">{de.profile.perAxis}</th>
          {axes.map((axis) => (
            <th key={axis} scope="col">
              {de.axis[axis]}
            </th>
          ))}
        </tr>
      </thead>
      <tbody>
        {rows.map(({ cell, label, unit }) => (
          <tr key={`${id}-${label}`}>
            <th scope="row">
              {label}
              {unit === undefined ? null : <small>{unit}</small>}
            </th>
            {axes.map((axis) => (
              <td key={axis}>{cell(axis)}</td>
            ))}
          </tr>
        ))}
      </tbody>
    </table>
  );
}

/** Eine Angabe mit ihrem Namen davor, außerhalb der Tabelle. */
export function Labelled({
  children,
  label,
  unit,
}: {
  children: ReactNode;
  label: string;
  unit?: string;
}) {
  return (
    <div className="profile-field">
      <span>
        {label}
        {unit === undefined ? null : <small>{unit}</small>}
      </span>
      {children}
    </div>
  );
}
