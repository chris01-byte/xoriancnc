import { useCallback, useState } from 'react';

import {
  axes,
  isPosition,
  wcsValues,
  type Axis,
  type Feeler,
  type Position,
  type ProbingKind,
  type StatusData,
} from '../api/protocol';
import { Choice } from '../components/choice';
import { ConfirmDialog } from '../components/confirm-dialog';
import { LockedDialog } from '../components/locked-dialog';
import { Pane } from '../components/pane';
import { Softkey, Softkeys } from '../components/softkeys';
import { TouchButton } from '../components/touch-button';
import { ProbingDialog } from '../features/probing/probing-dialog';
import { HomingDialog, type HomingOrder } from '../features/setup/homing-dialog';
import { jogSpeeds, jogSteps, jogVelocity, stepText } from '../features/setup/jog-choices';
import { JogPad } from '../features/setup/jog-pad';
import { LeaveLimitDialog } from '../features/setup/leave-limit-dialog';
import { OriginsDialog } from '../features/setup/origins-dialog';
import { ParkingDialog } from '../features/setup/parking-dialog';
import { SetupPad } from '../features/setup/setup-pad';
import {
  useContinuousJog,
  type CommandSender,
  type JogDirection,
} from '../features/setup/use-continuous-jog';
import type { JogChoice } from '../features/setup/use-jog-choice';
import { useKeyJog } from '../features/setup/use-key-jog';
import { useSetupMode } from '../features/setup/use-setup-mode';
import { ZeroDialog } from '../features/setup/zero-dialog';
import { de, interpolate } from '../i18n/de';
import { formatWhole } from '../i18n/format';
import type { SetupActionAvailability } from '../state/action-availability';
import { isSomebodyInside, missingBeforePower } from '../state/commissioning';
import { axesOnLimit } from '../state/limits';

interface SetupViewProps {
  availability: SetupActionAvailability;
  choice: JogChoice;
  /** Ab dieser Stelle in Maschinenkoordinaten zählt jetzt eine Strecke. Die Istwerte zeigen sie. */
  onMeasure?: (from: Position) => void;
  /** Ein Nullpunkt ist gesetzt. Zu sehen sein soll danach, wo die Achsen am Werkstück stehen. */
  onZero?: () => void;
  sendCommand: CommandSender;
  status: StatusData | null;
}

/** Einschalten, referenzieren, verfahren und Nullpunkte setzen. */
export function SetupView({
  availability,
  choice: { setSpeed, setStep, speed, step },
  onMeasure,
  onZero,
  sendCommand,
  status,
}: SetupViewProps) {
  const [isHoming, setHoming] = useState(false);
  const [isLeavingLimit, setLeavingLimit] = useState(false);
  const [axisToZero, setAxisToZero] = useState<Axis | null>(null);
  const [showsOrigins, setShowsOrigins] = useState(false);
  const [isProbing, setProbing] = useState(false);
  const [isParking, setParking] = useState(false);
  const [asksForSetup, setAsksForSetup] = useState(false);
  const jog = useContinuousJog(sendCommand);
  const setupMode = useSetupMode(status, sendCommand);

  const send = useCallback<(...command: Parameters<CommandSender>) => void>(
    (action, params) => void sendCommand(action, params).catch(() => undefined),
    [sendCommand],
  );
  // SAFETY: With the probe in the spindle the service jogs no faster than that. What the page shows
  // and what the axis does stay the same.
  const jogLimit = status?.probing?.jog_limit_mm_min ?? null;
  const touching = status?.probing?.touching ?? null;
  const velocity = useCallback(
    (axis: Axis) => jogVelocity(status?.axes, axis, speed, jogLimit),
    [jogLimit, speed, status?.axes],
  );
  const makeStep = useCallback(
    (axis: Axis, direction: JogDirection) => {
      const velocity_mm_min = velocity(axis);
      if (step === null || velocity_mm_min === null) return;
      send('jog.increment', { axis, direction, distance_mm: step, velocity_mm_min });
    },
    [send, step, velocity],
  );
  const { start } = jog;
  const pressKey = useCallback(
    (axis: Axis, direction: JogDirection) => {
      const velocity_mm_min = velocity(axis);
      if (step !== null) makeStep(axis, direction);
      else if (velocity_mm_min !== null) start(axis, direction, velocity_mm_min);
    },
    [makeStep, start, step, velocity],
  );
  const canMove = step === null ? availability.jog : availability.step;
  const keyJog = useKeyJog({
    canMove,
    isReady: status !== null,
    onPress: pressKey,
    onRelease: jog.stop,
  });
  const activeWcs = status?.active_wcs;
  const measure = async () => {
    try {
      const { data } = await sendCommand('position.measure_from_here', {});
      if (isPosition(data)) onMeasure?.(data); // Abgelehnt nennt der Service keine Stelle.
    } catch {
      // Eine unterbrochene Verbindung zeigt schon das Zustandsfeld.
    }
  };
  const needsHoming = availability.home && !availability.step && status?.homed !== undefined;
  const isHomed = axes.every((axis) => status?.homed?.[axis] === true);
  const missingProofs = missingBeforePower(status);
  const isInside = isSomebodyInside(status);
  const home = ({ atMark, onSwitch, target, untouched }: HomingOrder) => {
    setHoming(false);
    send('axis.home', {
      axis: target,
      ...(onSwitch.length === 0 ? {} : { on_switch: onSwitch }),
      ...(atMark.length === 0 ? {} : { at_mark: atMark }),
      ...(untouched.length === 0 ? {} : { untouched }),
    });
  };

  return (
    <section aria-label={de.setup.title} className="setup-view">
      {setupMode.isOn ? (
        <Pane aside={<mark>{de.setup.setupHint}</mark>} className="jog" title={de.setup.setupMode}>
          <SetupPad canStep={availability.setupStep} mode={setupMode} status={status} />
        </Pane>
      ) : (
        <Pane
          aside={<JogHint keys={keyJog.isOn} needsHoming={needsHoming} touches={touching} />}
          className="jog"
          title={de.setup.jogging}
        >
          <JogPad
            canMove={() => canMove}
            jog={jog}
            onStep={makeStep}
            step={step}
            velocity={velocity}
          />
          {/* SAFETY: What a key does stays the same for as long as somebody holds it. The click that
            follows the release would otherwise move one step more. */}
          <div className="jog__choices">
            <Choice
              className="choice--square"
              disabled={jog.isAnyActive}
              label={de.setup.step}
              onChoose={setStep}
              options={jogSteps.map((value) => [value, stepText(value)])}
              showsLabel
              value={step}
            />
            <Choice
              disabled={jog.isAnyActive}
              label={de.setup.speed}
              onChoose={setSpeed}
              options={jogSpeeds.map((value) => [value, `${value} %`])}
              showsLabel
              value={speed}
            />
            <SpeedFacts limit={limitText(status)} velocity={velocity} />
          </div>
        </Pane>
      )}

      <Pane className="origin" title={de.setup.origin}>
        <Choice
          disabled={!availability.wcs}
          label={de.setup.selectWcs}
          onChoose={(wcs) => send('wcs.set_active', { wcs })}
          options={wcsValues.map((wcs) => [wcs, wcs.toUpperCase()])}
          value={activeWcs}
        />
        <div className="choice">
          {axes.map((axis) => (
            <TouchButton
              disabled={!availability.wcs}
              key={axis}
              onClick={() => setAxisToZero(axis)}
            >
              {interpolate(de.setup.zeroAxis, { axis: de.axis[axis] })}
            </TouchButton>
          ))}
        </div>
      </Pane>

      <Softkeys>
        <Softkey
          disabled={!availability.disable}
          onStop={() => send('machine.disable', {})}
          shape="power"
          slot={1}
        >
          {de.setup.disable}
        </Softkey>
        <Softkey disabled={!availability.measure} onPress={() => void measure()} slot={2}>
          {de.setup.measure}
        </Softkey>
        <Softkey
          detail={status?.probing?.probe === null ? de.probing.missing : undefined}
          disabled={status?.probing === undefined}
          onPress={() => setProbing(true)}
          slot={3}
        >
          {de.probing.title}
        </Softkey>
        <Softkey
          detail={keyJog.isOn ? de.common.on : de.common.off}
          slot={4}
          {...keyJog.buttonProps}
        >
          {de.setup.keyJog}
        </Softkey>
        <Softkey disabled={status === null} onPress={() => setShowsOrigins(true)} slot={5}>
          {de.origins.title}
        </Softkey>
        <Softkey disabled={!availability.home} onPress={() => setHoming(true)} slot={6}>
          {de.setup.home}
        </Softkey>
        {/* Auf diesem Platz steht, was es nur je nach Stand der Maschine gibt: zuerst vom Endschalter
            weg, dann ohne Referenz der Einrichtbetrieb, mit ihr das Parken. */}
        {axesOnLimit(status?.io).length > 0 && !setupMode.isOn ? (
          <Softkey
            disabled={!availability.leaveLimit || isInside}
            onPress={() => setLeavingLimit(true)}
            slot={7}
          >
            {de.setup.leaveLimit}
          </Softkey>
        ) : setupMode.isOn || !isHomed ? (
          <Softkey
            aria-pressed={setupMode.isOn}
            disabled={!setupMode.isOn && !availability.enterSetup}
            onPress={() => (setupMode.isOn ? setupMode.leave() : setAsksForSetup(true))}
            slot={7}
          >
            {de.setup.setupMode}
          </Softkey>
        ) : status?.parking === null ? null : (
          <Softkey disabled={!availability.park} onPress={() => setParking(true)} slot={7}>
            {de.parking.title}
          </Softkey>
        )}
        <Softkey
          detail={
            isInside
              ? de.setup.someoneInside
              : missingProofs.length === 0
                ? undefined
                : de.setup.needsProofs
          }
          disabled={!availability.enable || missingProofs.length > 0 || isInside}
          onPress={() => send('machine.enable', {})}
          shape="play"
          slot={8}
        >
          {de.setup.enable}
        </Softkey>
      </Softkeys>

      {isHoming ? (
        <HomingDialog
          canHome={availability.home}
          io={status?.io}
          onCancel={() => setHoming(false)}
          onConfirm={home}
          probing={status?.probing}
          setup={status?.axes}
        />
      ) : null}
      {isLeavingLimit ? (
        <LeaveLimitDialog
          canLeave={availability.leaveLimit}
          io={status?.io}
          onClose={() => setLeavingLimit(false)}
          onLeave={(axis, direction) => send('axis.leave_limit', { axis, direction })}
          unproven={status?.commissioning?.unproven_axes}
        />
      ) : null}
      {asksForSetup ? (
        <ConfirmDialog
          confirmLabel={de.setup.setupConfirm}
          onCancel={() => setAsksForSetup(false)}
          onConfirm={() => {
            setAsksForSetup(false);
            setupMode.enter();
          }}
          text={de.setup.setupText}
          title={de.setup.setupMode}
        />
      ) : null}
      {isParking ? (
        <ParkingDialog
          canPark={availability.park}
          isToolKnown={
            status?.tool?.confirmed === true && status.tool.doubtful_numbers.length === 0
          }
          onClose={() => setParking(false)}
          onPark={() => send('machine.park_and_disable', {})}
          place={status?.parking ?? null}
        />
      ) : null}
      {axisToZero === null ? null : (
        <ZeroDialog
          at={status?.position?.machine[axisToZero]}
          axis={axisToZero}
          canZero={availability.wcs}
          onCancel={() => setAxisToZero(null)}
          onConfirm={(zero) => {
            send('wcs.zero_axis', { ...zero });
            setAxisToZero(null);
            onZero?.();
          }}
          origins={status?.origins}
        />
      )}
      {showsOrigins ? (
        <OriginsDialog
          active={activeWcs}
          canTakeBack={availability.wcs}
          onClose={() => setShowsOrigins(false)}
          origins={status?.origins}
          sendCommand={sendCommand}
        />
      ) : null}
      {!isProbing ? null : status?.probing?.probe === null ? (
        <LockedDialog
          onClose={() => setProbing(false)}
          reason={de.probing.why.noProbe}
          title={de.probing.title}
        />
      ) : (
        <ProbingDialog
          kinds={atThePart}
          onClose={() => setProbing(false)}
          onZero={onZero}
          question={de.probing.choose}
          sendCommand={sendCommand}
          status={status}
          title={de.probing.title}
        />
      )}
    </section>
  );
}

/**
 * Warum die Tasten gerade nichts tun oder was sonst noch fährt.
 *
 * SAFETY: In the title bar, where it moves no key when it comes or goes. It used to be a line below,
 * and on a phone „Maschine einschalten“ lay where „Mit Tasten fahren“ had just been.
 */
function JogHint({
  keys,
  needsHoming,
  touches,
}: {
  keys: boolean;
  needsHoming: boolean;
  touches: Feeler | null;
}) {
  // SAFETY: Nobody saw that the probe still pressed against the part. Twelve steps went 12 mm into it.
  if (touches !== null) return <mark>{de.setup.touches[touches]}</mark>;
  if (needsHoming) return <mark>{de.setup.homeFirst}</mark>;
  return keys ? <mark data-tone="action">{de.setup.keyJogHint}</mark> : null;
}

/** Was sich am Teil antasten lässt. Den Taster selbst misst man unter „Werkzeuge“. */
const atThePart = [
  'edge',
  'corner_outside',
  'corner_inside',
  'bore',
  'surface',
] as const satisfies readonly ProbingKind[];

/** Warum es gerade höchstens so schnell geht, `null`, wenn der Taster nichts begrenzt. */
function limitText(status: StatusData | null): string | null {
  const probing = status?.probing;
  if (probing === undefined || probing.jog_limit_mm_min === null) return null;
  const { slowly, untilKnown, untilTapped, withProbe } = de.setup.limited;
  const { probe } = probing;
  let text: string = withProbe;
  if (probing.touching !== null) text = slowly;
  // Nach einem Neustart kann er noch stecken. Antippen zählt erst, wenn das jemand gesagt hat.
  else if (probe?.proven === false)
    text = status?.tool?.number === probe.tool ? untilTapped : untilKnown;
  return interpolate(text, { limit: formatWhole(probing.jog_limit_mm_min) });
}

/** Wie schnell das je Achse ist. Die Grenzen im Profil können verschieden sein. */
function SpeedFacts({
  limit,
  velocity,
}: {
  limit: string | null;
  velocity: (axis: Axis) => number | null;
}) {
  return (
    <div>
      <dl className="jog__speeds">
        {axes.map((axis) => {
          const value = velocity(axis);
          return (
            <div key={axis}>
              <dt>{de.axis[axis]}</dt>
              <dd>{value === null ? de.common.unknown : formatWhole(value)}</dd>
            </div>
          );
        })}
        <div>
          <dd>{de.technology.feedUnit}</dd>
        </div>
      </dl>
      {limit === null ? null : <p>{limit}</p>}
    </div>
  );
}
