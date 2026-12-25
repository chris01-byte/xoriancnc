import { useCallback, useEffect, useMemo, useRef, useState } from 'react';

import { axes, wcsValues, type Axis, type StatusData } from '../api/protocol';
import { ConfirmDialog } from '../components/confirm-dialog';
import { ProbeDialog, type ProbeDialogKind } from '../components/probe-dialog';
import { StopButton } from '../components/stop-button';
import { TouchButton } from '../components/touch-button';
import { de, interpolate } from '../i18n/de';
import { isFunctionUnavailable, type SetupActionAvailability } from '../state/action-availability';
import type { Message } from '../state/machine-store';
import {
  type CommandSender,
  type JogDirection,
  type JogPointerHandlers,
  useContinuousJog,
} from '../features/setup/use-continuous-jog';

interface SetupViewProps {
  availability: SetupActionAvailability;
  messages?: readonly Message[];
  sendCommand: CommandSender;
  status: StatusData | null;
}

type JogStep = 0.01 | 0.1 | 1;

interface JogBinding {
  axis: Axis;
  direction: JogDirection;
}

const jogSteps: readonly JogStep[] = [0.01, 0.1, 1];
const jogStepLabels: Record<JogStep, string> = {
  0.01: de.setup.step001,
  0.1: de.setup.step01,
  1: de.setup.step1,
};
const jogVelocityMmMin = 500;
const keyBindings: Record<string, JogBinding> = {
  ArrowLeft: { axis: 'x', direction: 'minus' },
  ArrowRight: { axis: 'x', direction: 'plus' },
  ArrowUp: { axis: 'y', direction: 'plus' },
  ArrowDown: { axis: 'y', direction: 'minus' },
  PageUp: { axis: 'z', direction: 'plus' },
  PageDown: { axis: 'z', direction: 'minus' },
};

/** Bedienoberfläche für Referenzfahrt, Joggen und WCS-Nullpunkte. */
export function SetupView({ availability, messages = [], sendCommand, status }: SetupViewProps) {
  const [step, setStep] = useState<JogStep>(0.1);
  const [axisToZero, setAxisToZero] = useState<Axis | null>(null);
  const [probeKind, setProbeKind] = useState<Exclude<ProbeDialogKind, 'tool_length'> | null>(null);
  const { isActive, pointerHandlers, start, stop } = useContinuousJog(sendCommand);

  const sendWithoutWaiting = useCallback(
    (action: Parameters<CommandSender>[0], params: Parameters<CommandSender>[1]) => {
      void sendCommand(action, params).catch(() => undefined);
    },
    [sendCommand],
  );

  const increment = useCallback(
    (axis: Axis, direction: JogDirection) => {
      sendWithoutWaiting('jog.increment', {
        axis,
        direction,
        distance_mm: step,
        velocity_mm_min: jogVelocityMmMin,
      });
    },
    [sendWithoutWaiting, step],
  );

  const dialogOpen = axisToZero !== null;
  useKeyboardJog({
    canJog: availability.jog,
    canStep: availability.step,
    dialogOpen,
    increment,
    start,
    stop,
  });

  const probeLocked = isFunctionUnavailable(status, 'probe');
  const probeDisabled = status === null || probeLocked;
  const activeWcs = status?.active_wcs ?? '';
  const zeroDialogText = useMemo(
    () =>
      axisToZero === null
        ? ''
        : interpolate(de.setup.zeroConfirmationText, {
            axis: de.axis[axisToZero],
            wcs: activeWcs === '' ? de.common.unknown : activeWcs.toUpperCase(),
          }),
    [activeWcs, axisToZero],
  );

  const confirmZero = () => {
    if (axisToZero === null) {
      return;
    }
    sendWithoutWaiting('wcs.zero_axis', { axis: axisToZero });
    setAxisToZero(null);
  };

  return (
    <section aria-label={de.setup.title} className="setup-view">
      <div className="section-heading">
        <h1>{de.setup.title}</h1>
        <div className="power-controls">
          <TouchButton
            disabled={!availability.enable}
            onClick={() => sendWithoutWaiting('machine.enable', {})}
            tone="primary"
          >
            {de.setup.enable}
          </TouchButton>
          <StopButton
            disabled={!availability.disable}
            onStop={() => sendWithoutWaiting('machine.disable', {})}
          >
            {de.setup.disable}
          </StopButton>
        </div>
      </div>

      <section aria-label={de.setup.homing} className="setup-card">
        <h2>{de.setup.homing}</h2>
        {availability.home && !availability.step && status?.homed ? (
          <p>{de.setup.homeFirst}</p>
        ) : null}
        <div className="button-grid button-grid--four">
          <TouchButton
            disabled={!availability.home}
            onClick={() => sendWithoutWaiting('axis.home', { axis: 'all' })}
          >
            {de.setup.homeAll}
          </TouchButton>
          {axes.map((axis) => (
            <TouchButton
              disabled={!availability.home}
              key={axis}
              onClick={() => sendWithoutWaiting('axis.home', { axis })}
            >
              {interpolate(de.setup.homeAxis, { axis: de.axis[axis] })}
            </TouchButton>
          ))}
        </div>
      </section>

      <section aria-label={de.setup.incrementalJog} className="setup-card">
        <h2>{de.setup.incrementalJog}</h2>
        <fieldset className="step-selector">
          <legend>{de.setup.step}</legend>
          {jogSteps.map((jogStep) => (
            <TouchButton
              aria-pressed={step === jogStep}
              className="step-selector__button"
              key={jogStep}
              onClick={() => setStep(jogStep)}
            >
              {jogStepLabels[jogStep]}
            </TouchButton>
          ))}
        </fieldset>
        <JogButtonGrid disabled={!availability.step} onJog={increment} />
      </section>

      <section aria-label={de.setup.continuousJog} className="setup-card">
        <h2>{de.setup.continuousJog}</h2>
        <p>{de.setup.continuousHint}</p>
        <JogButtonGrid
          disabledForAxis={(axis) => !availability.jog && !isActive(axis)}
          onPointerJog={(axis, direction) => pointerHandlers(axis, direction, jogVelocityMmMin)}
        />
      </section>

      <section aria-label={de.setup.wcs} className="setup-card">
        <h2>{de.setup.wcs}</h2>
        <label className="wcs-select">
          <span>{de.setup.selectWcs}</span>
          <select
            aria-label={de.setup.selectWcs}
            disabled={!availability.wcs}
            onChange={(event) =>
              sendWithoutWaiting('wcs.set_active', { wcs: event.currentTarget.value })
            }
            value={activeWcs}
          >
            <option disabled value="">
              {de.common.unknown}
            </option>
            {wcsValues.map((wcs) => (
              <option key={wcs} value={wcs}>
                {wcs.toUpperCase()}
              </option>
            ))}
          </select>
        </label>
        <div className="button-grid button-grid--three">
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
      </section>

      <section aria-label={de.setup.probing} className="setup-card">
        <h2>{de.setup.probing}</h2>
        {probeLocked ? (
          <p className="function-locked">{de.probe.unavailable}</p>
        ) : (
          <>
            {status?.io?.probe_configured === false ? <p>{de.setup.probeMissing}</p> : null}
            {status === null ? null : <p>{de.setup.probeHint}</p>}
          </>
        )}
        <div className="button-grid button-grid--three">
          <TouchButton disabled={probeDisabled} onClick={() => setProbeKind('edge')}>
            {de.probe.edge}
          </TouchButton>
          <TouchButton disabled={probeDisabled} onClick={() => setProbeKind('corner')}>
            {de.probe.corner}
          </TouchButton>
          <TouchButton disabled={probeDisabled} onClick={() => setProbeKind('bore')}>
            {de.probe.bore}
          </TouchButton>
        </div>
      </section>

      {axisToZero !== null ? (
        <ConfirmDialog
          confirmLabel={de.setup.confirm}
          onCancel={() => setAxisToZero(null)}
          onConfirm={confirmZero}
          text={zeroDialogText}
          title={de.setup.zeroConfirmationTitle}
        />
      ) : null}
      {probeKind !== null ? (
        <ProbeDialog
          kind={probeKind}
          messages={messages}
          onClose={() => setProbeKind(null)}
          sendCommand={sendCommand}
          status={status}
        />
      ) : null}
    </section>
  );
}

interface JogButtonGridProps {
  disabled?: boolean;
  disabledForAxis?: (axis: Axis) => boolean;
  onJog?: (axis: Axis, direction: JogDirection) => void;
  onPointerJog?: (axis: Axis, direction: JogDirection) => JogPointerHandlers;
}

function JogButtonGrid({
  disabled = false,
  disabledForAxis,
  onJog,
  onPointerJog,
}: JogButtonGridProps) {
  return (
    <div className="jog-grid">
      {axes.map((axis) => (
        <div className="jog-grid__axis" key={axis}>
          <span>{de.axis[axis]}</span>
          <JogButton
            axis={axis}
            direction="minus"
            disabled={disabledForAxis?.(axis) ?? disabled}
            onJog={onJog}
            pointerHandlers={onPointerJog?.(axis, 'minus')}
          />
          <JogButton
            axis={axis}
            direction="plus"
            disabled={disabledForAxis?.(axis) ?? disabled}
            onJog={onJog}
            pointerHandlers={onPointerJog?.(axis, 'plus')}
          />
        </div>
      ))}
    </div>
  );
}

interface JogButtonProps {
  axis: Axis;
  direction: JogDirection;
  disabled: boolean;
  onJog?: (axis: Axis, direction: JogDirection) => void;
  pointerHandlers?: JogPointerHandlers;
}

function JogButton({ axis, direction, disabled, onJog, pointerHandlers }: JogButtonProps) {
  const text = interpolate(direction === 'plus' ? de.setup.jogPositive : de.setup.jogNegative, {
    axis: de.axis[axis],
  });
  return (
    <TouchButton
      aria-label={text}
      className={`jog-button jog-button--${direction}`}
      disabled={disabled}
      onClick={onJog ? () => onJog(axis, direction) : undefined}
      {...pointerHandlers}
    >
      {text}
    </TouchButton>
  );
}

interface KeyboardJogOptions {
  canJog: boolean;
  canStep: boolean;
  dialogOpen: boolean;
  increment: (axis: Axis, direction: JogDirection) => void;
  start: (axis: Axis, direction: JogDirection, velocityMmMin: number) => void;
  stop: (axis: Axis) => void;
}

/** Bindet die dokumentierten Pfeil- und Bildtasten an dieselben Jog-Pfade wie die Buttons. */
function useKeyboardJog({
  canJog,
  canStep,
  dialogOpen,
  increment,
  start,
  stop,
}: KeyboardJogOptions): void {
  const heldKeys = useRef(new Map<string, Axis>());

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      const binding = keyBindings[event.key];
      if (binding === undefined || dialogOpen || isEditableTarget(event.target)) {
        return;
      }
      event.preventDefault();
      if (event.repeat) {
        return;
      }
      if (event.shiftKey) {
        if (canStep) increment(binding.axis, binding.direction);
      } else if (canJog) {
        heldKeys.current.set(event.code, binding.axis);
        start(binding.axis, binding.direction, jogVelocityMmMin);
      }
    };
    const onKeyUp = (event: KeyboardEvent) => {
      // SAFETY: NumLock renames a held key of the number pad, its place stays the same.
      const axis = heldKeys.current.get(event.code) ?? keyBindings[event.key]?.axis;
      if (axis === undefined) {
        return;
      }
      heldKeys.current.delete(event.code);
      // SAFETY: Release must stop an already held jog even if focus changed in the meantime.
      stop(axis);
      if (dialogOpen || isEditableTarget(event.target)) {
        return;
      }
      event.preventDefault();
    };

    window.addEventListener('keydown', onKeyDown);
    window.addEventListener('keyup', onKeyUp);
    return () => {
      window.removeEventListener('keydown', onKeyDown);
      window.removeEventListener('keyup', onKeyUp);
    };
  }, [canJog, canStep, dialogOpen, increment, start, stop]);
}

function isEditableTarget(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) {
    return false;
  }
  return target.isContentEditable || ['INPUT', 'SELECT', 'TEXTAREA'].includes(target.tagName);
}
