import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type Dispatch,
  type RefObject,
  type SetStateAction,
} from 'react';

import {
  ProfileApiError,
  type ControllerDetection,
  type ProfileApi,
  type ProfileChange,
  type ProfileDescriptor,
  type ProfileValidation,
} from '../api/profile-api';
import { isMissing, isOutdated, unseenVersion } from '../api/stored-text';
import { axes, type ProfileActivationStatus, type StatusData } from '../api/protocol';
import type { StorageApi } from '../api/storage-api';
import { ConfirmDialog } from '../components/confirm-dialog';
import { Pane } from '../components/pane';
import { ProgramEditor } from '../components/program-editor';
import { Softkey, Softkeys } from '../components/softkeys';
import { TouchButton } from '../components/touch-button';
import { BackupPage } from '../features/backup/backup-page';
import { Commissioning } from '../features/commissioning/commissioning';
import { CheckPage } from '../features/profile/check-page';
import { lineDiff } from '../features/profile/diff';
import type { Page, ProfileDraft } from '../features/profile/draft';
import { ProfileFormPane } from '../features/profile/form';
import { nextDraftName, toProfileName } from '../features/profile/names';
import { useProfileForm } from '../features/profile/use-profile-form';
import { canActivate, openWarnings } from '../features/profile/warnings';
import type { CommandSender } from '../features/setup/use-continuous-jog';
import { de, interpolate } from '../i18n/de';
import { leaveTheField } from '../state/leave-field';
import { activationText, isMadeUpFor, type OpenActivation } from '../state/machine-store';

interface ConfigurationViewProps {
  api: ProfileApi;
  /** Liegt außerhalb der Ansicht, sonst ginge es verloren, sobald jemand sie wechselt. */
  draft: ProfileDraft | null;
  onDraft: Dispatch<SetStateAction<ProfileDraft | null>>;
  sendCommand: CommandSender;
  /** Der Status auch ohne bereite Steuerung. Die Inbetriebnahme prüft, was bei einem Ausfall ist. */
  service?: StatusData | null;
  status: StatusData | null;
  /** Stand der letzten Aktivierung. Er gilt auch, während die Steuerung neu startet. */
  activation?: ProfileActivationStatus | null;
  /** Warum die Steuerung gerade nicht läuft. */
  failure?: string | null;
  storage: StorageApi;
  /** Der Service hat den Auftrag zum Aktivieren angenommen. */
  onAccepted(): void;
  /** Der Bediener verlangt wieder etwas. */
  onAttempt(): void;
  /** Etwas Verlangtes ging nicht. In der Ansicht selbst steht es vielleicht außer Sicht. */
  onFailure(message: string): void;
  /** Ein Profil ist nicht aktiv geworden. `open` nennt es, wenn die Antwort fehlt. */
  onNotActivated(message: string, open?: string): void;
}

/** Ein Entwurf, der gelöscht werden soll, in der Fassung, die zu sehen war. */
interface Doomed {
  name: string;
  version: string | null;
  isNew?: true;
}

/** Ob es auf dieser Seite um das Profil im Editor geht. */
const needsDraft = (page: Page) => !['list', 'commissioning', 'backup'].includes(page);

/** So viele Texte merkt sich die Seite. Mehr sind nie zugleich unterwegs. */
const rememberedTexts = 5;

const nothingOpen: ProfileDraft = {
  page: 'list',
  formPage: 'machine',
  name: 'draft-maschine',
  opened: 0,
  stored: { name: null, text: '' },
  sent: [],
  text: '',
};

/** Was geöffnet werden soll: dieses Profil, unter diesem Namen und auf dieser Seite. */
interface Opening {
  /** `null`: ein neues, noch leeres. */
  from: ProfileDescriptor | null;
  name: string;
  page: Page;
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

/** Der Auftrag kam vielleicht an, nur die Antwort nicht. */
class OutcomeIsOpen extends Error {}

/** Spätestens dann steht im Status, dass die Steuerung wechselt. */
const showsActivationAfterMs = 3000;
const nothingRead: readonly string[] = [];

/** Maschinenprofile ausfüllen, prüfen und aktivieren, und die Maschine damit in Betrieb nehmen. */
export function ConfigurationView({
  api,
  draft,
  onAccepted,
  onAttempt,
  onDraft,
  onFailure,
  onNotActivated,
  sendCommand,
  service = null,
  status,
  activation = null,
  failure = null,
  storage,
}: ConfigurationViewProps) {
  const {
    formPage,
    name: profileName,
    opened,
    page,
    sent,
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
  /** Warum etwas nicht ging, das der Bediener verlangt hat. Es bleibt stehen, bis er weitermacht. */
  const [error, setError] = useState<{
    message: string;
    /** Nur, wenn auf „aktivieren“ keine Antwort kam. */
    open?: OpenActivation;
  } | null>(null);
  /** Warum die Liste oder ein Text daraus fehlt. */
  const [listError, setListError] = useState<string | null>(null);
  /** Warum es nicht zur nächsten Seite geht. */
  const [blocker, setBlocker] = useState<string | null>(null);
  const forgetErrors = () => {
    setBlocker(null);
    setError(null);
    setListError(null);
  };
  const [isLoading, setIsLoading] = useState(true);

  // Läuft die Steuerung wieder an, ist es vielleicht eine andere Maschine: ein anderes Gerät hat
  // gewechselt, oder jemand hat inzwischen etwas umgesteckt.
  const control = `${activation?.name} ${activation?.state} ${status !== null}`;
  const [seen, setSeen] = useState({ control, changes: 0 });
  if (seen.control !== control) setSeen({ control, changes: seen.changes + 1 });

  // SAFETY: What the check found belongs to exactly this text under this name, and to no other.
  const subject = `${opened} ${profileName}\n${toml}`;
  const [validation, holdValidation] = useAnswer<ProfileValidation | null>(subject, null);
  const [detection, holdDetection] = useAnswer<ControllerDetection | null>(subject, null);
  const [isSameMachine, holdSameMachine] = useAnswer<boolean | null>(subject, null);
  // Eine Warnung nennt selbst, was sie meint. Ändert sich daran etwas, heißt sie anders.
  const [read, holdRead] = useAnswer(`${opened}`, nothingRead);
  /** Solange kommt keine zweite Anfrage dazu. Sie vergliche mit einem Stand von davor. */
  const [isAsking, setIsAsking] = useState(false);
  /** Seit diesem Stand der Steuerung läuft ein Auftrag, der im Status noch nicht zu sehen ist. */
  const [activatingSince, setActivatingSince] = useState<number | null>(null);
  /** Was geöffnet wird, sobald der Bediener das Geschriebene aufgibt. */
  const [waiting, setWaiting] = useState<Opening | null>(null);
  /** Berichtigungen, die das ersetzten, was noch niemand gespeichert hat. */
  const [correcting, setCorrecting] = useState<readonly ProfileChange[] | null>(null);
  /**
   * Der Entwurf, nach dessen Löschen gerade gefragt ist. `isNew`: Erst beim Löschen kam heraus, dass
   * es ihn inzwischen anders gibt, als er in der Liste stand.
   */
  const [doomed, setDoomed] = useState<Doomed | null>(null);

  const registered = profiles?.find(({ active }) => active);
  const isActive = registered?.name === profileName;
  // SAFETY: The machine runs with the text that was activated, not with what somebody has typed since,
  // here or in the file itself.
  const isWhatRuns = isActive && toml === activatedToml && !registered.changed_by_hand;
  const diff = useMemo(
    () => (activatedToml === null ? null : lineDiff(activatedToml, toml)),
    [activatedToml, toml],
  );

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
  const editText = useCallback(
    (text: string, isBlank = false) => {
      edits.current += 1;
      // Ein leeres Profil, das noch niemand angefasst hat, ist nichts, was verloren gehen könnte.
      edit((current) => (isBlank ? { text, stored: { ...current.stored, text } } : { text }));
    },
    [edit],
  );
  const editName = (name: string) => {
    edits.current += 1;
    edit(() => ({ name }));
  };
  /** Wartet auf alles, was auf den Seiten noch unterwegs ist. */
  const form = useRef<(() => Promise<string>) | null>(null);
  const currentText = async () => {
    if (form.current === null) return toml;
    leaveTheField();
    return form.current();
  };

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
    ({ from, name, page: wanted }: Opening, text: string, isChanged = false) => {
      edits.current += 1;
      edit((current) => ({
        formPage: 'machine',
        name,
        opened: current.opened + 1,
        page: wanted,
        // Was noch niemand gespeichert hat, soll auch niemand ohne Frage verlieren.
        stored: { name: from?.draft ? from.name : null, text: isChanged ? '' : text },
        sent: [],
        text,
      }));
      setIsLoading(false);
    },
    [edit],
  );

  /** Wie oft die Seite schon gefragt hat, welche Profile es gibt. */
  const questions = useRef(0);
  /**
   * Liest die Liste und den Text, der gilt, und sagt, warum etwas davon fehlt. Dann kommt `null`.
   *
   * SAFETY: Without a new list the old one is gone as well. Another profile may be in force by now.
   * For the same reason only the answer to the last question counts, however late the others arrive
   * (B-281).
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
      const file = isFiled ? (await api.read(active.name)).text : null;
      const isAsFiled = isFiled && !active.changed_by_hand;
      const activated =
        active === undefined ? '' : isAsFiled ? file : await api.readActivated(active.name);
      if (isLatest()) {
        setInUse({ text: activated });
        setListError(null);
      }
      return { active, descriptors };
    } catch (cause) {
      if (isLatest()) {
        setProfiles(descriptors);
        setInUse(null);
        setListError(failed(messageFrom(cause)));
      }
      return null;
    }
  }, [api]);

  // SAFETY: It opens nothing by itself. On a new installation „Angaben“ showed the values of the
  // simulator as complete, and later a draft that somebody had left behind months ago. Whoever only
  // entered the parking place there brought its old numbers back into force (B-424).
  const loadProfiles = useCallback(async () => {
    setIsLoading(true);
    await readList();
    setIsLoading(false);
  }, [readList]);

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
  const remove = async ({ name, version }: Doomed) => {
    setDoomed(null);
    try {
      await api.remove(name, version);
    } catch (cause) {
      const present = unseenVersion(cause);
      if (present !== null) setDoomed({ name, version: present, isNew: true });
      else if (!isMissing(cause)) throw cause;
    }
    await readList();
  };

  /** Speichert diesen Text als Entwurf und nennt den Namen, unter dem er jetzt liegt. */
  const save = async (text: string) => {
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
      if (present?.text === text) return name;
      throw new Error(interpolate(de.configuration.isProtected, { name }));
    }
    // SAFETY: Somebody has corrected it, at the terminal or in another window. What stands here
    // would bring the old values back.
    const refuse = () => new Error(interpolate(de.configuration.isOutdated, { name }));
    const isOwn = present === null || own.some((one) => one.text === present.text);
    if (!isOwn && present.text !== text) throw refuse();
    const now = { name, text };
    const keep = (change: (current: ProfileDraft) => Partial<ProfileDraft>) =>
      // SAFETY: Somebody may have opened another one meanwhile. This name does not belong to it.
      edit((current) => (current.opened === opened ? change(current) : {}));
    keep((current) => ({ sent: [now, ...current.sent].slice(0, rememberedTexts) }));
    // SAFETY: Between reading and saving somebody else may have been faster. Then the service refuses,
    // for it compares and saves in one step (ADR-0044).
    const descriptor = await api
      .save(name, text, present?.version ?? null)
      .catch((cause: unknown) => {
        const isUnseen = cause instanceof ProfileApiError && cause.reason === isOutdated;
        throw isUnseen ? refuse() : cause;
      });
    // Weiß inzwischen niemand mehr, welche es gibt, ist es nicht nur dieses.
    setProfiles((current) => current && replaceDescriptor(current, descriptor));
    keep(() => ({ stored: now }));
    return name;
  };
  const onSave = () => void ask(async () => void (await save(await currentText())));

  /** Speichert und prüft diesen Text. */
  const validate = async (text: string) => {
    const checked = edits.current;
    const name = await save(text);
    const result = await api.validate(name);
    if (edits.current !== checked) {
      throw new Error(de.configuration.changedMeanwhile);
    }
    holdValidation({ subject: `${opened} ${name}\n${text}`, value: result });
    return result;
  };
  const onValidate = () =>
    void ask(async () => {
      await validate(toml);
    });

  const latestValidate = useRef(onValidate);
  useEffect(() => {
    latestValidate.current = onValidate;
  });

  const open = async (opening: Opening) => {
    setWaiting(null);
    edits.current += 1;
    const asked = edits.current;
    try {
      const text = opening.from === null ? '' : await readText(api, opening.from);
      if (edits.current !== asked || hasLeft.current) {
        return;
      }
      show(opening, text);
      forgetErrors();
    } catch (cause) {
      setError({ message: failed(messageFrom(cause)) });
    }
  };
  /** Fragt vorher, wenn dabei etwas verloren geht. */
  const askToOpen = (opening: Opening) =>
    toml === stored.text ? void open(opening) : setWaiting(opening);

  /** Zeigt eine andere Seite. Was jemand noch ins Feld getippt hat, kommt vorher in den Text. */
  const goTo = async (change: Partial<ProfileDraft>) => {
    try {
      await currentText();
      setBlocker(null);
      edit(() => change);
    } catch (cause) {
      setBlocker(messageFrom(cause));
    }
  };

  const detect = async () => {
    const text = await currentText();
    const name = await save(text);
    const value = await api.detect(name);
    holdDetection({ subject: `${opened} ${name}\n${text}`, value });
  };

  const activate = async () => {
    let isAccepted = false;
    setActivatingSince(seen.changes);
    try {
      const result = await validate(toml);
      // SAFETY: Only what has been confirmed on this screen. If the profile has changed meanwhile, its
      // new warnings are listed now, and somebody has to read them first.
      if (!canActivate(result, read, isSameMachine)) {
        const hasOpen = result.valid && openWarnings(result, read, isSameMachine).length > 0;
        throw new Error(hasOpen ? de.configuration.hasNewWarnings : de.configuration.invalid);
      }
      const asksForIdentity = result.warnings.some((warning) => warning.asks_for_identity);
      const answer = await api
        .activate(
          toProfileName(profileName),
          toml,
          result.warnings.map(({ id }) => id),
          asksForIdentity ? (isSameMachine ?? false) : undefined,
        )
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

  /** Macht aus dem, was die Inbetriebnahme gefunden hat, einen neuen Entwurf des aktiven Profils. */
  const correct = async (changes: readonly ProfileChange[]) => {
    const found = await readList();
    if (found?.active === undefined) throw new Error(de.configuration.noneInForce);
    const { content } = await api.edit(await readText(api, found.active), changes);
    const name = nextDraftName(found.active.name, found.descriptors);
    show({ from: found.active, name, page: 'check' }, content, true);
  };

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
    blocker ?? (isMadeUpFor(error?.open, activation) ? undefined : error?.message) ?? listError;
  const isBusy = isAsking || activatingSince === seen.changes || activation?.state === 'starting';
  const hasEditor = !isLoading && profiles !== null && opened > 0;
  const isHomed = axes.every((axis) => status?.homed?.[axis] === true);

  // Wer die Prüfseite öffnet, will wissen, was die Prüfung sagt. Einmal je Text: Scheitert sie, steht
  // da, woran, und der Bediener entscheidet.
  const tried = useRef('');
  const checksNow =
    page === 'check' && hasEditor && toml !== '' && validation === null && !isAsking;
  useEffect(() => {
    if (!checksNow || tried.current === subject) return undefined;
    const timer = window.setTimeout(() => {
      tried.current = subject;
      latestValidate.current();
    }, 0);
    return () => window.clearTimeout(timer);
  }, [checksNow, subject]);

  const pages = [
    ['list', de.configuration.profilesKey, 2],
    ['form', de.profile.title, 3],
    ['expert', de.configuration.expert, 4],
    ['check', de.configuration.validate, 5],
    ['commissioning', de.commissioning.title, 6],
    ['backup', de.backup.title, 7],
  ] as const;

  return (
    <section aria-label={de.configuration.title} className="configuration-view">
      <Softkeys>
        {pages.map(([id, label, slot]) => (
          <Softkey
            aria-pressed={page === id}
            detail={needsDraft(id) && opened === 0 ? de.configuration.chooseFirst : undefined}
            // Ohne Liste weiß niemand, was im Editor stünde.
            disabled={needsDraft(id) && !hasEditor}
            key={id}
            onPress={() => void goTo({ page: id })}
            slot={slot}
          >
            {label}
          </Softkey>
        ))}
      </Softkeys>

      {isLoading ? <p className="hint">{de.configuration.loading}</p> : null}
      {shownError !== null ? (
        <p className="note" data-tone="danger" role="alert">
          {shownError}
        </p>
      ) : null}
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

      {page === 'commissioning' ? (
        <Commissioning
          isBusy={isBusy}
          onCorrect={(changes) =>
            // SAFETY: What nobody has saved yet does not go without a question, here as anywhere.
            toml === stored.text ? void ask(() => correct(changes)) : setCorrecting(changes)
          }
          sendCommand={sendCommand}
          status={service}
        />
      ) : page === 'backup' ? (
        <BackupPage api={storage} ask={ask} isBusy={isBusy} />
      ) : page === 'list' || !hasEditor ? (
        <Pane title={de.configuration.profiles}>
          {opened > 0 || profiles === null ? null : (
            <p className="hint">{de.configuration.chooseHint}</p>
          )}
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
                  <TouchButton disabled={isBusy} onClick={() => setDoomed(profile)}>
                    {de.configuration.delete}
                  </TouchButton>
                ) : null}
              </div>
            ))}
          </div>
          {profiles === null ? null : (
            <TouchButton
              onClick={() =>
                askToOpen({ from: null, name: nextDraftName('maschine', profiles), page: 'form' })
              }
            >
              {de.configuration.newProfile}
            </TouchButton>
          )}
          <p className="hint">{inForce}</p>
        </Pane>
      ) : page === 'form' ? (
        <FormMode
          api={api}
          detected={
            detection === null
              ? null
              : { message: detection.controller.message, fits: detection.controller.matches }
          }
          here={isHomed ? (status?.position?.machine ?? null) : null}
          isBusy={isAsking}
          isStored={stored.name === toProfileName(profileName) && stored.text === toml}
          name={profileName}
          onCheck={() => void goTo({ page: 'check' })}
          onDetect={() => void ask(detect)}
          onName={editName}
          onPage={(wanted) => void goTo({ formPage: wanted })}
          onProblem={(message) => setError({ message: failed(message) })}
          onSave={onSave}
          onText={editText}
          page={formPage}
          settledRef={form}
          storedName={toProfileName(profileName)}
          text={toml}
        />
      ) : page === 'expert' ? (
        <ExpertEditor
          // Gilt nur für den Text, der geprüft ist. Wer weiterschreibt, hat vielleicht schon eine mehr.
          faultyLine={validation?.errors.find(({ line }) => line !== null)?.line ?? null}
          isAsking={isAsking}
          onName={editName}
          onSave={onSave}
          onToml={(text) => editText(text)}
          profileName={profileName}
          toml={toml}
        />
      ) : (
        <CheckPage
          diff={diff}
          inForce={inForce}
          isBusy={isBusy}
          isInForce={isRunning && isWhatRuns}
          isSameMachine={isSameMachine}
          name={toProfileName(profileName)}
          onActivate={() => void ask(activate, toProfileName(profileName))}
          onCheckAgain={onValidate}
          onIsSameMachine={(value) => holdSameMachine({ subject, value })}
          onExpert={() => edit(() => ({ page: 'expert' }))}
          onPage={(wanted) => edit(() => ({ page: 'form', formPage: wanted }))}
          onRead={(value) => holdRead({ subject: `${opened}`, value })}
          read={read}
          validation={validation}
        />
      )}

      {doomed !== null ? (
        <ConfirmDialog
          confirmLabel={de.configuration.deleteConfirm}
          onCancel={() => setDoomed(null)}
          onConfirm={() => void ask(() => remove(doomed))}
          text={interpolate(
            doomed.isNew === true ? de.configuration.deleteChanged : de.configuration.deleteText,
            { name: doomed.name },
          )}
          title={de.configuration.deleteTitle}
        />
      ) : null}
      {correcting !== null ? (
        <ConfirmDialog
          confirmLabel={de.configuration.discard}
          onCancel={() => setCorrecting(null)}
          onConfirm={() => {
            setCorrecting(null);
            void ask(() => correct(correcting));
          }}
          text={interpolate(de.configuration.discardText, { name: toProfileName(profileName) })}
          title={de.configuration.discardTitle}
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

type FormModeProps = Omit<Parameters<typeof ProfileFormPane>[0], 'form'> & {
  api: ProfileApi;
  onProblem: (message: string) => void;
  onText: (text: string, isBlank: boolean) => void;
  /** Hierüber wartet die Ansicht auf alles, was noch unterwegs ist. */
  settledRef: RefObject<(() => Promise<string>) | null>;
  text: string;
};

/** Die Seiten zum Ausfüllen, solange sie offen sind. */
function FormMode({ api, onProblem, onText, settledRef, text, ...rest }: FormModeProps) {
  const { form, settle } = useProfileForm({ api, onProblem, onText, text });
  useEffect(() => {
    settledRef.current = settle;
    return () => {
      settledRef.current = null;
    };
  }, [settle, settledRef]);
  return <ProfileFormPane {...rest} form={form} />;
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
  if (from.draft) return [[de.configuration.resume, { from, name, page: 'form' }]];
  const asDraft: Opening = { from, name: nextDraftName(name, profiles), page: 'form' };
  // Unter seinem Namen ist nichts mehr zu lesen. Als Entwurf kommt zurück, womit es aktiviert ist.
  if (from.file_missing) return [[de.configuration.newDraft, asDraft]];
  // Was gerade gilt, gibt es nicht noch einmal zu aktivieren.
  if (from.active && isRunning && !from.changed_by_hand)
    return [[de.configuration.newDraft, asDraft]];
  return [
    [de.configuration.newDraft, asDraft],
    [de.configuration.reuse, { from, name, page: 'check' }],
  ];
}

function ExpertEditor(props: {
  /** Hier stimmt laut der letzten Prüfung dieses Textes etwas nicht. */
  faultyLine: number | null;
  isAsking: boolean;
  onName(value: string): void;
  onSave(): void;
  onToml(value: string): void;
  profileName: string;
  toml: string;
}) {
  const [showsSearch, setShowsSearch] = useState(false);
  return (
    <Pane
      aside={<strong className="profile-form__name">{toProfileName(props.profileName)}</strong>}
      className="expert"
      title={de.configuration.expert}
    >
      <p className="hint">{de.configuration.expertHint}</p>
      <label className="field">
        <span>{de.configuration.profileName}</span>
        <input
          onChange={(event) => props.onName(event.currentTarget.value)}
          value={props.profileName}
        />
      </label>
      <ProgramEditor
        faultyLine={props.faultyLine}
        label={de.configuration.expert}
        onChange={props.onToml}
        showsSearch={showsSearch}
        text={props.toml}
      />
      <div className="actions">
        <TouchButton disabled={props.isAsking} onClick={props.onSave}>
          {de.configuration.saveDraft}
        </TouchButton>
        <TouchButton aria-pressed={showsSearch} onClick={() => setShowsSearch(!showsSearch)}>
          {de.program.searchAndReplace}
        </TouchButton>
      </div>
    </Pane>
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

/** Liest ein Profil. Ist seine Datei weg oder unlesbar, gilt, womit es aktiviert ist. */
async function readText(api: ProfileApi, { file_missing, name }: ProfileDescriptor) {
  const text = file_missing ? await api.readActivated(name) : (await api.read(name)).text;
  if (text === null) throw new Error(de.configuration.unknownText);
  return text;
}

const failed = (message: string) => interpolate(de.configuration.error, { message });

function messageFrom(cause: unknown): string {
  return cause instanceof Error ? cause.message : de.localErrors.invalidServiceResponse;
}
