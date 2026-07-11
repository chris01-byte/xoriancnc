import { cleanup, render, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import type { ProgramApi } from '../src/api/program-api';
import type { CommandSender } from '../src/features/setup/use-continuous-jog';
import type { ProgramActionAvailability } from '../src/state/action-availability';
import { ExecuteView } from '../src/views/execute-view';
import { baseStatus } from './fixtures';

vi.mock('../src/viz/preview-canvas', () => ({
  PreviewCanvas: () => <div data-testid="preview-canvas" />,
}));

afterEach(() => cleanup());

describe('ExecuteView preview freshness', () => {
  it('loads a new preview when the service increments preview_revision after a table change', async () => {
    const api = fakeApi();
    const status = {
      ...baseStatus,
      program: { ...baseStatus.program, state: 'loaded' as const, name: 'two-tools.ngc' },
    };
    const rendered = render(
      <ExecuteView
        api={api}
        availability={availability}
        sendCommand={sendCommand}
        status={status}
      />,
    );
    await waitFor(() => expect(api.preview).toHaveBeenCalledTimes(1));

    rendered.rerender(
      <ExecuteView
        api={api}
        availability={availability}
        sendCommand={sendCommand}
        status={{ ...status, preview_revision: status.preview_revision + 1 }}
      />,
    );

    await waitFor(() => expect(api.preview).toHaveBeenCalledTimes(2));
  });
});

const availability: ProgramActionAvailability = {
  connected: true,
  load: true,
  start: true,
  pause: false,
  resume: false,
  stop: true,
  singleBlock: true,
  mdi: true,
};

const sendCommand = vi.fn<CommandSender>().mockResolvedValue({
  v: 1,
  type: 'command.response',
  id: 'command',
  status: 'accepted',
});

function fakeApi(): ProgramApi & { preview: ReturnType<typeof vi.fn> } {
  return {
    list: vi.fn(),
    upload: vi.fn(),
    read: vi.fn(),
    remove: vi.fn(),
    preview: vi.fn().mockResolvedValue({
      v: 1,
      program: 'two-tools.ngc',
      units: 'mm',
      generated_at: '2026-07-11T10:00:00Z',
      max_deviation_mm: 0.05,
      bounds: { min: [0, 0, 0], max: [1, 1, 1] },
      stats: { length_feed_mm: 1, length_rapid_mm: 0, path_count: 1 },
      tools: [],
      paths: [{ motion: 'feed', line: 1, tool: 1, points: [0, 0, 0, 1, 1, 1] }],
    }),
  };
}
