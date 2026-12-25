import { useCallback, useEffect, useMemo, useState, type MouseEvent } from 'react';

import { AfterStop } from './components/after-stop';
import { ConnectionLost } from './components/connection-lost';
import { DroPanel } from './components/dro-panel';
import { EventPanel } from './components/event-panel';
import { Navigation, type ViewId } from './components/navigation';
import { RemainingStops } from './components/remaining-stops';
import { StatusBar } from './components/status-bar';
import { StopNoticeBar } from './components/stop-notice';
import { ToolChangeDialog } from './components/tool-change-dialog';
import { UnreadableNotice } from './components/unreadable-notice';
import { ConfirmDialog } from './components/confirm-dialog';
import { ControlBanner } from './components/control-banner';
import { AccessDialog } from './components/access-dialog';
import { de } from './i18n/de';
import { createProgramApi } from './api/program-api';
import { createProfileApi } from './api/profile-api';
import { createLogApi } from './api/log-api';
import {
  getProgramActionAvailability,
  getSetupActionAvailability,
  readyStatus,
  visibleStatus,
} from './state/action-availability';
import { MachineStore } from './state/machine-store';
import type { StopAction } from './state/stop-courier';
import { useMachineStore } from './state/use-machine-store';
import { MachineWebSocketClient, serviceWebSocketUrl } from './state/websocket-client';
import { type CommandSender } from './features/setup/use-continuous-jog';
import { PlaceholderView } from './views/placeholder-view';
import { ExecuteView } from './views/execute-view';
import { ProgramView } from './views/program-view';
import { SetupView } from './views/setup-view';
import { ToolsView } from './views/tools-view';
import { DiagnosticsView } from './views/diagnostics-view';
import { ConfigurationView } from './views/configuration-view';

/** Stellt den dauerhaften UI-Rahmen bereit und verbindet ihn mit dem Service. */
export function App() {
  const store = useMemo(() => new MachineStore(), []);
  const client = useMemo(
    () => new MachineWebSocketClient({ store, url: serviceWebSocketUrl() }),
    [store],
  );
  const state = useMachineStore(store);
  const programApi = useMemo(
    () => createProgramApi({ accessToken: () => client.accessToken }),
    [client],
  );
  const profileApi = useMemo(
    () => createProfileApi({ accessToken: () => client.accessToken }),
    [client],
  );
  const logApi = useMemo(() => createLogApi({ accessToken: () => client.accessToken }), [client]);
  const [activeView, setActiveView] = useState<ViewId>('setup');
  const [configurationConfirmationOpen, setConfigurationConfirmationOpen] = useState(false);
  const [configurationUnlocked, setConfigurationUnlocked] = useState(false);
  const availability = getSetupActionAvailability(state);
  const programAvailability = getProgramActionAvailability(state);
  const isObserver = state.status?.access.role === 'observer';
  const visible = visibleStatus(state);
  // Alle Ansichten bekommen nur Werte einer bereiten Steuerung. Sonst zeigen sie keine.
  const machine = readyStatus(visible);
  const isLost = state.freshness === 'lost';
  const needsLogin = state.connection === 'login';
  /** „Stopp“ wurde auf etwas gedrückt, das von selbst verschwindet. */
  const [stopped, setStopped] = useState(false);
  // Bis zur Anmeldung hält hier kein Knopf etwas an. Danach hat der Bediener die Hand woanders.
  if (stopped && needsLogin) setStopped(false);
  const pendingChange = machine?.pending?.[0];

  useEffect(() => {
    client.connect();
    return () => client.close();
  }, [client]);
  useEffect(() => {
    window.addEventListener('wheel', keepSize, { passive: false });
    return () => window.removeEventListener('wheel', keepSize);
  }, []);

  const sendCommand = useCallback<CommandSender>(
    (action, params) => client.sendCommand(action, params),
    [client],
  );
  const sendOverride = useCallback(
    (target: 'feed' | 'rapid' | 'spindle', value: number) =>
      sendCommand('override.set', { target, value }),
    [sendCommand],
  );
  const stopOnLayer = (action: StopAction) => {
    setStopped(true);
    void sendCommand(action, {}).catch(() => undefined);
  };
  const changeView = useCallback(
    (view: ViewId) => {
      if (view === 'configuration' && !configurationUnlocked) {
        setConfigurationConfirmationOpen(true);
        return;
      }
      setActiveView(view);
    },
    [configurationUnlocked],
  );

  return (
    <main
      aria-label={de.appName}
      className="app-shell"
      data-freshness={state.freshness}
      onContextMenu={suppressMenu}
    >
      {/* SAFETY: Unter der Tafel „Keine Verbindung“, der Anmeldung und nach „Stopp“ lässt sich nichts
          bedienen, auch nicht mit Tasten. */}
      <div inert={isLost || needsLogin || stopped}>
        <StatusBar
          availability={availability}
          onOverride={sendOverride}
          readOnly={isObserver}
          state={state}
        />
        <ControlBanner readOnly={isObserver} sendCommand={sendCommand} status={visible} />
        <div className="app-shell__workspace">
          <DroPanel status={machine} />
          {isObserver ? null : <Navigation activeView={activeView} onChange={changeView} />}
          <div className="app-shell__view">
            {isObserver ? (
              <ExecuteView
                api={programApi}
                availability={programAvailability}
                readOnly
                sendCommand={sendCommand}
                status={machine}
              />
            ) : activeView === 'setup' ? (
              <SetupView
                availability={availability}
                messages={state.messages}
                sendCommand={sendCommand}
                status={machine}
              />
            ) : activeView === 'execute' ? (
              <ExecuteView
                api={programApi}
                availability={programAvailability}
                sendCommand={sendCommand}
                status={machine}
              />
            ) : activeView === 'program' ? (
              <ProgramView
                api={programApi}
                availability={programAvailability}
                sendCommand={sendCommand}
                status={machine}
              />
            ) : activeView === 'tools' ? (
              <ToolsView
                isOnline={state.connection === 'online'}
                messages={state.messages}
                sendCommand={sendCommand}
                status={machine}
              />
            ) : activeView === 'diagnostics' ? (
              <DiagnosticsView
                connection={state.connection}
                logApi={logApi}
                messages={state.messages}
                status={visible}
              />
            ) : activeView === 'configuration' ? (
              <ConfigurationView
                activation={visible?.profile_activation ?? null}
                api={profileApi}
                sendCommand={sendCommand}
                status={machine}
              />
            ) : (
              <PlaceholderView view={activeView} />
            )}
          </div>
          {isObserver ? null : (
            <EventPanel onDismissCommandError={() => store.clearCommandError()} state={state} />
          )}
        </div>
        <UnreadableNotice status={visible} />
        {configurationConfirmationOpen ? (
          <ConfirmDialog
            confirmLabel={de.configuration.accessConfirm}
            onCancel={() => setConfigurationConfirmationOpen(false)}
            onConfirm={() => {
              setConfigurationConfirmationOpen(false);
              setConfigurationUnlocked(true);
              setActiveView('configuration');
            }}
            text={de.configuration.accessText}
            title={de.configuration.accessTitle}
          />
        ) : null}
        {/* SAFETY: Hier zuletzt. Eine offene Rückfrage deckte sonst „Programm stoppen“ zu. */}
        {isObserver || pendingChange === undefined ? null : (
          <ToolChangeDialog
            inProgram={machine?.program?.state === 'active'}
            key={pendingChange.event_id}
            onStop={() => stopOnLayer('program.stop')}
            pending={pendingChange}
            sendCommand={sendCommand}
          />
        )}
      </div>
      {/* SAFETY: The dialog of a tool change has its own „Stopp“, always at the same place, and as
          long as it is there nothing moves. A big one from the panel would hide what it says. */}
      {pendingChange === undefined ? (
        <RemainingStops onStop={() => stopOnLayer('program.stop')} />
      ) : null}
      {needsLogin ? (
        <AccessDialog
          isStopWaiting={state.stopNotice?.retrying === true}
          lastRole={state.lastRole}
          onAuthenticate={(role, pin) => client.authenticate(role, pin)}
        />
      ) : null}
      {isLost ? (
        <ConnectionLost
          measuredAt={state.measuredAt}
          onStop={isObserver ? null : () => stopOnLayer('program.stop')}
        />
      ) : stopped ? (
        <AfterStop
          activity={visible?.activity}
          onClose={() => setStopped(false)}
          onStop={() => stopOnLayer('program.stop')}
        />
      ) : null}
      {state.stopNotice === null ? null : (
        <StopNoticeBar
          needsLogin={needsLogin}
          notice={state.stopNotice}
          onDismiss={() => client.dismissStopNotice()}
          onStop={needsLogin || isObserver ? null : stopOnLayer}
        />
      )}
      <p aria-hidden="true" className="press-hint">
        {de.pressHint}
      </p>
    </main>
  );
}

/**
 * Spreizen auf dem Touchpad meldet der Browser als Mausrad mit Strg.
 *
 * SAFETY: Enlarged like this, „Stopp“ and the panel lie outside of the screen. „Strg +“ still works.
 */
function keepSize(event: WheelEvent): void {
  if (event.ctrlKey) event.preventDefault();
}

/**
 * SAFETY: While the menu of the browser is open, the next press only closes it, even on „Stopp“.
 * There is nothing in it for the machine, except in text fields.
 */
function suppressMenu(event: MouseEvent<HTMLElement>): void {
  if (!(event.target instanceof Element && event.target.closest('input, textarea') !== null)) {
    event.preventDefault();
  }
}
