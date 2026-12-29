import { useCallback, useEffect, useMemo, useRef, useState } from 'react';

import {
  mesaBoards,
  type ControllerDetection,
  type MesaBoard,
  type ProfileApi,
  type ProfileDescriptor,
  type ProfileValidation,
} from '../api/profile-api';
import { axes, type Axis, type ProfileActivationStatus, type StatusData } from '../api/protocol';
import { Choice } from '../components/choice';
import { ConfirmDialog } from '../components/confirm-dialog';
import { Pane } from '../components/pane';
import { Signal } from '../components/signal';
import { Softkey, Softkeys } from '../components/softkeys';
import { TouchButton } from '../components/touch-button';
import type { CommandSender } from '../features/setup/use-continuous-jog';
import { de, interpolate } from '../i18n/de';
import {
  readFields,
  writeField,
  type ControllerType,
  type ProfileFields,
} from '../state/profile-text';

interface ConfigurationViewProps {
  api: ProfileApi;
  sendCommand: CommandSender;
  status: StatusData | null;
  /** Stand der letzten Aktivierung. Er gilt auch, während die Steuerung neu startet. */
  activation?: ProfileActivationStatus | null;
}

type ConfigurationMode = 'wizard' | 'expert';

const wizardSteps = de.configuration.steps;
const switches = ['min', 'max', 'home'] as const;

/**
 * Profil-Editor mit absichtlich schmalem Assistenten: Er speichert nur TOML
 * als Entwurf und lässt die verbindliche Profilprüfung beim Service.
 */
export function ConfigurationView({
  api,
  sendCommand,
  status,
  activation = null,
}: ConfigurationViewProps) {
  const [mode, setMode] = useState<ConfigurationMode>('wizard');
  const [profiles, setProfiles] = useState<ProfileDescriptor[]>([]);
  const [profileName, setProfileName] = useState('draft-maschine');
  const [toml, setToml] = useState('');
  const [activeToml, setActiveToml] = useState('');
  const [step, setStep] = useState(0);
  const [axesChecked, setAxesChecked] = useState(false);
  const [limitsChecked, setLimitsChecked] = useState(false);
  const [spindleChecked, setSpindleChecked] = useState(false);
  const [estopReady, setEstopReady] = useState(false);
  const [validation, setValidation] = useState<ProfileValidation | null>(null);
  const [confirmed, setConfirmed] = useState<readonly string[]>([]);
  const [detection, setDetection] = useState<ControllerDetection | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [directionConfirmationOpen, setDirectionConfirmationOpen] = useState(false);

  const selectedProfile = useMemo(
    () => profiles.find((profile) => profile.name === profileName) ?? null,
    [profileName, profiles],
  );
  const profileIsActive = selectedProfile?.active ?? false;
  const testStepsAllowed = profileIsActive;
  const diff = useMemo(() => profileDiff(activeToml, toml), [activeToml, toml]);
  const fields = useMemo(() => readFields(toml), [toml]);

  // SAFETY: A result belongs to the text that was checked, and to its name. Checking takes a moment,
  // and somebody may go on typing.
  const edits = useRef(0);
  const forgetResult = useCallback(() => {
    edits.current += 1;
    setValidation(null);
  }, []);
  const editText = (change: string | ((text: string) => string)) => {
    setToml(change);
    forgetResult();
  };
  const editName = (name: string) => {
    setProfileName(name);
    forgetResult();
  };
  const editField = <Name extends keyof ProfileFields>(
    name: Name,
    value: NonNullable<ProfileFields[Name]>,
  ) => editText((text) => writeField(text, name, value));

  const loadProfiles = useCallback(
    async (preferredName?: string) => {
      setLoading(true);
      try {
        const descriptors = await api.list();
        setProfiles(descriptors);
        const active = descriptors.find((profile) => profile.active) ?? null;
        const resumable = descriptors.find((profile) => profile.draft) ?? null;
        const initial =
          descriptors.find((profile) => profile.name === preferredName) ?? resumable ?? active;
        let activeText = '';
        if (active !== null) {
          activeText = await api.read(active.name);
          setActiveToml(activeText);
        }
        if (initial !== null) {
          const text = initial.active ? activeText : await api.read(initial.name);
          setToml(text);
          setProfileName(
            initial.active && preferredName !== initial.name
              ? nextDraftName(initial.name, descriptors)
              : initial.name,
          );
        }
        setError(null);
      } catch (cause) {
        setError(messageFrom(cause));
      } finally {
        setLoading(false);
      }
    },
    [api],
  );

  useEffect(() => {
    const timer = window.setTimeout(() => void loadProfiles(), 0);
    return () => window.clearTimeout(timer);
  }, [loadProfiles]);

  const refreshList = useCallback(async () => {
    try {
      const descriptors = await api.list();
      setProfiles(descriptors);
      const active = descriptors.find((profile) => profile.active);
      if (active !== undefined) {
        setActiveToml(await api.read(active.name));
      }
    } catch (cause) {
      setError(messageFrom(cause));
    }
  }, [api]);

  // Beim Öffnen der Ansicht ist die Liste schon frisch. Ohne Verbindung fehlt die Aktivierung nur.
  const seenActivation = useRef(activation);
  useEffect(() => {
    const seen = seenActivation.current;
    if (
      activation === null ||
      (activation.name === seen?.name && activation.state === seen.state)
    ) {
      return undefined;
    }
    seenActivation.current = activation;
    if (activation.state !== 'ready') {
      return undefined;
    }
    // Erst jetzt nennt der Service das neue Profil aktiv. Der Text im Editor bleibt, vielleicht
    // hat ein anderes Gerät das Profil aktiviert.
    const timer = window.setTimeout(() => void refreshList(), 0);
    return () => window.clearTimeout(timer);
  }, [activation, refreshList]);

  const saveDraft = useCallback(async () => {
    const name = toProfileName(profileName);
    if (name !== profileName) {
      setProfileName(name);
    }
    try {
      const known = profiles.find((profile) => profile.name === name);
      if (known !== undefined && !known.draft) {
        // SAFETY: Nobody changes what is in force or ever was. As it is, it may be checked and
        // activated again. Read anew, for another window may have changed it.
        const isUnchanged = (await api.read(name)) === toml;
        setError(isUnchanged ? null : interpolate(de.configuration.isProtected, { name }));
        return isUnchanged ? name : null;
      }
      const descriptor = await api.save(name, toml);
      setProfiles((current) => replaceDescriptor(current, descriptor));
      setValidation(null);
      setError(null);
      return name;
    } catch (cause) {
      setError(messageFrom(cause));
      return null;
    }
  }, [api, profileName, profiles, toml]);

  const validate = useCallback(async () => {
    const checked = edits.current;
    setNotice(null);
    const name = await saveDraft();
    if (name === null) {
      return null;
    }
    try {
      const result = await api.validate(name);
      if (edits.current !== checked) {
        setNotice(de.configuration.changedMeanwhile);
        return null;
      }
      setValidation(result);
      setError(null);
      return result;
    } catch (cause) {
      setError(messageFrom(cause));
      return null;
    }
  }, [api, saveDraft]);

  const next = async () => {
    if (
      !stepIsValid(step, {
        profileName,
        fields,
        axesChecked,
        limitsChecked,
        spindleChecked,
        testStepsAllowed,
      })
    ) {
      setError(de.configuration.invalid);
      return;
    }
    const name = await saveDraft();
    if (name === null) {
      return;
    }
    if (step === wizardSteps.length - 1) {
      await validate();
      return;
    }
    setError(null);
    setStep((current) => Math.min(current + 1, wizardSteps.length - 1));
  };

  const open = async (from: ProfileDescriptor, name: string, atStep: number) => {
    try {
      editText(await api.read(from.name));
      setProfileName(name);
      // SAFETY: Whoever confirmed a warning meant the other profile.
      setConfirmed([]);
      setNotice(null);
      setError(null);
      setStep(atStep);
    } catch (cause) {
      setError(messageFrom(cause));
    }
  };

  const detect = async () => {
    const name = await saveDraft();
    if (name === null) {
      return;
    }
    try {
      setDetection(await api.detect(name));
      setError(null);
    } catch (cause) {
      setError(messageFrom(cause));
    }
  };

  const activate = async () => {
    const result = await validate();
    // SAFETY: Only what has been confirmed on this screen. If the profile has changed meanwhile, its
    // new warnings are listed now, and somebody has to read them first.
    if (result === null || !canActivate(result, confirmed)) {
      return;
    }
    setNotice(null);
    try {
      const answer = await api.activate(
        toProfileName(profileName),
        result.warnings.map(({ id }) => id),
      );
      if (answer.status === 'rejected') {
        setNotice(
          interpolate(de.configuration.activationRejected, { message: answer.message ?? '' }),
        );
      }
    } catch (cause) {
      setError(messageFrom(cause));
    }
  };

  const runDirectionTest = async () => {
    setDirectionConfirmationOpen(false);
    try {
      // SAFETY: One explicitly confirmed axis, 0.01 mm and 10 % feed override only.
      await sendCommand('override.set', { target: 'feed', value: 10 });
      await sendCommand('jog.increment', {
        axis: 'x',
        direction: 'plus',
        distance_mm: 0.01,
        velocity_mm_min: 50,
      });
      setNotice(de.configuration.directionTest);
    } catch (cause) {
      setError(messageFrom(cause));
    }
  };

  return (
    <section aria-label={de.configuration.title} className="configuration-view">
      <Softkeys>
        <Softkey aria-pressed={mode === 'wizard'} onPress={() => setMode('wizard')} slot={2}>
          {de.configuration.wizard}
        </Softkey>
        <Softkey aria-pressed={mode === 'expert'} onPress={() => setMode('expert')} slot={3}>
          {de.configuration.expert}
        </Softkey>
      </Softkeys>

      {loading ? <p className="hint">{de.configuration.loading}</p> : null}
      {error !== null ? (
        <p className="note" data-tone="danger" role="alert">
          {interpolate(de.configuration.error, { message: error })}
        </p>
      ) : null}
      {notice !== null ? <p className="note">{notice}</p> : null}
      {activation !== null ? (
        <p
          className="note"
          data-tone={activation.state === 'failed' ? 'danger' : 'action'}
          role={activation.state === 'failed' ? 'alert' : 'status'}
        >
          {interpolate(de.configuration.activation[activation.state], {
            name: activation.name,
            message: activation.message ?? '',
          }).trim()}
        </p>
      ) : null}

      <Pane title={de.configuration.profiles}>
        {profiles.length === 0 ? <p className="hint">{de.configuration.noProfiles}</p> : null}
        <div className="profiles">
          {profiles.map((profile) => (
            <div key={profile.name}>
              <div className="profiles__name">
                <strong>{profile.name}</strong>
                {profile.active ? <span>{de.configuration.active}</span> : null}
                {profile.draft ? <span>{de.configuration.draft}</span> : null}
              </div>
              {profile.draft ? (
                <TouchButton onClick={() => void open(profile, profile.name, 0)}>
                  {de.configuration.resume}
                </TouchButton>
              ) : (
                <TouchButton
                  onClick={() => void open(profile, nextDraftName(profile.name, profiles), 0)}
                >
                  {de.configuration.newDraft}
                </TouchButton>
              )}
              {profile.draft || profile.active ? null : (
                <TouchButton
                  onClick={() => void open(profile, profile.name, wizardSteps.length - 1)}
                >
                  {de.configuration.reuse}
                </TouchButton>
              )}
            </div>
          ))}
        </div>
      </Pane>

      {mode === 'wizard' ? (
        <Wizard
          axesChecked={axesChecked}
          confirmed={confirmed}
          detection={detection}
          directionAllowed={testStepsAllowed}
          estopReady={estopReady}
          fields={fields}
          limitsChecked={limitsChecked}
          onAxesChecked={setAxesChecked}
          onConfirmed={setConfirmed}
          onController={(value) => editField('controller', value)}
          onDetect={() => void detect()}
          onDirectionTest={() => setDirectionConfirmationOpen(true)}
          onEstopReady={setEstopReady}
          onLimitsChecked={setLimitsChecked}
          onMachineName={(value) => editField('machineName', value)}
          onMesaBoard={(value) => editField('mesaBoard', value)}
          onMesaIp={(value) => editField('mesaIp', value)}
          onNext={() => void next()}
          onPrevious={() => setStep((current) => Math.max(current - 1, 0))}
          onSave={() => void saveDraft()}
          onSpindleChecked={setSpindleChecked}
          onValidate={() => void validate()}
          onActivate={() => void activate()}
          profileName={profileName}
          setProfileName={editName}
          spindleChecked={spindleChecked}
          status={status}
          step={step}
          validation={validation}
        />
      ) : (
        <ExpertEditor
          confirmed={confirmed}
          diff={diff}
          onActivate={() => void activate()}
          onConfirmed={setConfirmed}
          onName={editName}
          onSave={() => void saveDraft()}
          onToml={editText}
          onValidate={() => void validate()}
          profileName={profileName}
          toml={toml}
          validation={validation}
        />
      )}

      {directionConfirmationOpen ? (
        <ConfirmDialog
          confirmLabel={de.configuration.directionConfirm}
          onCancel={() => setDirectionConfirmationOpen(false)}
          onConfirm={() => void runDirectionTest()}
          text={de.configuration.directionConfirmText}
          title={de.configuration.directionConfirmTitle}
        />
      ) : null}
    </section>
  );
}

interface WizardProps {
  axesChecked: boolean;
  confirmed: readonly string[];
  detection: ControllerDetection | null;
  directionAllowed: boolean;
  estopReady: boolean;
  /** `null`, wenn der Assistent sie nicht lesen kann. */
  fields: ProfileFields | null;
  limitsChecked: boolean;
  onAxesChecked(value: boolean): void;
  onConfirmed(value: readonly string[]): void;
  onController(value: ControllerType): void;
  onDetect(): void;
  onDirectionTest(): void;
  onEstopReady(value: boolean): void;
  onLimitsChecked(value: boolean): void;
  onMachineName(value: string): void;
  onMesaBoard(value: MesaBoard): void;
  onMesaIp(value: string): void;
  onNext(): void;
  onPrevious(): void;
  onSave(): void;
  onSpindleChecked(value: boolean): void;
  onValidate(): void;
  onActivate(): void;
  profileName: string;
  setProfileName(value: string): void;
  spindleChecked: boolean;
  status: StatusData | null;
  step: number;
  validation: ProfileValidation | null;
}

function Wizard(props: WizardProps) {
  const currentStep = wizardSteps[props.step] ?? wizardSteps[0];
  return (
    <Pane
      aside={<span>{`${props.step + 1}/${wizardSteps.length}`}</span>}
      className="wizard"
      title={de.configuration.wizard}
    >
      <ol aria-label={de.configuration.wizard} className="wizard__steps">
        {wizardSteps.map((label, index) => (
          <li aria-current={index === props.step ? 'step' : undefined} key={label}>
            {label}
          </li>
        ))}
      </ol>
      <h3>{currentStep}</h3>
      {props.step === 0 ? <GroundData {...props} /> : null}
      {props.step === 1 ? <ControllerStep {...props} /> : null}
      {props.step === 2 ? <AxesStep {...props} /> : null}
      {props.step === 3 ? <LimitsStep {...props} /> : null}
      {props.step === 4 ? <SpindleStep {...props} /> : null}
      {props.step === 5 ? <SummaryStep {...props} /> : null}
      <div className="actions">
        <TouchButton disabled={props.step === 0} onClick={props.onPrevious}>
          {de.configuration.previous}
        </TouchButton>
        <TouchButton onClick={props.onSave}>{de.configuration.saveDraft}</TouchButton>
        {props.step === wizardSteps.length - 1 ? (
          <TouchButton onClick={props.onValidate} tone="primary">
            {de.configuration.validate}
          </TouchButton>
        ) : (
          <TouchButton onClick={props.onNext} tone="primary">
            {de.configuration.next}
          </TouchButton>
        )}
      </div>
    </Pane>
  );
}

function GroundData({ fields, onMachineName, profileName, setProfileName }: WizardProps) {
  return (
    <div className="fields">
      <label className="field">
        <span>{de.configuration.profileName}</span>
        <input
          onChange={(event) => setProfileName(event.currentTarget.value)}
          value={profileName}
        />
      </label>
      {fields === null ? (
        <Unreadable />
      ) : (
        <label className="field">
          <span>{de.configuration.machineName}</span>
          <input
            onChange={(event) => onMachineName(event.currentTarget.value)}
            value={fields.machineName}
          />
        </label>
      )}
    </div>
  );
}

function Unreadable() {
  return (
    <p className="note" data-tone="caution">
      {de.configuration.unreadable}
    </p>
  );
}

function ControllerStep(props: WizardProps) {
  const { fields } = props;
  return (
    <div className="fields">
      {fields === null ? (
        <Unreadable />
      ) : (
        <Choice
          className="field--wide"
          label={de.configuration.controller}
          onChoose={props.onController}
          options={[
            ['sim', de.configuration.controllerSim],
            ['mesa', de.configuration.controllerMesa],
          ]}
          showsLabel
          value={fields.controller ?? undefined}
        />
      )}
      {fields?.controller === 'mesa' ? (
        <>
          <Choice
            label={de.configuration.mesaBoard}
            onChoose={props.onMesaBoard}
            options={mesaBoards.map((board) => [board, de.configuration.boards[board]])}
            showsLabel
            value={fields.mesaBoard ?? undefined}
          />
          <label className="field">
            <span>{de.configuration.mesaIp}</span>
            <input
              onChange={(event) => props.onMesaIp(event.currentTarget.value)}
              value={fields.mesaIp}
            />
          </label>
        </>
      ) : null}
      <TouchButton onClick={props.onDetect}>{de.configuration.detect}</TouchButton>
      {props.detection !== null ? (
        <p
          className="note"
          data-tone={props.detection.controller.matches === false ? 'danger' : undefined}
        >
          {props.detection.controller.message}
        </p>
      ) : null}
    </div>
  );
}

function AxesStep(props: WizardProps) {
  return (
    <div className="wizard__step">
      <label className="check">
        <input
          checked={props.axesChecked}
          onChange={(event) => props.onAxesChecked(event.currentTarget.checked)}
          type="checkbox"
        />
        {de.configuration.axesChecked}
      </label>
      {props.directionAllowed ? (
        <>
          <label className="check">
            <input
              checked={props.estopReady}
              onChange={(event) => props.onEstopReady(event.currentTarget.checked)}
              type="checkbox"
            />
            {de.configuration.estopReady}
          </label>
          <p>{de.configuration.directionTestText}</p>
          <TouchButton disabled={!props.estopReady} onClick={props.onDirectionTest} tone="danger">
            {de.configuration.directionTest}
          </TouchButton>
        </>
      ) : (
        <p>{de.configuration.onlyAfterActivation}</p>
      )}
    </div>
  );
}

function LimitsStep(props: WizardProps) {
  return (
    <div className="wizard__step">
      <p>{de.configuration.liveLimits}</p>
      <dl className="signals">
        {axes.map((axis) => (
          <LimitState axis={axis} key={axis} status={props.status} />
        ))}
      </dl>
      {props.directionAllowed ? (
        <label className="check">
          <input
            checked={props.limitsChecked}
            onChange={(event) => props.onLimitsChecked(event.currentTarget.checked)}
            type="checkbox"
          />
          {de.configuration.limitsChecked}
        </label>
      ) : (
        <p>{de.configuration.onlyAfterActivation}</p>
      )}
    </div>
  );
}

function SpindleStep(props: WizardProps) {
  return (
    <div className="wizard__step">
      {props.directionAllowed ? (
        <label className="check">
          <input
            checked={props.spindleChecked}
            onChange={(event) => props.onSpindleChecked(event.currentTarget.checked)}
            type="checkbox"
          />
          {de.configuration.spindleChecked}
        </label>
      ) : (
        <p>{de.configuration.onlyAfterActivation}</p>
      )}
    </div>
  );
}

function SummaryStep(props: WizardProps) {
  return (
    <div className="wizard__step">
      <ValidationResult
        confirmed={props.confirmed}
        onConfirmed={props.onConfirmed}
        validation={props.validation}
      />
      <TouchButton
        disabled={!canActivate(props.validation, props.confirmed)}
        onClick={props.onActivate}
        tone="primary"
      >
        {de.configuration.apply}
      </TouchButton>
    </div>
  );
}

interface ExpertEditorProps {
  confirmed: readonly string[];
  diff: string[];
  onActivate(): void;
  onConfirmed(value: readonly string[]): void;
  onName(value: string): void;
  onSave(): void;
  onToml(value: string): void;
  onValidate(): void;
  profileName: string;
  toml: string;
  validation: ProfileValidation | null;
}

function ExpertEditor(props: ExpertEditorProps) {
  return (
    <Pane className="expert" title={de.configuration.expert}>
      <p className="hint">{de.configuration.expertHint}</p>
      <label className="field">
        <span>{de.configuration.profileName}</span>
        <input
          onChange={(event) => props.onName(event.currentTarget.value)}
          value={props.profileName}
        />
      </label>
      <textarea
        aria-label={de.configuration.expert}
        onChange={(event) => props.onToml(event.currentTarget.value)}
        spellCheck={false}
        value={props.toml}
      />
      <div className="actions">
        <TouchButton onClick={props.onSave}>{de.configuration.save}</TouchButton>
        <TouchButton onClick={props.onValidate} tone="primary">
          {de.configuration.validate}
        </TouchButton>
        <TouchButton
          disabled={!canActivate(props.validation, props.confirmed)}
          onClick={props.onActivate}
          tone="primary"
        >
          {de.configuration.apply}
        </TouchButton>
      </div>
      <ValidationResult
        confirmed={props.confirmed}
        onConfirmed={props.onConfirmed}
        validation={props.validation}
      />
      <section aria-labelledby="configuration-diff-title">
        <h3 id="configuration-diff-title">{de.configuration.diff}</h3>
        {props.diff.length === 0 ? (
          <p>{de.configuration.noDiff}</p>
        ) : (
          <pre>{props.diff.join('\n')}</pre>
        )}
      </section>
    </Pane>
  );
}

/** Ob ein geprüftes Profil gilt und jede seiner Warnungen bestätigt ist. */
function canActivate(
  validation: ProfileValidation | null,
  confirmed: readonly string[],
): validation is ProfileValidation {
  return (
    validation !== null &&
    validation.valid &&
    validation.warnings.every(({ id }) => confirmed.includes(id))
  );
}

function ValidationResult({
  confirmed,
  onConfirmed,
  validation,
}: {
  confirmed: readonly string[];
  onConfirmed(value: readonly string[]): void;
  validation: ProfileValidation | null;
}) {
  if (validation === null) {
    return null;
  }
  if (validation.valid) {
    return validation.warnings.length === 0 ? (
      <p className="note" data-tone="running">
        {de.configuration.valid}
      </p>
    ) : (
      // SAFETY: One by one. „Alle bestätigen“ would mean that nobody has read any of them.
      <fieldset className="note" data-tone="caution">
        <legend>{de.configuration.warnings}</legend>
        <p>{de.configuration.warningsHint}</p>
        {validation.warnings.map(({ id, message }) => (
          <label className="check" key={id}>
            <input
              checked={confirmed.includes(id)}
              onChange={() =>
                onConfirmed(
                  confirmed.includes(id)
                    ? confirmed.filter((other) => other !== id)
                    : [...confirmed, id],
                )
              }
              type="checkbox"
            />
            <span>{message}</span>
          </label>
        ))}
      </fieldset>
    );
  }
  return (
    <section aria-label={de.configuration.validation} className="note" data-tone="danger">
      <strong>{de.configuration.invalid}</strong>
      <ul>
        {validation.errors.map((issue) => (
          <li key={`${issue.path}-${issue.message}`}>
            {interpolate(de.configuration.validationPath, {
              path: issue.path,
              expected: issue.expected,
              found: issue.found,
            })}{' '}
            — {issue.message}
          </li>
        ))}
      </ul>
    </section>
  );
}

/** SAFETY: What nobody can read is not „frei“. */
function LimitState({ axis, status }: { axis: Axis; status: StatusData | null }) {
  const limits = status?.io?.limits[axis];
  return switches.map((name) => {
    const isActive = limits?.[name];
    return (
      <Signal
        key={name}
        label={`${de.axis[axis]} ${de.diagnostics.switches[name]}`}
        state={isActive == null ? 'unknown' : isActive ? 'notable' : 'normal'}
      >
        {isActive === undefined
          ? de.common.unknown
          : isActive === null
            ? de.diagnostics.notConnected
            : isActive
              ? de.diagnostics.triggered
              : de.diagnostics.free}
      </Signal>
    );
  });
}

function replaceDescriptor(
  descriptors: ProfileDescriptor[],
  replacement: ProfileDescriptor,
): ProfileDescriptor[] {
  const index = descriptors.findIndex((descriptor) => descriptor.name === replacement.name);
  return index === -1
    ? [...descriptors, replacement]
    : descriptors.map((descriptor) =>
        descriptor.name === replacement.name ? replacement : descriptor,
      );
}

function stepIsValid(
  step: number,
  values: {
    profileName: string;
    fields: ProfileFields | null;
    axesChecked: boolean;
    limitsChecked: boolean;
    spindleChecked: boolean;
    testStepsAllowed: boolean;
  },
): boolean {
  // Was der Assistent nicht lesen kann, beurteilt am Ende der Service.
  const { fields } = values;
  if (step === 0) {
    return (
      toProfileName(values.profileName) === values.profileName &&
      (fields === null || fields.machineName.trim().length > 0)
    );
  }
  if (step === 1) {
    return (
      fields === null ||
      fields.controller === 'sim' ||
      (fields.controller === 'mesa' && fields.mesaBoard !== null && isIpv4(fields.mesaIp))
    );
  }
  if (step === 2) {
    return values.axesChecked;
  }
  if (step === 3) {
    return !values.testStepsAllowed || values.limitsChecked;
  }
  if (step === 4) {
    return !values.testStepsAllowed || values.spindleChecked;
  }
  return true;
}

function toProfileName(value: string): string {
  const normalized = value
    .toLowerCase()
    .trim()
    .replace(/[^a-z0-9-]+/g, '-')
    .replace(/^-+|-+$/g, '');
  const prefixed = /^[a-z]/.test(normalized) ? normalized : `draft-${normalized}`;
  return (prefixed || 'draft-maschine').slice(0, 64);
}

function nextDraftName(sourceName: string, descriptors: ProfileDescriptor[]): string {
  const base = toProfileName(`draft-${sourceName.replace(/^draft-(.+?)(?:-\d+)?$/, '$1')}`);
  if (!descriptors.some((descriptor) => descriptor.name === base)) {
    return base;
  }
  for (let counter = 2; counter < 1000; counter += 1) {
    const candidate = toProfileName(`${base}-${counter}`);
    if (!descriptors.some((descriptor) => descriptor.name === candidate)) {
      return candidate;
    }
  }
  return toProfileName(`${base}-neu`);
}

function isIpv4(value: string): boolean {
  const parts = value.split('.');
  return parts.length === 4 && parts.every((part) => /^\d+$/.test(part) && Number(part) <= 255);
}

function profileDiff(active: string, candidate: string): string[] {
  const activeLines = active.split('\n');
  const candidateLines = candidate.split('\n');
  const lines: string[] = [];
  const length = Math.max(activeLines.length, candidateLines.length);
  for (let index = 0; index < length; index += 1) {
    const before = activeLines[index];
    const after = candidateLines[index];
    if (before === after) {
      continue;
    }
    if (before !== undefined) {
      lines.push(`- ${before}`);
    }
    if (after !== undefined) {
      lines.push(`+ ${after}`);
    }
  }
  return lines;
}

function messageFrom(cause: unknown): string {
  return cause instanceof Error ? cause.message : de.localErrors.invalidServiceResponse;
}
