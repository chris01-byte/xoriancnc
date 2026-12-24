import { useCallback, useEffect, useMemo, useRef, useState } from 'react';

import {
  type ControllerDetection,
  type ProfileApi,
  type ProfileDescriptor,
  type ProfileValidation,
} from '../api/profile-api';
import { axes, type Axis, type ProfileActivationStatus, type StatusData } from '../api/protocol';
import { ConfirmDialog } from '../components/confirm-dialog';
import { TouchButton } from '../components/touch-button';
import type { CommandSender } from '../features/setup/use-continuous-jog';
import { de, interpolate } from '../i18n/de';

interface ConfigurationViewProps {
  api: ProfileApi;
  sendCommand: CommandSender;
  status: StatusData | null;
  /** Stand der letzten Aktivierung. Er gilt auch, während die Steuerung neu startet. */
  activation?: ProfileActivationStatus | null;
}

type ConfigurationMode = 'wizard' | 'expert';
type ControllerType = 'sim' | 'mesa';

const wizardSteps = de.configuration.steps;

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
  const [machineName, setMachineName] = useState('');
  const [controller, setController] = useState<ControllerType>('sim');
  const [mesaBoard, setMesaBoard] = useState<'7i95' | '7i76e'>('7i95');
  const [mesaIp, setMesaIp] = useState('192.168.1.121');
  const [axesChecked, setAxesChecked] = useState(false);
  const [limitsChecked, setLimitsChecked] = useState(false);
  const [spindleChecked, setSpindleChecked] = useState(false);
  const [estopReady, setEstopReady] = useState(false);
  const [validation, setValidation] = useState<ProfileValidation | null>(null);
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
          if (initial === null) {
            setToml(activeText);
            setMachineName(readTomlString(activeText, 'machine', 'name') ?? 'Maschine');
            setProfileName(`draft-${toProfileName(active.name)}`);
          }
        }
        if (initial !== null) {
          const text = initial.active ? activeText : await api.read(initial.name);
          setToml(text);
          setProfileName(
            initial.active && preferredName !== initial.name
              ? `draft-${toProfileName(initial.name)}`
              : initial.name,
          );
          setMachineName(readTomlString(text, 'machine', 'name') ?? 'Maschine');
          setController(readTomlString(text, 'controller', 'type') === 'mesa' ? 'mesa' : 'sim');
          setMesaBoard(readMesaBoard(text));
          setMesaIp(readTomlString(text, 'controller', 'ip') ?? '192.168.1.121');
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
    const preparedToml = wizardToml(toml, machineName, controller, mesaBoard, mesaIp);
    try {
      const descriptor = await api.save(name, preparedToml);
      setToml(preparedToml);
      setProfiles((current) => replaceDescriptor(current, descriptor));
      setValidation(null);
      setError(null);
      return name;
    } catch (cause) {
      setError(messageFrom(cause));
      return null;
    }
  }, [api, controller, machineName, mesaBoard, mesaIp, profileName, toml]);

  const validate = useCallback(async () => {
    const name = await saveDraft();
    if (name === null) {
      return null;
    }
    try {
      const result = await api.validate(name);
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
        machineName,
        controller,
        mesaBoard,
        mesaIp,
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

  const resume = async (descriptor: ProfileDescriptor) => {
    try {
      const text = await api.read(descriptor.name);
      setToml(text);
      setProfileName(descriptor.name);
      setMachineName(readTomlString(text, 'machine', 'name') ?? 'Maschine');
      setController(readTomlString(text, 'controller', 'type') === 'mesa' ? 'mesa' : 'sim');
      setMesaBoard(readMesaBoard(text));
      setMesaIp(readTomlString(text, 'controller', 'ip') ?? '192.168.1.121');
      setValidation(null);
      setNotice(null);
      setError(null);
      setStep(0);
    } catch (cause) {
      setError(messageFrom(cause));
    }
  };

  const createDraft = async (descriptor: ProfileDescriptor) => {
    try {
      const text = await api.read(descriptor.name);
      setToml(text);
      setProfileName(nextDraftName(descriptor.name, profiles));
      setMachineName(readTomlString(text, 'machine', 'name') ?? 'Maschine');
      setController(readTomlString(text, 'controller', 'type') === 'mesa' ? 'mesa' : 'sim');
      setMesaBoard(readMesaBoard(text));
      setMesaIp(readTomlString(text, 'controller', 'ip') ?? '192.168.1.121');
      setValidation(null);
      setNotice(null);
      setError(null);
      setStep(0);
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
    if (result === null || !result.valid) {
      return;
    }
    setNotice(null);
    try {
      const answer = await api.activate(toProfileName(profileName));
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
      <div className="section-heading">
        <h1>{de.configuration.title}</h1>
        <div className="segmented-control">
          <TouchButton aria-pressed={mode === 'wizard'} onClick={() => setMode('wizard')}>
            {de.configuration.wizard}
          </TouchButton>
          <TouchButton aria-pressed={mode === 'expert'} onClick={() => setMode('expert')}>
            {de.configuration.expert}
          </TouchButton>
        </div>
      </div>

      {loading ? <p className="view-status">{de.configuration.loading}</p> : null}
      {error !== null ? (
        <p className="configuration-message configuration-message--error">
          {interpolate(de.configuration.error, { message: error })}
        </p>
      ) : null}
      {notice !== null ? <p className="configuration-message">{notice}</p> : null}
      {activation !== null ? (
        <p
          className="configuration-message"
          role={activation.state === 'failed' ? 'alert' : 'status'}
        >
          {interpolate(de.configuration.activation[activation.state], {
            name: activation.name,
            message: activation.message ?? '',
          }).trim()}
        </p>
      ) : null}

      <section aria-labelledby="configuration-profiles-title" className="configuration-card">
        <h2 id="configuration-profiles-title">{de.configuration.profiles}</h2>
        {profiles.length === 0 ? <p>{de.configuration.noProfiles}</p> : null}
        <div className="configuration-profiles">
          {profiles.map((profile) => (
            <div className="configuration-profile" key={profile.name}>
              <strong>{profile.name}</strong>
              {profile.active ? <span>{de.configuration.active}</span> : null}
              {profile.draft ? <span>{de.configuration.draft}</span> : null}
              {profile.draft ? (
                <TouchButton onClick={() => void resume(profile)}>
                  {de.configuration.resume}
                </TouchButton>
              ) : null}
              {profile.active ? (
                <TouchButton onClick={() => void createDraft(profile)}>
                  {de.configuration.newDraft}
                </TouchButton>
              ) : null}
            </div>
          ))}
        </div>
      </section>

      {mode === 'wizard' ? (
        <Wizard
          axesChecked={axesChecked}
          controller={controller}
          detection={detection}
          directionAllowed={testStepsAllowed}
          estopReady={estopReady}
          limitsChecked={limitsChecked}
          machineName={machineName}
          mesaBoard={mesaBoard}
          mesaIp={mesaIp}
          onAxesChecked={setAxesChecked}
          onController={setController}
          onDetect={() => void detect()}
          onDirectionTest={() => setDirectionConfirmationOpen(true)}
          onEstopReady={setEstopReady}
          onLimitsChecked={setLimitsChecked}
          onMachineName={setMachineName}
          onMesaBoard={setMesaBoard}
          onMesaIp={setMesaIp}
          onNext={() => void next()}
          onPrevious={() => setStep((current) => Math.max(current - 1, 0))}
          onSave={() => void saveDraft()}
          onSpindleChecked={setSpindleChecked}
          onValidate={() => void validate()}
          onActivate={() => void activate()}
          profileName={profileName}
          setProfileName={setProfileName}
          spindleChecked={spindleChecked}
          status={status}
          step={step}
          validation={validation}
        />
      ) : (
        <ExpertEditor
          diff={diff}
          onActivate={() => void activate()}
          onName={setProfileName}
          onSave={() => void saveDraft()}
          onToml={setToml}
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
  controller: ControllerType;
  detection: ControllerDetection | null;
  directionAllowed: boolean;
  estopReady: boolean;
  limitsChecked: boolean;
  machineName: string;
  mesaBoard: '7i95' | '7i76e';
  mesaIp: string;
  onAxesChecked(value: boolean): void;
  onController(value: ControllerType): void;
  onDetect(): void;
  onDirectionTest(): void;
  onEstopReady(value: boolean): void;
  onLimitsChecked(value: boolean): void;
  onMachineName(value: string): void;
  onMesaBoard(value: '7i95' | '7i76e'): void;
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
    <section
      aria-labelledby="configuration-wizard-title"
      className="configuration-card configuration-wizard"
    >
      <div className="section-heading">
        <h2 id="configuration-wizard-title">{de.configuration.wizard}</h2>
        <span>{`${props.step + 1}/${wizardSteps.length}`}</span>
      </div>
      <ol aria-label={de.configuration.wizard} className="configuration-steps">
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
      <div className="configuration-actions">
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
    </section>
  );
}

function GroundData({ machineName, onMachineName, profileName, setProfileName }: WizardProps) {
  return (
    <div className="configuration-fields">
      <label>
        <span>{de.configuration.profileName}</span>
        <input
          onChange={(event) => setProfileName(event.currentTarget.value)}
          value={profileName}
        />
      </label>
      <label>
        <span>{de.configuration.machineName}</span>
        <input onChange={(event) => onMachineName(event.currentTarget.value)} value={machineName} />
      </label>
    </div>
  );
}

function ControllerStep(props: WizardProps) {
  return (
    <div className="configuration-fields">
      <label>
        <span>{de.configuration.controller}</span>
        <select
          onChange={(event) => props.onController(event.currentTarget.value as ControllerType)}
          value={props.controller}
        >
          <option value="sim">{de.configuration.controllerSim}</option>
          <option value="mesa">{de.configuration.controllerMesa}</option>
        </select>
      </label>
      {props.controller === 'mesa' ? (
        <>
          <label>
            <span>{de.configuration.mesaBoard}</span>
            <select
              onChange={(event) => props.onMesaBoard(event.currentTarget.value as '7i95' | '7i76e')}
              value={props.mesaBoard}
            >
              <option value="7i95">7i95</option>
              <option value="7i76e">7i76e</option>
            </select>
          </label>
          <label>
            <span>{de.configuration.mesaIp}</span>
            <input
              onChange={(event) => props.onMesaIp(event.currentTarget.value)}
              value={props.mesaIp}
            />
          </label>
        </>
      ) : null}
      <TouchButton onClick={props.onDetect}>{de.configuration.detect}</TouchButton>
      {props.detection !== null ? (
        <p className="configuration-detection">
          {props.detection.controller.message}
          {props.detection.controller.target_check
            ? ` — ${de.configuration.detectionTargetCheck}`
            : ''}
        </p>
      ) : null}
    </div>
  );
}

function AxesStep(props: WizardProps) {
  return (
    <div className="configuration-test-step">
      <label className="configuration-check">
        <input
          checked={props.axesChecked}
          onChange={(event) => props.onAxesChecked(event.currentTarget.checked)}
          type="checkbox"
        />
        {de.configuration.axesChecked}
      </label>
      {props.directionAllowed ? (
        <>
          <label className="configuration-check">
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
    <div className="configuration-test-step">
      <p>{de.configuration.liveLimits}</p>
      <div className="configuration-limits">
        {axes.map((axis) => (
          <LimitState axis={axis} key={axis} status={props.status} />
        ))}
      </div>
      {props.directionAllowed ? (
        <label className="configuration-check">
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
    <div className="configuration-test-step">
      {props.directionAllowed ? (
        <label className="configuration-check">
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
    <div className="configuration-summary">
      <ValidationResult validation={props.validation} />
      <TouchButton
        disabled={props.validation?.valid !== true}
        onClick={props.onActivate}
        tone="primary"
      >
        {de.configuration.apply}
      </TouchButton>
    </div>
  );
}

interface ExpertEditorProps {
  diff: string[];
  onActivate(): void;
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
    <section
      aria-labelledby="configuration-expert-title"
      className="configuration-card configuration-expert"
    >
      <h2 id="configuration-expert-title">{de.configuration.expert}</h2>
      <p>{de.configuration.expertHint}</p>
      <label className="configuration-fields">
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
      <div className="configuration-actions">
        <TouchButton onClick={props.onSave}>{de.configuration.save}</TouchButton>
        <TouchButton onClick={props.onValidate} tone="primary">
          {de.configuration.validate}
        </TouchButton>
        <TouchButton
          disabled={props.validation?.valid !== true}
          onClick={props.onActivate}
          tone="primary"
        >
          {de.configuration.apply}
        </TouchButton>
      </div>
      <ValidationResult validation={props.validation} />
      <section aria-labelledby="configuration-diff-title" className="configuration-diff">
        <h3 id="configuration-diff-title">{de.configuration.diff}</h3>
        {props.diff.length === 0 ? (
          <p>{de.configuration.noDiff}</p>
        ) : (
          <pre>{props.diff.join('\n')}</pre>
        )}
      </section>
    </section>
  );
}

function ValidationResult({ validation }: { validation: ProfileValidation | null }) {
  if (validation === null) {
    return null;
  }
  if (validation.valid) {
    return <p className="configuration-message">{de.configuration.valid}</p>;
  }
  return (
    <section aria-label={de.configuration.validation} className="configuration-validation">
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

function LimitState({ axis, status }: { axis: Axis; status: StatusData | null }) {
  const limits = status?.io?.limits[axis];
  if (limits === undefined) {
    // SAFETY: Was niemand lesen kann, ist nicht „nicht betätigt“.
    return (
      <div className="configuration-limit">
        <strong>{axis.toUpperCase()}</strong> {de.common.unknown}
      </div>
    );
  }
  return (
    <div className="configuration-limit">
      <strong>{axis.toUpperCase()}</strong>
      <span data-active={limits.min}>Min</span>
      <span data-active={limits.max}>Max</span>
      <span data-active={limits.home}>Home</span>
    </div>
  );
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
    machineName: string;
    controller: ControllerType;
    mesaBoard: string;
    mesaIp: string;
    axesChecked: boolean;
    limitsChecked: boolean;
    spindleChecked: boolean;
    testStepsAllowed: boolean;
  },
): boolean {
  if (step === 0) {
    return (
      toProfileName(values.profileName) === values.profileName &&
      values.machineName.trim().length > 0
    );
  }
  if (step === 1) {
    return values.controller === 'sim' || (values.mesaBoard !== '' && isIpv4(values.mesaIp));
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

function wizardToml(
  source: string,
  machineName: string,
  controller: ControllerType,
  mesaBoard: string,
  mesaIp: string,
): string {
  let result = setTomlValue(source, 'machine', 'name', machineName);
  result = setTomlValue(result, 'controller', 'type', controller);
  if (controller === 'mesa') {
    result = setTomlValue(result, 'controller', 'board', mesaBoard);
    result = setTomlValue(result, 'controller', 'ip', mesaIp);
  } else {
    result = removeTomlValue(result, 'controller', 'board');
    result = removeTomlValue(result, 'controller', 'ip');
  }
  return result;
}

function setTomlValue(source: string, section: string, key: string, value: string): string {
  const lines = source.split('\n');
  const sectionLine = lines.findIndex((line) => line.trim() === `[${section}]`);
  const serialized = `${key} = ${JSON.stringify(value)}`;
  if (sectionLine === -1) {
    return `${source.trimEnd()}\n\n[${section}]\n${serialized}\n`;
  }
  for (let index = sectionLine + 1; index < lines.length; index += 1) {
    const line = lines[index];
    if (line === undefined || line.trim().startsWith('[')) {
      break;
    }
    if (new RegExp(`^\\s*${key}\\s*=`).test(line)) {
      lines[index] = serialized;
      return lines.join('\n');
    }
  }
  lines.splice(sectionLine + 1, 0, serialized);
  return lines.join('\n');
}

function removeTomlValue(source: string, section: string, key: string): string {
  const lines = source.split('\n');
  const sectionLine = lines.findIndex((line) => line.trim() === `[${section}]`);
  if (sectionLine === -1) {
    return source;
  }
  for (let index = sectionLine + 1; index < lines.length; index += 1) {
    const line = lines[index];
    if (line === undefined || line.trim().startsWith('[')) {
      break;
    }
    if (new RegExp(`^\\s*${key}\\s*=`).test(line)) {
      lines.splice(index, 1);
      break;
    }
  }
  return lines.join('\n');
}

function readTomlString(source: string, section: string, key: string): string | null {
  const sectionExpression = new RegExp(
    `\\[${section.replace('.', '\\.')}]([\\s\\S]*?)(?:\\n\\[|$)`,
  );
  const body = source.match(sectionExpression)?.[1];
  const match = body?.match(new RegExp(`^\\s*${key}\\s*=\\s*"([^"]*)"`, 'm'));
  return match?.[1] ?? null;
}

function readMesaBoard(source: string): '7i95' | '7i76e' {
  return readTomlString(source, 'controller', 'board') === '7i76e' ? '7i76e' : '7i95';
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
  const base = toProfileName(`draft-${sourceName}`);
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
