import { useCallback, useEffect, useMemo, useState } from 'react';

import { isCommissioningDocument, type ProofEntry } from '../../api/commissioning';
import type { CommissioningDocument, Correction } from '../../api/commissioning';
import type { ProfileChange } from '../../api/profile-api';
import {
  commissioningPages,
  type CommissioningPage,
  type CommissioningStatus,
  type StatusData,
} from '../../api/protocol';
import { ConfirmDialog } from '../../components/confirm-dialog';
import { Pane } from '../../components/pane';
import { Softkey, Softkeys } from '../../components/softkeys';
import { TouchButton } from '../../components/touch-button';
import { de, interpolate, rejectionText } from '../../i18n/de';
import { formatMoment } from '../../i18n/format';
import { isAllowed, readyStatus } from '../../state/action-availability';
import { isSomebodyInside, missingBeforePower, withoutPower } from '../../state/commissioning';
import { axesOnLimit } from '../../state/limits';
import { useSettled } from '../../state/press-guard';
import { rememberText, rememberedText } from '../../state/remembered';
import { HomingDialog, type HomingOrder } from '../setup/homing-dialog';
import { LeaveLimitDialog } from '../setup/leave-limit-dialog';
import type { CommandSender } from '../setup/use-continuous-jog';
import { useSetupMode } from '../setup/use-setup-mode';
import { AxisSteps } from './axis-steps';
import { axisOf, isDriveOntoSwitch, itemLabel } from './labels';
import { SkipDialog } from './skip-dialog';
import { Task } from './task';

interface CommissioningProps {
  /** Gerade wird ein Profil gespeichert oder aktiviert. */
  isBusy: boolean;
  /** Macht aus dem Gefundenen einen neuen Entwurf. */
  onCorrect: (changes: readonly ProfileChange[]) => void;
  sendCommand: CommandSender;
  /** Auch ohne bereite Steuerung: Der Nachweis zum Netzwerkkabel entsteht gerade dadurch. */
  status: StatusData | null;
}

/** Auf diesen Seiten fährt jemand nur im Einrichtbetrieb. */
const withSetupMode: readonly CommissioningPage[] = ['direction', 'scale'];
const nameKey = 'xorian.commissioning.by';

/** Die Inbetriebnahme: neun Seiten, auf denen sich an der Maschine zeigt, ob das Profil stimmt. */
export function Commissioning({ isBusy, onCorrect, sendCommand, status }: CommissioningProps) {
  const state = status?.commissioning;
  return state === undefined ? (
    <Pane title={de.commissioning.title}>
      <p className="hint">{de.commissioning.unavailable}</p>
    </Pane>
  ) : (
    <Pages
      isBusy={isBusy}
      onCorrect={onCorrect}
      sendCommand={sendCommand}
      state={state}
      status={status}
    />
  );
}

function Pages({
  isBusy,
  onCorrect,
  sendCommand,
  state,
  status,
}: CommissioningProps & { state: CommissioningStatus }) {
  const texts = de.commissioning;
  const document = useProofs(sendCommand, state.revision, readyStatus(status) !== null);
  const [chosen, setChosen] = useState<CommissioningPage | null>(null);
  const [by, setBy] = useState(() => rememberedText(nameKey));
  const [skipping, setSkipping] = useState<string | null>(null);
  const [doubting, setDoubting] = useState<string | null>(null);
  const [homing, setHoming] = useState(false);
  const [leavingLimit, setLeavingLimit] = useState(false);
  const { refusal, clear, tell } = useRefusal(sendCommand);

  const used = commissioningPages.filter((page) => state.pages[page] !== 'absent');
  const { running } = state;
  const page = running?.page ?? chosen ?? state.next ?? used[0] ?? 'direction';
  const items = document?.proofs.filter((item) => item.page === page) ?? [];
  const done = items.filter(isDone).length;
  const machine = readyStatus(status);
  const setupMode = useSetupMode(machine, tell);
  const isOn = machine?.machine_state === 'on';

  const send = useCallback<(...command: Parameters<CommandSender>) => void>(
    (action, params) => void tell(action, params).catch(() => undefined),
    [tell],
  );
  const begin = (proof?: string) => {
    // Ist sie fertig, bleibt sie stehen und zeigt, was dabei herauskam.
    setChosen(page);
    send('commissioning.begin', {
      page,
      by: by.trim(),
      ...(proof === undefined ? {} : { proof }),
    });
  };
  const blocker = machine === null ? texts.notReady : blockerOf(page, state, isOn);
  const open = items.filter((item) => !isDone(item));
  const onlyCorrections = open.length > 0 && open.every(({ waits }) => waits);
  const current = items.find((item) => item.id === running?.proof);
  /** Womit es nach „Seite beginnen“ losgeht. Im Einrichtbetrieb fährt vorher nur diese Achse. */
  const upcoming = current ?? open.find(({ waits }) => !waits) ?? items[0];
  const axis = upcoming === undefined ? null : axisOf(upcoming.id);
  const drives =
    withSetupMode.includes(page) || (upcoming !== undefined && isDriveOntoSwitch(upcoming.id));
  // SAFETY: The next page has its key where the one before had „Weiter mit …“. The second press of a
  // double click began it, and nobody saw what the page says about safety.
  const isSettled = useSettled(running === null ? page : null);
  const isInside = isSomebodyInside(machine);
  /** Jetzt fehlt nur noch, dass jemand sagt, dass keiner mehr in die Maschine fasst. */
  const isOver = running?.step === 'done' || running?.step === 'abandoned';
  const home = ({ atMark, onSwitch, target, untouched }: HomingOrder) => {
    setHoming(false);
    send('axis.home', {
      axis: target,
      ...(onSwitch.length === 0 ? {} : { on_switch: onSwitch }),
      ...(atMark.length === 0 ? {} : { at_mark: atMark }),
      ...(untouched.length === 0 ? {} : { untouched }),
    });
  };

  return (
    <>
      <Softkeys>
        <Softkey onStop={() => send('machine.disable', {})} shape="power" slot={1}>
          {de.setup.disable}
        </Softkey>
        <Softkey
          disabled={!isAllowed(machine, 'axis.home')}
          onPress={() => setHoming(true)}
          slot={6}
        >
          {de.setup.home}
        </Softkey>
        {/* Nach jeder Fahrt auf einen Endschalter steht die Achse darauf, und die Maschine ist aus. */}
        {axesOnLimit(machine?.io).length > 0 ? (
          <Softkey
            disabled={!isAllowed(machine, 'axis.leave_limit') || isInside}
            onPress={() => setLeavingLimit(true)}
            slot={7}
          >
            {de.setup.leaveLimit}
          </Softkey>
        ) : null}
        <Softkey
          detail={
            isInside
              ? texts.someoneInside
              : missingBeforePower(machine).length === 0
                ? undefined
                : de.setup.needsProofs
          }
          disabled={
            !isAllowed(machine, 'machine.enable') ||
            isOn ||
            isInside ||
            missingBeforePower(machine).length > 0
          }
          onPress={() => send('machine.enable', {})}
          shape="play"
          slot={8}
        >
          {de.setup.enable}
        </Softkey>
      </Softkeys>

      <div className="commissioning">
        <nav aria-label={texts.title} className="commissioning__pages">
          {commissioningPages.map((id, index) => (
            <TouchButton
              aria-current={id === page ? 'page' : undefined}
              aria-label={`${texts.pages[id]}, ${texts.pageState[state.pages[id]]}`}
              data-state={state.pages[id]}
              disabled={state.pages[id] === 'absent' || running !== null}
              key={id}
              onClick={() => setChosen(id)}
            >
              <span>{index + 1}</span> {texts.pages[id]}
            </TouchButton>
          ))}
        </nav>
        <Pane
          aside={
            items.length === 0 ? null : (
              <span>
                {running === null ? '' : `${interpolate(texts.runBy, { by: running.by })} · `}
                {interpolate(texts.progress, { done, all: items.length })}
              </span>
            )
          }
          className="commissioning__page"
          title={`${texts.title}: ${texts.pages[page]}`}
        >
          <div className="commissioning__body">
            {running === null ? (
              <>
                <p className="commissioning__intro">{texts.intro[page]}</p>
                {state.next === null ? (
                  // SAFETY: Not while a correction waits. „Alles ist nachgewiesen“ stood in green right
                  // above „Not-Aus: Eingang 16 statt 0“ (B-404).
                  document === null || document.corrections.length > 0 ? null : (
                    <p className="note" data-tone="running" role="status">
                      {texts.allDone}
                    </p>
                  )
                ) : (
                  <p className="hint">
                    {!state.required
                      ? texts.practice
                      : missingBeforePower(status).length > 0
                        ? texts.neededForPower
                        : texts.neededForPrograms}
                  </p>
                )}
              </>
            ) : (
              <Task
                canRun={isAllowed(machine, 'spindle.try')}
                item={current}
                onAnswer={(proof, answer, terminal) =>
                  send('commissioning.answer', {
                    proof,
                    answer,
                    ...(terminal === undefined ? {} : { terminal }),
                  })
                }
                onBeginAgain={begin}
                onMeasure={(proof, measured_mm) =>
                  send('commissioning.answer', { proof, measured_mm })
                }
                onRunSpindle={(direction, rpm) => send('spindle.try', { direction, rpm })}
                running={running}
                speeds={document?.spindle ?? null}
                status={machine}
              />
            )}
            {document === null || document.corrections.length === 0 ? null : (
              <Corrections
                corrections={document.corrections}
                isBusy={isBusy}
                isChecking={running !== null}
                onCorrect={onCorrect}
                onDiscard={(proof) => send('commissioning.discard', { proof })}
              />
            )}
            <Items
              canRepeat={running === null && blocker === null && by.trim() !== ''}
              corrected={document?.corrections.map(({ proof }) => proof) ?? []}
              items={items}
              onRepeat={(item) => (isDone(item) ? setDoubting(item.id) : begin(item.id))}
              onSkip={by.trim() === '' ? undefined : setSkipping}
              running={running?.proof ?? null}
            />
          </div>

          {/* SAFETY: These keys keep their place, whatever comes and goes above them. */}
          <div className="commissioning__keys">
            {refusal === null ? null : (
              // SAFETY: Over the task and not in between. A key that moves aside gets pressed anyway.
              <button className="commissioning__refusal" onClick={clear} role="alert" type="button">
                {refusal}
              </button>
            )}
            {drives && axis !== null ? (
              <AxisSteps
                axis={axis}
                canEnter={isAllowed(machine, 'setup.enter')}
                canStep={isAllowed(machine, 'setup.step')}
                mode={setupMode}
              />
            ) : null}
            <div className="actions">
              {running === null ? (
                <>
                  <label className="field commissioning__who">
                    <span>{texts.who}</span>
                    <input
                      maxLength={40}
                      onChange={(event) => {
                        setBy(event.currentTarget.value);
                        rememberText(nameKey, event.currentTarget.value);
                      }}
                      value={by}
                    />
                  </label>
                  {items.length > 0 && done === items.length ? (
                    state.next === null || state.next === page ? null : (
                      <TouchButton
                        disabled={!isSettled}
                        onClick={() => setChosen(state.next)}
                        tone="primary"
                      >
                        {interpolate(texts.nextPage, { page: texts.pages[state.next] })}
                      </TouchButton>
                    )
                  ) : (
                    <TouchButton
                      disabled={
                        by.trim() === '' ||
                        blocker !== null ||
                        onlyCorrections ||
                        items.length === 0 ||
                        !isSettled
                      }
                      onClick={() => begin()}
                      tone="primary"
                    >
                      {done === 0 ? texts.begin : texts.goOn}
                    </TouchButton>
                  )}
                </>
              ) : (
                <>
                  <TouchButton
                    onClick={() => send('commissioning.end', {})}
                    tone={isOver ? 'primary' : undefined}
                  >
                    {texts.pause}
                  </TouchButton>
                  {current?.can_skip && !isOver ? (
                    <TouchButton onClick={() => setSkipping(current.id)}>{texts.skip}</TouchButton>
                  ) : null}
                </>
              )}
            </div>
            <p className="hint">
              {running === null
                ? (blocker ??
                  (onlyCorrections ? texts.onlyCorrections : by.trim() === '' ? texts.whoHint : ''))
                : ''}
            </p>
          </div>
        </Pane>
      </div>

      {homing ? (
        <HomingDialog
          canHome={isAllowed(machine, 'axis.home')}
          first={page === 'homing' && axis !== null ? axis : 'all'}
          io={machine?.io}
          onCancel={() => setHoming(false)}
          onConfirm={home}
          probing={machine?.probing}
          setup={machine?.axes}
        />
      ) : null}
      {leavingLimit ? (
        <LeaveLimitDialog
          canLeave={isAllowed(machine, 'axis.leave_limit')}
          io={machine?.io}
          onClose={() => setLeavingLimit(false)}
          onLeave={(stuck, direction) => send('axis.leave_limit', { axis: stuck, direction })}
          unproven={state.unproven_axes}
        />
      ) : null}
      {doubting === null ? null : (
        <ConfirmDialog
          confirmLabel={texts.againConfirm}
          onCancel={() => setDoubting(null)}
          onConfirm={() => {
            begin(doubting);
            setDoubting(null);
          }}
          text={texts.againText}
          title={interpolate(texts.againTitle, { item: itemLabel(doubting) })}
        />
      )}
      {skipping === null ? null : (
        <SkipDialog
          id={skipping}
          onCancel={() => setSkipping(null)}
          onSkip={(reason) => {
            send('commissioning.skip', { proof: skipping, by: by.trim(), reason });
            setSkipping(null);
          }}
        />
      )}
    </>
  );
}

const isDone = ({ state }: ProofEntry) => state === 'proven' || state === 'skipped';

/** Warum diese Seite jetzt nicht beginnen kann, `null`, wenn nichts dagegen spricht. */
function blockerOf(
  page: CommissioningPage,
  { pages }: CommissioningStatus,
  isOn: boolean,
): string | null {
  const before = commissioningPages.slice(0, commissioningPages.indexOf(page));
  const missing = before.find((other) => pages[other] === 'open');
  if (missing !== undefined) {
    return interpolate(de.commissioning.firstOther, { page: de.commissioning.pages[missing] });
  }
  if (withoutPower.includes(page)) return isOn ? de.commissioning.mustBeOff : null;
  // Die Seite „Antriebe“ beginnt am Schreibtisch, und eingeschaltet wird erst auf Verlangen.
  return isOn || page === 'drives' || page === 'homing' ? null : de.commissioning.mustBeOn;
}

/** Was im Profil anders heißen muss. Erst jemand macht daraus einen Entwurf oder verwirft es. */
function Corrections({
  corrections,
  isBusy,
  isChecking,
  onCorrect,
  onDiscard,
}: {
  corrections: readonly Correction[];
  isBusy: boolean;
  /** SAFETY: Ein anderes Profil kommt erst, wenn niemand mehr in die Maschine fasst. */
  isChecking: boolean;
  onCorrect: (changes: readonly ProfileChange[]) => void;
  onDiscard: (proof: string) => void;
}) {
  const texts = de.commissioning;
  const proofs = [...new Set(corrections.map(({ proof }) => proof))];
  return (
    <section aria-label={texts.corrections} className="note corrections" data-tone="caution">
      <strong>{texts.corrections}</strong>
      <ul>
        {proofs.map((proof) => (
          <li key={proof}>
            <span>
              {corrections
                .filter((correction) => correction.proof === proof)
                .map(({ path, text }) => (
                  <span key={path}>{text} </span>
                ))}
            </span>
            {/* Wer sich bei seiner Antwort vertan hat, käme sonst nur über den Umweg eines falschen
                Entwurfs davon weg. */}
            <TouchButton
              aria-label={`${texts.discard}: ${itemLabel(proof)}`}
              disabled={isBusy || isChecking}
              onClick={() => onDiscard(proof)}
            >
              {texts.discard}
            </TouchButton>
          </li>
        ))}
      </ul>
      <p>{isChecking ? texts.correctionsLater : texts.correctionsText}</p>
      <TouchButton
        disabled={isBusy || isChecking}
        onClick={() => onCorrect(corrections.map(({ path, value }) => ({ path, value })))}
        tone="primary"
      >
        {texts.correct}
      </TouchButton>
    </section>
  );
}

/** Jeder Punkt dieser Seite mit seinem Ergebnis. */
function Items({
  canRepeat,
  corrected,
  items,
  onRepeat,
  onSkip,
  running,
}: {
  canRepeat: boolean;
  /** Zu diesen steht im Profil etwas Falsches. */
  corrected: readonly string[];
  items: readonly ProofEntry[];
  onRepeat: (item: ProofEntry) => void;
  onSkip: ((proof: string) => void) | undefined;
  running: string | null;
}) {
  const texts = de.commissioning;
  const stateOf = ({ id, state, waits }: ProofEntry) =>
    !waits ? state : corrected.includes(id) ? 'corrected' : 'waiting';
  return (
    <table className="proofs">
      <thead>
        <tr>
          <th scope="col">{texts.item}</th>
          <th scope="col">{texts.found}</th>
          <th />
        </tr>
      </thead>
      <tbody>
        {items.map((item) => (
          <tr
            aria-current={item.id === running ? 'step' : undefined}
            data-state={item.state}
            key={item.id}
          >
            <th scope="row">
              {itemLabel(item.id)}
              {item.about === null ? null : <small>{item.about}</small>}
            </th>
            <td>
              <strong>{texts.states[stateOf(item)]}</strong>
              {item.state === 'outdated' ? <small>{texts.outdatedHint}</small> : null}
              {item.state === 'open' || item.result === null ? null : <small>{item.result}</small>}
              {item.by === null || item.at === null ? null : (
                <small>{interpolate(texts.byAt, { by: item.by, at: formatMoment(item.at) })}</small>
              )}
            </td>
            <td>
              {item.id === 'card' || stateOf(item) === 'waiting' ? null : isDone(item) ||
                item.state === 'outdated' ||
                item.waits ? (
                <TouchButton
                  aria-label={`${texts.again}: ${itemLabel(item.id)}`}
                  disabled={!canRepeat}
                  onClick={() => onRepeat(item)}
                >
                  {texts.again}
                </TouchButton>
              ) : item.can_skip ? (
                <TouchButton
                  aria-label={interpolate(texts.skipTitle, { item: itemLabel(item.id) })}
                  disabled={onSkip === undefined}
                  onClick={() => onSkip?.(item.id)}
                >
                  {texts.skip}
                </TouchButton>
              ) : null}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

/**
 * Schickt Kommandos und merkt sich, warum der Service zuletzt eines abgelehnt hat.
 *
 * SAFETY: The line at the top shows the worst message that nobody has read. From the first page on
 * that was the cable pulled on purpose, and behind it no refusal was to be seen any more (B-422).
 */
function useRefusal(sendCommand: CommandSender) {
  const [refusal, setRefusal] = useState<string | null>(null);
  const clear = useCallback(() => setRefusal(null), []);
  const tell = useCallback<CommandSender>(
    async (action, params) => {
      setRefusal(null);
      const response = await sendCommand(action, params);
      if (response.status === 'rejected') setRefusal(rejectionText(response));
      return response;
    },
    [sendCommand],
  );
  return { refusal, clear, tell };
}

/** Holt die Nachweise, sobald sich an ihnen etwas ändert. */
function useProofs(
  sendCommand: CommandSender,
  revision: number,
  isReady: boolean,
): CommissioningDocument | null {
  const [document, setDocument] = useState<CommissioningDocument | null>(null);
  const key = useMemo(() => `${revision} ${isReady}`, [isReady, revision]);
  useEffect(() => {
    let isCurrent = true;
    sendCommand('commissioning.get', {})
      .then(({ data }) => {
        if (isCurrent && isCommissioningDocument(data)) setDocument(data);
      })
      .catch(() => undefined); // Eine unterbrochene Verbindung zeigt schon das Zustandsfeld.
    return () => {
      isCurrent = false;
    };
  }, [key, sendCommand]);
  return document;
}
