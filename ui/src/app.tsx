import { useCallback, useEffect, useMemo, useState } from 'react';

import { DroPanel } from './components/dro-panel';
import { EventPanel } from './components/event-panel';
import { Navigation, type ViewId } from './components/navigation';
import { StatusBar } from './components/status-bar';
import { ToolChangeDialog } from './components/tool-change-dialog';
import { ConfirmDialog } from './components/confirm-dialog';
import { de } from './i18n/de';
import { createProgramApi } from './api/program-api';
import { createProfileApi } from './api/profile-api';
import {
  getProgramActionAvailability,
  getSetupActionAvailability,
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
  const programApi = useMemo(() => createProgramApi(), []);
  const profileApi = useMemo(() => createProfileApi(), []);
  const [activeView, setActiveView] = useState<ViewId>('setup');
  const [configurationConfirmationOpen, setConfigurationConfirmationOpen] = useState(false);
  const [configurationUnlocked, setConfigurationUnlocked] = useState(false);
  const availability = getSetupActionAvailability(state);
  const programAvailability = getProgramActionAvailability(state);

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
    <main aria-label={de.appName} className="app-shell">
      <StatusBar availability={availability} onOverride={sendOverride} state={state} />
      <div className="app-shell__workspace">
        <DroPanel status={state.status} />
        <Navigation activeView={activeView} onChange={changeView} />
        <div className="app-shell__view">
          {activeView === 'setup' ? (
            <SetupView
              availability={availability}
              events={state.events}
              sendCommand={sendCommand}
              status={state.status}
            />
          ) : activeView === 'execute' ? (
            <ExecuteView
              api={programApi}
              availability={programAvailability}
              sendCommand={sendCommand}
              status={state.status}
            />
          ) : activeView === 'program' ? (
            <ProgramView
              api={programApi}
              availability={programAvailability}
              sendCommand={sendCommand}
              status={state.status}
            />
          ) : activeView === 'tools' ? (
            <ToolsView events={state.events} sendCommand={sendCommand} status={state.status} />
          ) : activeView === 'diagnostics' ? (
            <DiagnosticsView
              connection={state.connection}
              events={state.events}
              status={state.status}
            />
          ) : activeView === 'configuration' ? (
            <ConfigurationView api={profileApi} sendCommand={sendCommand} status={state.status} />
          ) : (
            <PlaceholderView view={activeView} />
          )}
        </div>
        <EventPanel onDismissCommandError={() => store.clearCommandError()} state={state} />
      </div>
      <ToolChangeDialog
        events={state.events}
        onDismiss={(eventId) => store.dismissEvent(eventId)}
        sendCommand={sendCommand}
      />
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
