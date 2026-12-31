import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type Dispatch,
  type ReactNode,
  type SetStateAction,
} from 'react';

import {
  mesaBoards,
  ProfileApiError,
  type ControllerDetection,
  type MachineFacts,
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
import { activationText, isMadeUpFor, type OpenActivation } from '../state/machine-store';
import {
  readFields,
  writeField,
  type ControllerType,
  type ProfileFields,
} from '../state/profile-text';

interface ConfigurationViewProps {
  api: ProfileApi;
  /** Liegt außerhalb der Ansicht, sonst ginge es verloren, sobald jemand sie wechselt. */
  draft: ProfileDraft | null;
  onDraft: Dispatch<SetStateAction<ProfileDraft | null>>;
  sendCommand: CommandSender;
  status: StatusData | null;
  /** Stand der letzten Aktivierung. Er gilt auch, während die Steuerung neu startet. */
  activation?: ProfileActivationStatus | null;
  /** Warum die Steuerung gerade nicht läuft. */
  failure?: string | null;
  /** Der Service hat den Auftrag zum Aktivieren angenommen. */
  onAccepted(): void;
  /** Der Bediener verlangt wieder etwas. */
  onAttempt(): void;
  /** Etwas Verlangtes ging nicht. In der Ansicht selbst steht es vielleicht außer Sicht. */
  onFailure(message: string): void;
  /** Ein Profil ist nicht aktiv geworden. `open` nennt es, wenn die Antwort fehlt. */
  onNotActivated(message: string, open?: string): void;
}

type ConfigurationMode = 'wizard' | 'expert';

/** Das Profil im Editor. */
export interface ProfileDraft {
  mode: ConfigurationMode;
  name: string;
  /** Wie viele schon geöffnet waren. Eine späte Antwort gehört vielleicht zu einem davor. */
  opened: number;
  /** Steigt mit jeder Änderung an Name und Text, auch wenn jemand sie wieder zurücknimmt. */
  revision: number;
  step: number;
  /** Was davon beim Service liegt, und unter welchem Namen, wenn es ein Entwurf ist. */
  stored: Stored;
  /** Was die Seite davon gespeichert hat, auch wenn die Antwort noch aussteht oder verloren ging. */
  sent: readonly Stored[];
  text: string;
}

interface Stored {
  name: string | null;
  text: string;
}

/** So viele Texte merkt sich die Seite. Mehr sind nie zugleich unterwegs. */
const rememberedTexts = 5;

const nothingOpen: ProfileDraft = {
  mode: 'wizard',
  name: 'draft-maschine',
  opened: 0,
  revision: 0,
  step: 0,
  stored: { name: null, text: '' },
  sent: [],
  text: '',
};

/** Was geöffnet werden soll: dieses Profil, unter diesem Namen und bei diesem Schritt. */
interface Opening {
  from: ProfileDescriptor;
  mode?: ConfigurationMode;
  name: string;
  step: number;
}

/**
 * Eine Antwort oder ein Haken, der nur zu genau diesem Gegenstand gehört. Zu jedem anderen steht
 * wieder der Anfang da.
 *
 * SAFETY: Resetting them by hand was forgotten somewhere every time, and „Not-Aus ist geprüft“ stood
 * next to another text (B-221, B-223, B-229).
 */
function useAnswer<Value>(subject: string, nothing: Value) {
  const [held, hold] = useState({ subject, value: nothing });
  return [held.subject === subject ? held.value : nothing, hold] as const;
}

/** Was der Bediener an der Maschine geprüft und zum Profil bestätigt hat. */
interface Checks {
  axes: boolean;
  estop: boolean;
  limits: boolean;
  spindle: boolean;
  /** Die `id` jeder Warnung, die er gelesen hat. */
  warnings: readonly string[];
}

const nothingChecked: Checks = {
  axes: false,
  estop: false,
  limits: false,
  spindle: false,
  warnings: [],
};

/** Der Auftrag kam vielleicht an, nur die Antwort nicht. */
class OutcomeIsOpen extends Error {}

const wizardSteps = de.configuration.steps;
const axesStep = 2;
/** Spätestens dann steht im Status, dass die Steuerung wechselt. */
const showsActivationAfterMs = 3000;
const switches = ['min', 'max', 'home'] as const;

/**
 * Profil-Editor mit absichtlich schmalem Assistenten: Er speichert nur TOML
 * als Entwurf und lässt die verbindliche Profilprüfung beim Service.
 */
export function ConfigurationView({
  api,
  draft,
  onAccepted,
  onAttempt,
  onDraft,
  onFailure,
  onNotActivated,
  sendCommand,
  status,
  activation = null,
  failure = null,
}: ConfigurationViewProps) {
  const {
    mode,
    name: profileName,
    opened,
    revision,
    sent,
    step,
    stored,
    text: toml,
  } = draft ?? nothingOpen;
  /** `null`, solange niemand weiß, welche es gibt. */
  const [profiles, setProfiles] = useState<ProfileDescriptor[] | null>(null);
  /**
   * Der Text, mit dem das aktive Profil aktiviert ist. `null` darin: Den weiß niemand mehr. Ganz
   * `null`: Was gilt, ist noch nicht gelesen.
   */
  const [inUse, setInUse] = useState<{ text: string | null } | null>(null);
  const activatedToml = inUse?.text ?? null;
  const [notice, setNotice] = useState<string | null>(null);
  /** Warum etwas nicht ging, das der Bediener verlangt hat. Es bleibt stehen, bis er weitermacht. */
  const [error, setError] = useState<{
    message: string;
    /** Nur, wenn auf „aktivieren“ keine Antwort kam. */
    open?: OpenActivation;
  } | null>(null);
  /** Warum die Liste oder ein Text daraus fehlt. */
  const [listError, setListError] = useState<string | null>(null);
  const forgetErrors = () => {
    setError(null);
    setListError(null);
  };
  const [isLoading, setIsLoading] = useState(true);

  // Läuft die Steuerung wieder an, ist es vielleicht eine andere Maschine: ein anderes Gerät hat
  // gewechselt, oder jemand hat inzwischen etwas umgesteckt.
  const control = `${activation?.name} ${activation?.state} ${status !== null}`;
  const [seen, setSeen] = useState({ control, changes: 0 });
  if (seen.control !== control) setSeen({ control, changes: seen.changes + 1 });

  const atTheMachine = `${seen.changes} ${revision}`;
  const [validation, holdValidation] = useAnswer<ProfileValidation | null>(`${revision}`, null);
  const [detection, holdDetection] = useAnswer<ControllerDetection | null>(`${revision}`, null);
  // Eine Warnung nennt selbst, was sie meint. Ändert sich daran etwas, heißt sie anders.
  const [warnings, holdWarnings] = useAnswer(`${opened}`, nothingChecked.warnings);
  const [checkedThere, holdChecks] = useAnswer(atTheMachine, nothingChecked);
  const [asksForDirection, holdDirection] = useAnswer(atTheMachine, false);
  const checks = { ...checkedThere, warnings };
  /** Solange kommt keine zweite Anfrage dazu. Sie vergliche mit einem Stand von davor. */
  const [isAsking, setIsAsking] = useState(false);
  /** Seit diesem Stand der Steuerung läuft ein Auftrag, der im Status noch nicht zu sehen ist. */
  const [activatingSince, setActivatingSince] = useState<number | null>(null);
  /** Was geöffnet wird, sobald der Bediener das Geschriebene aufgibt. */
  const [waiting, setWaiting] = useState<Opening | null>(null);
  /** Der Entwurf, nach dessen Löschen gerade gefragt ist. */
  const [doomed, setDoomed] = useState<string | null>(null);

  const registered = profiles?.find(({ active }) => active);
  const isActive = registered?.name === profileName;
  // SAFETY: The machine runs with the text that was activated, not with what somebody has typed since,
  // here or in the file itself.
  const testStepsAllowed = isActive && toml === activatedToml && !registered.changed_by_hand;
  const diff = useMemo(
    () => (activatedToml === null ? null : profileDiff(activatedToml, toml)),
    [activatedToml, toml],
  );
  const fields = useMemo(() => readFields(toml), [toml]);

  const edit = useCallback(
    (change: (current: ProfileDraft) => Partial<ProfileDraft>) =>
      onDraft((current) => ({
        ...(current ?? nothingOpen),
        ...change(current ?? nothingOpen),
      })),
    [onDraft],
  );

  // Wer auf eine Antwort wartet, vergleicht diese Zahl. Inzwischen hat vielleicht jemand
  // weitergeschrieben oder ein anderes Profil geöffnet.
  const edits = useRef(0);
  const editText = (change: string | ((text: string) => string)) => {
    const text = typeof change === 'string' ? change : change(toml);
    if (text === toml) return; // Dasselbe noch einmal gewählt. Jeder Haken gilt weiter.
    edits.current += 1;
    edit((current) => ({ revision: current.revision + 1, text }));
  };
  const editName = (name: string) => {
    edits.current += 1;
    edit((current) => ({ name, revision: current.revision + 1 }));
  };
  const editField = <Name extends keyof ProfileFields>(
    name: Name,
    value: NonNullable<ProfileFields[Name]>,
  ) => editText((text) => writeField(text, name, value));

  // SAFETY: Whoever has left the view gets nothing into the editor any more. But what they asked for
  // goes on. It was dropped without a word, and the old profile stayed in force (B-246).
  const hasLeft = useRef(false);
  useEffect(() => {
    hasLeft.current = false;
    return () => {
      hasLeft.current = true;
    };
  }, []);
  /**
   * Tut, was der Bediener verlangt, und sagt ihm, wo auch immer er ist, woran es scheitert.
   * `profile` soll dabei aktiv werden.
   */
  const ask = async (work: () => Promise<void>, profile?: string) => {
    if (isAsking) return;
    setIsAsking(true);
    forgetErrors();
    onAttempt();
    try {
      await work();
    } catch (cause) {
      const reason = messageFrom(cause);
      // SAFETY: Here it stands above the list, and the key may be a page below. Whoever saw nothing
      // took the new profile for active (B-252).
      if (profile === undefined) {
        onFailure(reason);
        setError({ message: failed(reason) });
        return;
      }
      const { maybeActivated, notActivated } = de.configuration;
      const isOpen = cause instanceof OutcomeIsOpen;
      const message = interpolate(isOpen ? maybeActivated : notActivated, {
        message: reason,
        name: profile,
      });
      onNotActivated(message, isOpen ? profile : undefined);
      const open = { profile, before: activationText(activation) };
      setError(isOpen ? { message, open } : { message });
    } finally {
      setIsAsking(false);
    }
  };

  /** Legt ein Profil in den Editor. */
  const show = useCallback(
    ({ from, mode: wanted, name, step: atStep }: Opening, text: string) => {
      edits.current += 1;
      edit((current) => ({
        mode: wanted ?? current.mode,
        name,
        opened: current.opened + 1,
        revision: current.revision + 1,
        step: atStep,
        stored: { name: from.draft ? from.name : null, text },
        sent: [],
        text,
      }));
      setIsLoading(false);
    },
    [edit],
  );

  // SAFETY: Whatever stands there already is not replaced without a question, not even by the first
  // opening of a view: Somebody may have begun without any profile (B-233).
  const isUntouched = useRef(true);
  useEffect(() => {
    isUntouched.current = opened === 0 && toml === '';
  }, [opened, toml]);

  /** Wie oft die Seite schon gefragt hat, welche Profile es gibt. */
  const questions = useRef(0);
  /**
   * Liest die Liste und den Text, der gilt, und sagt, warum etwas davon fehlt. Dann kommt `null`.
   *
   * SAFETY: Without a new list the old one is gone as well. Another profile may be in force by now,
   * and the direction test would move an axis of that machine. For the same reason only the answer to
   * the last question counts, however late the others arrive (B-281).
   */
  const readList = useCallback(async () => {
    const question = (questions.current += 1);
    const isLatest = () => question === questions.current;
    let descriptors: ProfileDescriptor[] | null = null;
    try {
      descriptors = await api.list();
      if (isLatest()) setProfiles(descriptors);
      const active = descriptors.find((profile) => profile.active);
      // SAFETY: Somebody has changed the file, and here it is decided whether it counts. Compared with
      // itself, there was „no difference“ to what the machine works with (B-301). Or it is gone.
      const isFiled = active !== undefined && !active.file_missing;
      const file = isFiled ? await api.read(active.name) : null;
      const isAsFiled = isFiled && !active.changed_by_hand;
      const activated =
        active === undefined ? '' : isAsFiled ? file : await api.readActivated(active.name);
      if (isLatest()) {
        setInUse({ text: activated });
        setListError(null);
      }
      return { active, activeText: file ?? activated, descriptors };
    } catch (cause) {
      if (isLatest()) {
        setProfiles(descriptors);
        setInUse(null);
        setListError(failed(messageFrom(cause)));
      }
      return null;
    }
  }, [api]);

  const loadProfiles = useCallback(async () => {
    const asked = edits.current;
    setIsLoading(true);
    try {
      const found = await readList();
      const first = found?.descriptors.find((profile) => profile.draft) ?? found?.active;
      if (found !== null && first !== undefined && isUntouched.current) {
        const text = first.active ? found.activeText : await api.read(first.name);
        // SAFETY: Somebody may have opened another one meanwhile and checked it already.
        if (text !== null && edits.current === asked && !hasLeft.current) {
          const name = first.active ? nextDraftName(first.name, found.descriptors) : first.name;
          show({ from: first, name, step: 0 }, text);
        }
      }
    } catch (cause) {
      setListError(failed(messageFrom(cause)));
    } finally {
      setIsLoading(false);
    }
  }, [api, readList, show]);

  useEffect(() => {
    const timer = window.setTimeout(() => void loadProfiles(), 0);
    return () => window.clearTimeout(timer);
  }, [loadProfiles]);

  // Beim Öffnen der Ansicht ist die Liste schon frisch. Danach gilt vielleicht ein anderes Profil:
  // Ein anderes Gerät hat es aktiviert, oder die Steuerung läuft jetzt mit einer berichtigten Datei.
  // Der Text im Editor bleibt.
  // SAFETY: Or it stopped for a new reason, and that names a draft that was not there before. Whoever
  // found only the old profile took it for the corrected file (B-275).
  const activated = activation === null ? undefined : `${activation.name} ${activation.state}`;
  const isReady = activation?.state === 'ready';
  const isRunning = status !== null;
  const before = useRef({ activated, failure, isRunning });
  useEffect(() => {
    const last = before.current;
    before.current = {
      // Ohne Verbindung fehlt beides nur.
      activated: activated ?? last.activated,
      failure: isRunning ? null : (failure ?? last.failure),
      isRunning,
    };
    const hasSwitched = isReady && activated !== last.activated;
    const hasNewReason = failure !== null && failure !== last.failure;
    if (!hasSwitched && !hasNewReason && (!isRunning || last.isRunning)) {
      return undefined;
    }
    const timer = window.setTimeout(() => void readList(), 0);
    return () => window.clearTimeout(timer);
  }, [activated, failure, isReady, isRunning, readList]);

  /** Löscht einen Entwurf. Was davon im Editor steht, bleibt dort und lässt sich neu speichern. */
  const remove = async (name: string) => {
    setDoomed(null);
    await api.remove(name);
    await readList();
  };

  /** Speichert den Entwurf und nennt den Namen, unter dem er jetzt liegt. */
  const save = async () => {
    const name = toProfileName(profileName);
    if (name !== profileName) {
      edit(() => ({ name }));
    }
    // Die Liste auf dieser Seite ist vielleicht Stunden alt.
    const question = questions.current;
    const descriptors = await api.list();
    if (question === questions.current) setProfiles(descriptors);
    const known = descriptors.find((profile) => profile.name === name);
    const own = [stored, ...sent];
    if (known?.draft === true && !own.some((one) => one.name === name)) {
      // Sonst wäre er weg, und niemand hätte gefragt.
      throw new Error(interpolate(de.configuration.isTaken, { name }));
    }
    const present = known === undefined || known.file_missing ? null : await api.read(name);
    if (known?.draft === false) {
      // SAFETY: Nobody changes what is in force or ever was. As it is, it may be checked and
      // activated again.
      if (present === toml) return name;
      throw new Error(interpolate(de.configuration.isProtected, { name }));
    }
    if (present !== null && present !== toml && !own.some(({ text }) => text === present)) {
      // SAFETY: Somebody has corrected it, at the terminal or in another window. What stands here
      // would bring the old values back.
      throw new Error(interpolate(de.configuration.isOutdated, { name }));
    }
    const now = { name, text: toml };
    const keep = (change: (current: ProfileDraft) => Partial<ProfileDraft>) =>
      // SAFETY: Somebody may have opened another one meanwhile. This name does not belong to it.
      edit((current) => (current.opened === opened ? change(current) : {}));
    keep((current) => ({ sent: [now, ...current.sent].slice(0, rememberedTexts) }));
    const descriptor = await api.save(name, toml);
    // Weiß inzwischen niemand mehr, welche es gibt, ist es nicht nur dieses.
    setProfiles((current) => current && replaceDescriptor(current, descriptor));
    keep(() => ({ stored: now }));
    return name;
  };

  /** Speichert und prüft, was im Editor steht. */
  const validate = async () => {
    const checked = edits.current;
    setNotice(null);
    const result = await api.validate(await save());
    if (edits.current !== checked) {
      throw new Error(de.configuration.changedMeanwhile);
    }
    holdValidation({ subject: `${revision}`, value: result });
    return result;
  };

  const next = async () => {
    const missing = whatIsMissing(step, { profileName, fields, checks, testStepsAllowed });
    if (missing !== null) {
      throw new Error(missing);
    }
    if (step === wizardSteps.length - 1) {
      await validate();
      return;
    }
    await save();
    // SAFETY: Not „one further“. Pressed twice, that skipped a step together with its check.
    edit((current) => (current.opened === opened ? { step: step + 1 } : {}));
  };

  const open = async (opening: Opening) => {
    setWaiting(null);
    edits.current += 1;
    const asked = edits.current;
    try {
      const text = await readText(api, opening.from);
      if (edits.current !== asked || hasLeft.current) {
        return;
      }
      show(opening, text);
      setNotice(null);
      forgetErrors();
    } catch (cause) {
      setError({ message: failed(messageFrom(cause)) });
    }
  };
  /** Fragt vorher, wenn dabei etwas verloren geht. */
  const askToOpen = (opening: Opening) =>
    toml === stored.text ? void open(opening) : setWaiting(opening);

  const detect = async () => {
    const value = await api.detect(await save());
    holdDetection({ subject: `${revision}`, value });
  };

  const activate = async () => {
    let isAccepted = false;
    setActivatingSince(seen.changes);
    try {
      const result = await validate();
      // SAFETY: Only what has been confirmed on this screen. If the profile has changed meanwhile, its
      // new warnings are listed now, and somebody has to read them first.
      if (!canActivate(result, checks.warnings)) {
        throw new Error(result.valid ? de.configuration.hasNewWarnings : de.configuration.invalid);
      }
      const confirmed = result.warnings.map(({ id }) => id);
      const answer = await api
        .activate(toProfileName(profileName), toml, confirmed)
        .catch((cause: unknown) => {
          const isUnanswered = cause instanceof ProfileApiError && cause.status === 0;
          throw isUnanswered ? new OutcomeIsOpen(cause.message) : cause;
        });
      isAccepted = answer.status === 'accepted';
      if (!isAccepted) {
        throw new Error(answer.message ?? '');
      }
      onAccepted();
    } finally {
      // Bis der Status den Wechsel zeigt, vergeht ein Augenblick.
      window.setTimeout(() => setActivatingSince(null), isAccepted ? showsActivationAfterMs : 0);
    }
  };
  const onActivate = () => void ask(activate, toProfileName(profileName));
  // Ist die Platte voll, läuft ein Profil vielleicht, ohne dass die Ablage es weiß.
  const running = activation?.state === 'ready' ? activation.name : registered?.name;
  const isRegistered = running === registered?.name;
  const isHere = isRegistered && running === toProfileName(profileName);
  const inForce = describeInForce(isRunning ? running : registered?.name, {
    isChanged: isRegistered && registered?.changed_by_hand === true,
    isMissing: isRegistered && registered?.file_missing === true,
    isRunning,
    sameText: isHere && activatedToml !== null ? toml === activatedToml : undefined,
  });
  const shownError =
    (isMadeUpFor(error?.open, activation) ? undefined : error?.message) ?? listError;

  const runDirectionTest = async () => {
    holdDirection({ subject: atTheMachine, value: false });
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
      setError({ message: failed(messageFrom(cause)) });
    }
  };

  const check = (change: Partial<Checks>) => {
    holdWarnings({ subject: `${opened}`, value: change.warnings ?? warnings });
    holdChecks({ subject: atTheMachine, value: { ...checks, ...change } });
  };
  const isBusy = isAsking || activatingSince === seen.changes || activation?.state === 'starting';

  return (
    <section aria-label={de.configuration.title} className="configuration-view">
      <Softkeys>
        <Softkey
          aria-pressed={mode === 'wizard'}
          onPress={() => edit(() => ({ mode: 'wizard' }))}
          slot={2}
        >
          {de.configuration.wizard}
        </Softkey>
        <Softkey
          aria-pressed={mode === 'expert'}
          onPress={() => edit(() => ({ mode: 'expert' }))}
          slot={3}
        >
          {de.configuration.expert}
        </Softkey>
      </Softkeys>

      {isLoading ? <p className="hint">{de.configuration.loading}</p> : null}
      {shownError !== null ? (
        <p className="note" data-tone="danger" role="alert">
          {shownError}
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
        {(profiles === null || inUse === null) && !isLoading ? (
          <TouchButton onClick={() => void loadProfiles()}>{de.configuration.reload}</TouchButton>
        ) : null}
        {profiles?.length === 0 ? <p className="hint">{de.configuration.noProfiles}</p> : null}
        <div className="profiles">
          {profiles?.map((profile) => (
            <div key={profile.name}>
              <div className="profiles__name">
                <strong>{profile.name}</strong>
                {profile.active ? <span>{de.configuration.active}</span> : null}
                {profile.changed_by_hand ? <mark>{de.configuration.changedByHand}</mark> : null}
                {profile.file_missing ? <mark>{de.configuration.fileMissing}</mark> : null}
                {profile.draft ? <span>{de.configuration.draft}</span> : null}
              </div>
              {waysToOpen(profile, profiles, isRunning).map(([label, opening]) => (
                <TouchButton key={label} onClick={() => askToOpen(opening)}>
                  {label}
                </TouchButton>
              ))}
              {profile.draft ? (
                <TouchButton disabled={isBusy} onClick={() => setDoomed(profile.name)}>
                  {de.configuration.delete}
                </TouchButton>
              ) : null}
            </div>
          ))}
        </div>
      </Pane>

      {isLoading || profiles === null ? null : mode === 'wizard' ? (
        <Wizard
          checks={checks}
          detection={detection}
          directionAllowed={testStepsAllowed}
          fields={fields}
          inForce={inForce}
          isAsking={isAsking}
          isBusy={isBusy}
          isInForce={isRunning && testStepsAllowed}
          onCheck={check}
          onController={(value) => editField('controller', value)}
          onDetect={() => void ask(detect)}
          onDirectionTest={() => holdDirection({ subject: atTheMachine, value: true })}
          onMachineName={(value) => editField('machineName', value)}
          onMesaBoard={(value) => editField('mesaBoard', value)}
          onMesaIp={(value) => editField('mesaIp', value)}
          onNext={() => void ask(next)}
          onPrevious={() => edit(() => ({ step: Math.max(step - 1, 0) }))}
          onSave={() => void ask(async () => void (await save()))}
          onValidate={() => void ask(async () => void (await validate()))}
          onActivate={onActivate}
          profileName={profileName}
          setProfileName={editName}
          status={status}
          step={step}
          validation={validation}
        />
      ) : (
        <ExpertEditor
          checks={checks}
          diff={diff}
          inForce={inForce}
          isAsking={isAsking}
          isBusy={isBusy}
          isInForce={isRunning && testStepsAllowed}
          onActivate={onActivate}
          onCheck={check}
          onName={editName}
          onSave={() => void ask(async () => void (await save()))}
          onToml={editText}
          onValidate={() => void ask(async () => void (await validate()))}
          profileName={profileName}
          toml={toml}
          validation={validation}
        />
      )}

      {asksForDirection ? (
        <ConfirmDialog
          confirmLabel={de.configuration.directionConfirm}
          onCancel={() => holdDirection({ subject: atTheMachine, value: false })}
          onConfirm={() => void runDirectionTest()}
          text={de.configuration.directionConfirmText}
          title={de.configuration.directionConfirmTitle}
        />
      ) : null}
      {doomed !== null ? (
        <ConfirmDialog
          confirmLabel={de.configuration.deleteConfirm}
          onCancel={() => setDoomed(null)}
          onConfirm={() => void ask(() => remove(doomed))}
          text={interpolate(de.configuration.deleteText, { name: doomed })}
          title={de.configuration.deleteTitle}
        />
      ) : null}
      {waiting !== null ? (
        <ConfirmDialog
          confirmLabel={de.configuration.discard}
          onCancel={() => setWaiting(null)}
          onConfirm={() => void open(waiting)}
          text={interpolate(de.configuration.discardText, { name: toProfileName(profileName) })}
          title={de.configuration.discardTitle}
        />
      ) : null}
    </section>
  );
}

/**
 * Sagt, womit die Maschine arbeitet. `sameText` gibt es nur, wenn es das Profil im Editor ist und
 * feststeht, was darin steht.
 *
 * SAFETY: Next to the key, and not a message but a state. Another window may have activated a
 * profile of the same name with other values (B-265).
 */
function describeInForce(
  name: string | undefined,
  {
    isChanged,
    isMissing,
    isRunning,
    sameText,
  }: {
    isChanged: boolean;
    isMissing: boolean;
    isRunning: boolean;
    sameText: boolean | undefined;
  },
): string {
  const { inForce, inForceAsHere, inForceButOther, inForceChanged, inForceMissing } =
    de.configuration;
  const { noneInForce, wasInForce } = de.configuration;
  if (name === undefined) return noneInForce;
  const text = !isRunning
    ? wasInForce
    : isMissing
      ? inForceMissing
      : isChanged
        ? inForceChanged
        : sameText === undefined
          ? inForce
          : sameText
            ? inForceAsHere
            : inForceButOther;
  return interpolate(text, { name });
}

/**
 * Was sich mit einem Profil der Liste anfangen lässt. Läuft die Steuerung nicht, muss vielleicht
 * erst jemand entscheiden, ob das bisherige noch gilt.
 */
function waysToOpen(
  from: ProfileDescriptor,
  profiles: ProfileDescriptor[],
  isRunning: boolean,
): readonly (readonly [label: string, Opening])[] {
  const { name } = from;
  if (from.draft) return [[de.configuration.resume, { from, name, step: 0 }]];
  const last = wizardSteps.length - 1;
  const asDraft = { from, name: nextDraftName(name, profiles), step: 0 };
  // Unter seinem Namen ist nichts mehr zu lesen. Als Entwurf kommt zurück, womit es aktiviert ist.
  if (from.file_missing) return [[de.configuration.newDraft, asDraft]];
  return [
    [de.configuration.newDraft, asDraft],
    from.active && isRunning && !from.changed_by_hand
      ? [de.configuration.functionTests, { from, mode: 'wizard', name, step: axesStep }]
      : [de.configuration.reuse, { from, name, step: last }],
  ];
}

interface WizardProps {
  checks: Checks;
  detection: ControllerDetection | null;
  directionAllowed: boolean;
  /** `null`, wenn der Assistent sie nicht lesen kann. */
  fields: ProfileFields | null;
  /** Womit die Maschine arbeitet. */
  inForce: string;
  /** Eine Anfrage läuft schon. */
  isAsking: boolean;
  /** Ein Wechsel läuft schon, oder eine Anfrage. */
  isBusy: boolean;
  /** Die Maschine arbeitet genau mit dem, was im Editor steht. */
  isInForce: boolean;
  onCheck(change: Partial<Checks>): void;
  onController(value: ControllerType): void;
  onDetect(): void;
  onDirectionTest(): void;
  onMachineName(value: string): void;
  onMesaBoard(value: MesaBoard): void;
  onMesaIp(value: string): void;
  onNext(): void;
  onPrevious(): void;
  onSave(): void;
  onValidate(): void;
  onActivate(): void;
  profileName: string;
  setProfileName(value: string): void;
  status: StatusData | null;
  step: number;
  validation: ProfileValidation | null;
}

function Wizard(props: WizardProps) {
  const currentStep = wizardSteps[props.step] ?? wizardSteps[0];
  return (
    <Pane
      aside={
        <>
          <strong className="wizard__profile">{toProfileName(props.profileName)}</strong>
          <span>{`${props.step + 1}/${wizardSteps.length}`}</span>
        </>
      }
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
        <TouchButton disabled={props.isAsking} onClick={props.onSave}>
          {de.configuration.saveDraft}
        </TouchButton>
        {props.step === wizardSteps.length - 1 ? (
          <TouchButton disabled={props.isAsking} onClick={props.onValidate} tone="primary">
            {de.configuration.validate}
          </TouchButton>
        ) : (
          <TouchButton disabled={props.isAsking} onClick={props.onNext} tone="primary">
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
        <>
          <label className="field">
            <span>{de.configuration.machineName}</span>
            <input
              onChange={(event) => onMachineName(event.currentTarget.value)}
              value={fields.machineName}
            />
          </label>
          <p className="hint field--wide">{de.configuration.machineNameHint}</p>
        </>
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
      <TouchButton disabled={props.isAsking} onClick={props.onDetect}>
        {de.configuration.detect}
      </TouchButton>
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

function AxesStep(props: WizardProps) {
  const { checks, onCheck } = props;
  return (
    <div className="wizard__step">
      <Check isSet={checks.axes} onChange={(axes) => onCheck({ axes })}>
        {de.configuration.axesChecked}
      </Check>
      {props.directionAllowed ? (
        <>
          <Check isSet={checks.estop} onChange={(estop) => onCheck({ estop })}>
            {de.configuration.estopReady}
          </Check>
          <p>{de.configuration.directionTestText}</p>
          <TouchButton disabled={!checks.estop} onClick={props.onDirectionTest} tone="danger">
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
  // SAFETY: The machine that runs says nothing about the switches of another profile.
  return (
    <div className="wizard__step">
      {props.directionAllowed ? (
        <>
          <p>{de.configuration.liveLimits}</p>
          <dl className="signals">
            {axes.map((axis) => (
              <LimitState axis={axis} key={axis} status={props.status} />
            ))}
          </dl>
          <Check isSet={props.checks.limits} onChange={(limits) => props.onCheck({ limits })}>
            {de.configuration.limitsChecked}
          </Check>
        </>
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
        <Check isSet={props.checks.spindle} onChange={(spindle) => props.onCheck({ spindle })}>
          {de.configuration.spindleChecked}
        </Check>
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
        checks={props.checks}
        onCheck={props.onCheck}
        validation={props.validation}
      />
      <p className="hint">{props.inForce}</p>
      <ActivateButton {...props} />
    </div>
  );
}

/**
 * Nennt das Profil. Wer in der Liste danebengetippt hat, sieht es hier noch rechtzeitig.
 *
 * SAFETY: What is in force already cannot be activated again. With the machine switched on that was
 * refused, and „ist nicht aktiviert“ stood there about the very profile it worked with (B-265).
 */
function ActivateButton(
  props: Pick<
    WizardProps,
    'checks' | 'isBusy' | 'isInForce' | 'onActivate' | 'profileName' | 'validation'
  >,
) {
  const isPossible = canActivate(props.validation, props.checks.warnings);
  return (
    <TouchButton
      disabled={props.isBusy || props.isInForce || !isPossible}
      onClick={props.onActivate}
      tone="primary"
    >
      {interpolate(de.configuration.apply, { name: toProfileName(props.profileName) })}
    </TouchButton>
  );
}

interface ExpertEditorProps {
  checks: Checks;
  /** `null`, wenn niemand weiß, womit das aktive Profil aktiviert ist. */
  diff: string[] | null;
  inForce: string;
  isAsking: boolean;
  isBusy: boolean;
  isInForce: boolean;
  onActivate(): void;
  onCheck(change: Partial<Checks>): void;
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
      <p className="hint">{props.inForce}</p>
      <div className="actions">
        <TouchButton disabled={props.isAsking} onClick={props.onSave}>
          {de.configuration.saveDraft}
        </TouchButton>
        <TouchButton disabled={props.isAsking} onClick={props.onValidate} tone="primary">
          {de.configuration.validate}
        </TouchButton>
        <ActivateButton {...props} />
      </div>
      <ValidationResult
        checks={props.checks}
        onCheck={props.onCheck}
        validation={props.validation}
      />
      <section aria-labelledby="configuration-diff-title">
        <h3 id="configuration-diff-title">{de.configuration.diff}</h3>
        {props.diff === null || props.diff.length === 0 ? (
          <p>{props.diff === null ? de.configuration.unknownDiff : de.configuration.noDiff}</p>
        ) : (
          <pre>{props.diff.join('\n')}</pre>
        )}
      </section>
    </Pane>
  );
}

/** Sagt, wessen Nullpunkte und Werkzeuge nach dem Aktivieren gelten (ADR-0030). */
function machineText({ name, new: isNew, systems, tools }: MachineFacts): string {
  if (isNew) return interpolate(de.configuration.machineIsNew, { name });
  const parts = [
    tools === null
      ? de.configuration.machineToolsUnknown
      : tools === 1
        ? de.configuration.machineTool
        : interpolate(de.configuration.machineTools, { count: tools }),
    systems.length === 0
      ? de.configuration.machineNoZeros
      : interpolate(de.configuration.machineZeros, {
          systems: systems.map((system) => system.toUpperCase()).join(', '),
        }),
  ];
  return interpolate(de.configuration.machineKeeps, { name, parts: parts.join(', ') });
}

/** Ob ein geprüftes Profil gilt und jede seiner Warnungen bestätigt ist. */
function canActivate(validation: ProfileValidation | null, confirmed: readonly string[]): boolean {
  return (
    validation !== null &&
    validation.valid &&
    validation.warnings.every(({ id }) => confirmed.includes(id))
  );
}

function ValidationResult({
  checks,
  onCheck,
  validation,
}: Pick<WizardProps, 'checks' | 'onCheck' | 'validation'>) {
  if (validation === null) {
    return null;
  }
  if (validation.valid) {
    return (
      <>
        {validation.machine === null ? null : (
          <p className="note">{machineText(validation.machine)}</p>
        )}
        {validation.warnings.length === 0 ? (
          <p className="note" data-tone="running">
            {de.configuration.valid}
          </p>
        ) : (
          // SAFETY: One by one. „Alle bestätigen“ would mean that nobody has read any of them.
          <fieldset className="note" data-tone="caution">
            <legend>{de.configuration.warnings}</legend>
            <p>{de.configuration.warningsHint}</p>
            {validation.warnings.map(({ id, message }) => (
              <Check
                isSet={checks.warnings.includes(id)}
                key={id}
                onChange={(isRead) => {
                  const others = checks.warnings.filter((other) => other !== id);
                  onCheck({ warnings: isRead ? [...others, id] : others });
                }}
              >
                {message}
              </Check>
            ))}
          </fieldset>
        )}
      </>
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

/** Was in diesem Schritt noch fehlt, `null`, wenn es weitergehen kann. */
function whatIsMissing(
  step: number,
  values: {
    profileName: string;
    fields: ProfileFields | null;
    checks: Checks;
    testStepsAllowed: boolean;
  },
): string | null {
  const { checks, fields } = values;
  const mustCheck = (isDone: boolean, isPossible = values.testStepsAllowed) =>
    isDone || !isPossible ? null : de.configuration.missing.check;
  switch (step) {
    case 0:
      return values.profileName.trim() === '' || fields?.machineName.trim() === ''
        ? de.configuration.missing.names
        : null;
    case 1:
      return fields === null || namesItsController(fields)
        ? null // Was der Assistent nicht lesen kann, beurteilt am Ende der Service.
        : de.configuration.missing.controller;
    case 2:
      return mustCheck(checks.axes, true);
    case 3:
      return mustCheck(checks.limits);
    case 4:
      return mustCheck(checks.spindle);
    default:
      return null;
  }
}

function namesItsController({ controller, mesaBoard, mesaIp }: ProfileFields): boolean {
  return controller === 'mesa' ? mesaBoard !== null && isIpv4(mesaIp) : controller === 'sim';
}

/** Macht aus „Meine Fräse 2“ den Namen meine-fraese-2. Was der Service annimmt, bleibt, wie es ist. */
function toProfileName(value: string): string {
  if (/^[a-z][a-z0-9-]{0,63}$/.test(value)) return value;
  const name = value
    .normalize()
    .toLowerCase()
    .replace(/[äöüß]/g, (letter) => spelledOut[letter] ?? '')
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-|-$/g, '');
  if (name === '') return 'draft-maschine';
  return (/^[a-z]/.test(name) ? name : `draft-${name}`).slice(0, 64);
}

const spelledOut: Readonly<Record<string, string>> = { ä: 'ae', ö: 'oe', ü: 'ue', ß: 'ss' };

/** Liest ein Profil. Ist seine Datei weg oder unlesbar, gilt, womit es aktiviert ist. */
async function readText(api: ProfileApi, { file_missing, name }: ProfileDescriptor) {
  const text = await (file_missing ? api.readActivated(name) : api.read(name));
  if (text === null) throw new Error(de.configuration.unknownText);
  return text;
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

const failed = (message: string) => interpolate(de.configuration.error, { message });

function messageFrom(cause: unknown): string {
  return cause instanceof Error ? cause.message : de.localErrors.invalidServiceResponse;
}
