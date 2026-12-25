import { useCallback, useEffect, useMemo, useState } from 'react';

import { ConnectionLost } from './components/connection-lost';
import { DroPanel } from './components/dro-panel';
import { EventPanel } from './components/event-panel';
import { Navigation, type ViewId } from './components/navigation';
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

  useEffect(() => {
    client.connect();
    return () => client.close();
  }, [client]);

  const sendCommand = useCallback<CommandSender>(
    (action, params) => client.sendCommand(action, params),
    [client],
  );
  const sendOverride = useCallback(
    (target: 'feed' | 'rapid' | 'spindle', value: number) =>
      sendCommand('override.set', { target, value }),
    [sendCommand],
  );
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
    <main aria-label={de.appName} className="app-shell" data-freshness={state.freshness}>
      {/* SAFETY: Unter der Tafel „Keine Verbindung“ lässt sich nichts bedienen, auch nicht mit Tasten. */}
      <div inert={isLost}>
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
        {isObserver ? null : (
          <ToolChangeDialog pending={machine?.pending?.[0]} sendCommand={sendCommand} />
        )}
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
      </div>
      {state.connection === 'login' ? (
        <AccessDialog
          lastRole={state.lastRole}
          onAuthenticate={(role, pin) => client.authenticate(role, pin)}
        />
      ) : null}
      {isLost ? (
        <ConnectionLost
          measuredAt={state.measuredAt}
          onStop={
            isObserver ? null : () => void sendCommand('program.stop', {}).catch(() => undefined)
          }
        />
      ) : null}
      <StopNoticeBar
        needsLogin={state.connection === 'login'}
        notice={state.stopNotice}
        onDismiss={() => client.dismissStopNotice()}
      />
    </main>
  );
}
