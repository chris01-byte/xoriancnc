import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import {
  mesaBoards,
  type ControllerDetection,
  type ProfileActivation,
  type ProfileApi,
  type ProfileDescriptor,
  type ProfileValidation,
  type ProfileWarning,
} from '../src/api/profile-api';
import type { ProfileActivationStatus } from '../src/api/protocol';
import type { CommandSender } from '../src/features/setup/use-continuous-jog';
import { de } from '../src/i18n/de';
import { ConfigurationView } from '../src/views/configuration-view';
import { baseStatus } from './fixtures';

const profileToml = `[machine]
name = "Simulator"
type = "mill"
units = "mm"

[controller]
type = "sim"
`;

afterEach(cleanup);

describe('ConfigurationView', () => {
  it('blockiert den nächsten Assistentenschritt bei ungültigem Profilnamen', async () => {
    const api = fakeApi();
    render(<ConfigurationView api={api} sendCommand={acceptedCommand} status={baseStatus} />);

    await screen.findByText('sim');
    fireEvent.change(screen.getByLabelText(de.configuration.profileName), {
      target: { value: '1' },
    });
    fireEvent.click(screen.getByRole('button', { name: de.configuration.next }));

    expect(
      await screen.findByText(new RegExp(de.configuration.invalid.replace('.', '\\.'))),
    ).toBeInTheDocument();
    expect(screen.getByText('1/6')).toBeInTheDocument();
  });

  it('zeigt den Diff im Expertenmodus vor der Aktivierung', async () => {
    const api = fakeApi();
    render(<ConfigurationView api={api} sendCommand={acceptedCommand} status={baseStatus} />);

    await screen.findByText('sim');
    fireEvent.click(screen.getByRole('button', { name: de.configuration.expert }));
    const editor = screen.getByRole('textbox', { name: de.configuration.expert });
    fireEvent.change(editor, { target: { value: `${profileToml}# geaendert\n` } });

    expect(screen.getByText(de.configuration.diff)).toBeInTheDocument();
    expect(
      screen.getByText(
        (_, element) =>
          element?.tagName === 'PRE' && element.textContent?.includes('+ # geaendert') === true,
      ),
    ).toBeInTheDocument();
  });

  it('SAFETY: lässt im Expertenmodus jedes Zeichen stehen', async () => {
    // Aus einem Profil für eine Karte wurde still eines für den Simulator, samt „gültig“.
    const saved: string[] = [];
    const api = {
      ...fakeApi(),
      save: (name: string, text: string) => {
        saved.push(text);
        return Promise.resolve({ name, draft: true, active: false });
      },
    };
    render(<ConfigurationView api={api} sendCommand={acceptedCommand} status={baseStatus} />);
    await screen.findByText('sim');
    fireEvent.click(button(de.configuration.expert));
    const text = `# Meine Fräse
[machine]
name = "Meine \\"Große\\""  # mit Kommentar

[ controller ]
type = 'mesa'
board = "7i95"
ip = "10.0.0.5"
`;
    const editor = screen.getByRole('textbox', { name: de.configuration.expert });
    fireEvent.change(editor, { target: { value: text } });
    fireEvent.click(button(de.configuration.validate));
    await screen.findByText(de.configuration.valid);
    expect(saved).toEqual([text]);
    // SAFETY: Das Ergebnis galt dem Text von eben, nicht dem nächsten.
    fireEvent.change(editor, { target: { value: `${text}# neu` } });
    expect(screen.queryByText(de.configuration.valid)).not.toBeInTheDocument();

    // Der Assistent zeigt, was im Text steht, und ändert nur, was jemand dort ändert.
    fireEvent.click(button(de.configuration.wizard));
    const machineName = screen.getByLabelText(de.configuration.machineName);
    expect(machineName).toHaveValue('Meine "Große"');
    fireEvent.change(machineName, { target: { value: 'Neu' } });
    fireEvent.click(button(de.configuration.next));
    await screen.findByText('2/6');
    expect(button(de.configuration.boards['7i95'])).toHaveAttribute('aria-pressed', 'true');
    expect(screen.getByLabelText(de.configuration.mesaIp)).toHaveValue('10.0.0.5');
    expect(saved.at(-1)).toBe(`${text.replace(/name = .*/, 'name = "Neu"')}# neu`);
  });

  it('fordert vor dem Richtungstest eine zusätzliche Bestätigung an', async () => {
    const api = fakeApi();
    const sendCommand = vi.fn<CommandSender>().mockImplementation(acceptedCommand);
    const view = (activation: ProfileActivationStatus | null) => (
      <ConfigurationView
        activation={activation}
        api={api}
        sendCommand={sendCommand}
        status={baseStatus}
      />
    );
    const { rerender } = render(view(null));

    await screen.findByText('sim');
    await activateDraft(api);
    const name = api.activate.mock.calls[0]?.[0] ?? '';
    const loaded = api.list.mock.calls.length;
    rerender(view({ name, state: 'starting', message: null }));
    rerender(view({ name, state: 'ready', message: null }));
    // Erst mit der neuen Liste gilt der Entwurf als aktiv, und die Funktionstests werden frei.
    await waitFor(() => expect(api.list).toHaveBeenCalledTimes(loaded + 1));
    fireEvent.click(screen.getByRole('button', { name: de.configuration.previous }));
    fireEvent.click(screen.getByRole('button', { name: de.configuration.previous }));
    fireEvent.click(screen.getByRole('button', { name: de.configuration.previous }));

    // SAFETY: Er bewegt eine Achse mit Werten, die noch niemand erprobt hat.
    const test = screen.getByRole('button', { name: de.configuration.directionTest });
    expect(test).toBeDisabled();
    fireEvent.click(screen.getByLabelText(de.configuration.estopReady));
    fireEvent.click(test);
    expect(
      await screen.findByRole('dialog', { name: de.configuration.directionConfirmTitle }),
    ).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: de.configuration.directionConfirm }));
    await waitFor(() => {
      expect(sendCommand).toHaveBeenCalledWith('override.set', { target: 'feed', value: 10 });
      expect(sendCommand).toHaveBeenCalledWith('jog.increment', {
        axis: 'x',
        direction: 'plus',
        distance_mm: 0.01,
        velocity_mm_min: 50,
      });
    });
  });

  it('zeigt jeden Stand der Aktivierung und lädt danach die Profilliste neu', async () => {
    const api = fakeApi();
    const view = (activation: ProfileActivationStatus | null) => (
      <ConfigurationView
        activation={activation}
        api={api}
        sendCommand={acceptedCommand}
        status={null}
      />
    );
    const { rerender } = render(view(null));
    await screen.findByText('sim');
    const loaded = api.list.mock.calls.length;

    rerender(view({ name: 'neu', state: 'starting', message: null }));
    expect(screen.getByText(/Profil „neu“ wird aktiviert/)).toBeInTheDocument();
    expect(api.list).toHaveBeenCalledTimes(loaded);

    rerender(view({ name: 'neu', state: 'ready', message: null }));
    expect(screen.getByText(/Profil „neu“ ist aktiv/)).toBeInTheDocument();
    await waitFor(() => expect(api.list).toHaveBeenCalledTimes(loaded + 1));

    rerender(view({ name: 'neu', state: 'rolled_back', message: 'Pin fehlt.' }));
    expect(screen.getByText(/Pin fehlt. Das vorherige Profil läuft wieder/)).toBeInTheDocument();

    rerender(view({ name: 'neu', state: 'failed', message: 'Pin fehlt.' }));
    expect(screen.getByRole('alert')).toHaveTextContent('keine Steuerung ist aktiv');
  });

  it('lässt ungespeicherten Text stehen, wenn ein anderes Gerät ein Profil aktiviert', async () => {
    const api = fakeApi();
    const view = (activation: ProfileActivationStatus | null) => (
      <ConfigurationView
        activation={activation}
        api={api}
        sendCommand={acceptedCommand}
        status={null}
      />
    );
    const { rerender } = render(view(null));
    await screen.findByText('sim');
    fireEvent.click(screen.getByRole('button', { name: de.configuration.expert }));
    const editor = screen.getByRole('textbox', { name: de.configuration.expert });
    fireEvent.change(editor, { target: { value: `${profileToml}# eine Stunde Arbeit\n` } });
    const loaded = api.list.mock.calls.length;

    rerender(view({ name: 'fremd', state: 'starting', message: null }));
    rerender(view({ name: 'fremd', state: 'ready', message: null }));
    await waitFor(() => expect(api.list).toHaveBeenCalledTimes(loaded + 1));

    expect(editor).toHaveValue(`${profileToml}# eine Stunde Arbeit\n`);
  });

  it('lädt die Liste auch neu, wenn die Verbindung während der Aktivierung abriss', async () => {
    const api = fakeApi();
    const view = (activation: ProfileActivationStatus | null) => (
      <ConfigurationView
        activation={activation}
        api={api}
        sendCommand={acceptedCommand}
        status={null}
      />
    );
    const { rerender } = render(view(null));
    await screen.findByText('sim');
    const loaded = api.list.mock.calls.length;

    rerender(view({ name: 'neu', state: 'starting', message: null }));
    rerender(view(null));
    rerender(view({ name: 'neu', state: 'ready', message: null }));
    await waitFor(() => expect(api.list).toHaveBeenCalledTimes(loaded + 1));

    // Dieselbe Nachricht noch einmal, etwa nach einem weiteren Abriss, ändert nichts.
    rerender(view(null));
    rerender(view({ name: 'neu', state: 'ready', message: null }));
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 20));
    });
    expect(api.list).toHaveBeenCalledTimes(loaded + 1);
  });

  it('nennt den Grund, wenn der Service die Aktivierung ablehnt', async () => {
    const api = fakeApi();
    api.activate.mockResolvedValue({
      name: 'neu',
      status: 'rejected',
      reason: 'wrong_mode',
      message: 'Aktivierung ist nur bei ausgeschalteter Maschine zulässig.',
    });
    render(<ConfigurationView api={api} sendCommand={acceptedCommand} status={baseStatus} />);
    await screen.findByText('sim');

    await activateDraft(api);

    expect(await screen.findByText(/nur bei ausgeschalteter Maschine/)).toBeInTheDocument();
  });

  it('SAFETY: aktiviert erst, wenn jede Warnung einzeln bestätigt ist', async () => {
    // Ein doppelt vergebener Eingang sieht aus wie Absicht. Wer ihn bestätigt, hat ihn gelesen.
    const api = fakeApi();
    const [first, second] = [warning('normally_open'), warning('no_limit_switch')];
    api.validate.mockImplementation(async (name) => ({
      ...valid(name),
      warnings: [first, second],
    }));
    render(<ConfigurationView api={api} sendCommand={acceptedCommand} status={baseStatus} />);
    await screen.findByText('sim');
    fireEvent.click(button(de.configuration.expert));
    fireEvent.click(button(de.configuration.validate));

    const check = async ({ message }: ProfileWarning) =>
      fireEvent.click(await screen.findByRole('checkbox', { name: message }));
    await check(first);
    expect(button(de.configuration.apply)).toBeDisabled();
    await check(second);
    expect(button(de.configuration.apply)).toBeEnabled();
    await check(first);
    expect(button(de.configuration.apply)).toBeDisabled();
    await check(first);

    fireEvent.click(button(de.configuration.apply));
    await waitFor(() => expect(api.activate).toHaveBeenCalled());
    expect(api.activate.mock.calls[0]?.[1]).toEqual([first.id, second.id]);
  });

  it('SAFETY: aktiviert nicht, wenn inzwischen eine andere Warnung dazugekommen ist', async () => {
    const api = fakeApi();
    const [seen, fresh] = [warning('normally_open'), warning('no_drive_fault')];
    const answers = [[seen], [seen, fresh]];
    api.validate.mockImplementation(async (name) => ({
      ...valid(name),
      warnings: answers.shift() ?? [],
    }));
    render(<ConfigurationView api={api} sendCommand={acceptedCommand} status={baseStatus} />);
    await screen.findByText('sim');
    fireEvent.click(button(de.configuration.expert));
    fireEvent.click(button(de.configuration.validate));
    fireEvent.click(await screen.findByRole('checkbox', { name: seen.message }));

    fireEvent.click(button(de.configuration.apply));

    expect(await screen.findByRole('checkbox', { name: fresh.message })).not.toBeChecked();
    expect(screen.getByRole('checkbox', { name: seen.message })).toBeChecked();
    expect(button(de.configuration.apply)).toBeDisabled();
    expect(api.activate).not.toHaveBeenCalled();
  });

  it('SAFETY: nennt im Assistenten einen fehlenden Schalter nicht „frei“', async () => {
    const api = fakeApi();
    render(<ConfigurationView api={api} sendCommand={acceptedCommand} status={baseStatus} />);
    await screen.findByText('sim');
    fireEvent.click(button(de.configuration.next));
    await screen.findByText('2/6');
    fireEvent.click(button(de.configuration.next));
    await screen.findByText('3/6');
    fireEvent.click(screen.getByLabelText(de.configuration.axesChecked));
    fireEvent.click(button(de.configuration.next));
    await screen.findByText('4/6');
    const shown = (label: string) =>
      screen.getByText(label, { selector: 'dt' }).parentElement?.querySelector('dd')?.textContent;
    expect(shown('X Minimum')).toBe('nicht angeschlossen');
    expect(shown('X Referenz')).toBe('frei');
  });

  it('trägt jede Karte so ein, wie der Service sie kennt, und sagt, welche sich meldet', async () => {
    const api = fakeApi();
    api.detect.mockImplementation(async (name) => ({
      name,
      controller: {
        type: 'mesa',
        board: '7i96s',
        card: '7I95T',
        matches: false,
        message: 'Unter 192.168.1.121 meldet sich eine 7I95T, im Profil steht 7i96S.',
      },
    }));
    render(<ConfigurationView api={api} sendCommand={acceptedCommand} status={baseStatus} />);
    await screen.findByText('sim');
    fireEvent.click(button(de.configuration.next));
    await screen.findByText('2/6');
    fireEvent.click(button(de.configuration.controllerMesa));
    for (const board of mesaBoards) {
      fireEvent.click(button(de.configuration.boards[board]));
      fireEvent.click(button(de.configuration.saveDraft));
      await waitFor(() =>
        expect(api.save.mock.lastCall?.[1]).toContain(
          `type = "mesa"\nboard = "${board}"`.slice(14),
        ),
      );
    }
    fireEvent.click(button(de.configuration.detect));
    const answer = await screen.findByText(/meldet sich eine 7I95T/);
    expect(answer).toHaveAttribute('data-tone', 'danger');
  });

  it('SAFETY: zeigt „Simulator“ nur, wenn es wirklich dasteht', async () => {
    // Zu diesem gültigen Profil für eine Karte stand „Simulator“ da (B-217).
    const text = 'controller = { type = "mesa" }\n[machine]\nname = "Fräse"\n';
    const api = fakeApi([{ name: 'fraese', active: true, draft: false }]);
    api.read.mockResolvedValue(text);
    render(<ConfigurationView api={api} sendCommand={acceptedCommand} status={baseStatus} />);
    await screen.findByText(de.configuration.unreadable);
    expect(screen.queryByLabelText(de.configuration.machineName)).not.toBeInTheDocument();
    expect(screen.getByLabelText(de.configuration.profileName)).toBeEnabled();
    fireEvent.click(button(de.configuration.next));
    await screen.findByText('2/6');
    expect(screen.getByText(de.configuration.unreadable)).toBeInTheDocument();
    for (const name of [de.configuration.controllerSim, de.configuration.controllerMesa]) {
      expect(screen.queryByRole('button', { name })).not.toBeInTheDocument();
    }
    fireEvent.click(button(de.configuration.next));
    await screen.findByText('3/6');
    expect(api.save.mock.lastCall?.[1]).toBe(text);
  });

  it('SAFETY: verlangt Karte und Adresse, statt welche einzutragen', async () => {
    const api = fakeApi();
    render(<ConfigurationView api={api} sendCommand={acceptedCommand} status={baseStatus} />);
    await screen.findByText('sim');
    fireEvent.click(button(de.configuration.next));
    await screen.findByText('2/6');
    fireEvent.click(button(de.configuration.controllerMesa));
    for (const board of mesaBoards) {
      expect(button(de.configuration.boards[board])).toHaveAttribute('aria-pressed', 'false');
    }
    const refused = async () => {
      fireEvent.click(button(de.configuration.next));
      expect(await screen.findByRole('alert')).toBeInTheDocument();
      expect(screen.getByText('2/6')).toBeInTheDocument();
    };
    const address = (value: string) =>
      fireEvent.change(screen.getByLabelText(de.configuration.mesaIp), { target: { value } });
    await refused();
    address('10.0.0.5');
    await refused();
    fireEvent.click(button(de.configuration.boards['7i95']));
    address('');
    await refused();
    address('10.0.0.5');
    fireEvent.click(button(de.configuration.next));
    await screen.findByText('3/6');
  });

  it('SAFETY: sagt nichts zu einem Text, der sich während der Prüfung geändert hat', async () => {
    const api = fakeApi();
    let answer: (result: ProfileValidation) => void = () => undefined;
    api.validate.mockImplementation(
      () => new Promise<ProfileValidation>((resolve) => (answer = resolve)),
    );
    render(<ConfigurationView api={api} sendCommand={acceptedCommand} status={baseStatus} />);
    await screen.findByText('sim');
    fireEvent.click(button(de.configuration.expert));
    const editor = screen.getByRole('textbox', { name: de.configuration.expert });
    fireEvent.click(button(de.configuration.validate));
    await waitFor(() => expect(api.validate).toHaveBeenCalled());
    fireEvent.change(editor, { target: { value: `${profileToml}max_velocity_mm_min = 90000\n` } });
    await act(async () => answer(valid('draft-sim')));

    expect(screen.queryByText(de.configuration.valid)).not.toBeInTheDocument();
    expect(screen.getByText(de.configuration.changedMeanwhile)).toBeInTheDocument();
    expect(button(de.configuration.apply)).toBeDisabled();

    // Ebenso der Name: „gültig“ gälte sonst einem anderen Profil.
    fireEvent.click(button(de.configuration.validate));
    await waitFor(() => expect(api.validate).toHaveBeenCalledTimes(2));
    await act(async () => answer(valid('draft-sim')));
    expect(screen.getByText(de.configuration.valid)).toBeInTheDocument();
    expect(screen.queryByText(de.configuration.changedMeanwhile)).not.toBeInTheDocument();
    fireEvent.change(screen.getByLabelText(de.configuration.profileName), {
      target: { value: 'anderes' },
    });
    expect(screen.queryByText(de.configuration.valid)).not.toBeInTheDocument();
  });

  it('SAFETY: fragt bei einem anderen Profil nach jeder Warnung neu', async () => {
    const api = fakeApi([
      { name: 'sim', active: true, draft: false },
      { name: 'draft-xyz', active: false, draft: true },
    ]);
    const open = warning('normally_open');
    api.validate.mockImplementation(async (name) => ({ ...valid(name), warnings: [open] }));
    render(<ConfigurationView api={api} sendCommand={acceptedCommand} status={baseStatus} />);
    await screen.findByText('draft-xyz');
    fireEvent.click(button(de.configuration.expert));
    fireEvent.click(button(de.configuration.validate));
    fireEvent.click(await screen.findByRole('checkbox', { name: open.message }));
    expect(button(de.configuration.apply)).toBeEnabled();

    fireEvent.click(button(de.configuration.newDraft));
    await waitFor(() =>
      expect(screen.getByLabelText(de.configuration.profileName)).toHaveValue('draft-sim'),
    );
    fireEvent.click(button(de.configuration.validate));
    expect(await screen.findByRole('checkbox', { name: open.message })).not.toBeChecked();
    expect(button(de.configuration.apply)).toBeDisabled();
  });

  it('SAFETY: führt zurück zum vorigen Profil, ohne es anzurühren', async () => {
    // Wer dessen Namen eintippte, überschrieb es beim Prüfen mit dem Versuch (B-218).
    const api = fakeApi([
      { name: 'spindelprobe', active: true, draft: false },
      { name: 'fraese', active: false, draft: false },
    ]);
    const right = `${profileToml}# die richtige\n`;
    api.read.mockImplementation(async (name) => (name === 'fraese' ? right : profileToml));
    render(<ConfigurationView api={api} sendCommand={acceptedCommand} status={baseStatus} />);
    await screen.findByText('fraese');
    const name = () => screen.getByLabelText(de.configuration.profileName);

    fireEvent.click(button(de.configuration.expert));
    fireEvent.change(name(), { target: { value: 'fraese' } });
    fireEvent.click(button(de.configuration.validate));
    expect(await screen.findByRole('alert')).toHaveTextContent('„fraese“');
    expect(api.save).not.toHaveBeenCalled();
    expect(api.validate).not.toHaveBeenCalled();

    fireEvent.click(button(de.configuration.reuse));
    await waitFor(() =>
      expect(screen.getByRole('textbox', { name: de.configuration.expert })).toHaveValue(right),
    );
    expect(name()).toHaveValue('fraese');
    fireEvent.click(button(de.configuration.validate));
    await screen.findByText(de.configuration.valid);
    fireEvent.click(button(de.configuration.apply));
    await waitFor(() => expect(api.activate).toHaveBeenCalledWith('fraese', []));
    expect(api.save).not.toHaveBeenCalled();
  });

  it('öffnet das vorige Profil im Assistenten gleich bei der Prüfung', async () => {
    const api = fakeApi([
      { name: 'sim', active: true, draft: false },
      { name: 'fraese', active: false, draft: false },
    ]);
    render(<ConfigurationView api={api} sendCommand={acceptedCommand} status={baseStatus} />);
    await screen.findByText('fraese');
    fireEvent.click(button(de.configuration.reuse));
    await screen.findByText('6/6');
    // Ändern lässt es sich nur als Entwurf, und den gibt es von jedem Profil.
    const drafts = screen.getAllByRole('button', { name: de.configuration.newDraft });
    expect(drafts).toHaveLength(2);
    fireEvent.click(drafts[1] as HTMLElement);
    await screen.findByText('1/6');
    expect(screen.getByLabelText(de.configuration.profileName)).toHaveValue('draft-fraese');
  });

  it('nimmt für einen neuen Entwurf nie den Namen eines anderen Profils', async () => {
    // Der erste Entwurf ist inzwischen aktiv gewesen und schreibgeschützt.
    const api = fakeApi([
      { name: 'draft-sim', active: true, draft: false },
      { name: 'draft-sim-2', active: false, draft: false },
    ]);
    render(<ConfigurationView api={api} sendCommand={acceptedCommand} status={baseStatus} />);
    await screen.findByText('draft-sim');
    expect(screen.getByLabelText(de.configuration.profileName)).toHaveValue('draft-sim-3');
  });

  it('geht nach dem Aktivieren weiter, ohne noch einmal zu speichern', async () => {
    const api = fakeApi();
    const view = (activation: ProfileActivationStatus | null) => (
      <ConfigurationView
        activation={activation}
        api={api}
        sendCommand={acceptedCommand}
        status={baseStatus}
      />
    );
    const { rerender } = render(view(null));
    await screen.findByText('sim');
    await activateDraft(api);
    rerender(view({ name: 'draft-sim', state: 'ready', message: null }));
    const stored = api.save.mock.calls.length;
    for (const step of ['5/6', '4/6']) {
      fireEvent.click(button(de.configuration.previous));
      await screen.findByText(step);
    }
    fireEvent.click(await screen.findByLabelText(de.configuration.limitsChecked));
    fireEvent.click(button(de.configuration.next));
    await screen.findByText('5/6');
    expect(api.save).toHaveBeenCalledTimes(stored);
  });

  it('bietet einen gespeicherten Entwurf zum Wiedereinstieg an', async () => {
    const api = fakeApi([
      { name: 'sim', active: true, draft: false },
      { name: 'draft-xyz', active: false, draft: true },
    ]);
    render(<ConfigurationView api={api} sendCommand={acceptedCommand} status={baseStatus} />);

    expect(await screen.findByText('draft-xyz')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: de.configuration.resume }));

    await waitFor(() => expect(api.read).toHaveBeenCalledWith('draft-xyz'));
  });
});

const button = (name: string) => screen.getByRole('button', { name });

function warning(code: string): ProfileWarning {
  return { id: `${code}:axes.x`, path: 'axes.x', message: `Folge von ${code}` };
}

async function activateDraft(api: ReturnType<typeof fakeApi>): Promise<void> {
  fireEvent.click(screen.getByRole('button', { name: de.configuration.next }));
  await screen.findByText('2/6');
  fireEvent.click(screen.getByRole('button', { name: de.configuration.next }));
  await screen.findByText('3/6');
  fireEvent.click(screen.getByLabelText(de.configuration.axesChecked));
  fireEvent.click(screen.getByRole('button', { name: de.configuration.next }));
  await screen.findByText('4/6');
  fireEvent.click(screen.getByRole('button', { name: de.configuration.next }));
  await screen.findByText('5/6');
  fireEvent.click(screen.getByRole('button', { name: de.configuration.next }));
  await screen.findByText('6/6');
  fireEvent.click(screen.getByRole('button', { name: de.configuration.validate }));
  await screen.findByText(de.configuration.valid);
  fireEvent.click(screen.getByRole('button', { name: de.configuration.apply }));
  await waitFor(() => expect(api.activate).toHaveBeenCalled());
}

function fakeApi(initial: ProfileDescriptor[] = [{ name: 'sim', active: true, draft: false }]) {
  let profiles = [...initial];
  const toml = new Map<string, string>([
    ['sim', profileToml],
    ['draft-xyz', profileToml],
  ]);
  return {
    list: vi.fn<ProfileApi['list']>().mockImplementation(async () => profiles),
    read: vi
      .fn<ProfileApi['read']>()
      .mockImplementation(async (name) => toml.get(name) ?? profileToml),
    save: vi.fn<ProfileApi['save']>().mockImplementation(async (name, content) => {
      toml.set(name, content);
      const descriptor = { name, active: false, draft: true };
      profiles = [...profiles.filter((profile) => profile.name !== name), descriptor];
      return descriptor;
    }),
    validate: vi.fn<ProfileApi['validate']>().mockImplementation(async (name) => valid(name)),
    activate: vi.fn<ProfileApi['activate']>().mockImplementation(async (name) => {
      profiles = profiles.map((profile) => ({
        ...profile,
        active: profile.name === name,
        draft: profile.name === name ? false : profile.draft,
      }));
      return activated(name);
    }),
    detect: vi.fn<ProfileApi['detect']>().mockImplementation(async (name) => detected(name)),
  } satisfies ProfileApi;
}

function valid(name: string): ProfileValidation {
  return { name, valid: true, errors: [], warnings: [] };
}

function activated(name: string): ProfileActivation {
  return { name, status: 'accepted' };
}

function detected(name: string): ControllerDetection {
  return {
    name,
    controller: {
      type: 'sim',
      board: null,
      card: null,
      matches: null,
      message: 'Der Simulator braucht keine Karte.',
    },
  };
}

const acceptedCommand: CommandSender = () =>
  Promise.resolve({
    v: 1,
    type: 'command.response',
    id: 'configuration-test',
    status: 'accepted',
  });
