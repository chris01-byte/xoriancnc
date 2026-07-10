import { useCallback, useEffect, useMemo, useState } from 'react';

import { DroPanel } from './components/dro-panel';
import { EventPanel } from './components/event-panel';
import { Navigation, type ViewId } from './components/navigation';
import { StatusBar } from './components/status-bar';
import { de } from './i18n/de';
import { getSetupActionAvailability } from './state/action-availability';
import { MachineStore } from './state/machine-store';
import { useMachineStore } from './state/use-machine-store';
import { MachineWebSocketClient, serviceWebSocketUrl } from './state/websocket-client';
import { type CommandSender } from './features/setup/use-continuous-jog';
import { PlaceholderView } from './views/placeholder-view';
import { SetupView } from './views/setup-view';

/** Stellt den dauerhaften UI-Rahmen bereit und verbindet ihn mit dem Service. */
export function App() {
  const store = useMemo(() => new MachineStore(), []);
  const client = useMemo(
    () => new MachineWebSocketClient({ store, url: serviceWebSocketUrl() }),
    [store],
  );
  const state = useMachineStore(store);
  const [activeView, setActiveView] = useState<ViewId>('setup');
  const availability = getSetupActionAvailability(state);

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

  return (
    <main aria-label={de.appName} className="app-shell">
      <StatusBar availability={availability} onOverride={sendOverride} state={state} />
      <div className="app-shell__workspace">
        <DroPanel status={state.status} />
        <Navigation activeView={activeView} onChange={setActiveView} />
        <div className="app-shell__view">
          {activeView === 'setup' ? (
            <SetupView
              availability={availability}
              sendCommand={sendCommand}
              status={state.status}
            />
          ) : (
            <PlaceholderView view={activeView} />
          )}
        </div>
        <EventPanel onDismissCommandError={() => store.clearCommandError()} state={state} />
      </div>
    </main>
  );
}
