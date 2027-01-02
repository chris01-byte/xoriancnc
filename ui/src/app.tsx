import { useCallback, useEffect, useMemo, useState } from 'react';

import { createLogApi } from './api/log-api';
import { createProfileApi } from './api/profile-api';
import { createProgramApi } from './api/program-api';
import { createStorageApi } from './api/storage-api';
import { AccessDialog } from './components/access-dialog';
import { Clock } from './components/clock';
import { ConfirmDialog } from './components/confirm-dialog';
import { ConnectionLost } from './components/connection-lost';
import { ControlBanner } from './components/control-banner';
import { MessageLine } from './components/message-line';
import { MessageList } from './components/message-list';
import { ModesPanel } from './components/modes-panel';
import { Navigation, type ViewId } from './components/navigation';
import { PositionPanel } from './components/position-panel';
import { ProgramBar } from './components/program-bar';
import { SoftkeyBar } from './components/softkeys';
import { StateField } from './components/state-field';
import { Stop } from './components/stop';
import { StopNoticeBar } from './components/stop-notice';
import { TechnologyPanel } from './components/technology-panel';
import { ToolChangeDialog } from './components/tool-change-dialog';
import { isProfileDraft } from './features/profile/draft';
import { isProgramDraft } from './features/program/draft';
import { useMdi } from './features/program/use-mdi';
import { type CommandSender } from './features/setup/use-continuous-jog';
import { useJogChoice } from './features/setup/use-jog-choice';
import { de } from './i18n/de';
import {
  getProgramActionAvailability,
  getSetupActionAvailability,
  readyStatus,
  visibleStatus,
} from './state/action-availability';
import { keepFromBrowser } from './state/browser-keys';
import { FrameContext, type Frame } from './state/frame';
import { leaveTheField } from './state/leave-field';
import { MachineStore } from './state/machine-store';
import { describeMachine } from './state/machine-view';
import { isOnlyTheFailure, rejectionsOf, unreadMessages, useReadUntil } from './state/messages';
import { usePositionMode } from './state/use-position-mode';
import { useMachineStore } from './state/use-machine-store';
import { useMatchingPage } from './state/release';
import { useTabDraft } from './state/tab-draft';
import { useToolTable } from './state/use-tool-table';
import {
  isNetworkPage,
  MachineWebSocketClient,
  serviceWebSocketUrl,
} from './state/websocket-client';
import { ConfigurationView } from './views/configuration-view';
import { DiagnosticsView } from './views/diagnostics-view';
import { ExecuteView } from './views/execute-view';
import { ProgramView } from './views/program-view';
import { SetupView } from './views/setup-view';
import { ToolsView } from './views/tools-view';

/** Der feste Rahmen der Oberfläche (ADR-0035), verbunden mit dem Service. */
export function App() {
  const store = useMemo(() => new MachineStore(), []);
  const client = useMemo(
    () => new MachineWebSocketClient({ store, url: serviceWebSocketUrl() }),
    [store],
  );
  const state = useMachineStore(store);
  useMatchingPage(state);
  const programApi = useMemo(
    () => createProgramApi({ accessToken: () => client.accessToken }),
    [client],
  );
  const profileApi = useMemo(
    () => createProfileApi({ accessToken: () => client.accessToken }),
    [client],
  );
  const logApi = useMemo(() => createLogApi({ accessToken: () => client.accessToken }), [client]);
  const storageApi = useMemo(
    () => createStorageApi({ accessToken: () => client.accessToken }),
    [client],
  );

  const [activeView, setActiveView] = useState<ViewId>('setup');
  const [programDraft, setProgramDraft] = useTabDraft('xorian.program-draft', isProgramDraft);
  const [profileDraft, setProfileDraft] = useTabDraft('xorian.profile-draft', isProfileDraft);
  const [configuration, setConfiguration] = useState<'locked' | 'asking' | 'open'>('locked');
  const [showsMessages, setShowsMessages] = useState(false);
  const [typedSecret, setTypedSecret] = useState('');
  const [readUntil, markRead] = useReadUntil();

  // SAFETY: In the network nobody ever operates (ADR-0028). Until the service has said who this is,
  // a tablet showed „Stopp“ and „Maschine ausschalten“, and neither did anything.
  const expectedRole = isNetworkPage() ? 'observer' : 'operator';
  const isObserver = (state.status?.access.role ?? expectedRole) === 'observer';
  const isLost = state.freshness === 'lost';
  const needsLogin = state.connection === 'login';
  const isOnline = state.connection === 'online';
  const visible = visibleStatus(state);
  // Alle Ansichten bekommen nur Werte einer bereiten Steuerung. Sonst zeigen sie keine.
  const machine = readyStatus(visible);
  const shown = usePositionMode(machine?.position?.measured_from);
  const pendingChange = machine?.pending?.[0];
  const jogChoice = useJogChoice(machine);
  const setupAvailability = getSetupActionAvailability(state);
  const programAvailability = getProgramActionAvailability(state);

  const [frame, setLayer, setSoftkeys] = useFrame();

  useEffect(() => {
    const takeNewSecret = () => client.takeNewSecret();
    window.addEventListener('hashchange', takeNewSecret);
    client.connect();
    return () => {
      window.removeEventListener('hashchange', takeNewSecret);
      client.close();
    };
  }, [client]);
  useEffect(() => {
    window.addEventListener('wheel', keepSize, { passive: false });
    window.addEventListener('keydown', ignoreHeldEnter, true);
    window.addEventListener('keydown', keepFromBrowser, true);
    return () => {
      window.removeEventListener('wheel', keepSize);
      window.removeEventListener('keydown', ignoreHeldEnter, true);
      window.removeEventListener('keydown', keepFromBrowser, true);
    };
  }, []);

  const sendCommand = useCallback<CommandSender>(
    (action, params) => client.sendCommand(action, params),
    [client],
  );
  const mdi = useMdi(sendCommand);
  const sendOverride = useCallback(
    (target: 'feed' | 'rapid' | 'spindle', value: number) =>
      sendCommand('override.set', { target, value }),
    [sendCommand],
  );
  const stop = useCallback(() => {
    void sendCommand('program.stop', {}).catch(() => undefined);
  }, [sendCommand]);
  const toolTable = useToolTable(sendCommand, {
    checksum: machine?.tool_table_checksum ?? null,
    isOnline: isOnline && !isObserver,
  });
  const changeView = useCallback(
    (view: ViewId) => {
      leaveTheField();
      if (view === 'configuration' && configuration !== 'open') setConfiguration('asking');
      else setActiveView(view);
    },
    [configuration],
  );

  const chooseProgram = useCallback(() => changeView('program'), [changeView]);

  // Was in der offenen Liste erscheint, hat jemand vor sich.
  const newest = state.messages[0]?.event.event_id;
  useEffect(() => {
    if (showsMessages && newest !== undefined) markRead(newest);
  }, [markRead, newest, showsMessages]);
  const readTheFailure = () => {
    const unread = unreadMessages(state.messages, readUntil);
    if (newest !== undefined && isOnlyTheFailure(unread)) markRead(newest);
  };
  const closeMessages = () => {
    setShowsMessages(false);
    store.clearRejections();
  };
  // Ein Werkzeugwechsel geht vor. Danach käme die Liste sonst ungefragt wieder.
  if (showsMessages && pendingChange !== undefined) setShowsMessages(false);

  const stopNotice =
    state.stopNotice === null ? null : (
      <StopNoticeBar
        needsLogin={needsLogin}
        notice={state.stopNotice}
        onDismiss={() => client.dismissStopNotice()}
      />
    );
  const isCovered = isLost || needsLogin;
  // SAFETY: Under a dialog, without values and before the login nothing on the page can be operated,
  // not even with the keyboard. „Stopp“ is not part of it.
  const isBlocked = isCovered || frame.dialogs.length > 0;

  return (
    <FrameContext value={frame}>
      <main
        aria-label={de.appName}
        className="frame"
        data-freshness={state.freshness}
        data-observer={isObserver || undefined}
        // SAFETY: While the menu of the browser is open, the next press only closes it, even one on
        // „Stopp“. That holds for text fields as well, copying works with the keyboard.
        onContextMenu={(event) => event.preventDefault()}
      >
        <header className="frame__header">
          <StateField view={describeMachine(state, isObserver)} />
          <div className="frame__info" inert={isBlocked}>
            <ProgramBar isDryRun={machine?.z_lock != null} program={machine?.program ?? null} />
            <MessageLine
              messages={state.messages}
              onOpen={() => setShowsMessages(true)}
              readUntil={readUntil}
              rejections={rejectionsOf(state)}
            />
          </div>
          {/* SAFETY: Only where it works. A „Stopp“ without effect is worse than none. */}
          {isObserver || needsLogin ? (
            <p className="frame__no-stop">
              {/* Im Netz ändert die Anmeldung daran nichts. */}
              {needsLogin && state.login.method === 'access_key'
                ? de.stop.needsLogin
                : de.stop.observer}
            </p>
          ) : (
            <Stop isUnderway={state.isStopUnderway} onStop={stop} />
          )}
        </header>

        <div className="frame__body" inert={isBlocked}>
          <aside aria-label={de.dro.title} className="frame__side">
            <PositionPanel mode={shown.mode} onChoose={shown.choose} status={machine} />
            <TechnologyPanel
              canOverride={setupAvailability.override}
              onOverride={sendOverride}
              readOnly={isObserver}
              status={machine}
              tools={toolTable.table?.tools ?? null}
            />
            <ModesPanel gcodes={machine?.active_gcodes} />
          </aside>
          <div className="frame__main">
            <ControlBanner
              onRestart={readTheFailure}
              readOnly={isObserver}
              sendCommand={sendCommand}
              status={visible}
            />
            {isObserver || activeView === 'execute' ? (
              <ExecuteView
                api={programApi}
                availability={programAvailability}
                onChooseProgram={chooseProgram}
                readOnly={isObserver}
                sendCommand={sendCommand}
                status={machine}
              />
            ) : activeView === 'setup' ? (
              <SetupView
                availability={setupAvailability}
                choice={jogChoice}
                onMeasure={shown.measureFrom}
                onZero={() => shown.choose('work')}
                sendCommand={sendCommand}
                status={machine}
              />
            ) : activeView === 'program' ? (
              <ProgramView
                api={programApi}
                availability={programAvailability}
                draft={programDraft}
                mdi={mdi}
                onDraft={setProgramDraft}
                onFailure={(message) => store.recordFailure(message)}
                sendCommand={sendCommand}
                status={machine}
                storage={storageApi}
              />
            ) : activeView === 'tools' ? (
              <ToolsView sendCommand={sendCommand} status={machine} toolTable={toolTable} />
            ) : activeView === 'diagnostics' ? (
              <DiagnosticsView
                connection={state.connection}
                logApi={logApi}
                messages={state.messages}
                release={state.release}
                status={visible}
                storage={storageApi}
              />
            ) : (
              <ConfigurationView
                activation={visible?.profile_activation ?? null}
                api={profileApi}
                draft={profileDraft}
                failure={visible?.link?.linuxcnc_failure?.cause ?? null}
                onDraft={setProfileDraft}
                onAccepted={() => store.acceptActivation()}
                onAttempt={() => store.beginAttempt()}
                onFailure={(message) => store.recordFailure(message)}
                onNotActivated={(message, open) => store.recordActivationError(message, open)}
                sendCommand={sendCommand}
                service={visible}
                status={machine}
                storage={storageApi}
              />
            )}
          </div>
          {isObserver ? null : (
            <>
              <SoftkeyBar hostRef={setSoftkeys} />
              <Navigation activeView={activeView} isBlocked={isBlocked} onChange={changeView} />
            </>
          )}
          <Clock />
        </div>

        <div className="frame__layer" inert={isCovered} ref={setLayer} />
        {showsMessages ? (
          <MessageList
            rejections={rejectionsOf(state)}
            messages={state.messages}
            onClose={closeMessages}
            readOnly={isObserver}
          />
        ) : null}
        {configuration === 'asking' ? (
          <ConfirmDialog
            confirmLabel={de.configuration.accessConfirm}
            onCancel={() => setConfiguration('locked')}
            onConfirm={() => {
              setConfiguration('open');
              setActiveView('configuration');
            }}
            text={de.configuration.accessText}
            title={de.configuration.accessTitle}
          />
        ) : null}
        {isObserver || pendingChange === undefined ? null : (
          <ToolChangeDialog
            key={pendingChange.event_id}
            pending={pendingChange}
            sendCommand={sendCommand}
          />
        )}
        {needsLogin ? (
          <AccessDialog
            login={state.login}
            notice={stopNotice}
            onAuthenticate={(secret) => client.authenticate(secret)}
            onType={setTypedSecret}
            typed={typedSecret}
            wasLoggedIn={state.wasLoggedIn}
          />
        ) : isLost ? (
          <ConnectionLost isFromNetwork={isNetworkPage()} measuredAt={state.measuredAt} />
        ) : null}
        {/* Bei der Anmeldung steht er darin, sonst läge er auf ihr. */}
        {needsLogin ? null : stopNotice}
        <p aria-hidden="true" className="press-hint">
          {de.pressHint}
        </p>
      </main>
    </FrameContext>
  );
}

type Host = (element: HTMLElement | null) => void;

/** Verwalte die Plätze des Rahmens und welche Dialoge gerade offen sind. */
function useFrame(): [Frame, Host, Host] {
  const [layer, setLayer] = useState<HTMLElement | null>(null);
  const [softkeys, setSoftkeys] = useState<HTMLElement | null>(null);
  const [dialogs, setDialogs] = useState<readonly string[]>([]);
  const open = useCallback((dialog: string) => {
    setDialogs((before) => [...before, dialog]);
    return () => setDialogs((before) => before.filter((other) => other !== dialog));
  }, []);
  const frame = useMemo(
    () => ({ layer, softkeys, dialogs, open }),
    [layer, softkeys, dialogs, open],
  );
  return [frame, setLayer, setSoftkeys];
}

/**
 * Spreizen auf dem Touchpad meldet der Browser als Mausrad mit Strg.
 *
 * SAFETY: Enlarged like this, „Stopp“ lies outside of the screen. „Strg +“ still works.
 */
function keepSize(event: WheelEvent): void {
  if (event.ctrlKey) event.preventDefault();
}

/**
 * Eine gehaltene Eingabetaste wirkt einmal, außer beim Schreiben eines Programms.
 *
 * SAFETY: The browser repeats it thirty times a second. „G91 G0 X10“ ran again and again while the
 * answer to the first line was still on its way.
 */
function ignoreHeldEnter(event: KeyboardEvent): void {
  const isWriting = event.target instanceof HTMLTextAreaElement;
  if (event.key === 'Enter' && event.repeat && !isWriting) event.preventDefault();
}
