import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import {
  activities,
  type CommandResponse,
  type CommissioningPage,
  type RunningProof,
  type StatusData,
  type StatusFields,
} from '../src/api/protocol';
import { ModesPanel } from '../src/components/modes-panel';
import { PositionPanel } from '../src/components/position-panel';
import { ProgramBar } from '../src/components/program-bar';
import { StateField } from '../src/components/state-field';
import { TechnologyPanel } from '../src/components/technology-panel';
import { de, interpolate } from '../src/i18n/de';
import { describeMachine, type MachineKind, type Tone } from '../src/state/machine-view';
import type { MachineStoreState } from '../src/state/machine-store';
import { usePositionMode } from '../src/state/use-position-mode';
import {
  acceptedResponse,
  baseStatus,
  cardStatus,
  statusDelta,
  storeState,
  toolTable,
  withProgram,
  withoutField,
} from './fixtures';
import { openView, pass, ServiceStub } from './service';

afterEach(cleanup);

describe('Zustandsfeld', () => {
  /** Läuft eines, nennt es auch der Status aktiv. Davor beginnt der Start erst. */
  const { program } = withProgram({ state: 'active' });
  const see = (status: Partial<StatusFields>, change: Partial<MachineStoreState> = {}) => {
    const all = { ...baseStatus, ...(status.activity === 'program' ? { program } : {}), ...status };
    return describeMachine(storeState({ status: all, ...change }));
  };
  const notHomed = { x: true, y: false, z: false };

  /** Was ADR-0035 für jede Tätigkeit verlangt. */
  const expected: Record<(typeof activities)[number], [MachineKind, Tone]> = {
    starting: ['starting', 'neutral'],
    failed: ['failed', 'danger'],
    estop: ['estop', 'danger'],
    off: ['off', 'neutral'],
    tool_change: ['tool_change', 'action'],
    homing: ['homing', 'running'],
    probing: ['probing', 'running'],
    jogging: ['jogging', 'running'],
    setup: ['setup', 'caution'],
    program_paused: ['program_paused', 'caution'],
    program: ['program', 'running'],
    moving: ['moving', 'running'],
    idle: ['idle', 'neutral'],
  };

  it.each(activities)('zeigt %s mit Wort und Farbe', (activity) => {
    const [kind, tone] = expected[activity];
    expect(see({ activity })).toMatchObject({ kind, tone, title: de.machine[kind].title });
  });

  it('sagt bei ausgeschalteter Maschine, wenn vor dem Einschalten noch ein Nachweis fehlt', () => {
    // „Maschine einschalten“ hülfe dann niemandem weiter.
    const { commissioning } = baseStatus;
    const missing = {
      ...commissioning,
      pages: { ...commissioning.pages, switches: 'open' as const },
      required: true,
    };
    expect(see({ activity: 'off', commissioning: missing }).detail).toBe(de.needsProofs);
    expect(see({ activity: 'off', commissioning }).detail).toBe(de.machine.off.detail);
    expect(see({ activity: 'idle', commissioning: missing }).detail).not.toBe(de.needsProofs);
  });

  it('SAFETY: sagt auf jedem Bildschirm, wenn gerade jemand in die Maschine fasst', () => {
    // Am anderen Gerät stand „Unter „Einrichten“ einschalten“, und niemand sah die Hand darin.
    const inside = (page: CommissioningPage) => {
      const running: RunningProof = {
        page,
        proof: null,
        by: 'AB',
        step: 'done',
        tripped: null,
        other_terminal: null,
        moved_mm: null,
        hint: null,
      };
      return { ...baseStatus.commissioning, running };
    };
    const limits = { ...baseStatus.io.limits, x: { min: true, max: false, home: false } };
    for (const activity of ['off', 'estop'] as const) {
      // Auch wenn er dabei einen Endschalter drückt.
      const io = { ...baseStatus.io, limits };
      const status = { activity, commissioning: inside('switches'), io };
      expect(see(status).detail, activity).toBe(de.someoneInside);
    }
    const spindle = { ...baseStatus.spindle, at_rest: null };
    expect(see({ activity: 'off', commissioning: inside('estop'), spindle }).detail).toBe(
      `${de.someoneInside}. ${de.spindleState.off.unmeasured}`,
    );
    // Wo die Achsen fahren, fasst niemand hinein.
    expect(see({ activity: 'off', commissioning: inside('homing') }).detail).toBe(
      de.machine.off.detail,
    );
  });

  it('SAFETY: „Bereit“ heißt es erst, wenn alle Achsen referenziert sind', () => {
    expect(see({ activity: 'idle', homed: notHomed })).toMatchObject({
      kind: 'not_homed',
      tone: 'caution',
      detail: 'Referenzfahrt fehlt: Y, Z',
    });
    // Ohne Referenz ausgeschaltet ist sie einfach aus.
    expect(see({ activity: 'off', homed: notHomed }).kind).toBe('off');
    // „Referenzfahrt fehlt“ wäre eine Behauptung, die niemand geprüft hat.
    expect(describeMachine(storeState({ status: withoutField('homed') }))).toMatchObject({
      kind: 'unknown_reference',
      tone: 'caution',
      detail: de.machine.unknown_reference.detail,
    });
  });

  it('SAFETY: was sich nicht lesen lässt, sieht nie wie Stillstand aus', () => {
    for (const name of ['activity', 'link'] as const) {
      expect(describeMachine(storeState({ status: withoutField(name) }))).toMatchObject({
        kind: 'unreadable',
        tone: 'danger',
        detail: de.machine.unreadable.detail,
      });
    }
  });

  it('SAFETY: nennt in der zweiten Zeile, was fehlt, und behält die Farbe dessen, was fährt', () => {
    expect(describeMachine(storeState({ status: withoutField('tool') }))).toMatchObject({
      kind: 'idle',
      tone: 'caution',
      detail: 'Nicht lesbar: Werkzeug',
    });
    const running = { ...withoutField('tool'), program, activity: 'program' as const };
    expect(describeMachine(storeState({ status: running }))).toMatchObject({
      kind: 'program',
      tone: 'running',
      detail: 'Nicht lesbar: Werkzeug',
    });
  });

  it('schickt niemanden, der nur zusieht, zu einer Taste, die er nicht hat', () => {
    const seen = (activity: StatusFields['activity']) =>
      describeMachine(storeState({ status: { ...baseStatus, activity } }), true).detail;
    expect(seen('off')).toBe('Einschalten nur an der Maschine');
    expect(seen('estop')).toBe('Entriegeln nur an der Maschine');
    expect(see({ activity: 'off' }).detail).toBe('Unter „Einrichten“ einschalten');
    // SAFETY: Dass die Spindel vielleicht noch ausläuft, geht auch hier vor.
    const spindle = { ...baseStatus.spindle, at_rest: null };
    const status = { ...baseStatus, activity: 'off' as const, spindle };
    expect(describeMachine(storeState({ status }), true).detail).toBe(
      de.spindleState.off.unmeasured,
    );
    // Solange eine Achse auf ihrem Endschalter steht, ginge die Maschine nicht an.
    const y = { min: null, max: true, home: false };
    const io = { ...baseStatus.io, limits: { ...baseStatus.io.limits, y } };
    expect(see({ activity: 'off', io }).detail).toBe('Endschalter ausgelöst: Y');
    // Ohne Drehzahlmesser stand sonst nur die Spindel da, und niemand erfuhr, warum nichts angeht.
    expect(see({ activity: 'off', io, spindle }).detail).toBe(
      'Endschalter ausgelöst: Y. Spindel aus oder im Auslauf',
    );
    const paused = { ...withoutField('spindle'), activity: 'program_paused' as const };
    expect(de.machineFromAfar.program_paused).toBe('Weiter nur an der Maschine');
    expect(describeMachine(storeState({ status: paused }), true).kind).toBe('program_paused');
  });

  it('SAFETY: ohne Verbindung und vor der Anmeldung zählt der letzte Status nicht', () => {
    expect(see({ activity: 'idle' }, { freshness: 'lost' })).toMatchObject({
      kind: 'lost',
      tone: 'lost',
    });
    expect(see({ activity: 'idle' }, { connection: 'login' }).kind).toBe('login');
    expect(describeMachine(storeState({ status: null })).kind).toBe('connecting');
    expect(see({ activity: 'program' }, { freshness: 'stale' })).toMatchObject({
      kind: 'program',
      detail: de.connection.outdated,
    });
  });

  it('SAFETY: sagt „Spindel steht“ nur, wenn es gemessen ist', () => {
    // „Spindel aus“ stand da, während sie noch aus 24000 U/min auslief.
    const spindle = (change: Partial<StatusFields['spindle']>) => ({
      ...baseStatus.spindle,
      ...change,
    });
    const on = spindle({ direction: 'cw', at_rest: false });
    const slowing = spindle({ at_rest: false });
    const unmeasured = spindle({ at_rest: null });
    expect(see({ activity: 'program', spindle: on }).detail).toBe('Achsen fahren, Spindel dreht');
    expect(see({ activity: 'program' }).detail).toBe('Achsen fahren, Spindel steht');
    // Eingeschaltet heißt nicht, dass sie dreht. Vielleicht steht das Werkzeug im Material.
    const blocked = spindle({ direction: 'cw', at_rest: true });
    expect(see({ activity: 'program', spindle: blocked }).detail).toBe(
      'Achsen fahren, Spindel ein, aber steht',
    );
    expect(
      see({ activity: 'program', spindle: spindle({ direction: 'ccw', at_rest: null }) }).detail,
    ).toBe('Achsen fahren, Spindel ein');
    // Auch wer joggt oder referenziert, hat sie vor sich.
    expect(see({ activity: 'jogging', spindle: on }).detail).toBe('Achse fährt, Spindel dreht');
    expect(see({ activity: 'homing', spindle: slowing }).detail).toBe(
      'Achsen fahren, Spindel läuft noch aus',
    );
    // Auch die Spindelprobe ist ein Vorgang. Dabei fährt keine Achse.
    expect(see({ activity: 'moving', spindle: on }).detail).toBe('Fahrt möglich, Spindel dreht');
    expect(see({ activity: 'program_paused', spindle: on }).detail).toBe(
      'Achsen stehen, Spindel dreht',
    );
    expect(see({ activity: 'idle', spindle: on }).detail).toBe('Achsen stehen, Spindel dreht');
    expect(see({ activity: 'idle', spindle: slowing }).detail).toBe(
      'Achsen stehen, Spindel läuft noch aus',
    );
    expect(see({ activity: 'idle', spindle: unmeasured }).detail).toBe(
      'Achsen stehen, Spindel aus oder im Auslauf',
    );
    // Auch nach dem Ausschalten und nach dem Not-Aus dreht sie weiter.
    for (const activity of ['off', 'estop'] as const) {
      expect(see({ activity, spindle: slowing }).detail).toBe('Vorsicht, die Spindel dreht noch');
      expect(see({ activity }).detail).toBe(de.machine[activity].detail);
      expect(see({ activity, spindle: unmeasured }).detail).toBe('Spindel aus oder im Auslauf');
    }
    const lost = { activity: 'idle', homed: notHomed } as const;
    expect(see({ ...lost, spindle: slowing }).detail).toBe('Vorsicht, die Spindel dreht noch');
    expect(see({ ...lost, spindle: unmeasured }).detail).toBe('Spindel aus oder im Auslauf');
    expect(see(lost).detail).toMatch(/^Referenzfahrt fehlt: /);
  });

  it('SAFETY: warnt vor der drehenden Spindel, auch wenn sich etwas anderes nicht lesen lässt', () => {
    // „Nicht lesbar: Vorschau“ stand nach dem Not-Aus da, bei 18000 U/min.
    const spindle = { ...baseStatus.spindle, at_rest: false };
    for (const activity of ['estop', 'off'] as const) {
      const status = { ...withoutField('preview_revision'), activity, spindle };
      expect(describeMachine(storeState({ status })).detail).toBe(
        'Vorsicht, die Spindel dreht noch',
      );
    }
    const status = { ...withoutField('preview_revision'), activity: 'program' as const, spindle };
    expect(describeMachine(storeState({ status })).detail).toBe('Nicht lesbar: Vorschau');
  });

  it('SAFETY: warnt vor ihr auch dann, wenn LinuxCNC ausgefallen ist', () => {
    // Der Umrichter wird weiter gemessen, und wer die Störung sieht, geht zur Maschine.
    const slowing = { ...baseStatus.spindle, at_rest: false };
    const linuxcnc_failure = { cause: 'milltask weg.', output: [], during: 'operation' as const };
    const link = { ...baseStatus.link, linuxcnc: 'failed' as const, linuxcnc_failure };
    const warning = 'Vorsicht, die Spindel dreht noch';
    expect(see({ activity: 'failed', link, spindle: slowing }).detail).toBe(warning);
    expect(see({ activity: 'starting', spindle: slowing }).detail).toBe(warning);
    const unmeasured = { ...baseStatus.spindle, at_rest: null };
    expect(see({ activity: 'failed', link, spindle: unmeasured }).detail).toBe('milltask weg.');
  });

  it('sagt in der zweiten Zeile, was zu tun ist', () => {
    const change = {
      event_id: 'x',
      kind: 'tool_change',
      since: '',
      spindle_at_rest: true,
    } as const;
    const pending = (tool: number) => [{ ...change, tool: { ...toolTable.tools[1]!, tool } }];
    expect(see({ activity: 'tool_change', pending: pending(2) }).detail).toBe('T2 einsetzen');
    expect(
      see({ activity: 'tool_change', pending: [{ ...change, tool: { tool: 0 } }] }).detail,
    ).toBe(de.toolChange.emptySpindle);
    const linuxcnc_failure = { cause: 'milltask weg.', output: [], during: 'start' as const };
    const link = { ...baseStatus.link, linuxcnc: 'failed' as const, linuxcnc_failure };
    expect(see({ activity: 'failed', link }).detail).toBe('milltask weg.');
  });

  it('hat für jeden Zustand ein eigenes Zeichen, damit niemand die Farbe braucht', () => {
    const symbols = (Object.keys(de.machine) as MachineKind[]).map((kind) => {
      const { container } = render(
        <StateField view={{ kind, tone: 'neutral', title: 'x', detail: 'y' }} />,
      );
      return container.querySelector('svg')!.innerHTML;
    });
    // Eine ausgefallene, eine unlesbare und eine halb unlesbare Steuerung teilen sich eines, zweimal
    // „warten“ ebenso.
    expect(new Set(symbols).size).toBe(symbols.length - 3);
  });
});

/** Die Istwerte mit ihrer Wahl, wie die App sie zusammensetzt. */
function Positions({ status }: { status: StatusData | null }) {
  const { choose, measureFrom, mode } = usePositionMode(status?.position?.measured_from);
  return (
    <>
      <PositionPanel mode={mode} onChoose={choose} status={status} />
      <button onClick={() => measureFrom({ x: -40.5, y: 20, z: -4 })}>messen</button>
    </>
  );
}

describe('Istwerte', () => {
  it('zeigen Werkstück oder Maschine, immer mit Restweg und Referenz', () => {
    const position = { ...baseStatus.position, dtg: { x: 5, y: 0, z: -1.5 } };
    const homed = { x: true, y: false, z: true };
    render(<Positions status={{ ...baseStatus, position, homed, active_wcs: 'g55' }} />);
    const value = (axis: string) => screen.getByRole('status', { name: `Istwert ${axis}` });
    expect(value('X')).toHaveTextContent('1.000');
    expect(value('X').parentElement).toHaveTextContent('Restweg 5.000');
    expect(value('Z').parentElement).toHaveTextContent('Restweg -1.500');
    // SAFETY: Wörtlich, sonst fällt nicht auf, wenn jemand die beiden vertauscht.
    expect(screen.getAllByTitle('referenziert')).toHaveLength(2);
    expect(value('Y').parentElement).toContainElement(screen.getByTitle('nicht referenziert'));
    expect(screen.getByRole('button', { name: 'Werkstück G55' })).toHaveAttribute(
      'aria-pressed',
      'true',
    );

    fireEvent.click(screen.getByRole('button', { name: de.dro.modes.machine }));
    expect(value('X')).toHaveTextContent('10.000');
    expect(value('Z').parentElement).toHaveTextContent('Restweg -1.500');
  });

  it('SAFETY: sagen, wenn sich nichts Wirkliches bewegt', () => {
    // Er wollte gefahrlos probieren und bewegte die echte Maschine (B-263).
    const { rerender } = render(<Positions status={baseStatus} />);
    const title = () => screen.getByRole('heading').textContent;
    expect(title()).toBe('Istwerte im Simulator');
    for (const status of [cardStatus, null]) {
      rerender(<Positions status={status} />);
      expect(title()).toBe('Istwerte');
    }
  });

  it('sagen, dass eine Verschiebung im Werkstück eingerechnet ist, nicht in der Maschine', () => {
    const position = { ...baseStatus.position, shifted: true };
    const { rerender } = render(<Positions status={{ ...baseStatus, position }} />);
    expect(screen.getByText('verschoben (G52, G92)')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: de.dro.modes.machine }));
    expect(screen.queryByText(de.dro.shifted)).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Werkstück G54' }));
    rerender(<Positions status={baseStatus} />);
    expect(screen.queryByText(de.dro.shifted)).not.toBeInTheDocument();
  });

  it('SAFETY: sagen, wenn Z nicht mehr zur Länge des Werkzeugs passt', () => {
    // Z zeigte 5, und die Spitze stand 4 mm im Teil (B-377). Das geht vor einer Verschiebung.
    const z_doubt = { tool: 2, zeroed_length_mm: 50, length_mm: 41 };
    const withDoubt = (shifted: boolean) => ({
      ...baseStatus,
      position: { ...baseStatus.position, shifted, z_doubt },
    });
    const { rerender } = render(<Positions status={withDoubt(false)} />);
    for (const shifted of [false, true]) {
      rerender(<Positions status={withDoubt(shifted)} />);
      expect(screen.getByText('Z passt nicht zu T2')).toBeInTheDocument();
      // Dass es der Simulator ist, steht trotzdem noch da (B-263).
      expect(screen.getByRole('heading')).toHaveTextContent(/^Simulator$/);
    }
    // In Maschinenkoordinaten zählt weder ein Nullpunkt noch eine Länge.
    fireEvent.click(screen.getByRole('button', { name: de.dro.modes.machine }));
    expect(screen.queryByText('Z passt nicht zu T2')).not.toBeInTheDocument();
  });

  it('SAFETY: zeigen eine Strecke nie wie eine Stelle am Werkstück', () => {
    // Wer sie dafür hält, fährt um den Abstand daneben.
    const measured = { x: 50.5, y: 0, z: -1 };
    const measuring = (x: number) => ({
      ...baseStatus,
      position: { ...baseStatus.position, measured, measured_from: { x, y: 20, z: -4 } },
    });
    const status = measuring(-40.5);
    const { rerender } = render(<Positions status={baseStatus} />);
    expect(screen.queryByRole('button', { name: 'Strecke' })).not.toBeInTheDocument();
    rerender(<Positions status={status} />);
    const value = () => screen.getByRole('status', { name: 'Istwert X' });
    expect(value()).toHaveTextContent('1.000');
    fireEvent.click(screen.getByRole('button', { name: 'Strecke' }));
    expect(value()).toHaveTextContent('50.500');
    expect(screen.getByText('Strecke in mm')).toBeInTheDocument();

    // Ohne Referenz ist die gemerkte Stelle nirgends. Dann steht dort wieder das Werkstück, und dabei
    // bleibt es, auch wenn danach das andere Gerät misst, von woanders aus oder von derselben Stelle,
    // etwa beide Male gleich nach der Referenzfahrt (B-315).
    for (const later of [baseStatus, measuring(10), status]) {
      rerender(<Positions status={later} />);
      expect(value()).toHaveTextContent('1.000');
      expect(screen.queryByText('Strecke in mm')).not.toBeInTheDocument();
      expect(screen.getByRole('button', { name: 'Werkstück G54' })).toHaveAttribute(
        'aria-pressed',
        'true',
      );
    }
    fireEvent.click(screen.getByRole('button', { name: 'Strecke' }));
    expect(value()).toHaveTextContent('50.500');
  });

  it('SAFETY: zeigen die Strecke erst, wenn der Service sie von dort aus misst', () => {
    // Die Antwort kommt oft vor dem Status, und dort steht noch die Strecke von vorhin.
    const measured = { x: 7, y: 0, z: 0 };
    const measuring = (x: number) => ({
      ...baseStatus,
      position: { ...baseStatus.position, measured, measured_from: { x, y: 20, z: -4 } },
    });
    const { rerender } = render(<Positions status={measuring(3)} />);
    const value = () => screen.getByRole('status', { name: 'Istwert X' }).textContent;
    fireEvent.click(screen.getByRole('button', { name: 'messen' }));
    expect(value()).toBe('1.000');
    rerender(<Positions status={measuring(-40.5)} />);
    expect(value()).toBe('7.000');
    // Ohne Verbindung ist nichts zu lesen, und danach gilt sie weiter.
    rerender(<Positions status={null} />);
    expect(value()).toBe(de.common.unknown);
    rerender(<Positions status={measuring(-40.5)} />);
    expect(value()).toBe('7.000');
  });

  it('SAFETY: zeigen nichts, wo nichts zu lesen ist, auch keine Referenz', () => {
    render(<Positions status={null} />);
    for (const value of screen.getAllByRole('status')) {
      expect(value).toHaveTextContent(de.common.unknown);
    }
    expect(document.querySelector('.position__homed')).toBeNull();
  });
});

describe('Werkzeug, Vorschub, Spindel', () => {
  const panel = (props: Partial<Parameters<typeof TechnologyPanel>[0]> = {}) => (
    <TechnologyPanel
      canOverride
      onOverride={vi.fn(() => new Promise<CommandResponse>(() => undefined))}
      status={baseStatus}
      tools={toolTable.tools}
      {...props}
    />
  );
  const fact = (name: string) => screen.getByRole('status', { name }).closest('p')!;

  it('nennen Nummer, Art, Durchmesser und Länge, ohne Punkt nach den Tausendern', () => {
    // Daneben stehen Istwerte mit Dezimalpunkt. „1.800“ läse sich dort wie 1,8.
    const offset = { length_offset_active: true, length_offset_mm: 20 };
    const tool = { ...baseStatus.tool, ...offset, number: 2 };
    const spindle = { ...baseStatus.spindle, rpm_actual: 11980 };
    render(panel({ status: { ...baseStatus, tool, spindle, feed_rate_set: 1800 } }));
    expect(fact('Werkzeug')).toHaveTextContent('2 Bohrer 4 mmLänge 20.000');
    expect(fact('Vorschub')).toHaveTextContent('1800 mm/min');
    expect(fact('Spindel')).toHaveTextContent('11980 von 12000 U/min');
  });

  it.each([
    ['Vorschub', 'feed'],
    ['Spindel', 'spindle'],
    ['Eilgang', 'rapid'],
  ])('SAFETY: der Regler „%s“ verstellt %s', (name, target) => {
    const onOverride = vi.fn(() => new Promise<CommandResponse>(() => undefined));
    render(panel({ onOverride }));
    fireEvent.change(screen.getByRole('slider', { name: `Override ${name}` }), {
      target: { value: '70' },
    });
    expect(onOverride).toHaveBeenCalledExactlyOnceWith(target, 70);
  });

  it('SAFETY: sagen, wenn keine Längenkorrektur gilt oder kein Werkzeug steckt', () => {
    render(panel());
    expect(fact(de.technology.tool)).toHaveTextContent(de.technology.noLength);
    cleanup();
    const tool = { ...baseStatus.tool, number: 0 };
    render(panel({ status: { ...baseStatus, tool } }));
    expect(fact(de.technology.tool)).toHaveTextContent(de.technology.noTool);
    expect(document.querySelector('mark')).toBeNull();
  });

  it('SAFETY: sagen, mit welcher Länge Z genullt ist, wenn es nicht diese ist', () => {
    const see = (number: number) => {
      const tool = { ...baseStatus.tool, length_offset_active: true, length_offset_mm: 41, number };
      const z_doubt = { tool: 2, zeroed_length_mm: 50, length_mm: 41 };
      const position = { ...baseStatus.position, z_doubt };
      render(panel({ status: { ...baseStatus, position, tool } }));
      const { textContent } = fact(de.technology.tool);
      cleanup();
      return textContent;
    };
    expect(see(2)).toMatch(/Länge 41\.000 beim Nullen 50\.000$/);
    // Genullt ist mit T2. Neben T1 wäre das eine falsche Aussage.
    expect(see(1)).toMatch(/Länge 41\.000$/);
  });

  it('SAFETY: sagen nach einem abgebrochenen Wechsel, was vielleicht schon steckt', () => {
    // „0 kein Werkzeug“ stand da, und T5 steckte in der Spindel.
    const see = (number: number, ...doubtful_numbers: number[]) => {
      const tool = { ...baseStatus.tool, number, doubtful_numbers };
      render(panel({ status: { ...baseStatus, tool } }));
      const { textContent } = fact(de.technology.tool);
      cleanup();
      return textContent;
    };
    expect(see(0, 5)).toMatch(/^0 vielleicht T5 /);
    expect(see(1, 0)).toMatch(/^1 vielleicht leer /);
    expect(see(5, 3, 1)).toMatch(/^5 vielleicht T3 oder T1 /);
  });

  it('SAFETY: sagen nach einem Neustart, was zuletzt steckte, und nicht, dass es noch so ist', () => {
    // LinuxCNC beginnt immer mit einer leeren Spindel, gleich was steckt.
    const see = (last_number: number | null) => {
      const tool = { ...baseStatus.tool, number: 0, confirmed: false, last_number };
      render(panel({ status: { ...baseStatus, tool } }));
      const { textContent } = fact(de.technology.tool);
      cleanup();
      return textContent;
    };
    expect(see(3)).toMatch(/^0 +zuletzt T3\? kein Werkzeug/);
    for (const nothing of [null, 0]) expect(see(nothing)).not.toContain('zuletzt');
  });

  it('SAFETY: sagen nicht „0“, wo niemand gemessen hat', () => {
    const spindle = { ...baseStatus.spindle, rpm_actual: null };
    render(panel({ status: { ...baseStatus, spindle } }));
    expect(fact(de.technology.spindle)).toHaveTextContent(`${de.common.unknown} von 12000 U/min`);
  });

  it('SAFETY: sagen, wenn die gemessene Drehzahl alt ist', () => {
    render(panel());
    expect(screen.queryByText(de.technology.stale)).not.toBeInTheDocument();
    cleanup();
    render(panel({ status: { ...baseStatus, spindle: { ...baseStatus.spindle, stale: true } } }));
    // Am Anfang der Zeile: Was hinten steht, schneidet ein kleiner Bildschirm ab.
    expect(fact(de.technology.spindle)).toHaveTextContent(/^veraltet 0 von 12000/);
  });

  it('schicken je Regler ein Kommando auf einmal und danach den letzten Wert', async () => {
    const sent: [string, number][] = [];
    const answers: ((response: CommandResponse) => void)[] = [];
    render(
      panel({
        onOverride: (target, value) => {
          sent.push([target, value]);
          return new Promise((resolve) => answers.push(resolve));
        },
      }),
    );
    const drag = (name: string, value: number) =>
      fireEvent.change(screen.getByRole('slider', { name: `Override ${name}` }), {
        target: { value: String(value) },
      });
    const answer = () => act(async () => answers.shift()?.(acceptedResponse('test')));

    for (const value of [90, 80, 70, 60]) drag(de.technology.feed, value);
    drag(de.technology.rapid, 50);
    expect(sent).toEqual([
      ['feed', 90],
      ['rapid', 50],
    ]);

    await answer();
    expect(sent.slice(2)).toEqual([['feed', 60]]);
    await answer();
    await answer();
    expect(sent).toHaveLength(3);

    drag(de.technology.feed, 55);
    expect(sent.slice(3)).toEqual([['feed', 55]]);
  });

  it('gehen beim Eilgang nur bis 100 %, sonst bis 200 %', () => {
    render(panel());
    const most = (name: string) =>
      screen.getByRole('slider', { name: `Override ${name}` }).getAttribute('max');
    expect(most(de.technology.rapid)).toBe('100');
    expect(most(de.technology.feed)).toBe('200');
    expect(most(de.technology.spindle)).toBe('200');
  });

  it('SAFETY: halten die Spindel nicht an', () => {
    // Bei 0 stünde sie mitten im Schnitt, und der Vorschub liefe weiter.
    render(panel());
    const least = (name: string) =>
      screen.getByRole('slider', { name: `Override ${name}` }).getAttribute('min');
    expect(least(de.technology.spindle)).toBe('50');
    expect(least(de.technology.feed)).toBe('0');
    expect(least(de.technology.rapid)).toBe('0');
  });

  it('SAFETY: lassen sich nicht bedienen, solange niemand weiß, wo die Regler stehen', () => {
    // Sie standen auf 0. Ein Tastendruck stellte den Vorschub von 100 auf 1 %.
    render(panel({ status: null }));
    for (const slider of screen.getAllByRole('slider')) {
      expect(slider).toBeDisabled();
      expect(slider).toHaveAttribute('data-unknown');
    }
    cleanup();
    render(panel({ canOverride: false }));
    for (const slider of screen.getAllByRole('slider')) expect(slider).toBeDisabled();
  });

  it('zeigen Beobachtern die Werte ohne Regler', () => {
    render(panel({ readOnly: true }));
    expect(screen.queryByRole('slider')).not.toBeInTheDocument();
    expect(screen.getAllByText('100 %')).toHaveLength(3);
  });
});

describe('Programm in der Kopfzeile', () => {
  it.each([
    ['none', 'Kein Programm'],
    ['loaded', 'Geladen'],
    ['active', 'Aktiv'],
    ['finished', 'Fertig'],
    ['aborted', 'Abgebrochen'],
    ['failed', 'Gestört'],
  ] as const)('SAFETY: heißt bei %s „%s“', (state, word) => {
    // Hieße ein abgebrochenes „Fertig“, nähme jemand das Teil heraus.
    const { program } = withProgram({ state });
    render(<ProgramBar program={program} />);
    expect(screen.getByText(word)).toBeInTheDocument();
  });

  it('nennt Stand, Satz, Restzeit und Fortschritt', () => {
    const { program } = withProgram({
      state: 'active',
      line: 4,
      progress: 0.427,
      remaining_seconds: 95,
      single_block: true,
    });
    render(<ProgramBar program={program} />);
    for (const text of [
      'part.ngc',
      'Aktiv',
      '4 / 10',
      'etwa 95 s',
      '43 %',
      de.execute.singleBlock,
    ]) {
      expect(screen.getByText(text)).toBeInTheDocument();
    }
    expect(screen.getByRole('progressbar')).toHaveAttribute('value', '0.427');
    cleanup();
    render(<ProgramBar program={{ ...program, remaining_paused: true }} />);
    expect(screen.getByText(de.execute.remainingPaused)).toBeInTheDocument();
  });

  it('sagt nicht „0 s“ oder „0 %“, wenn Restzeit und Fortschritt unbekannt sind', () => {
    const { program } = withProgram({ state: 'active', line: 4 });
    render(<ProgramBar program={{ ...program, progress: null, remaining_seconds: null }} />);
    const facts = screen.getAllByRole('definition').map((fact) => fact.textContent);
    expect(facts).toEqual(['Aktiv', '4 / 10', de.common.unknown, de.common.unknown]);
  });

  it('unterscheidet „kein Programm“ von „nicht zu lesen“', () => {
    render(<ProgramBar program={baseStatus.program} />);
    expect(screen.getByText(de.execute.noProgram)).toBeInTheDocument();
    cleanup();
    render(<ProgramBar program={null} />);
    expect(screen.queryByText(de.execute.noProgram)).not.toBeInTheDocument();
    expect(screen.getByText(de.common.unknown)).toBeInTheDocument();
  });
});

describe('Aktive G-Funktionen', () => {
  it('heben Zoll und relative Maße hervor', () => {
    render(<ModesPanel gcodes={['G1', 'G20', 'G91', 'G54']} />);
    expect(screen.getByText('G20')).toHaveAttribute('title', de.program.inches);
    expect(screen.getByText('G91')).toHaveAttribute('title', de.program.relative);
    expect(document.querySelectorAll('mark')).toHaveLength(2);
    cleanup();
    render(<ModesPanel gcodes={undefined} />);
    expect(screen.getByText(de.common.unknown)).toBeInTheDocument();
  });
});

describe('Tastenreihen', () => {
  const service = new ServiceStub();
  beforeEach(() => service.install());
  afterEach(() => service.restore());
  const views = ['setup', 'execute', 'tools', 'program', 'diagnostics'] as const;
  const region = (name: string) => screen.queryByRole('region', { name });
  const names = {
    setup: de.setup.title,
    execute: de.execute.title,
    tools: de.navigation.tools,
    program: de.program.title,
    diagnostics: de.diagnostics.title,
  };

  it('F1 bis F5 öffnen die Ansichten, F6 fragt erst', () => {
    service.open();
    views.forEach((view, index) => {
      // Sonst lädt F5 die Seite neu.
      expect(fireEvent.keyDown(document.body, { key: `F${index + 1}` })).toBe(false);
      expect(screen.getByRole('button', { name: de.navigation[view] })).toHaveAttribute(
        'aria-current',
        'page',
      );
      expect(region(names[view])).toBeInTheDocument();
    });
    fireEvent.keyDown(document.body, { key: 'F6' });
    expect(screen.getByRole('dialog', { name: de.configuration.accessTitle })).toBeInTheDocument();
    expect(region(names.diagnostics) ?? document.querySelector('.diagnostics-view')).not.toBeNull();
  });

  it('heben auf, was jemand in ein Profil geschrieben hat', async () => {
    const list = {
      v: 1,
      profiles: [
        {
          name: 'sim',
          draft: false,
          active: true,
          changed_by_hand: false,
          file_missing: false,
          version: null,
        },
      ],
    };
    const answer = (url: string) =>
      Promise.resolve(new Response(url.endsWith('/profiles') ? JSON.stringify(list) : ''));
    vi.stubGlobal('fetch', vi.fn(answer));
    service.open();
    fireEvent.keyDown(document.body, { key: 'F6' });
    await pass(1000);
    fireEvent.click(screen.getByRole('button', { name: de.configuration.accessConfirm }));
    await pass(1000);
    fireEvent.click(screen.getByRole('button', { name: de.configuration.newDraft }));
    await pass(1);
    fireEvent.click(screen.getByRole('button', { name: de.configuration.expert }));
    await pass(1);
    // Ohne neue Werte wäre die Seite jetzt gesperrt, und die Tasten täten nichts.
    service.receive(statusDelta(1));
    const name = () => screen.getByLabelText(de.configuration.profileName);
    fireEvent.change(name(), { target: { value: 'meine-fraese' } });

    // SAFETY: Mit der Taste verlässt niemand das Feld. Eine fertig getippte Zahl ging so verloren,
    // und die alte blieb stehen (B-430).
    const left = vi.fn();
    name().addEventListener('blur', left);
    act(() => name().focus());
    fireEvent.keyDown(document.body, { key: 'F1' });
    expect(left).toHaveBeenCalledOnce();
    expect(region(names.setup)).toBeInTheDocument();
    fireEvent.keyDown(document.body, { key: 'F6' });
    await pass(1000);
    expect(name()).toHaveValue('meine-fraese');
  });

  it('SAFETY: zeigen in der offenen Liste das Profil, das eine Störung nennt', async () => {
    // Dort stand nur das alte, und wer es für seine berichtigte Datei hielt, aktivierte es (B-275).
    const profiles = [
      {
        name: 'sim',
        draft: false,
        active: true,
        changed_by_hand: false,
        file_missing: false,
        version: null,
      },
    ];
    const answer = async (url: string) =>
      new Response(url.endsWith('/profiles') ? JSON.stringify({ v: 1, profiles }) : '');
    vi.stubGlobal('fetch', vi.fn(answer));
    service.open();
    fireEvent.keyDown(document.body, { key: 'F6' });
    fireEvent.click(screen.getByRole('button', { name: de.configuration.accessConfirm }));
    await pass(1000);
    expect(screen.getByText('sim')).toBeInTheDocument();
    profiles.push({
      name: 'sim-2',
      draft: true,
      active: false,
      changed_by_hand: false,
      file_missing: false,
      version: null,
    });
    const cause = 'Der Inhalt der Datei liegt als Entwurf „sim-2“ bereit.';
    const linuxcnc_failure = { cause, during: 'start' as const, output: [] };
    const link = { ...baseStatus.link, linuxcnc: 'failed' as const, linuxcnc_failure };
    service.receive(statusDelta(1, { activity: 'failed', link }));
    await pass(1000);
    expect(screen.getByText('sim-2')).toBeInTheDocument();
  });

  it('SAFETY: sagen in der Kopfzeile, wenn ein Programm erst danach abgelehnt wird', async () => {
    // Wer gleich nach dem Hochladen wechselt, lud sonst das alte und hielt es für das neue.
    let refuse: () => void = () => undefined;
    const taken = { v: 1, status: 'rejected', reason: 'text_outdated', message: 'Gibt es schon.' };
    const answer = async (_url: string, init?: RequestInit) => {
      if (init?.method !== 'PUT') return Response.json({ v: 1, programs: [] });
      await new Promise<void>((done) => (refuse = done));
      return Response.json(taken, { status: 428, headers: { etag: '"a"' } });
    };
    vi.stubGlobal('fetch', vi.fn(answer));
    service.open();
    fireEvent.keyDown(document.body, { key: 'F4' });
    await pass(100);
    const files = { item: () => ({ name: '1001.nc', text: async () => 'G0 X1' }) };
    fireEvent.change(document.querySelector('input[type="file"]')!, { target: { files } });
    await pass(100);
    fireEvent.keyDown(document.body, { key: 'F2' });
    refuse();
    await pass(100);
    const { notStored, takenThere } = de.program;
    const text = interpolate(notStored, { message: takenThere, name: '1001.nc' });
    expect(screen.getByRole('button', { name: /Nicht gespeichert/ })).toHaveTextContent(text);
  });

  it('SAFETY: „Strecke messen“ zeigt danach die Strecke, und die Istwerte beginnen am Werkstück', async () => {
    service.open();
    const shown = () =>
      within(screen.getByRole('group', { name: de.dro.system }))
        .getAllByRole('button')
        .filter((key) => key.getAttribute('aria-pressed') === 'true')
        .map(({ textContent }) => textContent);
    expect(shown()).toEqual(['Werkstück G54']);
    fireEvent.click(screen.getByRole('button', { name: 'Strecke messen' }));
    const { id } = service.commands().at(-1)!;
    const measured_from = { x: 10, y: 20, z: -5 };
    service.receive({ ...acceptedResponse(id), data: measured_from });
    await pass(1);
    const measured = { x: 0, y: 0, z: 0 };
    const position = { ...baseStatus.position, measured, measured_from };
    service.receive(statusDelta(1, { position }));
    expect(shown()).toEqual(['Strecke']);

    // Wer jetzt nullt, will sehen, wo die Achse am Werkstück steht. Sonst stünde dort weiter 7.500.
    fireEvent.click(screen.getByRole('button', { name: 'X auf 0 setzen' }));
    await pass(1000);
    fireEvent.click(screen.getByRole('button', { name: de.setup.zeroConfirm }));
    expect(shown()).toEqual(['Werkstück G54']);
  });

  describe('SAFETY: sagen oben, wenn ein Profil nicht aktiv geworden ist', () => {
    // Bis B-246 erfuhr es hinter einer anderen Ansicht niemand, und es galt still das alte weiter.
    const inTheLine = () => document.querySelector('.message-line__text');
    const press = (name: string) => fireEvent.click(screen.getByRole('button', { name }));
    const activate = () => press(interpolate(de.configuration.apply, { name: 'draft-sim' }));

    /** Öffnet den Expertenmodus. `answers` nennt, was der Service zu jedem Weg sagt. */
    const openEditor = async (answers: Record<string, object | null>) => {
      const documents: Record<string, object | null> = {
        '/profiles': {
          profiles: [
            {
              name: 'sim',
              draft: false,
              active: true,
              changed_by_hand: false,
              file_missing: false,
              version: null,
            },
          ],
        },
        '/draft-sim': {
          profile: {
            name: 'draft-sim',
            draft: true,
            active: false,
            changed_by_hand: false,
            file_missing: false,
            version: null,
          },
        },
        '/validate': { name: 'draft-sim', valid: true, errors: [], warnings: [], machine: null },
        ...answers,
      };
      vi.stubGlobal(
        'fetch',
        vi.fn(async (url: string, init?: RequestInit) => {
          const [end, answer] =
            Object.entries(documents).find(([path]) => url.endsWith(path)) ?? [];
          if (answer === null && (end !== '/draft-sim' || init?.method === 'PUT')) {
            throw new Error('Platte voll.');
          }
          return new Response(answer ? JSON.stringify({ v: 1, ...answer }) : '# sim');
        }),
      );
      let received = 0;
      const answered = async (status = {}) => {
        await pass(1000); // Die Seite wechselt,
        await pass(1000); // und was sie dabei selbst fragt, ist beantwortet.
        service.receive(statusDelta((received += 1), status));
      };
      service.open();
      fireEvent.keyDown(document.body, { key: 'F6' });
      await answered();
      press(de.configuration.accessConfirm);
      await answered();
      press(de.configuration.newDraft);
      await answered();
      press(de.configuration.expert);
      await answered();
      return { answered, documents };
    };

    it('auch wenn danach etwas anderes nicht geht, bis der Service einen Auftrag annimmt', async () => {
      const saved = {
        profile: {
          name: 'draft-sim',
          draft: true,
          active: false,
          changed_by_hand: false,
          file_missing: false,
          version: null,
        },
      };
      const { answered, documents } = await openEditor({
        '/draft-sim': null,
        '/activate': {
          name: 'draft-sim',
          status: 'rejected',
          reason: 'wrong_mode',
          message: 'Erst ausschalten.',
        },
      });
      press(de.configuration.saveDraft);
      await answered();
      expect(inTheLine()).toHaveTextContent(de.localErrors.connectionLost);
      documents['/draft-sim'] = saved;
      press(de.configuration.validate);
      await answered();
      expect(inTheLine()).not.toHaveTextContent(de.localErrors.connectionLost);
      activate();
      fireEvent.keyDown(document.body, { key: 'F1' });
      await answered();
      expect(region(names.setup)).toBeInTheDocument();
      const failure = /Profil „draft-sim“ ist nicht aktiviert\. Erst ausschalten\./;
      expect(inTheLine()).toHaveTextContent(failure);

      // Speichern geht danach nicht und dann doch. Aktiviert ist deshalb noch nichts (B-267).
      fireEvent.keyDown(document.body, { key: 'F6' });
      await answered();
      documents['/draft-sim'] = null;
      press(de.configuration.expert);
      await answered();
      press(de.configuration.saveDraft);
      await answered();
      expect(inTheLine()).toHaveTextContent(de.localErrors.connectionLost);
      documents['/draft-sim'] = saved;
      press(de.configuration.validate);
      await answered();
      press(de.configuration.checkAgain);
      await answered();
      expect(inTheLine()).toHaveTextContent(failure);

      documents['/activate'] = { name: 'draft-sim', status: 'accepted' };
      activate();
      await answered();
      expect(inTheLine()).not.toHaveTextContent(failure);
    });

    it('oder wenn es offen ist, weil keine Antwort kam, bis der Status es zeigt', async () => {
      const { answered } = await openEditor({ '/activate': null });
      press(de.configuration.validate);
      await answered();
      activate();
      await answered();
      expect(inTheLine()).toHaveTextContent(/Ob Profil „draft-sim“ jetzt gilt, ist offen\./);
      await answered({
        profile_activation: { name: 'draft-sim', state: 'starting', message: null },
      });
      expect(inTheLine()).not.toHaveTextContent('ist offen');
    });
  });

  it.each([{ ctrlKey: true }, { altKey: true }, { metaKey: true }, { shiftKey: true }])(
    'wechseln mit %o nichts, und der Browser bekommt sie auch nicht',
    (modifier) => {
      service.open();
      expect(fireEvent.keyDown(document.body, { key: 'F5', ...modifier })).toBe(false);
      expect(region(names.setup)).toBeInTheDocument();
    },
  );

  it('SAFETY: F7 daneben bekommt der Browser nicht, auch nicht aus einem Textfeld', () => {
    // Er fragt sonst nach der „Tastaturnavigation“, und bis dahin wirkt kein „Stopp“.
    service.open();
    expect(fireEvent.keyDown(document.body, { key: 'F7' })).toBe(false);
    openView('program');
    const line = screen.getByRole('textbox', { name: de.program.mdiLabel });
    expect(fireEvent.keyDown(line, { key: 'F7' })).toBe(false);
    expect(fireEvent.keyDown(line, { key: 'f', ctrlKey: true })).toBe(false);
    expect(fireEvent.keyDown(line, { key: 'v', ctrlKey: true })).toBe(true);
  });

  it('SAFETY: wechseln hinter einem Dialog und ohne Verbindung nichts', () => {
    service.open();
    fireEvent.click(screen.getByRole('button', { name: `X auf 0 setzen` }));
    expect(fireEvent.keyDown(document.body, { key: 'F2' })).toBe(false);
    expect(document.querySelector('.setup-view')).toBeInTheDocument();
  });

  it('SAFETY: legen oben, was anhält, und unten, was etwas in Gang setzt', () => {
    service.open(withProgram());
    const row = (name: string | RegExp) =>
      Number(screen.getByRole('button', { name }).style.gridRow.split(' ')[0]);
    expect(row(de.setup.disable)).toBe(1);
    expect(row(de.setup.enable)).toBe(8);
    fireEvent.click(screen.getByRole('button', { name: de.navigation.execute }));
    expect(row(de.execute.pause)).toBe(1);
    expect(row(new RegExp(`^${de.execute.resume}`))).toBe(7);
    expect(row(de.execute.start)).toBe(8);
    // In den anderen Ansichten liegt direkt unter „Stopp“ nichts.
    for (const view of ['tools', 'program', 'diagnostics'] as const) {
      fireEvent.click(screen.getByRole('button', { name: de.navigation[view] }));
      const keys = within(screen.getByRole('toolbar', { name: de.softkeys })).getAllByRole(
        'button',
      );
      expect(keys.every((key) => Number(key.style.gridRow.split(' ')[0]) > 1)).toBe(true);
    }
  });
});
