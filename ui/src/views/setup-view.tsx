import { useCallback, useState } from 'react';

import { axes, wcsValues, type Axis, type StatusData } from '../api/protocol';
import { Choice } from '../components/choice';
import { ConfirmDialog } from '../components/confirm-dialog';
import { LockedDialog } from '../components/locked-dialog';
import { Pane } from '../components/pane';
import { Softkey, Softkeys } from '../components/softkeys';
import { TouchButton } from '../components/touch-button';
import { HomingDialog } from '../features/setup/homing-dialog';
import type { HomingTarget } from '../features/setup/homing-steps';
import { jogSpeeds, jogSteps, jogVelocity, stepText } from '../features/setup/jog-choices';
import { JogPad } from '../features/setup/jog-pad';
import { LeaveLimitDialog } from '../features/setup/leave-limit-dialog';
import { ProbeChoice } from '../features/setup/probe-choice';
import {
  useContinuousJog,
  type CommandSender,
  type JogDirection,
} from '../features/setup/use-continuous-jog';
import type { JogChoice } from '../features/setup/use-jog-choice';
import { useKeyJog } from '../features/setup/use-key-jog';
import { de, interpolate } from '../i18n/de';
import { formatWhole } from '../i18n/format';
import { isFunctionUnavailable, type SetupActionAvailability } from '../state/action-availability';
import { axesOnLimit } from '../state/limits';
import type { Message } from '../state/machine-store';

interface SetupViewProps {
  availability: SetupActionAvailability;
  choice: JogChoice;
  messages?: readonly Message[];
  sendCommand: CommandSender;
  status: StatusData | null;
}

/** Einschalten, referenzieren, verfahren und Nullpunkte setzen. */
export function SetupView({
  availability,
  choice: { setSpeed, setStep, speed, step },
  messages = [],
  sendCommand,
  status,
}: SetupViewProps) {
  const [isHoming, setHoming] = useState(false);
  const [isLeavingLimit, setLeavingLimit] = useState(false);
  const [axisToZero, setAxisToZero] = useState<Axis | null>(null);
  const [probing, setProbing] = useState<'locked' | 'open' | null>(null);
  const jog = useContinuousJog(sendCommand);

  const send = useCallback<(...command: Parameters<CommandSender>) => void>(
    (action, params) => void sendCommand(action, params).catch(() => undefined),
    [sendCommand],
  );
  const velocity = useCallback(
    (axis: Axis) => jogVelocity(status?.axes, axis, speed),
    [speed, status?.axes],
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
  const needsHoming = availability.home && !availability.step && status?.homed !== undefined;
  const home = (target: HomingTarget, onSwitch: readonly Axis[], atMark: readonly Axis[]) => {
    setHoming(false);
    send('axis.home', {
      axis: target,
      ...(onSwitch.length === 0 ? {} : { on_switch: onSwitch }),
      ...(atMark.length === 0 ? {} : { at_mark: atMark }),
    });
  };

  return (
    <section aria-label={de.setup.title} className="setup-view">
      <Pane
        aside={<JogHint keys={keyJog.isOn} needsHoming={needsHoming} />}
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
          <SpeedFacts velocity={velocity} />
        </div>
      </Pane>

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
        <Softkey
          detail={isFunctionUnavailable(status, 'probe') ? de.locked.short : undefined}
          disabled={status === null}
          onPress={() => setProbing(isFunctionUnavailable(status, 'probe') ? 'locked' : 'open')}
          slot={3}
        >
          {de.setup.probing}
        </Softkey>
        <Softkey
          detail={keyJog.isOn ? de.common.on : de.common.off}
          slot={4}
          {...keyJog.buttonProps}
        >
          {de.setup.keyJog}
        </Softkey>
        <Softkey disabled={!availability.home} onPress={() => setHoming(true)} slot={6}>
          {de.setup.home}
        </Softkey>
        {/* Nur wenn eine Achse dort steht. An ihrem Platz ist sonst nichts, sie verschiebt also keine. */}
        {axesOnLimit(status?.io).length === 0 ? null : (
          <Softkey
            disabled={!availability.leaveLimit}
            onPress={() => setLeavingLimit(true)}
            slot={7}
          >
            {de.setup.leaveLimit}
          </Softkey>
        )}
        <Softkey
          disabled={!availability.enable}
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
          setup={status?.axes}
        />
      ) : null}
      {isLeavingLimit ? (
        <LeaveLimitDialog
          canLeave={availability.leaveLimit}
          io={status?.io}
          onClose={() => setLeavingLimit(false)}
          onLeave={(axis, direction) => send('axis.leave_limit', { axis, direction })}
        />
      ) : null}
      {axisToZero === null ? null : (
        <ConfirmDialog
          // SAFETY: Which zero point is about to change must stand there, to the end.
          canConfirm={activeWcs !== undefined}
          confirmLabel={de.setup.zeroConfirm}
          onCancel={() => setAxisToZero(null)}
          onConfirm={() => {
            send('wcs.zero_axis', { axis: axisToZero, wcs: activeWcs });
            setAxisToZero(null);
          }}
          text={interpolate(de.setup.zeroText, {
            axis: de.axis[axisToZero],
            wcs: activeWcs?.toUpperCase() ?? de.common.unknown,
          })}
          title={de.setup.zeroTitle}
        />
      )}
      {probing === 'locked' ? (
        <LockedDialog
          onClose={() => setProbing(null)}
          reason={de.probe.unavailable}
          title={de.setup.probing}
        />
      ) : probing === 'open' ? (
        <ProbeChoice
          messages={messages}
          onClose={() => setProbing(null)}
          sendCommand={sendCommand}
          status={status}
        />
      ) : null}
    </section>
  );
}

/**
 * Warum die Tasten gerade nichts tun oder was sonst noch fährt.
 *
 * SAFETY: In the title bar, where it moves no key when it comes or goes. It used to be a line below,
 * and on a phone „Maschine einschalten“ lay where „Mit Tasten fahren“ had just been.
 */
function JogHint({ keys, needsHoming }: { keys: boolean; needsHoming: boolean }) {
  if (needsHoming) return <mark>{de.setup.homeFirst}</mark>;
  return keys ? <mark data-tone="action">{de.setup.keyJogHint}</mark> : null;
}

/** Wie schnell das je Achse ist. Die Grenzen im Profil können verschieden sein. */
function SpeedFacts({ velocity }: { velocity: (axis: Axis) => number | null }) {
  return (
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
  );
}
