import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import type { StatusFields } from '../src/api/protocol';
import type { ZeroChange, ZeroHistory } from '../src/api/zero-history';
import { OriginsDialog } from '../src/features/setup/origins-dialog';
import type { CommandSender } from '../src/features/setup/use-continuous-jog';
import { de } from '../src/i18n/de';
import { acceptedResponse, rejectedResponse } from './fixtures';

afterEach(cleanup);

const before = { x: 10, y: 20, z: -30, rotation_deg: 0 };
const accident: ZeroChange = {
  id: 17,
  at: '2026-12-30T08:15:00Z',
  cause: { kind: 'button', detail: null },
  place: 'g54',
  before,
  after: { ...before, x: 42.5 },
  can_be_taken_back: true,
};
const typed: ZeroChange = {
  ...accident,
  id: 16,
  cause: { kind: 'mdi', detail: 'G10 L2 P1 X10 R5' },
  before: { ...before, x: 9, rotation_deg: 5 },
  after: before,
  can_be_taken_back: false,
};
const origins: StatusFields['origins'] = {
  history_checksum: 'e'.repeat(64),
  systems: [
    { wcs: 'g54', zero: accident.after, program: 'platte.ngc' },
    { wcs: 'g55', zero: { x: 1, y: 2, z: 3, rotation_deg: 1.5 }, program: null },
  ],
};

function service(history: ZeroHistory | null) {
  return vi.fn<CommandSender>().mockImplementation(() =>
    Promise.resolve({
      ...acceptedResponse('x'),
      data: { ...history } as Record<string, unknown>,
    }),
  );
}

const dialog = (
  sendCommand: CommandSender,
  props: Partial<Parameters<typeof OriginsDialog>[0]> = {},
) => (
  <OriginsDialog
    active="g54"
    canTakeBack
    onClose={() => undefined}
    origins={origins}
    sendCommand={sendCommand}
    {...props}
  />
);

describe('Nullpunkte', () => {
  it('zeigen jedes benutzte System mit seinem letzten Programm und was sich geändert hat', async () => {
    render(dialog(service({ changes: [accident, typed], problem: null })));
    const rows = screen.getAllByRole('row').map(({ textContent }) => textContent);
    expect(rows).toEqual([
      'SystemXYZletztes Programm',
      'G54gilt42,520-30platte.ngc',
      'G55123keines, um 1,5° gedreht',
    ]);
    const entries = await screen.findAllByRole('listitem');
    expect(entries[0]).toHaveTextContent('G54 X von 10 auf 42,5');
    expect(entries[0]).toHaveTextContent('am Bildschirm gesetzt');
    expect(entries[1]).toHaveTextContent('G54 X von 9 auf 10, Drehung von 5° auf 0°');
    expect(entries[1]).toHaveTextContent('in MDI mit „G10 L2 P1 X10 R5“');
  });

  it('SAFETY: nehmen eine Änderung erst nach einer Rückfrage zurück, die die alten Werte nennt', async () => {
    const sendCommand = service({ changes: [accident, typed], problem: null });
    render(dialog(sendCommand));
    // Nur, solange noch gilt, was sie gesetzt hat.
    fireEvent.click(await screen.findByRole('button', { name: 'Zurücknehmen' }));
    const question = within(screen.getByRole('dialog', { name: 'Zurücknehmen' }));
    // Y und Z kommen nicht zurück. Vielleicht hat sie seither jemand gesetzt.
    expect(question.getByText(/G54 wieder bei X 10\. Alles andere bleibt/)).toBeInTheDocument();
    expect(sendCommand).toHaveBeenCalledTimes(1);
    // SAFETY: Bei einer alten Änderung hat er weit hinabgerollt, und die Absage steht darüber (B-321).
    const seen = vi.spyOn(Element.prototype, 'scrollIntoView');
    const refusal = rejectedResponse('x', 'not_available', 'Inzwischen gilt etwas anderes.');
    sendCommand.mockResolvedValueOnce(refusal);
    fireEvent.click(question.getByRole('button', { name: 'Zurücknehmen' }));
    expect(sendCommand).toHaveBeenLastCalledWith('wcs.take_back', { change: 17 });
    expect(await screen.findByRole('alert')).toHaveTextContent('Inzwischen gilt etwas anderes.');
    expect(seen.mock.contexts.at(-1)).toHaveTextContent('Inzwischen gilt etwas anderes.');
    seen.mockRestore();
  });

  it('nennen in der Rückfrage auch eine Drehung, die zurückgeht', async () => {
    const turned = { ...typed, can_be_taken_back: true };
    render(dialog(service({ changes: [turned], problem: null })));
    fireEvent.click(await screen.findByRole('button', { name: 'Zurücknehmen' }));
    expect(screen.getByText(/G54 wieder bei X 9, Drehung 5°\./)).toBeInTheDocument();
  });

  it('nehmen nichts zurück, solange es laut Status nicht geht', async () => {
    const sendCommand = service({ changes: [accident], problem: null });
    const { rerender } = render(dialog(sendCommand));
    fireEvent.click(await screen.findByRole('button', { name: 'Zurücknehmen' }));
    rerender(dialog(sendCommand, { canTakeBack: false }));
    for (const key of screen.getAllByRole('button', { name: 'Zurücknehmen', hidden: true })) {
      expect(key).toBeDisabled();
    }
  });

  it('holen den Verlauf neu, sobald es einen neuen gibt', async () => {
    const sendCommand = service({ changes: [], problem: null });
    const { rerender } = render(dialog(sendCommand));
    expect(await screen.findByText(de.origins.nothing)).toBeInTheDocument();
    rerender(dialog(sendCommand));
    await act(() => new Promise((done) => setTimeout(done, 20)));
    expect(sendCommand).toHaveBeenCalledTimes(1);
    rerender(dialog(sendCommand, { origins: { ...origins, history_checksum: 'f'.repeat(64) } }));
    await waitFor(() => expect(sendCommand).toHaveBeenCalledTimes(2));
  });

  it('SAFETY: sagen, wenn sich gerade nichts festhalten lässt oder der Verlauf nicht zu lesen ist', async () => {
    const problem = 'Der Arbeitsspeicher ist voll.';
    render(dialog(service({ changes: [accident], problem })));
    expect(await screen.findByRole('alert')).toHaveTextContent(problem);
    cleanup();

    const broken = { changes: [{ ...accident, place: 'g53' }], problem: null } as never;
    render(dialog(service(broken)));
    expect(await screen.findByRole('alert')).toHaveTextContent(
      de.localErrors.invalidServiceResponse,
    );
    cleanup();

    const sendCommand = service(null).mockRejectedValueOnce(new Error('weg'));
    render(dialog(sendCommand, { origins: undefined }));
    expect(screen.getByText(de.setup.zeroUnknown)).toBeInTheDocument();
    expect(await screen.findByRole('alert')).toHaveTextContent(de.localErrors.connectionLost);
  });
});
