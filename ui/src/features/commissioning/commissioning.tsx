import { useCallback, useEffect, useMemo, useState } from 'react';

import { isCommissioningDocument, type ProofEntry } from '../../api/commissioning';
import type { CommissioningDocument } from '../../api/commissioning';
import type { ProfileChange } from '../../api/profile-api';
import {
  commissioningPages,
  type CommissioningPage,
  type CommissioningStatus,
  type StatusData,
} from '../../api/protocol';
import { Pane } from '../../components/pane';
import { Softkey, Softkeys } from '../../components/softkeys';
import { TouchButton } from '../../components/touch-button';
import { de, interpolate } from '../../i18n/de';
import { formatMoment } from '../../i18n/format';
import { isAllowed, readyStatus } from '../../state/action-availability';
import { missingBeforePower } from '../../state/commissioning';
import { rememberText, rememberedText } from '../../state/remembered';
import { HomingDialog, type HomingOrder } from '../setup/homing-dialog';
import type { CommandSender } from '../setup/use-continuous-jog';
import { useSetupMode } from '../setup/use-setup-mode';
import { AxisSteps } from './axis-steps';
import { axisOf, itemLabel } from './labels';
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

/** Auf diesen Seiten fährt jemand im Einrichtbetrieb. */
const withSetupMode: readonly CommissioningPage[] = ['direction', 'scale'];
/** Hier zieht jemand Drähte ab und betätigt Schalter. */
const withoutPower: readonly CommissioningPage[] = ['card', 'estop', 'switches', 'probes'];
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
  const [homing, setHoming] = useState(false);

  const used = commissioningPages.filter((page) => state.pages[page] !== 'absent');
  const { running } = state;
  const page = running?.page ?? chosen ?? state.next ?? used[0] ?? 'direction';
  const items = document?.proofs.filter((item) => item.page === page) ?? [];
  const done = items.filter(isDone).length;
  const machine = readyStatus(status);
  const setupMode = useSetupMode(machine, sendCommand);
  const isOn = machine?.machine_state === 'on';

  const send = useCallback<(...command: Parameters<CommandSender>) => void>(
    (action, params) => void sendCommand(action, params).catch(() => undefined),
    [sendCommand],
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
  const current = items.find((item) => item.id === running?.proof);
  /** Womit es nach „Seite beginnen“ losgeht. Im Einrichtbetrieb fährt vorher nur diese Achse. */
  const upcoming = current ?? items.find((item) => !isDone(item)) ?? items[0];
  const axis = upcoming === undefined ? null : axisOf(upcoming.id);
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
          slot={7}
        >
          {de.setup.home}
        </Softkey>
        <Softkey
          detail={missingBeforePower(machine).length === 0 ? undefined : de.setup.needsProofs}
          disabled={
            !isAllowed(machine, 'machine.enable') || isOn || missingBeforePower(machine).length > 0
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
              <span>{interpolate(texts.progress, { done, all: items.length })}</span>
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
                  <p className="note" data-tone="running" role="status">
                    {texts.allDone}
                  </p>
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
                onAnswer={(proof, answer) => send('commissioning.answer', { proof, answer })}
                onBeginAgain={begin}
                onMeasure={(proof, measured_mm) =>
                  send('commissioning.answer', { proof, measured_mm })
                }
                onRunSpindle={(direction, rpm) => send('spindle.try', { direction, rpm })}
                running={running}
                status={machine}
              />
            )}
            {document === null || document.corrections.length === 0 ? null : (
              <section aria-label={texts.corrections} className="note" data-tone="caution">
                <strong>{texts.corrections}</strong>
                <ul>
                  {document.corrections.map((correction) => (
                    <li key={`${correction.proof} ${correction.path}`}>{correction.text}</li>
                  ))}
                </ul>
                <p>{texts.correctionsText}</p>
                <TouchButton
                  disabled={isBusy}
                  onClick={() =>
                    onCorrect(document.corrections.map(({ path, value }) => ({ path, value })))
                  }
                  tone="primary"
                >
                  {texts.correct}
                </TouchButton>
              </section>
            )}
            <Items
              canRepeat={running === null && blocker === null && by.trim() !== ''}
              items={items}
              onRepeat={begin}
              onSkip={by.trim() === '' ? undefined : setSkipping}
              running={running?.proof ?? null}
            />
          </div>

          {/* SAFETY: These keys keep their place, whatever comes and goes above them. */}
          <div className="commissioning__keys">
            {withSetupMode.includes(page) && axis !== null ? (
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
                      <TouchButton onClick={() => setChosen(state.next)} tone="primary">
                        {interpolate(texts.nextPage, { page: texts.pages[state.next] })}
                      </TouchButton>
                    )
                  ) : (
                    <TouchButton
                      disabled={by.trim() === '' || blocker !== null || items.length === 0}
                      onClick={() => begin()}
                      tone="primary"
                    >
                      {done === 0 ? texts.begin : texts.goOn}
                    </TouchButton>
                  )}
                </>
              ) : (
                <>
                  <TouchButton onClick={() => send('commissioning.end', {})}>
                    {texts.pause}
                  </TouchButton>
                  {current?.can_skip ? (
                    <TouchButton onClick={() => setSkipping(current.id)}>{texts.skip}</TouchButton>
                  ) : null}
                </>
              )}
            </div>
            <p className="hint">
              {running === null ? (blocker ?? (by.trim() === '' ? texts.whoHint : '')) : ''}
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

/** Jeder Punkt dieser Seite mit seinem Ergebnis. */
function Items({
  canRepeat,
  items,
  onRepeat,
  onSkip,
  running,
}: {
  canRepeat: boolean;
  items: readonly ProofEntry[];
  onRepeat: (proof: string) => void;
  onSkip: ((proof: string) => void) | undefined;
  running: string | null;
}) {
  const texts = de.commissioning;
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
              <strong>{texts.states[item.state]}</strong>
              {item.state === 'outdated' ? <small>{texts.outdatedHint}</small> : null}
              {item.state === 'open' || item.result === null ? null : <small>{item.result}</small>}
              {item.by === null || item.at === null ? null : (
                <small>{interpolate(texts.byAt, { by: item.by, at: formatMoment(item.at) })}</small>
              )}
            </td>
            <td>
              {item.id === 'card' ? null : isDone(item) || item.state === 'outdated' ? (
                <TouchButton
                  aria-label={`${texts.again}: ${itemLabel(item.id)}`}
                  disabled={!canRepeat}
                  onClick={() => onRepeat(item.id)}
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
