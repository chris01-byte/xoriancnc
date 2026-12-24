import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import type { CommandSender } from '../src/features/setup/use-continuous-jog';
import { de } from '../src/i18n/de';
import type { ToolEntry, ToolTable } from '../src/api/protocol';
import { ToolsView } from '../src/views/tools-view';
import { baseStatus } from './fixtures';

const initialTool: ToolEntry = {
  tool: 1,
  pocket: 1,
  type: 'end_mill',
  length_mm: 12.5,
  diameter_mm: 6,
  comment: 'Schaftfräser 6 mm',
};

const initialTable: ToolTable = {
  revision: 1,
  tools: [initialTool],
};

afterEach(() => cleanup());

describe('ToolsView', () => {
  it('edits a tool through the service snapshot contract', async () => {
    let table = structuredClone(initialTable);
    const sendCommand = vi.fn<CommandSender>().mockImplementation((action, params) => {
      if (action === 'tool.table.get') return accepted(table);
      if (action === 'tool.table.update') {
        table = { revision: table.revision + 1, tools: params.tools as typeof table.tools };
        return accepted(table);
      }
      throw new Error(`unexpected action ${action}`);
    });
    render(<ToolsView messages={[]} sendCommand={sendCommand} status={baseStatus} />);

    await screen.findByText('Schaftfräser 6 mm');
    fireEvent.click(screen.getByRole('button', { name: de.tools.edit }));
    fireEvent.change(screen.getByLabelText(de.tools.diameter), { target: { value: '8' } });
    fireEvent.click(screen.getByRole('button', { name: de.tools.save }));

    await waitFor(() => {
      expect(sendCommand).toHaveBeenCalledWith('tool.table.update', {
        tools: [expect.objectContaining({ tool: 1, diameter_mm: 8 })],
      });
    });
    expect(screen.getByText('8')).toBeInTheDocument();
  });

  it('lädt die Tabelle neu, sobald ihre Prüfsumme im Status eine andere ist', async () => {
    let table = structuredClone(initialTable);
    const sendCommand = vi.fn<CommandSender>().mockImplementation((action) => {
      if (action === 'tool.table.get') return accepted(table);
      throw new Error(`unexpected action ${action}`);
    });
    const rendered = render(
      <ToolsView messages={[]} sendCommand={sendCommand} status={baseStatus} />,
    );
    await screen.findByText('Schaftfräser 6 mm');
    table = {
      revision: 2,
      tools: [{ ...initialTool, comment: 'Aktualisierter Fräser' }],
    };

    const changed = { ...baseStatus, tool_table_checksum: 'd'.repeat(64) };
    rendered.rerender(<ToolsView messages={[]} sendCommand={sendCommand} status={changed} />);

    await screen.findByText('Aktualisierter Fräser');
    expect(sendCommand.mock.calls.filter(([action]) => action === 'tool.table.get')).toHaveLength(
      2,
    );
  });

  it('shows guided length measurement only with a configured fixed toolsetter', async () => {
    const sendCommand = vi.fn<CommandSender>().mockImplementation((action) => {
      if (action === 'tool.table.get') return accepted(initialTable);
      throw new Error(`unexpected action ${action}`);
    });
    const rendered = render(
      <ToolsView
        messages={[]}
        sendCommand={sendCommand}
        status={{ ...baseStatus, io: { ...baseStatus.io, toolsetter_configured: false } }}
      />,
    );

    await screen.findByText('Schaftfräser 6 mm');
    expect(screen.getByText(de.tools.toolsetterMissing)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: de.tools.measureLength })).not.toBeInTheDocument();

    rendered.rerender(<ToolsView messages={[]} sendCommand={sendCommand} status={baseStatus} />);
    expect(await screen.findByRole('button', { name: de.tools.measureLength })).toBeInTheDocument();
  });

  it('SAFETY: übernimmt als Länge nur eine Position, die es gibt', async () => {
    const sendCommand = vi.fn<CommandSender>().mockImplementation(() => accepted(initialTable));
    const rendered = render(
      <ToolsView messages={[]} sendCommand={sendCommand} status={baseStatus} />,
    );
    await screen.findByText('Schaftfräser 6 mm');
    fireEvent.click(screen.getByRole('button', { name: de.tools.edit }));
    const touchOff = () => screen.getByRole('button', { name: de.tools.touchOff });
    fireEvent.click(touchOff());
    expect(screen.getByText(/-0,5 mm als Werkzeuglänge/)).toBeInTheDocument();

    // Früher galt ohne Status einfach 0 mm.
    rendered.rerender(<ToolsView messages={[]} sendCommand={sendCommand} status={null} />);
    expect(screen.queryByText(de.tools.touchOffTitle)).not.toBeInTheDocument();
    expect(touchOff()).toBeDisabled();
    expect(screen.getByLabelText(de.tools.length)).toHaveValue('12.5');
  });

  it('guides the selected tool through a confirmation before measuring', async () => {
    const sendCommand = vi.fn<CommandSender>().mockImplementation((action) => {
      if (action === 'tool.table.get') return accepted(initialTable);
      if (action === 'probe.tool_length') return acceptedCommand();
      throw new Error(`unexpected action ${action}`);
    });
    render(<ToolsView messages={[]} sendCommand={sendCommand} status={baseStatus} />);

    await screen.findByText('Schaftfräser 6 mm');
    fireEvent.click(screen.getByRole('button', { name: de.tools.measureLength }));
    expect(screen.getByLabelText(de.probe.tool)).toHaveValue('1');
    fireEvent.click(screen.getByRole('button', { name: de.probe.start }));
    fireEvent.click(screen.getByRole('button', { name: de.probe.startConfirm }));

    await waitFor(() => {
      expect(sendCommand).toHaveBeenCalledWith('probe.tool_length', { tool: 1 });
    });
  });
});

function accepted(data: ToolTable) {
  return Promise.resolve({
    v: 1 as const,
    type: 'command.response' as const,
    id: 'tool-table',
    status: 'accepted' as const,
    data: data as unknown as Record<string, unknown>,
  });
}

function acceptedCommand() {
  return Promise.resolve({
    v: 1 as const,
    type: 'command.response' as const,
    id: 'probe',
    status: 'accepted' as const,
  });
}
