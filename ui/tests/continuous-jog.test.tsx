import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { useContinuousJog, type CommandSender } from '../src/features/setup/use-continuous-jog';

function DeadmanHarness({ sendCommand }: { sendCommand: CommandSender }) {
  const { pointerHandlers } = useContinuousJog(sendCommand, 250);
  return <button {...pointerHandlers('x', 'plus', 500)}>jog</button>;
}

function acceptedCommand() {
  return Promise.resolve({
    v: 1 as const,
    type: 'command.response' as const,
    id: 'test',
    status: 'accepted' as const,
  });
}

describe('useContinuousJog', () => {
  afterEach(() => {
    cleanup();
    vi.useRealTimers();
  });

  it('sends jog.stop immediately after pointerup and stops renewals', () => {
    vi.useFakeTimers();
    const sendCommand = vi.fn<CommandSender>().mockImplementation(acceptedCommand);
    render(<DeadmanHarness sendCommand={sendCommand} />);
    const button = screen.getByRole('button');

    fireEvent.pointerDown(button, { button: 0, pointerId: 1 });
    act(() => vi.advanceTimersByTime(250));
    fireEvent.pointerUp(button, { pointerId: 1 });
    act(() => vi.advanceTimersByTime(1000));

    expect(sendCommand.mock.calls).toEqual([
      ['jog.start', { axis: 'x', direction: 'plus', velocity_mm_min: 500 }],
      ['jog.start', { axis: 'x', direction: 'plus', velocity_mm_min: 500 }],
      ['jog.stop', { axis: 'x' }],
    ]);
  });

  it('sends jog.stop when the browser window loses focus', () => {
    const sendCommand = vi.fn<CommandSender>().mockImplementation(acceptedCommand);
    render(<DeadmanHarness sendCommand={sendCommand} />);
    const button = screen.getByRole('button');

    fireEvent.pointerDown(button, { button: 0, pointerId: 2 });
    fireEvent.blur(window);

    expect(sendCommand.mock.calls).toEqual([
      ['jog.start', { axis: 'x', direction: 'plus', velocity_mm_min: 500 }],
      ['jog.stop', { axis: 'x' }],
    ]);
  });
});
