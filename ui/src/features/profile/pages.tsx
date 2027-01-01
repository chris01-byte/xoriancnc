import { useState, type ReactNode } from 'react';

import { mesaBoards, type MesaBoard } from '../../api/profile-api';
import { axes, type Axis, type Position } from '../../api/protocol';
import { Choice } from '../../components/choice';
import { TouchButton } from '../../components/touch-button';
import { de } from '../../i18n/de';
import { formatMillimetres } from '../../i18n/format';
import {
  AxisTable,
  Labelled,
  NumberInput,
  Selection,
  TerminalInput,
  TextInput,
  type AxisRow,
} from './fields';
import type { FormPageId } from './form-pages';
import { labelOf } from './labels';
import { StepsDialog } from './steps-dialog';
import type { ProfileForm } from './use-profile-form';
import { boardOf, hasCard, namedOutputs, terminalAt, valueAt } from './values';

interface PageProps {
  form: ProfileForm;
  /** Hier stehen die Achsen gerade, `null`, wenn es niemand weiß oder keine Referenz da ist. */
  here: Position | null;
}

const field = de.profile.fields;
const unit = de.profile.units;
type FieldName = keyof typeof field;
const nsPerMicrosecond = 1000;

const axisPath = (axis: Axis, name: string) => `axes.${axis}.${name}`;
const axisLabel = (axis: Axis, name: FieldName) => `${de.axis[axis]}, ${field[name]}`;

/** Eine Zeile der Achstabelle mit einer Zahl in jeder Zelle. */
function numbers(
  name: string,
  options: { isOptional?: boolean; isWhole?: boolean; perUnit?: number; unit?: string } = {},
): AxisRow {
  const general = `axes.*.${name}` as FieldName;
  const { unit: shownUnit, ...rest } = options;
  return {
    label: field[general],
    unit: shownUnit,
    cell: (axis) => (
      <NumberInput label={axisLabel(axis, general)} path={axisPath(axis, name)} {...rest} />
    ),
  };
}

function MachinePage({ form }: PageProps) {
  const isCard = hasCard(form.values);
  return (
    <>
      <Labelled label={field['machine.name']}>
        <TextInput label={field['machine.name']} path="machine.name" />
      </Labelled>
      <Labelled label={field['controller.type']}>
        <Selection
          // Was nur zu einer Karte gehört, hat im Simulator nichts verloren.
          along={(type) =>
            type === 'sim'
              ? [
                  ...['controller.board', 'controller.ip', 'safety'],
                  ...axes.flatMap((axis) => [`axes.${axis}.drive`, `axes.${axis}.switches`]),
                ].map((path) => ({ path, value: null }))
              : axes.map((axis) => ({ path: `axes.${axis}.drive.type`, value: 'step_dir' }))
          }
          label={field['controller.type']}
          options={[
            ['mesa', de.profile.controllers.mesa],
            ['sim', de.profile.controllers.sim],
          ]}
          path="controller.type"
        />
      </Labelled>
      {isCard ? (
        <>
          <Labelled label={field['controller.board']}>
            <Selection<MesaBoard>
              label={field['controller.board']}
              options={mesaBoards.map((board) => [board, de.configuration.boards[board]])}
              path="controller.board"
            />
          </Labelled>
          <Labelled label={field['controller.ip']}>
            <TextInput label={field['controller.ip']} path="controller.ip" />
          </Labelled>
          <Labelled label={field['safety.estop_feedback']}>
            <TerminalInput
              kind="input"
              label={field['safety.estop_feedback']}
              path="safety.estop_feedback"
            />
          </Labelled>
        </>
      ) : null}
    </>
  );
}

function AxesPage() {
  const holds = 'axes.*.holds_without_power';
  return (
    <AxisTable
      rows={[
        numbers('travel_min_mm', { unit: unit.mm }),
        numbers('travel_max_mm', { unit: unit.mm }),
        numbers('max_velocity_mm_min', { unit: unit.speed }),
        numbers('max_accel_mm_s2', { unit: unit.acceleration }),
        {
          label: field[holds],
          cell: (axis) => (axis === 'z' ? <HoldsWithoutPower /> : null),
        },
      ]}
    />
  );
}

/** Ja, nein, oder noch nicht gemessen. */
function HoldsWithoutPower() {
  return (
    <Selection<string>
      // „Unbekannt“ steht nicht im Profil. Dort fehlt die Angabe dann.
      clear="unknown"
      isOptional
      label={axisLabel('z', 'axes.*.holds_without_power')}
      options={[
        ['true', de.profile.yes],
        ['false', de.profile.no],
        ['unknown', de.profile.unknown],
      ]}
      path="axes.z.holds_without_power"
    />
  );
}

function DrivesPage({ form }: PageProps) {
  const [calculates, setCalculates] = useState<Axis | null>(null);
  if (!hasCard(form.values)) return <NotNeeded />;
  const time = { perUnit: nsPerMicrosecond, unit: unit.time };
  const steps = numbers('drive.steps_per_mm');
  return (
    <>
      <AxisTable
        rows={[
          numbers('drive.channel', { isWhole: true }),
          {
            ...steps,
            cell: (axis) => (
              <div className="terminal-input">
                {steps.cell(axis)}
                <TouchButton
                  aria-label={`${de.profile.calculate}, ${de.axis[axis]}`}
                  onClick={() => setCalculates(axis)}
                >
                  …
                </TouchButton>
              </div>
            ),
          },
          {
            label: field['axes.*.drive.reverse'],
            cell: (axis) => (
              <Selection<boolean>
                label={axisLabel(axis, 'axes.*.drive.reverse')}
                options={[
                  [false, de.profile.no],
                  [true, de.profile.yes],
                ]}
                path={axisPath(axis, 'drive.reverse')}
              />
            ),
          },
          numbers('drive.pulse_ns', time),
          numbers('drive.pause_ns', time),
          numbers('drive.dir_setup_ns', time),
          numbers('drive.dir_hold_ns', time),
          {
            label: field['axes.*.drive.enable'],
            cell: (axis) => (
              <TerminalInput
                hasInversion
                isOptional
                kind="output"
                label={axisLabel(axis, 'axes.*.drive.enable')}
                path={axisPath(axis, 'drive.enable')}
              />
            ),
          },
          {
            label: field['axes.*.drive.fault'],
            cell: (axis) => (
              <TerminalInput
                isOptional
                kind="input"
                label={axisLabel(axis, 'axes.*.drive.fault')}
                path={axisPath(axis, 'drive.fault')}
              />
            ),
          },
        ]}
      />
      {calculates === null ? null : (
        <StepsDialog
          axis={calculates}
          onClose={() => setCalculates(null)}
          onTake={(value) => {
            const path = axisPath(calculates, 'drive.steps_per_mm');
            form.apply([{ path, value }], [path]);
            setCalculates(null);
          }}
        />
      )}
    </>
  );
}

function SwitchesPage({ form }: PageProps) {
  if (!hasCard(form.values)) return <NotNeeded />;
  const sides = ['min', 'max', 'home'] as const;
  return (
    <AxisTable
      rows={sides.map((side) => ({
        label: field[`axes.*.switches.${side}`],
        cell: (axis) => (
          <TerminalInput
            // Ob es einen braucht, hängt an der Referenzfahrt. Das sagt die Prüfung.
            isOptional={side !== 'home'}
            kind="input"
            label={axisLabel(axis, `axes.*.switches.${side}`)}
            path={axisPath(axis, `switches.${side}`)}
          />
        ),
      }))}
    />
  );
}

function HomingPage({ form }: PageProps) {
  const isManual = (axis: Axis) =>
    valueAt(form.values, axisPath(axis, 'homing.method')) === 'manual';
  /** Was es nur mit Schalter gibt, und die Marke nur ohne. */
  const only = (row: AxisRow, when: (axis: Axis) => boolean): AxisRow => ({
    ...row,
    cell: (axis) => (when(axis) ? row.cell(axis) : <NotHere />),
  });
  const withSwitch = (axis: Axis) => !isManual(axis);
  return (
    <AxisTable
      rows={[
        {
          label: field['axes.*.homing.method'],
          cell: (axis) => (
            <Selection
              along={(method) =>
                (method === 'manual'
                  ? ['sequence', 'direction', 'velocity_mm_min', 'backoff_mm']
                  : ['at_mm']
                ).map((name) => ({ path: axisPath(axis, `homing.${name}`), value: null }))
              }
              label={axisLabel(axis, 'axes.*.homing.method')}
              options={[
                ['switch', de.profile.homing.switch],
                ['manual', de.profile.homing.manual],
              ]}
              path={axisPath(axis, 'homing.method')}
            />
          ),
        },
        only(numbers('homing.sequence', { isWhole: true }), withSwitch),
        only(
          {
            label: field['axes.*.homing.direction'],
            cell: (axis) => (
              <Selection
                label={axisLabel(axis, 'axes.*.homing.direction')}
                options={[
                  ['minus', de.profile.ways.minus],
                  ['plus', de.profile.ways.plus],
                ]}
                path={axisPath(axis, 'homing.direction')}
              />
            ),
          },
          withSwitch,
        ),
        only(numbers('homing.velocity_mm_min', { unit: unit.speed }), withSwitch),
        only(numbers('homing.backoff_mm', { isOptional: true, unit: unit.mm }), withSwitch),
        only(numbers('homing.at_mm', { unit: unit.mm }), isManual),
      ]}
    />
  );
}

function SpindlePage({ form }: PageProps) {
  const isCard = hasCard(form.values);
  const isClock = valueAt(form.values, 'spindle.output') === 'step_dir';
  const time = { perUnit: nsPerMicrosecond };
  return (
    <>
      <Labelled label={field['spindle.rpm_min']} unit={unit.turns}>
        <NumberInput label={field['spindle.rpm_min']} path="spindle.rpm_min" />
      </Labelled>
      <Labelled label={field['spindle.rpm_max']} unit={unit.turns}>
        <NumberInput label={field['spindle.rpm_max']} path="spindle.rpm_max" />
      </Labelled>
      {isCard ? (
        <>
          <Labelled label={field['spindle.spinup_s']} unit={unit.seconds}>
            <NumberInput label={field['spindle.spinup_s']} path="spindle.spinup_s" />
          </Labelled>
          <Labelled label={field['spindle.output']}>
            <Selection
              along={(output) =>
                output === 'step_dir' ? [] : [{ path: 'spindle.step_dir', value: null }]
              }
              label={field['spindle.output']}
              options={[
                ['analog', de.profile.outputs.analog],
                ['step_dir', de.profile.outputs.step_dir],
                ['on_off', de.profile.outputs.on_off],
              ]}
              path="spindle.output"
            />
          </Labelled>
          <SpindleOutput form={form} path="spindle.enable" />
          <SpindleOutput form={form} isOptional path="spindle.reverse" />
          <Labelled label={field['spindle.at_speed']}>
            <TerminalInput
              isOptional
              kind="input"
              label={field['spindle.at_speed']}
              path="spindle.at_speed"
            />
          </Labelled>
          <Labelled label={field['spindle.fault']}>
            <TerminalInput
              isOptional
              kind="input"
              label={field['spindle.fault']}
              path="spindle.fault"
            />
          </Labelled>
          {isClock ? (
            <section aria-label={de.profile.sections.clock} className="profile-section">
              <h3>{de.profile.sections.clock}</h3>
              <Labelled label={field['spindle.step_dir.channel']}>
                <NumberInput
                  isWhole
                  label={labelOf('spindle.step_dir.channel')}
                  path="spindle.step_dir.channel"
                />
              </Labelled>
              <Labelled label={field['spindle.step_dir.steps_per_rev']}>
                <NumberInput
                  label={labelOf('spindle.step_dir.steps_per_rev')}
                  path="spindle.step_dir.steps_per_rev"
                />
              </Labelled>
              {(['pulse_ns', 'pause_ns', 'dir_setup_ns', 'dir_hold_ns'] as const).map((name) => (
                <Labelled key={name} label={field[`spindle.step_dir.${name}`]} unit={unit.time}>
                  <NumberInput
                    label={labelOf(`spindle.step_dir.${name}`)}
                    path={`spindle.step_dir.${name}`}
                    {...time}
                  />
                </Labelled>
              ))}
            </section>
          ) : null}
        </>
      ) : null}
      <p className="hint profile-form__note">{de.profile.modbusNote}</p>
    </>
  );
}

/** Ein Ausgang für die Spindel. An mancher Karte haben zwei davon einen Namen statt einer Nummer. */
function SpindleOutput({
  form,
  isOptional = false,
  path,
}: {
  form: ProfileForm;
  isOptional?: boolean;
  path: 'spindle.enable' | 'spindle.reverse';
}) {
  const board = boardOf(form.values);
  const named = board === null ? [] : (namedOutputs[board] ?? []);
  const number = terminalAt(form.values, path)?.number;
  const names: Readonly<Record<string, string>> = de.profile.named;
  const isNamed = typeof number === 'string';
  return (
    <Labelled label={field[path]}>
      <div className="terminal-input">
        {isNamed ? null : (
          <TerminalInput isOptional={isOptional} kind="output" label={field[path]} path={path} />
        )}
        {named.map((name) => (
          <TouchButton
            aria-pressed={number === name}
            key={name}
            onClick={() =>
              form.apply(
                [{ path, value: number === name ? null : { output: name } }],
                [`${path}.output`],
              )
            }
          >
            {names[name] ?? name}
          </TouchButton>
        ))}
      </div>
    </Labelled>
  );
}

function FeelersPage({ form, here }: PageProps) {
  const isCard = hasCard(form.values);
  return (
    <>
      <OptionalSection
        // Er steckt wie ein Werkzeug in der Spindel. 99 ist üblich.
        begins={{ tool: 99 }}
        form={form}
        path="probe"
        title={de.profile.sections.probe}
      >
        <Row isWhole path="probe.tool" />
        {isCard ? <Input path="probe.input" /> : null}
        <Row path="probe.overtravel_mm" unit={unit.mm} />
        <Row path="probe.fast_feed_mm_min" unit={unit.speed} />
        <Row path="probe.fine_feed_mm_min" unit={unit.speed} />
        <Row path="probe.max_search_distance_mm" unit={unit.mm} />
        <Row path="probe.retract_distance_mm" unit={unit.mm} />
      </OptionalSection>
      <OptionalSection form={form} path="toolsetter" title={de.profile.sections.toolsetter}>
        <Row path="toolsetter.x_mm" unit={unit.mm} />
        <Row path="toolsetter.y_mm" unit={unit.mm} />
        <TakeHere form={form} here={here} names={['x', 'y']} section="toolsetter" />
        {isCard ? <Input path="toolsetter.input" /> : null}
        <Row path="toolsetter.plate_diameter_mm" unit={unit.mm} />
        <Row path="toolsetter.overtravel_mm" unit={unit.mm} />
        <Row path="toolsetter.fast_feed_mm_min" unit={unit.speed} />
        <Row path="toolsetter.fine_feed_mm_min" unit={unit.speed} />
        <Row path="toolsetter.retract_distance_mm" unit={unit.mm} />
      </OptionalSection>
    </>
  );
}

function ExtrasPage({ form, here }: PageProps) {
  return (
    <>
      <OptionalSection
        begins={{ max_tool_mm: 0 }}
        form={form}
        path="parking"
        title={de.profile.sections.parking}
      >
        <Row isOptional path="parking.x_mm" unit={unit.mm} />
        <Row isOptional path="parking.y_mm" unit={unit.mm} />
        <Row path="parking.z_mm" unit={unit.mm} />
        <TakeHere form={form} here={here} names={['x', 'y', 'z']} section="parking" />
        <Row path="parking.max_tool_mm" unit={unit.mm} />
      </OptionalSection>
      {hasCard(form.values) ? (
        <section aria-label={de.profile.sections.coolant} className="profile-section">
          <h3>{de.profile.sections.coolant}</h3>
          {(['coolant.flood', 'coolant.mist'] as const).map((path) => (
            <Labelled key={path} label={field[path]}>
              <TerminalInput isOptional kind="output" label={field[path]} path={path} />
            </Labelled>
          ))}
        </section>
      ) : null}
    </>
  );
}

/** Eine Zahl mit ihrem Namen davor. */
function Row({
  path,
  unit: shownUnit,
  ...rest
}: {
  isOptional?: boolean;
  isWhole?: boolean;
  path: FieldName;
  unit?: string;
}) {
  return (
    <Labelled label={field[path]} unit={shownUnit}>
      <NumberInput label={labelOf(path)} path={path} {...rest} />
    </Labelled>
  );
}

function Input({ path }: { path: FieldName }) {
  return (
    <Labelled label={field[path]}>
      <TerminalInput kind="input" label={labelOf(path)} path={path} />
    </Labelled>
  );
}

interface OptionalSectionProps {
  /** Womit der Abschnitt beginnt, wenn es ihn geben soll. Alles andere fehlt dann noch. */
  begins?: Readonly<Record<string, number>>;
  children: ReactNode;
  form: ProfileForm;
  path: 'probe' | 'toolsetter' | 'parking';
  title: string;
}

/** Ein Abschnitt, den nicht jede Maschine hat. Ohne ihn stehen auch seine Felder nicht da. */
function OptionalSection({ begins = {}, children, form, path, title }: OptionalSectionProps) {
  const isThere = valueAt(form.values, path) !== undefined;
  // Ohne Karte gibt es keinen Eingang, aber das Profil verlangt ihn auch im Simulator.
  const input =
    hasCard(form.values) || path === 'parking'
      ? {}
      : { [`${path}.input`]: { input: path === 'probe' ? 0 : 1, contact: 'normally_closed' } };
  return (
    <section aria-label={title} className="profile-section">
      <Labelled label={title}>
        <div className="profile-choice">
          <Choice
            label={title}
            onChoose={(wanted) => {
              if ((wanted === 'yes') === isThere) return;
              form.apply(
                isThere
                  ? [{ path, value: null }]
                  : [
                      { path, value: {} },
                      ...Object.entries(begins).map(([name, value]) => ({
                        path: `${path}.${name}`,
                        value,
                      })),
                      ...Object.entries(input).map(([at, value]) => ({ path: at, value })),
                    ],
              );
            }}
            options={[
              ['no', de.profile.no],
              ['yes', de.profile.yes],
            ]}
            value={isThere ? 'yes' : 'no'}
          />
        </div>
      </Labelled>
      {isThere ? children : null}
    </section>
  );
}

/**
 * Trägt ein, wo die Achsen gerade stehen.
 *
 * SAFETY: Only with a reference. Without one the numbers mean nothing, and the machine would drive
 * somewhere else later.
 */
function TakeHere({
  form,
  here,
  names,
  section,
}: {
  form: ProfileForm;
  here: Position | null;
  names: readonly Axis[];
  section: 'parking' | 'toolsetter';
}) {
  return (
    <TouchButton
      className="profile-form__here"
      disabled={here === null}
      onClick={() => {
        if (here === null) return;
        const paths = names.map((axis) => `${section}.${axis}_mm`);
        form.apply(
          names.map((axis, index) => ({
            path: paths[index] ?? '',
            value: Math.round(here[axis] * 1000) / 1000,
          })),
          paths,
        );
      }}
    >
      {de.profile.here}
      <small>
        {here === null
          ? de.setup.homeFirst
          : names.map((axis) => `${de.axis[axis]} ${formatMillimetres(here[axis])}`).join('  ')}
      </small>
    </TouchButton>
  );
}

function NotHere() {
  return <span className="axis-table__nothing">{de.profile.notHere}</span>;
}

function NotNeeded() {
  return <p className="hint">{de.profile.onlyWithCard}</p>;
}

const pages: Readonly<Record<FormPageId, (props: PageProps) => ReactNode>> = {
  machine: MachinePage,
  axes: AxesPage,
  drives: DrivesPage,
  switches: SwitchesPage,
  homing: HomingPage,
  spindle: SpindlePage,
  feelers: FeelersPage,
  extras: ExtrasPage,
};

/** Der Inhalt einer Seite. */
export function FormPageContent({ page, ...props }: PageProps & { page: FormPageId }) {
  const Content = pages[page];
  return <Content {...props} />;
}
