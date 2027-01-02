import type { ReactNode } from 'react';

import type {
  MachineFacts,
  ProfileValidation,
  ProfileValidationError,
} from '../../api/profile-api';
import { Choice } from '../../components/choice';
import { Pane } from '../../components/pane';
import { TouchButton } from '../../components/touch-button';
import { de, interpolate } from '../../i18n/de';
import { formPages, pageOf, type FormPageId } from './form-pages';
import { labelOf } from './labels';
import { problemText } from './use-profile-form';
import { canActivate } from './warnings';

interface CheckPageProps {
  /** Zeilen, die anders lauten als im aktiven Profil, `null`, wenn es niemand weiß. */
  diff: readonly string[] | null;
  /** Womit die Maschine arbeitet. */
  inForce: string;
  isBusy: boolean;
  /** Die Maschine arbeitet genau mit dem, was im Editor steht. */
  isInForce: boolean;
  /** Ob es dieselbe Maschine unter neuem Namen ist, `null`, solange es niemand gesagt hat. */
  isSameMachine: boolean | null;
  name: string;
  onActivate: () => void;
  onCheckAgain: () => void;
  onExpert: () => void;
  onIsSameMachine: (isSame: boolean) => void;
  onPage: (page: FormPageId) => void;
  onRead: (ids: readonly string[]) => void;
  /** Die `id` jeder Warnung, die der Bediener gelesen hat. */
  read: readonly string[];
  /** `null`, solange nichts geprüft ist. */
  validation: ProfileValidation | null;
}

/** Prüfen und aktivieren: was noch fehlt, welche Folgen das Profil hat, und der Knopf dafür. */
export function CheckPage(props: CheckPageProps) {
  const { diff, inForce, isBusy, name, validation } = props;
  return (
    <Pane
      aside={<strong className="profile-form__name">{name}</strong>}
      className="profile-check"
      title={de.configuration.validate}
    >
      {validation === null ? (
        <p className="hint">{isBusy ? de.configuration.checking : de.configuration.notChecked}</p>
      ) : validation.valid ? (
        <ValidProfile {...props} validation={validation} />
      ) : (
        <Problems onExpert={props.onExpert} onPage={props.onPage} validation={validation} />
      )}
      <p className="hint">{inForce}</p>
      <div className="actions">
        <TouchButton disabled={isBusy} onClick={props.onCheckAgain}>
          {de.configuration.checkAgain}
        </TouchButton>
        {/* Nennt das Profil. Wer in der Liste danebengetippt hat, sieht es hier noch rechtzeitig.
            SAFETY: What is in force already cannot be activated again (B-265). */}
        <TouchButton
          disabled={
            isBusy || props.isInForce || !canActivate(validation, props.read, props.isSameMachine)
          }
          onClick={props.onActivate}
          tone="primary"
        >
          {interpolate(de.configuration.apply, { name })}
        </TouchButton>
      </div>
      <section aria-labelledby="configuration-diff-title">
        <h3 id="configuration-diff-title">{de.configuration.diff}</h3>
        {diff === null || diff.length === 0 ? (
          <p>{diff === null ? de.configuration.unknownDiff : de.configuration.noDiff}</p>
        ) : (
          <pre>{diff.join('\n')}</pre>
        )}
      </section>
    </Pane>
  );
}

function ValidProfile({
  isSameMachine,
  onIsSameMachine,
  onRead,
  read,
  validation,
}: CheckPageProps & { validation: ProfileValidation }) {
  const identity = validation.warnings.find((warning) => warning.asks_for_identity);
  const others = validation.warnings.filter((warning) => !warning.asks_for_identity);
  const fresh = others.filter((warning) => !warning.confirmed);
  const known = others.filter((warning) => warning.confirmed);
  return (
    <>
      {validation.machine === null || identity !== undefined ? null : (
        <p className="note">{machineText(validation.machine)}</p>
      )}
      {identity === undefined ? null : (
        <div className="note" data-tone="caution">
          <p>{identity.message}</p>
          <Choice
            label={de.configuration.identity}
            onChoose={(answer) => onIsSameMachine(answer === 'same')}
            options={[
              ['same', de.configuration.sameMachine],
              ['other', de.configuration.otherMachine],
            ]}
            showsLabel
            value={isSameMachine === null ? undefined : isSameMachine ? 'same' : 'other'}
          />
        </div>
      )}
      {fresh.length === 0 ? (
        identity === undefined ? (
          <p className="note" data-tone="running">
            {de.configuration.valid}
          </p>
        ) : null
      ) : (
        // SAFETY: One by one. „Alle bestätigen“ would mean that nobody has read any of them.
        <fieldset className="note" data-tone="caution">
          <legend>{de.configuration.warnings}</legend>
          <p>{de.configuration.warningsHint}</p>
          {fresh.map(({ id, message }) => (
            <Check
              isSet={read.includes(id)}
              key={id}
              onChange={(isRead) => {
                const rest = read.filter((other) => other !== id);
                onRead(isRead ? [...rest, id] : rest);
              }}
            >
              {message}
            </Check>
          ))}
        </fieldset>
      )}
      {known.length === 0 ? null : (
        // Für das Profil, das gilt, sind sie schon bestätigt. Wer nur etwas berichtigt, soll nicht
        // jedes Mal alles noch einmal ankreuzen, dann liest sie niemand mehr (ADR-0042).
        <section aria-label={de.configuration.knownWarnings} className="note">
          <strong>{de.configuration.knownWarnings}</strong>
          <ul>
            {known.map(({ id, message }) => (
              <li key={id}>{message}</li>
            ))}
          </ul>
        </section>
      )}
    </>
  );
}

function Check(props: { children: ReactNode; isSet: boolean; onChange(isSet: boolean): void }) {
  return (
    <label className="check">
      <input
        checked={props.isSet}
        onChange={(event) => props.onChange(event.currentTarget.checked)}
        type="checkbox"
      />
      <span>{props.children}</span>
    </label>
  );
}

/** Was noch fehlt oder nicht stimmt, nach den Seiten geordnet, auf denen es steht. */
function Problems({
  onExpert,
  onPage,
  validation,
}: {
  onExpert: () => void;
  onPage: (page: FormPageId) => void;
  validation: ProfileValidation;
}) {
  // Was an einer Zeile hängt, steht in keinem Feld. Das geht nur im Text.
  const inTheText = validation.errors.filter(({ line }) => line !== null);
  const inTheForm = validation.errors.filter(({ line }) => line === null);
  return (
    <section aria-label={de.configuration.validation} className="note" data-tone="danger">
      <strong>{de.configuration.invalid}</strong>
      <ProblemsOfPage label={de.configuration.expert} onOpen={onExpert} problems={inTheText} />
      {formPages.map((page) => (
        <ProblemsOfPage
          key={page}
          label={de.profile.pages[page]}
          onOpen={() => onPage(page)}
          problems={inTheForm.filter((problem) => pageOf(problem.path) === page)}
        />
      ))}
    </section>
  );
}

function ProblemsOfPage({
  label,
  onOpen,
  problems,
}: {
  label: string;
  onOpen: () => void;
  problems: readonly ProfileValidationError[];
}) {
  if (problems.length === 0) return null;
  return (
    <div className="profile-check__page">
      <TouchButton onClick={onOpen}>{label}</TouchButton>
      <ul>
        {problems.map((problem) => (
          <li key={`${problem.path} ${problem.expected}`}>
            {`${labelOf(problem.path)}: ${problemText(problem)}`}
          </li>
        ))}
      </ul>
    </div>
  );
}

/** Sagt, wessen Nullpunkte, Werkzeuge und Nachweise nach dem Aktivieren gelten (ADR-0030). */
function machineText({ name, new: isNew, proofs, systems, tools }: MachineFacts): string {
  const texts = de.configuration;
  if (isNew) return interpolate(texts.machineIsNew, { name });
  const parts = [
    tools === null
      ? texts.machineToolsUnknown
      : tools === 1
        ? texts.machineTool
        : interpolate(texts.machineTools, { count: tools }),
    systems.length === 0
      ? texts.machineNoZeros
      : interpolate(texts.machineZeros, {
          systems: systems.map((system) => system.toUpperCase()).join(', '),
        }),
    ...(proofs === 0 ? [] : [interpolate(texts.machineProofs, { count: proofs })]),
  ];
  return interpolate(texts.machineKeeps, { name, parts: parts.join(', ') });
}
