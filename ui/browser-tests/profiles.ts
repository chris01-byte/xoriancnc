import type { Page } from '@playwright/test';

import type { CommissioningDocument, ProofEntry } from '../src/api/commissioning';
import type { ProfileEdit, ProfileValidation } from '../src/api/profile-api';
import type { CommissioningPage, RunningProof, StatusFields } from '../src/api/protocol';
import { commissioningPages } from '../src/api/protocol';
import { acceptedResponse, cardStatus } from '../tests/status-fixtures';
import { FakeService } from './fake-service';
import { button, openView } from './pages';

const closed = (input: number) => ({ input, contact: 'normally_closed' });
const times = { pulse_ns: 2500, pause_ns: 2500, dir_setup_ns: 5000, dir_hold_ns: 5000 };
const axis = (first: number, isZ = false) => ({
  travel_min_mm: isZ ? -120.125 : 0,
  travel_max_mm: isZ ? 0 : 1400,
  max_velocity_mm_min: 12000,
  max_accel_mm_s2: 1500,
  ...(isZ ? { holds_without_power: true } : {}),
  homing: {
    method: 'switch',
    sequence: isZ ? 0 : 1,
    direction: isZ ? 'plus' : 'minus',
    velocity_mm_min: 600,
    backoff_mm: 1.5,
  },
  drive: {
    type: 'step_dir',
    channel: first,
    steps_per_mm: 1066.666667,
    reverse: false,
    ...times,
    enable: { output: 10 + first, inverted: true },
    fault: closed(20 + first),
  },
  switches: { min: closed(1), max: closed(2), home: closed(13) },
});

/** Eine Fräse mit allem, was es im Profil gibt, und mit so langen Werten, wie sie vorkommen. */
const everything: ProfileEdit = {
  content: '# Fräse',
  values: {
    machine: { name: 'Portalfräse mit Messtaster', type: 'mill', units: 'mm' },
    controller: { type: 'mesa', board: '7i76e', ip: '192.168.111.121' },
    safety: { estop_feedback: closed(0) },
    axes: { x: axis(0), y: axis(1), z: axis(2, true) },
    spindle: {
      rpm_min: 6000,
      rpm_max: 24000,
      output: 'step_dir',
      enable: { output: 'spinena' },
      reverse: { output: 'spindir' },
      spinup_s: 4.5,
      at_speed: { input: 14, contact: 'normally_open' },
      fault: closed(15),
      step_dir: { channel: 3, steps_per_rev: 200, ...times },
    },
    probe: {
      tool: 99,
      input: closed(16),
      overtravel_mm: 5,
      fast_feed_mm_min: 600,
      fine_feed_mm_min: 60,
      max_search_distance_mm: 50,
      retract_distance_mm: 2,
    },
    toolsetter: { x_mm: 1000.125, y_mm: 20, input: closed(17), plate_diameter_mm: 20 },
    parking: { x_mm: 1380, y_mm: 20, z_mm: -115.5, max_tool_mm: 30 },
    coolant: { flood: { output: 2 }, mist: { output: 3 } },
  },
  unreadable: null,
  errors: [
    {
      path: 'axes.y.drive.channel',
      expected: 'einen freien Schrittkanal',
      found: '1',
      message: 'Kanal 1 gehört schon zu einer anderen Achse. Jeder Antrieb braucht einen eigenen.',
      line: null,
    },
    {
      path: 'toolsetter.overtravel_mm',
      expected: 'eine Zahl',
      found: 'nichts',
      message: 'Fehlt.',
      line: null,
    },
  ],
};

const warned: ProfileValidation = {
  name: 'draft-fraese',
  valid: true,
  errors: [],
  machine: { name: 'Portalfräse', new: false, tools: 12, systems: ['g54', 'g55'], proofs: 31 },
  warnings: Array.from({ length: 8 }, (_, index) => ({
    id: `warning-${index}`,
    path: 'axes.x',
    message:
      'Der Antrieb der Achse Z verliert beim Ausschalten seinen Strom. Ohne Bremse sinkt sie dann vielleicht ab.',
    confirmed: index > 4,
  })),
};

/** Öffnet die Konfiguration mit einem ausgefüllten Profil für eine Karte. */
export async function openProfile(page: Page): Promise<FakeService> {
  const service = await FakeService.open(page, cardStatus);
  const fraese = {
    name: 'fraese',
    active: true,
    changed_by_hand: false,
    draft: false,
    file_missing: false,
    version: null,
  };
  const draft = { ...fraese, name: 'draft-fraese', active: false, draft: true };
  await page.route('**/api/v1/profile**', async (route) => {
    const { pathname } = new URL(route.request().url());
    if (pathname.endsWith('/profiles')) {
      await route.fulfill({ json: { v: 1, profiles: [fraese, draft] } });
    } else if (pathname.endsWith('/profile-edit')) {
      await route.fulfill({ json: { v: 1, ...everything } });
    } else if (pathname.endsWith('/validate')) {
      await route.fulfill({ json: { v: 1, ...warned } });
    } else if (route.request().method() === 'PUT') {
      await route.fulfill({ json: { v: 1, profile: draft } });
    } else {
      await route.fulfill({ body: everything.content, contentType: 'text/plain' });
    }
  });
  await openView(page, 'Konfiguration');
  await button(page, 'Entwurf fortsetzen').click();
  await page.getByLabel('Name der Maschine').waitFor();
  return service;
}

const isOn = { activity: 'idle', machine_state: 'on' } as const;
const isOff = { activity: 'off', machine_state: 'off' } as const;
/** Diese Seiten gehören an eine ausgeschaltete Maschine. */
const withoutPower: readonly CommissioningPage[] = ['card', 'estop', 'switches', 'probes'];

const idle: RunningProof = {
  page: 'switches',
  proof: null,
  by: 'AB',
  step: 'trip',
  tripped: null,
  other_terminal: null,
  moved_mm: null,
  hint: null,
};

/** Ein Auftrag auf einer Seite, auf der alles davor schon nachgewiesen ist. */
export function atTask(running: Partial<RunningProof> & { page: CommissioningPage }) {
  const at = commissioningPages.indexOf(running.page);
  const pages = Object.fromEntries(
    commissioningPages.map((page, index) => [page, index < at ? 'done' : 'open']),
  ) as StatusFields['commissioning']['pages'];
  return {
    ...(withoutPower.includes(running.page) ? isOff : isOn),
    ...(running.page === 'direction' || running.page === 'scale' || running.step === 'drive'
      ? {
          activity: 'setup' as const,
          setup: { moving: null, moved_mm: { x: 0, y: 0, z: 0 } },
        }
      : {}),
    commissioning: {
      revision: 1,
      pages,
      next: running.page,
      running: { ...idle, ...running },
      required: true,
      unproven_axes: [],
    },
  };
}

const proofsOf: Record<CommissioningPage, readonly string[]> = {
  card: ['card', 'cable'],
  estop: ['estop'],
  switches: [
    ...['x', 'y', 'z'].flatMap((name) => [
      `switch.${name}.min`,
      `switch.${name}.max`,
      `switch.${name}.home`,
      `fault.${name}`,
    ]),
    ...Array.from({ length: 14 }, (_, number) => `wire.${number}`),
  ],
  drives: ['drive.x', 'drive.y', 'drive.z', 'rest.z'],
  direction: ['direction.x', 'direction.y', 'direction.z'],
  scale: ['scale.x', 'scale.y', 'scale.z'],
  homing: [
    ...['z', 'x', 'y'].flatMap((name) => [
      `stop.${name}.max`,
      `stop.${name}.home`,
      `stop.${name}.min`,
    ]),
    ...['z', 'x', 'y'].map((name) => `reference.${name}`),
  ],
  spindle: ['spindle.cw', 'spindle.ccw'],
  probes: ['switch.probe', 'switch.toolsetter'],
};

/** An welchem Ende der Schalter sitzt, um den es geht. */
function sideOf(proof: string): ProofEntry['side'] {
  const [, axis, kind] = proof.split('.');
  if (kind === 'min' || kind === 'max') return kind;
  return kind === 'home' ? (axis === 'z' ? 'max' : 'min') : null;
}

/** Öffnet die Inbetriebnahme bei diesem Auftrag. */
export async function openTask(
  page: Page,
  running: Partial<RunningProof> & { page: CommissioningPage },
): Promise<FakeService> {
  const service = await openProfile(page);
  const proofs = commissioningPages.flatMap((id) =>
    proofsOf[id].map((proof, index): ProofEntry => ({
      id: proof,
      page: id,
      state: index === 0 && id !== running.page ? 'proven' : 'open',
      waits: proof === 'wire.7',
      can_skip: proof.startsWith('fault') || proof.startsWith('wire') || proof === 'cable',
      terminals: [1],
      side: sideOf(proof),
      about: '1066,666667 Schritte je mm bei 12000 mm/min: 213,3 kHz, der Antrieb schafft 200 kHz.',
      result: 'Ausgelöst. Sie stand nach höchstens 0,4 mm.',
      by: 'Maximilian Mustermann',
      at: '2027-01-01T10:15:00Z',
    })),
  );
  const document: CommissioningDocument = {
    revision: 1,
    machine: 'Portalfräse',
    proofs,
    corrections: [
      {
        proof: 'switch.x.min',
        path: 'axes.x.switches.min.input',
        value: 8,
        before: 7,
        text: 'Referenzschalter Y: Eingang 8 statt 7.',
      },
    ],
    spindle: { lowest_rpm: 3000, highest_rpm: 24_000, is_fixed: false },
  };
  service.answers['commissioning.get'] = ({ id }) => ({ ...acceptedResponse(id), data: document });
  service.show(atTask(running));
  await button(page, 'Inbetriebnahme').click();
  await page.getByRole('table').waitFor();
  return service;
}
