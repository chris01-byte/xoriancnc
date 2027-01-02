/** Reine Testdaten, ohne Testwerkzeug. Auch die Tests im echten Browser benutzen sie. */
import type { ProgramPreview } from '../src/api/program-api';
import type { ProgramCheck } from '../src/api/program-check';
import type {
  ApiEvent,
  PendingToolChange,
  ProbingResult,
  StatusData,
  StatusFields,
  StatusPatch,
  ToolTable,
} from '../src/api/protocol';

/** Die Uhr des Service hat einen anderen Nullpunkt als die der Seite. */
export function serviceTime(): number {
  return Math.round(performance.now()) + 7_000_000;
}

/** Ein Status, in dem alles lesbar ist. */
export const baseStatus: StatusFields = {
  activity: 'idle',
  machine_state: 'on',
  mode: 'manual',
  homed: { x: true, y: true, z: true },
  position: {
    machine: { x: 10, y: 20, z: -5 },
    work: { x: 1, y: 2, z: -0.5 },
    dtg: { x: 0, y: 0, z: 0 },
    shifted: false,
    z_doubt: null,
    measured: null,
    measured_from: null,
  },
  z_lock: null,
  active_wcs: 'g54',
  origins: {
    history_checksum: 'e'.repeat(64),
    systems: [{ wcs: 'g54', zero: { x: 10, y: 20, z: -30, rotation_deg: 0 }, program: null }],
  },
  tool: {
    number: 1,
    length_offset_active: false,
    length_offset_mm: 0,
    doubtful_numbers: [],
    confirmed: true,
    last_number: null,
  },
  overrides: { feed: 100, rapid: 100, spindle: 100 },
  spindle: {
    direction: 'stopped',
    rpm_set: 12000,
    rpm_actual: 0,
    current_a: 2.4,
    temp_c: 36.5,
    drive_fault: { code: 0, text: 'Kein Umrichterfehler' },
    stale: false,
    at_rest: true,
  },
  program: {
    state: 'none',
    mode: null,
    name: null,
    line: null,
    total_lines: null,
    progress: null,
    path_index: null,
    single_block: false,
    remaining_seconds: null,
    remaining_paused: false,
    checksum: null,
    loaded_at: null,
    source: null,
  },
  preview_revision: 0,
  active_gcodes: ['G54'],
  active_mcodes: [],
  feed_rate_set: 500,
  io: {
    // Wie im Simulator: Dort gibt es keine Karte, an der etwas angeschlossen sein könnte.
    limits: {
      x: { min: null, max: null, home: false },
      y: { min: null, max: null, home: false },
      z: { min: null, max: null, home: false },
    },
    drive_faults: { x: null, y: null, z: null },
    spindle_fault: null,
    spindle_at_speed: null,
    estop_feedback: true,
    spindle_enable: false,
    warnings: [],
    terminals: null,
  },
  probing: {
    running: null,
    directions: {},
    jog_limit_mm_min: null,
    touching: null,
    result: null,
    probe: { tool: 99, tripped: false, proven: true, max_search_distance_mm: 50 },
    toolsetter: {
      tripped: false,
      proven: true,
      plate_diameter_mm: 16,
      tooth_direction: 'plus',
      reference: { tool: 1, set_at: '2026-12-30T09:30:00Z' },
    },
  },
  axes: {
    x: {
      travel_min_mm: 0,
      travel_max_mm: 400,
      max_velocity_mm_min: 6000,
      homing: { method: 'switch', sequence: 1, direction: 'minus' },
      holds_without_power: null,
    },
    y: {
      travel_min_mm: 0,
      travel_max_mm: 300,
      max_velocity_mm_min: 6000,
      homing: { method: 'switch', sequence: 1, direction: 'minus' },
      holds_without_power: null,
    },
    z: {
      travel_min_mm: -120,
      travel_max_mm: 0,
      max_velocity_mm_min: 3000,
      homing: { method: 'switch', sequence: 0, direction: 'plus' },
      holds_without_power: null,
    },
  },
  link: {
    service: 'connected',
    linuxcnc: 'connected',
    linuxcnc_failure: null,
    hostmot2: 'sim',
    modbus: 'sim',
  },
  release: { granted: true, heartbeat: true, card: null, drives: null, estop_chain: true },
  pending: [],
  tool_table_checksum: 'c'.repeat(64),
  length_reference: { tool: 0, set_at: '2026-12-30T08:15:00Z' },
  profile_activation: null,
  setup: null,
  parking: { x_mm: 200, y_mm: 290, z_mm: -40, max_tool_mm: 60 },
  commissioning: {
    revision: 0,
    pages: {
      card: 'absent',
      estop: 'absent',
      switches: 'absent',
      drives: 'absent',
      direction: 'open',
      scale: 'open',
      homing: 'open',
      spindle: 'open',
      probes: 'absent',
    },
    next: 'direction',
    running: null,
    required: false,
    unproven_axes: [],
  },
  access: { role: 'operator', network: { state: 'closed', address: null, cause: null } },
};

/** Dieselbe Maschine mit einer Mesa-Karte, an der alles angeschlossen ist. */
export const cardStatus: StatusFields = {
  ...baseStatus,
  io: {
    ...baseStatus.io,
    limits: {
      x: { min: false, max: false, home: false },
      y: { min: false, max: false, home: false },
      z: { min: false, max: false, home: false },
    },
    drive_faults: { x: false, y: false, z: false },
    spindle_fault: false,
    spindle_at_speed: false,
  },
  link: { ...baseStatus.link, hostmot2: 'connected' },
  release: { ...baseStatus.release, card: true, drives: true },
};

/** In der Spindel steckt sicher der Taster. */
export const probeStatus: StatusFields = {
  ...baseStatus,
  tool: { ...baseStatus.tool, number: 99 },
  probing: { ...baseStatus.probing, jog_limit_mm_min: 1860 },
};

/** Was ein Ablauf eben ergeben hat. */
export function probingResult(changes: Partial<ProbingResult> = {}): ProbingResult {
  return {
    result_id: 'result-1',
    kind: 'edge',
    measured_at: '2026-12-31T10:15:00Z',
    expires_at: '2026-12-31T10:25:00Z',
    failure: null,
    spot: { x: 98.0163 },
    diameter_mm: null,
    tool: 99,
    length_mm: null,
    shift_mm: null,
    ...changes,
  };
}

/** Der Status danach. */
export function withResult(
  changes: Partial<ProbingResult> = {},
  status: StatusFields = probeStatus,
): StatusFields {
  return { ...status, probing: { ...status.probing, result: probingResult(changes) } };
}

/** Ein Status, in dem sich ein Feld gerade nicht lesen lässt. */
export function withoutField(
  name: Exclude<keyof StatusFields, 'access'>,
  status: StatusFields = baseStatus,
): StatusData {
  const rest: StatusData = { ...status };
  delete rest[name];
  return rest;
}

/** Die erste Nachricht einer Verbindung, so wie der Service sie schickt. */
export function fullStatus(data: StatusFields = baseStatus, sentAt = serviceTime()) {
  return {
    v: 1,
    type: 'status',
    seq: 0,
    full: true,
    sent_at: sentAt,
    data: { ...structuredClone(data), invalid: [] },
  };
}

/** Jede weitere Nachricht. Unter `invalid` stehen die Felder, die sich nicht lesen lassen. */
export function statusDelta(
  seq: number,
  data: StatusPatch & { invalid?: string[] } = {},
  sentAt = serviceTime(),
) {
  return { v: 1, type: 'status', seq, full: false, sent_at: sentAt, data };
}

export function apiEvent(number: number, changes: Partial<ApiEvent> = {}): ApiEvent {
  return {
    v: 1,
    type: 'event',
    event_id: `event-${number}`,
    number,
    name: 'message',
    severity: 'info',
    sender: 'service',
    message: `Meldung ${number}`,
    timestamp: '2026-12-24T10:00:00Z',
    ...changes,
  };
}

export const pendingToolChange: PendingToolChange = {
  event_id: 'change-1',
  kind: 'tool_change',
  tool: {
    tool: 2,
    pocket: 2,
    type: 'drill',
    length_mm: 20,
    diameter_mm: 4,
    comment: 'Bohrer 4 mm',
  },
  since: '2026-12-24T10:00:00Z',
  spindle_at_rest: true,
};

/** Das laufende Programm wartet auf T2. */
export const toolChangeStatus: StatusFields = {
  ...baseStatus,
  activity: 'tool_change',
  program: { ...baseStatus.program, state: 'active', name: 'part.ngc', total_lines: 10 },
  pending: [pendingToolChange],
};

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

/** Status mit geladenem Programm. */
export function withProgram(
  program: Partial<StatusFields['program']> = {},
  status: Partial<StatusFields> = {},
): StatusFields {
  return {
    ...baseStatus,
    ...status,
    program: {
      ...baseStatus.program,
      state: 'loaded',
      name: 'part.ngc',
      total_lines: 10,
      checksum: 'a'.repeat(64),
      loaded_at: '2026-07-11T10:02:00.000Z',
      source: 'unchanged',
      ...program,
    },
  };
}

export const programCheck: ProgramCheck = {
  check_id: 'check-1',
  program: 'part.ngc',
  mode: 'normal',
  first_cut: null,
  other_parts: [],
  findings: [],
  axes: {
    x: { min_mm: 5, max_mm: 120.5, travel_min_mm: 0, travel_max_mm: 400 },
    y: { min_mm: 5, max_mm: 60, travel_min_mm: 0, travel_max_mm: 300 },
    z: { min_mm: -30.25, max_mm: 0, travel_min_mm: -120, travel_max_mm: 0 },
  },
  tools: [
    { tool: 5, length_mm: 50 },
    { tool: 9, length_mm: null },
  ],
  origin: {
    wcs: 'g54',
    position: { x: 12.5, y: 20, z: -60 },
    rotation_deg: 0,
    changed_at: null,
    changed_by: null,
  },
  tool_changes: 0,
  estimated_seconds: 754,
};

export const preview: ProgramPreview = {
  v: 1,
  program: 'part.ngc',
  units: 'mm',
  generated_at: '2026-07-11T10:00:00Z',
  max_deviation_mm: 0.05,
  bounds: { min: [0, 0, 0], max: [1, 1, 1] },
  stats: { length_feed_mm: 1, length_rapid_mm: 0, path_count: 1 },
  tools: [],
  first_cut: { line: 1, wcs: 'g54', x_mm: 0, y_mm: 0 },
  paths: [{ motion: 'feed', line: 1, tool: 1, points: [0, 0, 0, 1, 1, 1] }],
};

export const toolTable: ToolTable = {
  revision: 1,
  checksum: 'c'.repeat(64),
  deviations: [],
  tools: [
    {
      tool: 1,
      pocket: 1,
      type: 'end_mill',
      length_mm: 35,
      diameter_mm: 10,
      comment: 'VHM 3 Schneiden',
    },
    {
      tool: 2,
      pocket: 2,
      type: 'drill',
      length_mm: 20,
      diameter_mm: 4,
      comment: 'Bohrer 4 mm',
    },
  ],
};
