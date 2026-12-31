import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import type { CommandResponse, StatusData, ToolEntry, ToolTable } from '../src/api/protocol';
import type { CommandSender } from '../src/features/setup/use-continuous-jog';
import { de } from '../src/i18n/de';
import { pressGuard } from '../src/state/press-guard';
import { useToolTable } from '../src/state/use-tool-table';
import { ToolsView } from '../src/views/tools-view';
import {
  acceptedResponse,
  baseStatus,
  rejectedResponse,
  withoutField,
  withResult,
} from './fixtures';

const mill: ToolEntry = {
  tool: 1,
  pocket: 1,
  type: 'end_mill',
  length_mm: 12.5,
  diameter_mm: 6,
  comment: 'Schaftfräser 6 mm',
};
const drill: ToolEntry = { ...mill, tool: 2, pocket: 4, type: 'drill', comment: 'Bohrer' };

const { quietMs } = pressGuard;
afterEach(() => {
  cleanup();
  vi.useRealTimers();
  pressGuard.quietMs = quietMs;
});

/** Ein Service, der die Tabelle führt. */
function toolService(tools: ToolEntry[] = [mill, drill]) {
  const service = {
    table: { revision: 1, checksum: 'c1', tools, deviations: [] } as ToolTable,
    sendCommand: vi.fn<CommandSender>().mockImplementation((action, params) => {
      if (action === 'tool.table.update') {
        const next = params.tools as ToolEntry[];
        const revision = service.table.revision + 1;
        service.table = { revision, checksum: `c${revision}`, tools: next, deviations: [] };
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

/** Ein Programm hat T2 mit `G10 L1` vermessen. */
function deviating(change = {}) {
  const measured = { tool: 2, length_mm: 62, diameter_mm: 6, x_mm: 0, y_mm: 0 };
  const service = toolService();
  service.table = { ...service.table, deviations: [{ ...measured, ...change }] };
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
  return <ToolsView sendCommand={sendCommand} status={status} toolTable={toolTable} />;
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

  it('SAFETY: rollt jede Absage beim Speichern ins Bild', async () => {
    // Sie stand auf einem niedrigen Bildschirm unter den Knöpfen, und „Werkzeug speichern“ tat
    // scheinbar nichts (B-313).
    const seen = vi.spyOn(Element.prototype, 'scrollIntoView');
    const service = toolService();
    render(<View sendCommand={service.sendCommand} />);
    await loaded();
    press('T1');
    press(de.tools.edit);
    type(de.tools.number, '2');
    // Auch die zweite gleiche: Vielleicht hat er inzwischen wieder nach oben gerollt.
    for (const times of [1, 2]) {
      press(de.tools.save);
      expect(seen).toHaveBeenCalledTimes(times);
      expect(seen.mock.contexts.at(-1)).toHaveTextContent('T2 gibt es schon.');
    }
    type(de.tools.number, '1');
    service.sendCommand.mockResolvedValueOnce(rejectedResponse('x', 'table_outdated'));
    press(de.tools.save);
    expect(await screen.findByRole('alert')).toHaveTextContent(de.commandReasons.table_outdated);
    expect(seen.mock.contexts.at(-1)).toHaveTextContent(de.commandReasons.table_outdated);
    seen.mockRestore();
  });

  it('SAFETY: speichert auf einer langsamen Leitung nicht zweimal', async () => {
    // Der zweite Druck kam zu spät und wurde abgelehnt. In Rot stand da, die Tabelle habe sich
    // geändert, dabei war alles gespeichert (B-317).
    const service = deviating();
    render(<View sendCommand={service.sendCommand} />);
    await loaded();
    let answer: (response: CommandResponse) => void = () => undefined;
    const slow = () =>
      service.sendCommand.mockImplementationOnce(() => new Promise((done) => (answer = done)));
    const arrives = () =>
      act(async () => answer({ ...acceptedResponse('x'), data: { ...service.table } }));

    press(de.tools.compare);
    slow();
    press(de.tools.keepTable);
    expect(button(de.tools.keepTable)).toBeDisabled();
    expect(button(de.tools.takeOver)).toBeDisabled();
    service.table = { ...service.table, checksum: 'c9', deviations: [] };
    await arrives();
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();

    press('T1');
    press(de.tools.edit);
    slow();
    press(de.tools.save);
    expect(button(de.tools.save)).toBeDisabled();
    // Ein anderer Dialog hat damit nichts zu tun.
    press(de.common.cancel);
    press(de.tools.create);
    expect(button(de.tools.save)).toBeEnabled();
    press(de.common.cancel);
    await arrives();
    // Nach einer Absage geht es noch einmal.
    press('T1');
    press(de.tools.edit);
    service.sendCommand.mockResolvedValueOnce(rejectedResponse('x', 'busy'));
    press(de.tools.save);
    await screen.findByRole('alert');
    expect(button(de.tools.save)).toBeEnabled();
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
    const tools = [{ ...mill, comment: 'Aktualisierter Fräser' }];
    service.table = { ...service.table, checksum: 'c2', tools };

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

describe('Womit LinuxCNC rechnet', () => {
  it('SAFETY: steht neben der Tabelle, wenn es etwas anderes ist', async () => {
    // Die Tabelle zeigte weiter 12,5 mm. Wer das nächste Werkzeug danach einstellte, lag 50 mm daneben.
    render(<View sendCommand={deviating().sendCommand} />);
    await loaded();
    expect(screen.getByText(/rechnet bei T2 mit anderen Maßen/)).toBeInTheDocument();
    const [, , row] = screen.getAllByRole('row');
    expect(row).toHaveTextContent('T2Bohrer612,5 gilt: 624Bohrer');
  });

  it('lässt sich übernehmen, oder es gilt wieder die Tabelle', async () => {
    const service = deviating();
    render(<View sendCommand={service.sendCommand} />);
    await loaded();
    press(de.tools.compare);
    const [, row] = within(screen.getByRole('dialog')).getAllByRole('row');
    expect(row).toHaveTextContent('T2Länge 12,5, Durchmesser 6Länge 62, Durchmesser 6');
    expect(screen.queryByText(de.tools.sideDropped)).not.toBeInTheDocument();
    // SAFETY: Mit den Maßen der Tabelle führe das nächste Programm um den Unterschied zu tief (B-311).
    expect(screen.getByRole('dialog')).toHaveTextContent(
      'Wer die der Tabelle nimmt, setzt Z danach neu.',
    );
    press('Maße von LinuxCNC');
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    expect(service.updates()).toEqual([[mill, { ...drill, length_mm: 62 }]]);
    expect(screen.queryByText(/mit anderen Maßen/)).not.toBeInTheDocument();
    cleanup();

    const other = deviating({ x_mm: 0.1 });
    render(<View sendCommand={other.sendCommand} />);
    await loaded();
    press(de.tools.compare);
    expect(screen.getByText(de.tools.sideDropped)).toBeInTheDocument();
    press('Maße der Tabelle');
    await waitFor(() => expect(other.updates()).toEqual([[mill, drill]]));
  });
});

describe('Solange LinuxCNC anders rechnet', () => {
  it('SAFETY: ist zuerst zu entscheiden, welche Maße gelten', async () => {
    // Beim Anlegen von T5 ging die alte Länge von T2 mit, und die gemessene war weg.
    const service = toolService();
    const deviations = [{ tool: 2, length_mm: 62, diameter_mm: 6, x_mm: 0, y_mm: 0 }];
    service.table = { ...service.table, deviations };
    render(<View sendCommand={service.sendCommand} />);
    await loaded();
    press('T1');
    for (const key of [de.tools.create, de.tools.edit, de.tools.delete]) {
      press(key);
      expect(screen.getByRole('dialog', { name: de.tools.deviationsTitle })).toBeInTheDocument();
      press(de.common.cancel);
    }
    press(de.tools.create);
    press(de.tools.takeOver);
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    press(de.tools.create);
    expect(screen.getByRole('dialog', { name: de.tools.createTitle })).toBeInTheDocument();
  });
});

describe('Zwei Geräte', () => {
  it('SAFETY: speichern gegen die Tabelle, die der Bediener vor sich hatte', async () => {
    // Am anderen Gerät hat jemand T1 berichtigt. Wer hier T2 ändert, darf das nicht zurücksetzen.
    const service = toolService();
    const rendered = render(<View sendCommand={service.sendCommand} />);
    await loaded();
    press('T2');
    press(de.tools.edit);
    service.table = {
      ...service.table,
      checksum: 'c9',
      tools: [{ ...mill, length_mm: 60 }, drill],
    };
    const status = { ...baseStatus, tool_table_checksum: 'd'.repeat(64) };
    rendered.rerender(<View sendCommand={service.sendCommand} status={status} />);
    await screen.findByText('60');
    const message = 'Die Werkzeugtabelle hat sich inzwischen geändert.';
    service.sendCommand.mockResolvedValueOnce(rejectedResponse('x', 'table_outdated', message));
    press(de.tools.save);
    expect(await screen.findByRole('alert')).toHaveTextContent(message);
    const params = () => service.sendCommand.mock.lastCall![1];
    expect(params()).toMatchObject({ based_on: 'c1', tools: [mill, drill] });
    // Noch einmal geöffnet, zählt die neue.
    press(de.common.cancel);
    press(de.tools.edit);
    press(de.tools.save);
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    expect(params()).toMatchObject({ based_on: 'c9' });
    expect(service.table.tools[0]).toMatchObject({ tool: 1, length_mm: 60 });
  });

  it.each([
    [de.tools.edit, de.tools.save, [mill, { ...drill, length_mm: 41 }]],
    [de.tools.delete, de.tools.deleteConfirm, [mill]],
  ])(
    'SAFETY: lassen den Dialog „%s“ offen, auch wenn es das Werkzeug nicht mehr gibt',
    async (key, done, tools) => {
      // Er verschwand mitsamt der getippten Länge und kam von selbst wieder, sobald es neu angelegt war.
      const service = toolService();
      const rendered = render(<View sendCommand={service.sendCommand} />);
      await loaded();
      press('T2');
      press(key);
      if (key === de.tools.edit) type('Länge (mm)', '41');
      service.table = { ...service.table, checksum: 'c9', tools: [mill] };
      const status = { ...baseStatus, tool_table_checksum: 'd'.repeat(64) };
      rendered.rerender(<View sendCommand={service.sendCommand} status={status} />);
      await waitFor(() => expect(screen.queryByText('Bohrer', { selector: 'td' })).toBeNull());
      press(done);
      await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
      // Der Service lehnt es ab, weil sich die Tabelle geändert hat. Stillschweigend geht nichts verloren.
      const update = service.sendCommand.mock.calls.find(([name]) => name === 'tool.table.update')!;
      expect(update[1]).toEqual({ based_on: 'c1', tools });
    },
  );

  it.each([
    ['Was steckt?', 'So ist es'],
    ['Bezugshöhe', 'Höhe merken'],
  ])(
    'SAFETY: eine späte Antwort auf „%s“ schließt nicht den nächsten Dialog',
    async (key, confirm) => {
      const service = toolService();
      render(<View sendCommand={service.sendCommand} />);
      await loaded();
      press(key);
      const dialog = within(screen.getByRole('dialog'));
      const nothing = dialog.queryByRole('button', { name: 'nichts' });
      if (nothing !== null) fireEvent.click(nothing);
      let answer: (response: CommandResponse) => void = () => undefined;
      service.sendCommand.mockReturnValueOnce(new Promise((resolve) => (answer = resolve)));
      press(confirm);
      press(de.common.cancel);
      press(de.tools.create);
      type('Nummer', '7');
      await act(async () => answer(acceptedResponse('x')));
      expect(screen.getByLabelText('Nummer')).toHaveValue('7');
    },
  );
});

describe('Was in der Spindel steckt', () => {
  const tool = (change: Partial<NonNullable<StatusData['tool']>>) => ({
    ...baseStatus,
    tool: { ...baseStatus.tool, ...change },
  });
  const choices = () =>
    within(screen.getByRole('group', { name: de.tools.lookedUp }))
      .getAllByRole('button')
      .map(({ textContent }) => textContent);

  it('SAFETY: sagt der Bediener, ohne Vorschlag und mit einem Druck', async () => {
    // In MDI waren es zwei Zeilen. Wer die zweite vergaß, fuhr um die ganze Länge zu tief.
    const { sendCommand } = toolService();
    render(<View sendCommand={sendCommand} />);
    await loaded();
    press('T2');
    press(de.tools.whatIsInKey);
    expect(screen.getByRole('dialog')).toHaveTextContent('Laut Steuerung steckt T1.');
    expect(choices()).toEqual(['T2', 'T1', 'nichts']);
    expect(button(de.tools.tell)).toBeDisabled();
    // Gesagt wird, was er antippt, und nicht, was in der Tabelle ausgewählt ist.
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'T1' }));
    sendCommand.mockResolvedValueOnce(rejectedResponse('x', 'not_executed', 'Probe'));
    press(de.tools.tell);
    expect(await screen.findByRole('alert')).toHaveTextContent('Probe');
    press(de.tools.tell);
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    expect(sendCommand).toHaveBeenLastCalledWith('tool.set_in_spindle', { tool: 1 });
  });

  it('nennt nach einem Neustart, was zuletzt steckte, und nach einem Abbruch alle', async () => {
    const restarted = tool({ number: 0, confirmed: false, last_number: 2 });
    const { sendCommand } = toolService();
    const { rerender } = render(<View sendCommand={sendCommand} status={restarted} />);
    await loaded();
    expect(screen.getByText('zuletzt gesteckt').closest('tr')).toHaveTextContent('T2');
    press(de.tools.whatIsInKey);
    expect(screen.getByRole('dialog')).toHaveTextContent('Zuletzt steckte T2.');
    expect(choices()).toEqual(['T2', 'nichts']);
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'nichts' }));
    press(de.tools.tell);
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    expect(sendCommand).toHaveBeenLastCalledWith('tool.set_in_spindle', { tool: 0 });

    for (const [change, says] of [
      [{ number: 0, confirmed: false }, de.tools.neverTold],
      [{ number: 0 }, 'Laut Steuerung ist die Spindel leer.'],
      [{ number: 1, doubtful_numbers: [2, 0] }, de.tools.changeAborted],
    ] as const) {
      rerender(<View sendCommand={sendCommand} status={tool({ ...change } as never)} />);
      press(de.tools.whatIsInKey);
      expect(screen.getByRole('dialog')).toHaveTextContent(says);
      press(de.common.cancel);
    }
  });

  it('lässt sich nur sagen, solange es geht', async () => {
    const { sendCommand } = toolService();
    const { rerender } = render(<View sendCommand={sendCommand} />);
    await loaded();
    press(de.tools.whatIsInKey);
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'nichts' }));
    rerender(<View sendCommand={sendCommand} status={{ ...baseStatus, activity: 'program' }} />);
    expect(button(de.tools.tell)).toBeDisabled();
    expect(screen.getByRole('dialog')).toHaveTextContent(de.tools.notNow);
    rerender(<View sendCommand={sendCommand} status={withoutField('tool')} />);
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(button(de.tools.whatIsInKey)).toBeDisabled();
    // Kommt die Steuerung wieder, kommt nicht auch noch der Dialog von vorhin.
    rerender(<View sendCommand={sendCommand} />);
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it('SAFETY: bleibt zur Wahl, auch wenn das andere Gerät etwas anderes sagt', async () => {
    // Dort hieß es inzwischen „nichts“. T2 verschwand hier vom Bildschirm und wurde trotzdem gesagt.
    const { sendCommand } = toolService();
    const restarted = tool({ number: 0, confirmed: false, last_number: 2 });
    const { rerender } = render(<View sendCommand={sendCommand} status={restarted} />);
    await loaded();
    press(de.tools.whatIsInKey);
    const key = () => within(screen.getByRole('dialog')).getByRole('button', { name: 'T2' });
    fireEvent.click(key());
    rerender(<View sendCommand={sendCommand} status={tool({ number: 0, last_number: 0 })} />);
    expect(choices()).toEqual(['T2', 'nichts']);
    expect(key()).toHaveAttribute('aria-pressed', 'true');
    press(de.tools.tell);
    expect(sendCommand).toHaveBeenLastCalledWith('tool.set_in_spindle', { tool: 2 });
  });
});

describe('Werkzeuglänge', () => {
  const reference = { tool: 0, set_at: '2026-12-30T08:15:00Z' };
  const answer = (length_mm: unknown) => ({
    ...acceptedResponse('x'),
    data: { length_mm, reference },
  });

  it('SAFETY: rechnet der Service, und die Oberfläche sagt, wogegen', async () => {
    // Früher rechnete sie selbst, im gerade gewählten Koordinatensystem (B-41, B-118).
    const { sendCommand } = toolService();
    render(<View sendCommand={sendCommand} />);
    await loaded();
    press('T1');
    press(de.tools.edit);
    const length = screen.getByLabelText(de.tools.length);
    sendCommand.mockResolvedValueOnce(answer(45.2));
    press(de.tools.touchOff);
    await waitFor(() => expect(length).toHaveValue('45.2'));
    expect(sendCommand).toHaveBeenLastCalledWith('tool.length_from_position', {});
    const note = screen.getByRole('status');
    expect(note).toHaveTextContent('45,2 mm, gerechnet gegen die Bezugshöhe von');
    expect(note).toHaveTextContent('mit der leeren Spindel');

    // Kommt keine Länge, bleibt stehen, was dasteht.
    for (const [response, says] of [
      [rejectedResponse('x', 'not_available', 'Das ergäbe eine Länge von -3 mm.'), 'von -3 mm'],
      [answer(null), de.localErrors.invalidServiceResponse],
    ] as const) {
      sendCommand.mockResolvedValueOnce(response);
      press(de.tools.touchOff);
      await waitFor(() => expect(screen.getByRole('dialog')).toHaveTextContent(says));
      expect(length).toHaveValue('45.2');
    }
    sendCommand.mockRejectedValueOnce(new Error('weg'));
    press(de.tools.touchOff);
    await screen.findByText(new RegExp(de.localErrors.connectionLost));
  });

  it('SAFETY: rollt die Antwort in Sicht und überschreibt keine Länge, die jemand inzwischen tippt', async () => {
    // Auf 1024 × 600 stand die Absage unter den Knöpfen, und daneben unverändert die alte Länge.
    const seen = vi.spyOn(Element.prototype, 'scrollIntoView');
    const { sendCommand } = toolService();
    render(<View sendCommand={sendCommand} />);
    await loaded();
    press('T1');
    press(de.tools.edit);
    expect(seen).not.toHaveBeenCalled();
    let respond: (response: CommandResponse) => void = () => undefined;
    sendCommand.mockReturnValueOnce(new Promise((resolve) => (respond = resolve)));
    press(de.tools.touchOff);
    type('Länge (mm)', '61,5');
    await act(async () => respond(answer(33.3)));
    expect(screen.getByLabelText('Länge (mm)')).toHaveValue('61,5');
    expect(seen.mock.contexts.at(-1)).toHaveTextContent('33,3 mm');
    for (const why of ['Das ergäbe -3 mm.', 'Das ergäbe -4 mm.']) {
      sendCommand.mockResolvedValueOnce(rejectedResponse('x', 'not_available', why));
      press(de.tools.touchOff);
      await screen.findByText(new RegExp(why));
      expect(seen.mock.contexts.at(-1)).toHaveTextContent(why);
    }
    seen.mockRestore();
  });

  it.each([
    ['es keine Bezugshöhe gibt', { length_reference: null }, de.tools.noHeight],
    [
      'eine Achse nicht referenziert ist',
      { homed: { x: true, y: true, z: false } },
      de.tools.notNow,
    ],
    ['etwas fährt', { activity: 'moving' as const }, de.tools.notNow],
  ])('SAFETY: kommt nicht aus der Position, wenn %s', async (_case, change, reason) => {
    const { sendCommand } = toolService();
    const { rerender } = render(<View sendCommand={sendCommand} />);
    await loaded();
    press('T1');
    press(de.tools.edit);
    expect(button(de.tools.touchOff)).toBeEnabled();
    rerender(<View sendCommand={sendCommand} status={{ ...baseStatus, ...change }} />);
    expect(button(de.tools.touchOff)).toBeDisabled();
    expect(screen.getByRole('dialog')).toHaveTextContent(reason);
  });

  it('SAFETY: braucht eine Bezugshöhe, die mit dem genannten Werkzeug gesetzt ist', async () => {
    const { sendCommand } = toolService();
    const { rerender } = render(<View sendCommand={sendCommand} />);
    await loaded();
    press(de.tools.heightKey);
    expect(screen.getByRole('dialog')).toHaveTextContent('Berührt T1 jetzt den festen Punkt?');
    expect(screen.getByRole('dialog')).toHaveTextContent('mit der leeren Spindel');
    sendCommand.mockResolvedValueOnce(rejectedResponse('x', 'wrong_tool', 'Laut Steuerung T2.'));
    press(de.tools.rememberHeight);
    expect(await screen.findByRole('alert')).toHaveTextContent('Laut Steuerung T2.');
    press(de.tools.rememberHeight);
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    expect(sendCommand).toHaveBeenLastCalledWith('tool.length_reference.set', { tool: 1 });

    // Weiß niemand, was steckt, wäre seine Länge in jeder gemessenen.
    const empty = { ...baseStatus.tool, number: 0 };
    for (const [tool, says] of [
      [empty, 'Berührt die leere Spindel jetzt den festen Punkt?'],
      [{ ...empty, confirmed: false }, de.tools.tellFirst],
      [{ ...empty, doubtful_numbers: [2] }, de.tools.tellFirst],
    ] as const) {
      const status = { ...baseStatus, length_reference: null, tool } as StatusData;
      rerender(<View sendCommand={sendCommand} status={status} />);
      press(de.tools.heightKey);
      expect(screen.getByRole('dialog')).toHaveTextContent(says);
      expect(screen.getByRole('dialog')).toHaveTextContent(de.tools.noHeight);
      expect(button(de.tools.rememberHeight).hasAttribute('disabled')).toBe(
        says === de.tools.tellFirst,
      );
      press(de.common.cancel);
    }
  });

  it('SAFETY: sagt, wenn Z inzwischen verfahren ist, und wartet damit kurz', async () => {
    // Ein anderes Fenster fuhr Z 10 mm hoch, und jedes danach gemessene Werkzeug war 10 mm zu kurz
    // (B-312).
    const { sendCommand } = toolService();
    const at = (z: number) => {
      const position = { ...baseStatus.position, machine: { x: 10, y: 20, z } };
      return <View sendCommand={sendCommand} status={{ ...baseStatus, position }} />;
    };
    const { rerender } = render(at(-60));
    await loaded();
    pressGuard.quietMs = 700;
    vi.useFakeTimers();
    press(de.tools.heightKey);
    act(() => vi.advanceTimersByTime(800));
    rerender(at(-60.01));
    expect(screen.queryByText(de.tools.heightMoved)).not.toBeInTheDocument();
    expect(button(de.tools.rememberHeight)).toBeEnabled();
    rerender(at(-50));
    expect(screen.getByText(de.tools.heightMoved)).toBeInTheDocument();
    expect(button(de.tools.rememberHeight)).toBeDisabled();
    act(() => vi.advanceTimersByTime(800));
    expect(button(de.tools.rememberHeight)).toBeEnabled();
    press(de.common.cancel);

    // Beim Messen gegen sie genauso: Zwei Millisekunden nach dem Halt nahm die Taste die Länge von
    // dort, und der Hinweis lag unter den Knöpfen. Im Feld stand 1 mm zu viel (B-320).
    press('T1');
    press(de.tools.edit);
    act(() => vi.advanceTimersByTime(800));
    expect(screen.queryByText(de.tools.heightMoved)).not.toBeInTheDocument();
    for (const [z, length] of [
      [-40, 33.3],
      [-39, 34.3],
    ] as const) {
      expect(button(de.tools.touchOff)).toBeEnabled();
      rerender(at(z));
      expect(screen.getByText(de.tools.heightMoved)).toBeInTheDocument();
      expect(button(de.tools.touchOff)).toBeDisabled();
      act(() => vi.advanceTimersByTime(800));
      sendCommand.mockResolvedValueOnce(answer(length));
      press(de.tools.touchOff);
      await act(async () => undefined);
      // Bis die Länge dasteht. Fährt Z danach noch einmal, gilt es wieder.
      expect(screen.queryByText(de.tools.heightMoved)).not.toBeInTheDocument();
      expect(screen.getByLabelText('Länge (mm)')).toHaveValue(String(length));
    }
  });

  it('SAFETY: rollt auch in den anderen Dialogen ins Bild, was jemand lesen muss', async () => {
    // Auf kleinen Bildschirmen stand es unter den Knöpfen, und sie taten scheinbar nichts (B-321).
    const seen = vi.spyOn(Element.prototype, 'scrollIntoView');
    const service = deviating();
    const { rerender } = render(<View sendCommand={service.sendCommand} />);
    await loaded();
    const refuses = async (why: string, ...keys: string[]) => {
      service.sendCommand.mockResolvedValueOnce(rejectedResponse('x', 'busy', why));
      const dialog = within(screen.getByRole('dialog'));
      keys.forEach((name) => fireEvent.click(dialog.getByRole('button', { name })));
      await screen.findByText(why);
      expect(seen.mock.contexts.at(-1)).toHaveTextContent(why);
    };
    for (const why of ['Es fährt gerade.', 'Es fährt noch.']) {
      if (why.endsWith('gerade.')) press(de.tools.compare);
      await refuses(why, de.tools.takeOver);
    }
    press(de.common.cancel);
    press(de.tools.whatIsInKey);
    await refuses('Es fährt schon wieder.', 'T1', de.tools.tell);
    press(de.common.cancel);
    press(de.tools.heightKey);
    await refuses('Es fährt immer noch.', de.tools.rememberHeight);
    // Auch beim zweiten Mal: Vielleicht hat er inzwischen weitergerollt.
    for (const z of [-1, -2]) {
      seen.mockClear();
      const position = { ...baseStatus.position, machine: { x: 10, y: 20, z } };
      rerender(<View sendCommand={service.sendCommand} status={{ ...baseStatus, position }} />);
      expect(seen.mock.contexts.at(-1)).toHaveTextContent(de.tools.heightMoved);
    }
    seen.mockRestore();
  });

  const { probe, toolsetter } = baseStatus.probing;
  const { kinds } = de.probing;
  it.each([
    ['beide', { probe, toolsetter }, [kinds.tool_length, kinds.calibrate_toolsetter]],
    ['beide', { probe, toolsetter }, [kinds.calibrate_length, kinds.calibrate_tip]],
    ['nur den Messtaster', { probe: null, toolsetter }, [kinds.tool_length]],
    ['nur den Taster', { probe, toolsetter: null }, [kinds.calibrate_tip]],
  ])('misst mit dem, was es gibt: %s', async (_case, feelers, offered) => {
    const probing = { ...baseStatus.probing, ...feelers };
    render(<View sendCommand={toolService().sendCommand} status={{ ...baseStatus, probing }} />);
    await loaded();
    press(de.tools.measure);
    for (const name of offered) expect(button(name)).toBeInTheDocument();
    if (feelers.toolsetter === null) {
      expect(screen.queryByRole('button', { name: kinds.tool_length })).not.toBeInTheDocument();
    }
    if (feelers.probe === null) {
      expect(screen.queryByRole('button', { name: kinds.calibrate_tip })).not.toBeInTheDocument();
    }
  });

  it('sagt, warum sich nichts messen lässt, wenn es weder den einen noch den anderen gibt', async () => {
    const probing = { ...baseStatus.probing, probe: null, toolsetter: null };
    render(<View sendCommand={toolService().sendCommand} status={{ ...baseStatus, probing }} />);
    await loaded();
    expect(button(new RegExp(de.tools.measure))).toHaveTextContent(de.probing.missing);
    fireEvent.click(button(new RegExp(de.tools.measure)));
    expect(screen.getByRole('dialog')).toHaveTextContent(de.probing.why.neither);
    press(de.dialog.close);
    cleanup();
    render(<View sendCommand={toolService().sendCommand} status={withoutField('probing')} />);
    await loaded();
    expect(button(de.tools.measure)).toBeDisabled();
  });

  /** T1 ist eben gemessen. */
  const measured = (status = baseStatus) =>
    withResult({ kind: 'tool_length', length_mm: 40.25, spot: null, tool: 1 }, status);

  it('trägt die gemessene Länge ein und lässt alle anderen Werkzeuge, wie sie sind', async () => {
    const service = toolService();
    const { rerender } = render(<View sendCommand={service.sendCommand} />);
    await loaded();
    press(de.tools.measure);
    press(kinds.tool_length);
    rerender(<View sendCommand={service.sendCommand} status={measured()} />);
    press(de.probing.save);
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    expect(service.updates()).toEqual([[drill, { ...mill, length_mm: 40.25 }]]);
    expect(service.sendCommand).toHaveBeenCalledWith(
      'tool.table.update',
      expect.objectContaining({ based_on: 'c1' }),
    );
  });

  it('SAFETY: sagt, warum sie nicht eingetragen ist, und bleibt dabei offen', async () => {
    const service = toolService();
    const { rerender } = render(<View sendCommand={service.sendCommand} />);
    await loaded();
    press(de.tools.measure);
    rerender(<View sendCommand={service.sendCommand} status={measured()} />);
    service.sendCommand.mockResolvedValue(rejectedResponse('x', 'table_outdated', 'Zu alt.'));
    press(de.probing.save);
    expect(await screen.findByText('Zu alt.')).toBeInTheDocument();
    expect(screen.getByRole('dialog')).toHaveTextContent('40,25 mm');
  });

  it('SAFETY: vor dem Messen entscheidet er, welche Maße gelten', async () => {
    render(<View sendCommand={deviating().sendCommand} />);
    await loaded();
    press(de.tools.measure);
    expect(screen.getByRole('dialog', { name: de.tools.deviationsTitle })).toBeInTheDocument();
  });

  it('kennt den Taster als Art eines Werkzeugs', async () => {
    render(<View sendCommand={toolService([{ ...mill, type: 'probe' }]).sendCommand} />);
    expect(await screen.findByRole('cell', { name: 'Taster' })).toBeInTheDocument();
  });
});
