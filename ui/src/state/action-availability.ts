import type { MachineStoreState } from './machine-store';

export interface SetupActionAvailability {
  connected: boolean;
  enable: boolean;
  disable: boolean;
  home: boolean;
  jog: boolean;
  jogStop: boolean;
  wcs: boolean;
  override: boolean;
}

/**
 * Komfortspiegelung der dokumentierten Zustandsmatrix. Diese Werte sind keine
 * Autorisierung; jede verbindliche Prüfung findet weiterhin im Service statt.
 */
export function getSetupActionAvailability(state: MachineStoreState): SetupActionAvailability {
  const status = state.status;
  const connected = state.connection === 'online' && status !== null;
  if (status === null) {
    return unavailableAvailability();
  }
  const enabled = status.machine_state === 'on';
  const allHomed = status.homed.x && status.homed.y && status.homed.z;
  const setupMode = status.mode === 'manual' || status.mode === 'mdi';
  const idle = !status.busy;
  const setupReady = connected && enabled && allHomed && setupMode && idle;
  return {
    connected,
    enable: connected,
    disable: connected,
    home: connected && enabled && setupMode && idle,
    jog: setupReady,
    jogStop: connected,
    wcs: setupReady,
    override: connected && enabled,
  };
}

function unavailableAvailability(): SetupActionAvailability {
  return {
    connected: false,
    enable: false,
    disable: false,
    home: false,
    jog: false,
    jogStop: false,
    wcs: false,
    override: false,
  };
}
