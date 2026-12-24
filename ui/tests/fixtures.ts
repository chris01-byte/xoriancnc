import type { StatusData, StatusMessage, StatusPatch } from '../src/api/protocol';

export const baseStatus: StatusData = {
  activity: 'idle',
  machine_state: 'on',
  mode: 'manual',
  homed: { x: true, y: true, z: true },
  position: {
    machine: { x: 10, y: 20, z: -5 },
    work: { x: 1, y: 2, z: -0.5 },
    dtg: { x: 0, y: 0, z: 0 },
  },
  active_wcs: 'g54',
  tool: { number: 1, length_offset_active: false, length_offset_mm: 0 },
  overrides: { feed: 100, rapid: 100, spindle: 100 },
  spindle: {
    direction: 'stopped',
    rpm_set: 12000,
    rpm_actual: 11980,
    current_a: 2.4,
    temp_c: 36.5,
    drive_fault: { code: 0, text: 'Kein Umrichterfehler' },
    stale: false,
  },
  program: {
    state: 'none',
    name: null,
    line: null,
    total_lines: null,
    progress: null,
    single_block: false,
    remaining_seconds: null,
    remaining_paused: false,
  },
  preview_revision: 0,
  active_gcodes: ['G54'],
  active_mcodes: [],
  feed_rate_set: 500,
  io: {
    limits: {
      x: { min: false, max: false, home: false },
      y: { min: false, max: false, home: false },
      z: { min: false, max: false, home: false },
    },
    probe: false,
    probe_configured: true,
    toolsetter_configured: true,
    probe_parameters: {
      tip_diameter_mm: 4,
      fast_feed_mm_min: 120,
      fine_feed_mm_min: 30,
      max_search_distance_mm: 50,
      retract_distance_mm: 2,
    },
    estop_feedback: true,
    spindle_enable: false,
    warnings: [],
  },
  link: {
    service: 'connected',
    linuxcnc: 'connected',
    linuxcnc_failure: null,
    hostmot2: 'sim',
    modbus: 'sim',
  },
  release: { granted: true, heartbeat: true, card: null, drives: null, estop_chain: true },
  profile_activation: null,
  unavailable_functions: [],
  access: { role: 'operator', lan_enabled: false },
};

export function fullStatus(seq = 0, data: StatusData = baseStatus): StatusMessage {
  return { v: 1, type: 'status', seq, full: true, data: structuredClone(data) };
}

export function statusDelta(seq: number, data: StatusPatch): StatusMessage {
  return { v: 1, type: 'status', seq, full: false, data };
}

export function acceptedResponse(id: string) {
  return { v: 1 as const, type: 'command.response' as const, id, status: 'accepted' as const };
}

export function rejectedResponse(id: string, reason: string, message?: string) {
  return {
    v: 1 as const,
    type: 'command.response' as const,
    id,
    status: 'rejected' as const,
    reason,
    message,
  };
}
