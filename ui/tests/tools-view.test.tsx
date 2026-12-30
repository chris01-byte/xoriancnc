import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import type { CommandResponse, StatusData, ToolEntry, ToolTable } from '../src/api/protocol';
import type { CommandSender } from '../src/features/setup/use-continuous-jog';
import { de } from '../src/i18n/de';
import { useToolTable } from '../src/state/use-tool-table';
import { ToolsView } from '../src/views/tools-view';
import { acceptedResponse, baseStatus, rejectedResponse, withoutField } from './fixtures';

const mill: ToolEntry = {
  tool: 1,
  pocket: 1,
  type: 'end_mill',
  length_mm: 12.5,
  diameter_mm: 6,
  comment: 'Schaftfräser 6 mm',
};
const drill: ToolEntry = { ...mill, tool: 2, pocket: 4, type: 'drill', comment: 'Bohrer' };

afterEach(cleanup);

/** Ein Service, der die Tabelle führt. */
function toolService(tools: ToolEntry[] = [mill, drill]) {
  const service = {
    table: { revision: 1, tools } as ToolTable,
    sendCommand: vi.fn<CommandSender>().mockImplementation((action, params) => {
      if (action === 'tool.table.update') {
        const next = params.tools as ToolEntry[];
        service.table = { revision: service.table.revision + 1, tools: next };
      }
      const data = { ...service.table } as Record<string, unknown>;
      return Promise.resolve({ ...acceptedResponse('x'), data });
    }),
    updates: () =>
      service.sendCommand.mock.calls
        .filter(([action]) => action === 'tool.table.update')
        .map(([, params]) => params.tools as ToolEntry[]),
  };
  return service;
}

/** Die Ansicht mit der Tabelle, wie die App sie zusammensetzt. */
function View({
  isOnline = true,
  sendCommand,
  status = baseStatus,
}: {
  isOnline?: boolean;
  sendCommand: CommandSender;
  status?: StatusData | null;
}) {
  const checksum = status?.tool_table_checksum ?? null;
  const toolTable = useToolTable(sendCommand, { checksum, isOnline });
  return (
    <ToolsView messages={[]} sendCommand={sendCommand} status={status} toolTable={toolTable} />
  );
}

const button = (name: string | RegExp) => screen.getByRole('button', { name });
const press = (name: string) => fireEvent.click(button(name));
const type = (label: string, value: string) =>
  fireEvent.change(screen.getByLabelText(label), { target: { value } });
const loaded = () => screen.findByText('Schaftfräser 6 mm');

describe('Werkzeugtabelle', () => {
  it('SAFETY: speichert Länge und Durchmesser so, wie die Felder heißen', async () => {
    // Wörtlich und nicht aus der Sprachdatei: Vertauscht jemand sie dort, fällt es sonst nicht auf.
    const service = toolService();
    render(<View sendCommand={service.sendCommand} />);
    await loaded();
    press('T2');
    press(de.tools.edit);
    type('Länge (mm)', '41');
    type('Durchmesser (mm)', '8');
    press(de.tools.save);
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    expect(service.updates()).toEqual([[mill, { ...drill, length_mm: 41, diameter_mm: 8 }]]);
  });

  it('zeigt jedes Werkzeug und welches in der Spindel steckt', async () => {
    render(<View sendCommand={toolService().sendCommand} />);
    await loaded();
    const rows = screen.getAllByRole('row').map((row) => row.textContent);
    expect(rows).toEqual([
      'NummerArtDurchmesserLängeTascheKommentar',
      `T1${de.tools.inSpindle}Schaftfräser612,51Schaftfräser 6 mm`,
      'T2Bohrer612,54Bohrer',
    ]);
  });

  it('zeigt in einem neuen Dialog nicht mehr, was vorher nicht ging', async () => {
    const service = toolService();
    render(<View sendCommand={service.sendCommand} />);
    await loaded();
    press('T1');
    service.sendCommand.mockResolvedValueOnce(rejectedResponse('x', 'busy'));
    press(de.tools.delete);
    press(de.tools.deleteConfirm);
    expect(await screen.findByRole('alert')).toHaveTextContent(de.commandReasons.busy);
    press(de.tools.edit);
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    // Was jetzt nicht geht, steht im Dialog.
    service.sendCommand.mockResolvedValueOnce(rejectedResponse('x', 'busy'));
    press(de.tools.save);
    const dialog = screen.getByRole('dialog');
    expect(await within(dialog).findByRole('alert')).toHaveTextContent(de.commandReasons.busy);
  });

  it('SAFETY: ein spätes Speichern oder Löschen lässt den nächsten Dialog in Ruhe', async () => {
    const service = toolService();
    render(<View sendCommand={service.sendCommand} />);
    await loaded();
    /** Der Service antwortet erst, wenn der Test es sagt. */
    const hold = () => {
      let answer: (response: CommandResponse) => void = () => undefined;
      service.sendCommand.mockImplementationOnce(() => new Promise((done) => (answer = done)));
      return (response: CommandResponse) => act(async () => answer(response));
    };
    const typesOn = () => {
      expect(screen.getByLabelText('Länge (mm)')).toHaveValue('41');
      expect(screen.queryByRole('alert')).not.toBeInTheDocument();
      press(de.common.cancel);
    };

    const saved = hold();
    press('T1');
    press(de.tools.edit);
    press(de.tools.save);
    press(de.common.cancel);
    press('T2');
    press(de.tools.edit);
    type('Länge (mm)', '41');
    const data = { ...service.table } as Record<string, unknown>;
    await saved({ ...acceptedResponse('x'), data });
    typesOn();
    expect(button('T2')).toHaveAttribute('aria-pressed', 'true');

    const deleted = hold();
    press('T1');
    press(de.tools.delete);
    press(de.tools.deleteConfirm);
    press('T2');
    press(de.tools.edit);
    type('Länge (mm)', '41');
    await deleted(rejectedResponse('x', 'busy'));
    typesOn();
  });

  it('ändert genau das gewählte Werkzeug und lässt alle anderen stehen', async () => {
    const service = toolService();
    render(<View sendCommand={service.sendCommand} />);
    await loaded();
    expect(button(de.tools.edit)).toBeDisabled();
    expect(button(de.tools.delete)).toBeDisabled();

    press('T1');
    expect(button('T1')).toHaveAttribute('aria-pressed', 'true');
    press(de.tools.edit);
    type(de.tools.diameter, '8,25');
    press(de.tools.save);
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    expect(service.updates()).toEqual([[drill, { ...mill, diameter_mm: 8.25 }]]);
    expect(screen.getByText('8,25')).toBeInTheDocument();
  });

  it('fragt ohne Verbindung nicht nach der Tabelle und meldet deshalb auch keinen Fehler', async () => {
    const { sendCommand } = toolService();
    const { rerender } = render(<View isOnline={false} sendCommand={sendCommand} />);
    await act(() => new Promise((done) => setTimeout(done, 20)));
    expect(sendCommand).not.toHaveBeenCalled();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    rerender(<View sendCommand={sendCommand} />);
    await loaded();
  });

  it('lässt sich auch durch einen Druck auf die Zeile wählen', async () => {
    render(<View sendCommand={toolService().sendCommand} />);
    await loaded();
    fireEvent.click(screen.getByText('Bohrer', { selector: 'td:last-child' }));
    expect(button('T2')).toHaveAttribute('aria-pressed', 'true');
  });

  it('legt ein Werkzeug dazu und löscht eines erst nach einer Rückfrage', async () => {
    const service = toolService();
    render(<View sendCommand={service.sendCommand} />);
    await loaded();
    press(de.tools.create);
    for (const [label, value] of [
      [de.tools.number, '7'],
      [de.tools.pocket, '7'],
      [de.tools.diameter, '3'],
      [de.tools.length, '20'],
    ] as const) {
      type(label, value);
    }
    press(de.tools.save);
    await waitFor(() => expect(button('T7')).toHaveAttribute('aria-pressed', 'true'));
    expect(service.updates()[0]).toHaveLength(3);

    press('T2');
    press(de.tools.delete);
    expect(service.updates()).toHaveLength(1);
    expect(screen.getByRole('dialog')).toHaveTextContent('T2');
    press(de.tools.deleteConfirm);
    await waitFor(() => expect(service.updates()).toHaveLength(2));
    expect(service.updates()[1]!.map(({ tool }) => tool)).toEqual([1, 7]);
  });

  it.each([
    [de.tools.number, '0'],
    [de.tools.number, '1.5'],
    [de.tools.number, '10000'],
    [de.tools.pocket, ''],
    [de.tools.diameter, '0'],
    [de.tools.diameter, '501'],
    [de.tools.diameter, 'acht'],
    [de.tools.length, '1001'],
    [de.tools.length, '-1001'],
    [de.tools.length, ' '],
  ])('SAFETY: nimmt bei „%s“ den Wert „%s“ nicht an', async (label, value) => {
    const service = toolService();
    render(<View sendCommand={service.sendCommand} />);
    await loaded();
    press('T1');
    press(de.tools.edit);
    type(label, value);
    fireEvent.submit(screen.getByRole('dialog').querySelector('form')!);
    expect(screen.getByRole('alert')).toHaveTextContent(de.tools.invalid);
    expect(service.updates()).toEqual([]);
  });

  it('sagt im Dialog, warum sich ein Werkzeug nicht speichern ließ', async () => {
    const service = toolService();
    render(<View sendCommand={service.sendCommand} />);
    await loaded();
    press('T1');
    press(de.tools.edit);
    service.sendCommand.mockResolvedValueOnce(rejectedResponse('x', 'busy'));
    press(de.tools.save);
    expect(await screen.findByRole('alert')).toHaveTextContent(de.commandReasons.busy);
    expect(screen.getByRole('dialog')).toBeInTheDocument();
    // Was an den Angaben nicht stimmt, weiß der Service genauer.
    const message = 'Die Werkzeugart ist ungültig.';
    service.sendCommand.mockResolvedValueOnce(rejectedResponse('x', 'invalid_params', message));
    press(de.tools.save);
    expect(await screen.findByText(message)).toBeInTheDocument();
  });

  it('sagt gleich, wenn es die Nummer oder die Tasche schon gibt', async () => {
    const service = toolService();
    render(<View sendCommand={service.sendCommand} />);
    await loaded();
    press('T1');
    press(de.tools.edit);
    type(de.tools.number, '2');
    press(de.tools.save);
    expect(screen.getByRole('alert')).toHaveTextContent('T2 gibt es schon.');
    type(de.tools.number, '1');
    type(de.tools.pocket, '4');
    press(de.tools.save);
    expect(screen.getByRole('alert')).toHaveTextContent('In Tasche 4 steckt schon T2.');
    expect(service.updates()).toEqual([]);
    // Es selbst zählt beim Bearbeiten nicht mit, beim Anlegen schon.
    type(de.tools.pocket, '1');
    press(de.tools.save);
    await waitFor(() => expect(service.updates()).toHaveLength(1));
    press(de.tools.create);
    type(de.tools.number, '1');
    type(de.tools.pocket, '9');
    type(de.tools.length, '10');
    type(de.tools.diameter, '6');
    press(de.tools.save);
    expect(screen.getByRole('alert')).toHaveTextContent('T1 gibt es schon.');
  });
});

describe('Stand der Tabelle', () => {
  it('lädt sie neu, sobald ihre Prüfsumme im Status eine andere ist', async () => {
    const service = toolService();
    const rendered = render(<View sendCommand={service.sendCommand} />);
    await loaded();
    service.table = { revision: 2, tools: [{ ...mill, comment: 'Aktualisierter Fräser' }] };

    const status = { ...baseStatus, tool_table_checksum: 'd'.repeat(64) };
    rendered.rerender(<View sendCommand={service.sendCommand} status={status} />);
    await screen.findByText('Aktualisierter Fräser');
    expect(service.sendCommand).toHaveBeenCalledTimes(2);
  });

  it('sagt, warum sich die Tabelle nicht lesen lässt', async () => {
    const service = toolService();
    const cause = 'Die Werkzeugtabelle lässt sich nicht lesen: Zeile 3.';
    service.sendCommand.mockResolvedValueOnce(rejectedResponse('x', 'internal_error', cause));
    render(<View sendCommand={service.sendCommand} />);
    expect(await screen.findByText(cause)).toBeInTheDocument();
    expect(button(de.tools.create)).toBeDisabled();
  });

  it('SAFETY: schreibt nie eine Tabelle, die es nicht kennt, und liest sie nach einem Abriss neu', async () => {
    // Das Kommando ersetzt die ganze Tabelle. Aus zwölf Werkzeugen wurde so das eine neue.
    const service = toolService();
    service.sendCommand.mockRejectedValueOnce(new Error('weg'));
    const rendered = render(<View sendCommand={service.sendCommand} />);
    expect(await screen.findByText(de.tools.loadError)).toBeInTheDocument();
    expect(button(de.tools.create)).toBeDisabled();

    // Ohne Verbindung fragt es nicht. Steht sie wieder, lädt es von selbst.
    rendered.rerender(<View isOnline={false} sendCommand={service.sendCommand} />);
    rendered.rerender(<View sendCommand={service.sendCommand} />);
    await loaded();
    expect(screen.queryByText(de.tools.loadError)).not.toBeInTheDocument();
    expect(button(de.tools.create)).toBeEnabled();
    expect(service.sendCommand.mock.calls.map(([action]) => action)).toEqual([
      'tool.table.get',
      'tool.table.get',
    ]);
  });
});

describe('Werkzeuglänge', () => {
  it('SAFETY: übernimmt als Länge nur eine Position, die es gibt', async () => {
    const { sendCommand } = toolService();
    const rendered = render(<View sendCommand={sendCommand} />);
    await loaded();
    press('T1');
    press(de.tools.edit);
    press(de.tools.touchOff);
    expect(screen.getByText(/-0,5 mm als Werkzeuglänge/)).toBeInTheDocument();

    // Zittert die Achse um einen Mikrometer, ist trotzdem immer dasselbe zu bestätigen.
    const { position } = baseStatus;
    const work = { ...position.work, z: -0.501 };
    const trembling = { ...baseStatus, position: { ...position, work } };
    rendered.rerender(<View sendCommand={sendCommand} status={trembling} />);
    expect(screen.getByText(/-0,5 mm als Werkzeuglänge/)).toBeInTheDocument();
    press(de.tools.touchOffConfirm);
    expect(screen.getByLabelText(de.tools.length)).toHaveValue('-0.5');

    // Früher galt ohne Status einfach 0 mm.
    press(de.tools.touchOff);
    rendered.rerender(<View sendCommand={sendCommand} status={null} />);
    expect(screen.queryByText(de.tools.touchOffTitle)).not.toBeInTheDocument();
    expect(button(de.tools.touchOff)).toBeDisabled();
    expect(screen.getByLabelText(de.tools.length)).toHaveValue('-0.5');
  });

  it.each([
    [
      'schon eine Länge verrechnet ist',
      { tool: { ...baseStatus.tool, length_offset_active: true, length_offset_mm: 60 } },
      'G49',
    ],
    // Nach einem Programm mit „G92 Z0“ standen 10 statt 30 mm in der Tabelle (B-136).
    ['alles verschoben ist', { position: { ...baseStatus.position, shifted: true } }, 'G92.1'],
    [
      'eine Achse nicht referenziert ist',
      { homed: { x: true, y: true, z: false } },
      de.commandReasons.not_homed,
    ],
  ])('SAFETY: übernimmt keine Höhe, wenn %s', async (_case, change, reason) => {
    // Mit G43 stand für ein Werkzeug von 60 mm fast 0 in der Tabelle.
    const status = { ...baseStatus, ...change };
    render(<View sendCommand={toolService().sendCommand} status={status} />);
    await loaded();
    press('T1');
    press(de.tools.edit);
    expect(button(de.tools.touchOff)).toBeDisabled();
    expect(screen.getByRole('dialog')).toHaveTextContent(reason);
  });

  it.each(['tool', 'homed', 'position'] as const)(
    'SAFETY: übernimmt keine Höhe, solange %s nicht zu lesen ist',
    async (name) => {
      render(<View sendCommand={toolService().sendCommand} status={withoutField(name)} />);
      await loaded();
      press('T1');
      press(de.tools.edit);
      expect(button(de.tools.touchOff)).toBeDisabled();
      expect(screen.getByRole('dialog')).toHaveTextContent(de.tools.touchOffUnknown);
    },
  );

  it.each([
    ['kein Messtaster da ist', { toolsetter_configured: false }, de.probe.noToolsetter],
    ['kein Tastereingang da ist', { probe_configured: false }, de.probe.noInput],
  ])('sagt, warum sie sich nicht messen lässt, wenn %s', async (_case, change, reason) => {
    const status = { ...baseStatus, io: { ...baseStatus.io, ...change } };
    render(<View sendCommand={toolService().sendCommand} status={status} />);
    await loaded();
    fireEvent.click(button(new RegExp(de.tools.measureLength)));
    expect(screen.getByRole('dialog')).toHaveTextContent(reason);
  });

  it('fragt vor dem Messen, welches Werkzeug, und lässt es bestätigen', async () => {
    const { sendCommand } = toolService();
    render(<View sendCommand={sendCommand} />);
    await loaded();
    press(de.tools.measureLength);
    const choice = within(screen.getByRole('group', { name: de.probe.tool }));
    expect(choice.getByRole('button', { name: 'T1' })).toHaveAttribute('aria-pressed', 'true');
    press(de.probe.start);
    press(de.probe.startConfirm);
    await waitFor(() => expect(sendCommand).toHaveBeenCalledWith('probe.tool_length', { tool: 1 }));
  });
});
