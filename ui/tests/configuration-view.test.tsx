import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import type {
  ControllerDetection,
  ProfileActivation,
  ProfileApi,
  ProfileDescriptor,
  ProfileValidation,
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
  return { name, valid: true, errors: [] };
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
      reachable: true,
      firmware: 'sim',
      target_check: false,
      message: 'Simulator erkannt.',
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
