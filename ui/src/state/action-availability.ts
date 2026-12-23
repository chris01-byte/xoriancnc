import type { StatusData } from '../api/protocol';
import type { MachineStoreState } from './machine-store';

/** Werte aus common.schema.json#/$defs/unavailable_function, die diese UI anbietet. */
export type UnavailableFunction = 'dry_run' | 'probe';

/**
 * Liefert den Status nur, solange die Steuerung bereit ist. Sonst sind alle Maschinenwerte darin
 * Platzhalter und dürfen nirgends wie gemessen aussehen.
 */
export function readyStatus(status: StatusData | null): StatusData | null {
  return status?.link.linuxcnc === 'connected' ? status : null;
}

/** Meldet, ob der Service eine Funktion laut Status in jedem Zustand ablehnt. */
export function isFunctionUnavailable(
  status: StatusData | null,
  name: UnavailableFunction,
): boolean {
  return status?.unavailable_functions.includes(name) ?? false;
}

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

export interface ProgramActionAvailability {
  connected: boolean;
  load: boolean;
  start: boolean;
  pause: boolean;
  resume: boolean;
  stop: boolean;
  singleBlock: boolean;
  mdi: boolean;
}

/**
 * Komfortspiegelung der dokumentierten Zustandsmatrix. Diese Werte sind keine
 * Autorisierung; jede verbindliche Prüfung findet weiterhin im Service statt.
 */
export function getSetupActionAvailability(state: MachineStoreState): SetupActionAvailability {
  const online = state.connection === 'online' && state.status !== null;
  const status = readyStatus(state.status);
  if (status === null) {
    return { ...unavailableAvailability(), disable: online, jogStop: online };
  }
  const connected = online;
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

/**
 * Komfortspiegelung der Programmlauf-Zeilen der Zustandsmatrix. Sie ersetzt
 * niemals die serverseitige Prüfung und bleibt daher bei einem veralteten
 * Status bewusst defensiv.
 */
export function getProgramActionAvailability(state: MachineStoreState): ProgramActionAvailability {
  const online = state.connection === 'online' && state.status !== null;
  const status = readyStatus(state.status);
  if (status === null) {
    return {
      connected: false,
      load: false,
      start: false,
      pause: false,
      resume: false,
      // SAFETY: Auch bei ausgefallener Steuerung. Der Service sagt dann, dass Stopp nicht ankam.
      stop: online,
      singleBlock: false,
      mdi: false,
    };
  }
  const connected = online;
  const enabled = status.machine_state === 'on';
  const allHomed = status.homed.x && status.homed.y && status.homed.z;
  const setupMode = status.mode === 'manual' || status.mode === 'mdi';
  const loaded = status.program.state === 'loaded';
  const readyForStart = connected && enabled && allHomed && setupMode && !status.busy && loaded;

  return {
    connected,
    load: connected && !status.busy,
    start: readyForStart,
    pause:
      connected &&
      enabled &&
      allHomed &&
      status.mode === 'auto' &&
      status.program.state === 'running',
    resume:
      connected &&
      enabled &&
      allHomed &&
      status.mode === 'auto' &&
      status.program.state === 'paused',
    // SAFETY: Stopp bleibt auch bei einem veralteten lokalen Status sofort erreichbar.
    stop: connected,
    singleBlock: readyForStart,
    mdi: connected && enabled && allHomed && setupMode && !status.busy,
  };
}
