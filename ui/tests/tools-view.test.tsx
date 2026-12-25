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
    render(<ToolsView isOnline messages={[]} sendCommand={sendCommand} status={baseStatus} />);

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
      <ToolsView isOnline messages={[]} sendCommand={sendCommand} status={baseStatus} />,
    );
    await screen.findByText('Schaftfräser 6 mm');
    table = {
      revision: 2,
      tools: [{ ...initialTool, comment: 'Aktualisierter Fräser' }],
    };

    const changed = { ...baseStatus, tool_table_checksum: 'd'.repeat(64) };
    rendered.rerender(
      <ToolsView isOnline messages={[]} sendCommand={sendCommand} status={changed} />,
    );

    await screen.findByText('Aktualisierter Fräser');
    expect(sendCommand.mock.calls.filter(([action]) => action === 'tool.table.get')).toHaveLength(
      2,
    );
  });

  it('SAFETY: schreibt nie eine Tabelle, die es nicht kennt', async () => {
    // Das Kommando ersetzt die ganze Tabelle. Aus zwölf Werkzeugen wurde so das eine neue.
    let isLoadable = false;
    const sendCommand = vi
      .fn<CommandSender>()
      .mockImplementation(() =>
        isLoadable ? accepted(initialTable) : Promise.reject(new Error('weg')),
      );
    const view = (isOnline: boolean) => (
      <ToolsView isOnline={isOnline} messages={[]} sendCommand={sendCommand} status={baseStatus} />
    );
    const create = () => screen.getByRole('button', { name: de.tools.create });
    const rendered = render(view(true));
    expect(await screen.findByText(de.tools.loadError)).toBeInTheDocument();
    expect(create()).toBeDisabled();

    // Ohne Verbindung fragt es nicht. Steht sie wieder, lädt es von selbst.
    rendered.rerender(view(false));
    isLoadable = true;
    rendered.rerender(view(true));
    await screen.findByText('Schaftfräser 6 mm');
    expect(screen.queryByText(de.tools.loadError)).not.toBeInTheDocument();
    expect(create()).toBeEnabled();
    expect(sendCommand.mock.calls.map(([action]) => action)).toEqual([
      'tool.table.get',
      'tool.table.get',
    ]);
  });

  it('shows guided length measurement only with a configured fixed toolsetter', async () => {
    const sendCommand = vi.fn<CommandSender>().mockImplementation((action) => {
      if (action === 'tool.table.get') return accepted(initialTable);
      throw new Error(`unexpected action ${action}`);
    });
    const rendered = render(
      <ToolsView
        isOnline
        messages={[]}
        sendCommand={sendCommand}
        status={{ ...baseStatus, io: { ...baseStatus.io, toolsetter_configured: false } }}
      />,
    );

    await screen.findByText('Schaftfräser 6 mm');
    expect(screen.getByText(de.tools.toolsetterMissing)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: de.tools.measureLength })).not.toBeInTheDocument();

    rendered.rerender(
      <ToolsView isOnline messages={[]} sendCommand={sendCommand} status={baseStatus} />,
    );
    expect(await screen.findByRole('button', { name: de.tools.measureLength })).toBeInTheDocument();
  });

  it('SAFETY: übernimmt als Länge nur eine Position, die es gibt', async () => {
    const sendCommand = vi.fn<CommandSender>().mockImplementation(() => accepted(initialTable));
    const rendered = render(
      <ToolsView isOnline messages={[]} sendCommand={sendCommand} status={baseStatus} />,
    );
    await screen.findByText('Schaftfräser 6 mm');
    fireEvent.click(screen.getByRole('button', { name: de.tools.edit }));
    const touchOff = () => screen.getByRole('button', { name: de.tools.touchOff });
    fireEvent.click(touchOff());
    expect(screen.getByText(/-0,5 mm als Werkzeuglänge/)).toBeInTheDocument();

    // Zittert die Achse um einen Mikrometer, ist trotzdem immer dasselbe zu bestätigen.
    const { position } = baseStatus;
    const work = { ...position.work, z: -0.501 };
    const trembling = { ...baseStatus, position: { ...position, work } };
    rendered.rerender(
      <ToolsView isOnline messages={[]} sendCommand={sendCommand} status={trembling} />,
    );
    expect(screen.getByText(/-0,5 mm als Werkzeuglänge/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: de.tools.touchOffConfirm }));
    expect(screen.getByLabelText(de.tools.length)).toHaveValue('-0.5');

    // Früher galt ohne Status einfach 0 mm.
    fireEvent.click(touchOff());
    rendered.rerender(<ToolsView isOnline messages={[]} sendCommand={sendCommand} status={null} />);
    expect(screen.queryByText(de.tools.touchOffTitle)).not.toBeInTheDocument();
    expect(touchOff()).toBeDisabled();
    expect(screen.getByLabelText(de.tools.length)).toHaveValue('-0.5');
  });

  it('guides the selected tool through a confirmation before measuring', async () => {
    const sendCommand = vi.fn<CommandSender>().mockImplementation((action) => {
      if (action === 'tool.table.get') return accepted(initialTable);
      if (action === 'probe.tool_length') return acceptedCommand();
      throw new Error(`unexpected action ${action}`);
    });
    render(<ToolsView isOnline messages={[]} sendCommand={sendCommand} status={baseStatus} />);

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
