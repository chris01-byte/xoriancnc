import { useCallback, useEffect, useMemo, useState } from 'react';

import { DroPanel } from './components/dro-panel';
import { EventPanel } from './components/event-panel';
import { Navigation, type ViewId } from './components/navigation';
import { StatusBar } from './components/status-bar';
import { ToolChangeDialog } from './components/tool-change-dialog';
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
  const [showAccessDialog, setShowAccessDialog] = useState(false);
  const availability = getSetupActionAvailability(state);
  const programAvailability = getProgramActionAvailability(state);
  const isObserver = state.status?.access.role === 'observer';
  // Alle Ansichten bekommen nur Werte einer bereiten Steuerung. Sonst zeigen sie keine.
  const machine = readyStatus(state.status);
  const accessRequired = state.connection === 'synchronizing' && state.status === null;

  useEffect(() => {
    client.connect();
    return () => client.close();
  }, [client]);

  useEffect(() => {
    if (!accessRequired) {
      return undefined;
    }
    // Der lokale Kiosk erhält seinen vollständigen Status unmittelbar. Die
    // kurze Verzögerung verhindert, dass dort beim Verbindungsaufbau ein
    // LAN-Dialog aufflackert; eine entfernte Sitzung bleibt ohne Rolle stehen.
    const timer = window.setTimeout(() => setShowAccessDialog(true), 200);
    return () => window.clearTimeout(timer);
  }, [accessRequired]);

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
    <main aria-label={de.appName} className="app-shell">
      <StatusBar
        availability={availability}
        onOverride={sendOverride}
        readOnly={isObserver}
        state={state}
      />
      <ControlBanner readOnly={isObserver} sendCommand={sendCommand} status={state.status} />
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
              events={state.events}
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
            <ToolsView events={state.events} sendCommand={sendCommand} status={machine} />
          ) : activeView === 'diagnostics' ? (
            <DiagnosticsView
              connection={state.connection}
              events={state.events}
              logApi={logApi}
              status={state.status}
            />
          ) : activeView === 'configuration' ? (
            <ConfigurationView
              activation={state.status?.profile_activation ?? null}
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
      {isObserver ? null : (
        <ToolChangeDialog
          events={state.events}
          onDismiss={(eventId) => store.dismissEvent(eventId)}
          sendCommand={sendCommand}
        />
      )}
      {accessRequired && showAccessDialog ? (
        <AccessDialog onAuthenticate={(role, pin) => client.authenticate(role, pin)} />
      ) : null}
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
    </main>
  );
}
