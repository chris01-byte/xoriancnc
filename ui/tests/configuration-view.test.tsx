import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { useState, type ComponentProps } from 'react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import {
  ProfileApiError,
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
import { de, interpolate } from '../src/i18n/de';
import { ConfigurationView, type ProfileDraft } from '../src/views/configuration-view';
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
  it('macht aus jeder Eingabe einen Namen, den der Service annimmt', async () => {
    // Zu „Meine Fräse 2“ hieß es nur, das Profil sei nicht gültig.
    const api = fakeApi();
    render(<Page api={api} sendCommand={acceptedCommand} status={baseStatus} />);
    await screen.findByText('sim');
    const typed = async (value: string, stored: string) => {
      fireEvent.change(await screen.findByLabelText(de.configuration.profileName), {
        target: { value },
      });
      expect(screen.getByText(stored, { selector: '.wizard__profile' })).toBeInTheDocument();
      fireEvent.click(button(de.configuration.saveDraft));
      await waitFor(() => expect(api.save.mock.lastCall?.[0]).toBe(stored));
    };
    await typed('Meine Fräse 2', 'meine-fraese-2');
    await typed(' Fra\u0308se/groß! ', 'fraese-gross');
    await typed('7i95', 'draft-7i95');
    // Was der Service schon kennt, bekommt keinen neuen Namen.
    await typed('alt--neu-', 'alt--neu-');
    await typed('x'.repeat(70), 'x'.repeat(64));
  });

  it('sagt vor jedem Schritt, was noch fehlt', async () => {
    const api = fakeApi();
    render(<Page api={api} sendCommand={acceptedCommand} status={baseStatus} />);
    await screen.findByText('sim');
    const refused = async (missing: string, step: string) => {
      fireEvent.click(button(de.configuration.next));
      expect(await screen.findByRole('alert')).toHaveTextContent(missing);
      expect(screen.getByText(step)).toBeInTheDocument();
    };
    const fill = (label: string, value: string) =>
      fireEvent.change(screen.getByLabelText(label), { target: { value } });
    const { missing } = de.configuration;

    await screen.findByText('1/6');
    fill(de.configuration.profileName, ' ');
    await refused(missing.names, '1/6');
    fill(de.configuration.profileName, 'fraese');
    fill(de.configuration.machineName, ' ');
    await refused(missing.names, '1/6');
    expect(api.save).not.toHaveBeenCalled();
    fill(de.configuration.machineName, 'Fräse');
    fireEvent.click(button(de.configuration.next));
    await screen.findByText('2/6');
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    fireEvent.click(button(de.configuration.controllerMesa));
    await refused(missing.controller, '2/6');
    fireEvent.click(button(de.configuration.controllerSim));
    fireEvent.click(button(de.configuration.next));
    await screen.findByText('3/6');
    await refused(missing.check, '3/6');
  });

  it('zeigt den Diff im Expertenmodus vor der Aktivierung', async () => {
    const api = fakeApi();
    render(<Page api={api} sendCommand={acceptedCommand} status={baseStatus} />);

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
    const api = fakeApi();
    render(<Page api={api} sendCommand={acceptedCommand} status={baseStatus} />);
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
    expect(api.save.mock.calls).toEqual([['draft-sim', text]]);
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
    const saved = api.save.mock.lastCall?.[1];
    expect(saved).toBe(`${text.replace(/name = .*"/, 'name = "Neu"')}# neu`);
  });

  it('fordert vor dem Richtungstest eine zusätzliche Bestätigung an', async () => {
    const api = fakeApi();
    const sendCommand = vi.fn<CommandSender>().mockImplementation(acceptedCommand);
    const view = (activation: ProfileActivationStatus | null) => (
      <Page activation={activation} api={api} sendCommand={sendCommand} status={baseStatus} />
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
      <Page activation={activation} api={api} sendCommand={acceptedCommand} status={null} />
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
      <Page activation={activation} api={api} sendCommand={acceptedCommand} status={null} />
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
      <Page activation={activation} api={api} sendCommand={acceptedCommand} status={null} />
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
    render(<Page api={api} sendCommand={acceptedCommand} status={baseStatus} />);
    await screen.findByText('sim');

    await activateDraft(api);

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Profil „draft-sim“ ist nicht aktiviert. Aktivierung ist nur bei ausgeschalteter Maschine zulässig.',
    );
  });

  it('SAFETY: aktiviert erst, wenn jede Warnung einzeln bestätigt ist', async () => {
    // Ein doppelt vergebener Eingang sieht aus wie Absicht. Wer ihn bestätigt, hat ihn gelesen.
    const api = fakeApi();
    const [first, second] = [warning('normally_open'), warning('no_limit_switch')];
    api.validate.mockImplementation(async (name) => ({
      ...valid(name),
      warnings: [first, second],
    }));
    render(<Page api={api} sendCommand={acceptedCommand} status={baseStatus} />);
    await screen.findByText('sim');
    fireEvent.click(button(de.configuration.expert));
    fireEvent.click(button(de.configuration.validate));

    const check = async ({ message }: ProfileWarning) =>
      fireEvent.click(await screen.findByRole('checkbox', { name: message }));
    await check(first);
    expect(apply()).toBeDisabled();
    await check(second);
    expect(apply()).toBeEnabled();
    await check(first);
    expect(apply()).toBeDisabled();
    await check(first);

    fireEvent.click(apply());
    await waitFor(() => expect(api.activate).toHaveBeenCalled());
    expect(api.activate.mock.calls[0]?.[2]).toEqual([first.id, second.id]);
  });

  it('SAFETY: aktiviert nicht, wenn inzwischen eine andere Warnung dazugekommen ist', async () => {
    const api = fakeApi();
    const [seen, fresh] = [warning('normally_open'), warning('no_drive_fault')];
    const answers = [[seen], [seen, fresh]];
    api.validate.mockImplementation(async (name) => ({
      ...valid(name),
      warnings: answers.shift() ?? [],
    }));
    render(<Page api={api} sendCommand={acceptedCommand} status={baseStatus} />);
    await screen.findByText('sim');
    fireEvent.click(button(de.configuration.expert));
    fireEvent.click(button(de.configuration.validate));
    fireEvent.click(await screen.findByRole('checkbox', { name: seen.message }));

    fireEvent.click(apply());

    expect(await screen.findByRole('checkbox', { name: fresh.message })).not.toBeChecked();
    expect(screen.getByRole('checkbox', { name: seen.message })).toBeChecked();
    expect(apply()).toBeDisabled();
    expect(api.activate).not.toHaveBeenCalled();
  });

  it('SAFETY: zeigt Endschalter nur zu dem Profil, das läuft, und keinen fehlenden als „frei“', async () => {
    // Neben einem Entwurf, der X Minimum nennt, stand „nicht angeschlossen“ von der Maschine, die
    // gerade lief.
    const api = fakeApi();
    render(<Page api={api} sendCommand={acceptedCommand} status={baseStatus} />);
    await screen.findByText('sim');
    const shown = (label: string) =>
      screen.queryByText(label, { selector: 'dt' })?.parentElement?.querySelector('dd')
        ?.textContent;
    const toSwitches = async () => {
      fireEvent.click(button(de.configuration.next));
      await screen.findByText('2/6');
      fireEvent.click(button(de.configuration.next));
      await screen.findByText('3/6');
      const isDone = screen.getByLabelText<HTMLInputElement>(de.configuration.axesChecked);
      if (!isDone.checked) fireEvent.click(isDone);
      fireEvent.click(button(de.configuration.next));
      await screen.findByText('4/6');
    };
    await screen.findByText('1/6');
    await toSwitches();
    expect(shown('X Minimum')).toBeUndefined();
    expect(screen.getByText(de.configuration.onlyAfterActivation)).toBeInTheDocument();

    for (const step of ['3/6', '2/6', '1/6']) {
      fireEvent.click(button(de.configuration.previous));
      await screen.findByText(step);
    }
    fireEvent.change(screen.getByLabelText(de.configuration.profileName), {
      target: { value: 'sim' },
    });
    await toSwitches();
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
    render(<Page api={api} sendCommand={acceptedCommand} status={baseStatus} />);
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
    const api = fakeApi([
      { name: 'fraese', active: true, draft: false, changed_by_hand: false, file_missing: false },
    ]);
    api.read.mockResolvedValue(text);
    render(<Page api={api} sendCommand={acceptedCommand} status={baseStatus} />);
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
    render(<Page api={api} sendCommand={acceptedCommand} status={baseStatus} />);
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
    render(<Page api={api} sendCommand={acceptedCommand} status={baseStatus} />);
    await screen.findByText('sim');
    fireEvent.click(button(de.configuration.expert));
    const editor = screen.getByRole('textbox', { name: de.configuration.expert });
    fireEvent.click(button(de.configuration.validate));
    await waitFor(() => expect(api.validate).toHaveBeenCalled());
    fireEvent.change(editor, { target: { value: `${profileToml}max_velocity_mm_min = 90000\n` } });
    await act(async () => answer(valid('draft-sim')));

    expect(screen.queryByText(de.configuration.valid)).not.toBeInTheDocument();
    expect(screen.getByRole('alert')).toHaveTextContent(de.configuration.changedMeanwhile);
    expect(apply()).toBeDisabled();

    // Ebenso der Name: „gültig“ gälte sonst einem anderen Profil.
    fireEvent.click(button(de.configuration.validate));
    await waitFor(() => expect(api.validate).toHaveBeenCalledTimes(2));
    await act(async () => answer(valid('draft-sim')));
    expect(screen.getByText(de.configuration.valid)).toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    fireEvent.change(screen.getByLabelText(de.configuration.profileName), {
      target: { value: 'anderes' },
    });
    expect(screen.queryByText(de.configuration.valid)).not.toBeInTheDocument();
  });

  it('SAFETY: legt nie den Text eines anderen Profils neben ein „gültig“', async () => {
    // Geprüft war das eine, dann kam der erste Entwurf der Liste an und nahm seinen Platz ein. Das
    // „gültig“ blieb stehen, und „Aktivieren“ nahm den falschen (B-221).
    const api = fakeApi([
      { name: 'sim', active: true, draft: false, changed_by_hand: false, file_missing: false },
      { name: 'alt', active: false, draft: true, changed_by_hand: false, file_missing: false },
      { name: 'neu', active: false, draft: true, changed_by_hand: false, file_missing: false },
    ]);
    const texts = answersOnDemand(api);
    render(<Page api={api} sendCommand={acceptedCommand} status={baseStatus} />);
    await listed('neu');
    // Bis der erste Text da ist, gibt es nichts zu ändern und nichts zu prüfen.
    expect(screen.queryByLabelText(de.configuration.profileName)).not.toBeInTheDocument();
    fireEvent.click(button(de.configuration.expert));
    await texts.give('sim', profileToml);
    expect(screen.queryByRole('textbox')).not.toBeInTheDocument();

    const [, second] = screen.getAllByRole('button', { name: de.configuration.resume });
    fireEvent.click(second as HTMLElement);
    await texts.give('neu', `${profileToml}# neu\n`);
    fireEvent.click(button(de.configuration.validate));
    await screen.findByText(de.configuration.valid);
    await texts.give('alt', `${profileToml}# alt\n`);
    expect(screen.getByText(de.configuration.valid)).toBeInTheDocument();
    fireEvent.click(apply('neu'));
    const [, saved] = api.save.mock.lastCall ?? [];
    await waitFor(() => expect(api.activate).toHaveBeenCalledWith('neu', saved, []));
    expect(api.save.mock.lastCall).toEqual(['neu', `${profileToml}# neu\n`]);
  });

  it('öffnet, was zuletzt gedrückt wurde, auch wenn es zuerst ankommt', async () => {
    const api = fakeApi([
      { name: 'alt', active: false, draft: true, changed_by_hand: false, file_missing: false },
      { name: 'neu', active: false, draft: true, changed_by_hand: false, file_missing: false },
    ]);
    render(<Page api={api} sendCommand={acceptedCommand} status={baseStatus} />);
    await screen.findByText('1/6');
    fireEvent.click(button(de.configuration.expert));
    const texts = answersOnDemand(api);
    const resume = screen.getAllByRole('button', { name: de.configuration.resume });
    for (const one of resume) fireEvent.click(one);
    await texts.give('neu', '# neu');
    await texts.give('alt', '# alt');
    expect(screen.getByRole('textbox', { name: de.configuration.expert })).toHaveValue('# neu');
    expect(screen.getByLabelText(de.configuration.profileName)).toHaveValue('neu');
  });

  it('überschreibt keinen anderen Entwurf, dessen Name eingetippt wird', async () => {
    const api = fakeApi([
      { name: 'sim', active: true, draft: false, changed_by_hand: false, file_missing: false },
      { name: 'alt', active: false, draft: true, changed_by_hand: false, file_missing: false },
      { name: 'neu', active: false, draft: true, changed_by_hand: false, file_missing: false },
    ]);
    render(<Page api={api} sendCommand={acceptedCommand} status={baseStatus} />);
    const name = await screen.findByLabelText(de.configuration.profileName);
    expect(name).toHaveValue('alt');
    fireEvent.click(button(de.configuration.saveDraft));
    await waitFor(() => expect(api.save).toHaveBeenCalledTimes(1));
    fireEvent.change(name, { target: { value: 'Neu' } });
    fireEvent.click(button(de.configuration.saveDraft));
    expect(await screen.findByRole('alert')).toHaveTextContent('„neu“');
    expect(api.save).toHaveBeenCalledTimes(1);

    // Unter einem neuen Namen gespeichert, ist es der eigene.
    fireEvent.change(name, { target: { value: 'dritter' } });
    for (const times of [2, 3]) {
      fireEvent.click(button(de.configuration.saveDraft));
      await waitFor(() => expect(api.save).toHaveBeenCalledTimes(times));
    }
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('überschreibt auch keinen Entwurf, den ein anderes Gerät inzwischen angelegt hat', async () => {
    // Die Liste auf dieser Seite ist vielleicht Stunden alt.
    const api = fakeApi();
    render(<Page api={api} sendCommand={acceptedCommand} status={baseStatus} />);
    const name = await screen.findByLabelText(de.configuration.profileName);
    await api.save('neu', 'title = "Vom anderen Gerät"\n');
    api.save.mockClear();

    fireEvent.change(name, { target: { value: 'neu' } });
    fireEvent.click(button(de.configuration.saveDraft));

    expect(await screen.findByRole('alert')).toHaveTextContent('„neu“');
    expect(api.save).not.toHaveBeenCalled();
    expect(button(de.configuration.resume)).toBeInTheDocument();
  });

  it('SAFETY: sagt „Das passt.“ nur zu der Karte und der Adresse, die gefragt war', async () => {
    const api = fakeApi();
    const fits = 'Unter 10.0.0.5 meldet sich eine 7I95T. Das passt.';
    const answers: (() => void)[] = [];
    api.detect.mockImplementation(
      (name) =>
        new Promise((resolve) =>
          answers.push(() =>
            resolve({
              name,
              controller: {
                type: 'mesa',
                board: '7i95',
                card: '7I95T',
                matches: true,
                message: fits,
              },
            }),
          ),
        ),
    );
    render(<Page api={api} sendCommand={acceptedCommand} status={baseStatus} />);
    await screen.findByText('1/6');
    fireEvent.click(button(de.configuration.next));
    await screen.findByText('2/6');
    fireEvent.click(button(de.configuration.controllerMesa));
    fireEvent.click(button(de.configuration.boards['7i95']));
    const address = (value: string) =>
      fireEvent.change(screen.getByLabelText(de.configuration.mesaIp), { target: { value } });
    address('10.0.0.5');
    const ask = async () => {
      fireEvent.click(button(de.configuration.detect));
      await waitFor(() => expect(answers).toHaveLength(1));
      return answers.pop() as () => void;
    };
    const answer = await ask();
    await act(async () => answer());
    expect(screen.getByText(fits)).toBeInTheDocument();
    address('10.0.0.6');
    expect(screen.queryByText(fits)).not.toBeInTheDocument();

    const late = await ask();
    fireEvent.click(button(de.configuration.boards['7i76e']));
    await act(async () => late());
    expect(screen.queryByText(fits)).not.toBeInTheDocument();
  });

  it('SAFETY: vergisst beim Wechsel des Profils jeden Haken', async () => {
    // „Hardware-Not-Aus ist geprüft“ galt weiter, auch für eine Maschine, die niemand geprüft hatte.
    const api = fakeApi([
      { name: 'sim', active: true, draft: false, changed_by_hand: false, file_missing: false },
      { name: 'alt', active: false, draft: true, changed_by_hand: false, file_missing: false },
    ]);
    render(<Page api={api} sendCommand={acceptedCommand} status={baseStatus} />);
    const forward = async (to: string) => {
      fireEvent.click(button(de.configuration.next));
      await screen.findByText(to);
    };
    /** Öffnet das aktive Profil selbst, denn nur dazu gibt es alle Haken. */
    const toAxes = async () => {
      await screen.findByText('1/6');
      fireEvent.change(screen.getByLabelText(de.configuration.profileName), {
        target: { value: 'sim' },
      });
      await forward('2/6');
      await forward('3/6');
    };
    const box = (label: string) => screen.getByLabelText(label);
    await toAxes();
    fireEvent.click(box(de.configuration.axesChecked));
    fireEvent.click(box(de.configuration.estopReady));
    await forward('4/6');
    fireEvent.click(box(de.configuration.limitsChecked));
    await forward('5/6');
    fireEvent.click(box(de.configuration.spindleChecked));
    await forward('6/6');

    fireEvent.click(button(de.configuration.resume));
    await toAxes();
    expect(box(de.configuration.estopReady)).not.toBeChecked();
    expect(button(de.configuration.directionTest)).toBeDisabled();
    expect(box(de.configuration.axesChecked)).not.toBeChecked();
    fireEvent.click(box(de.configuration.axesChecked));
    await forward('4/6');
    expect(box(de.configuration.limitsChecked)).not.toBeChecked();
    fireEvent.click(box(de.configuration.limitsChecked));
    await forward('5/6');
    expect(box(de.configuration.spindleChecked)).not.toBeChecked();
  });

  it('SAFETY: lässt Haken und Endschalter nur für genau den Text gelten, der läuft', async () => {
    // Skalierung geändert, umbenannt, aktiviert: „Not-Aus ist geprüft“ stand schon da (B-229).
    const api = fakeApi();
    render(<Page api={api} sendCommand={acceptedCommand} status={baseStatus} />);
    await screen.findByText('1/6');
    fireEvent.click(button(de.configuration.functionTests));
    await screen.findByText('3/6');
    expect(screen.getByText('sim', { selector: '.wizard__profile' })).toBeInTheDocument();
    const axes = () => screen.getByLabelText(de.configuration.axesChecked);
    fireEvent.click(axes());
    fireEvent.click(screen.getByLabelText(de.configuration.estopReady));
    expect(button(de.configuration.directionTest)).toBeEnabled();

    fireEvent.click(button(de.configuration.expert));
    const editor = () => screen.getByRole('textbox', { name: de.configuration.expert });
    fireEvent.change(editor(), { target: { value: `${profileToml}steps_per_mm = 80\n` } });
    fireEvent.click(button(de.configuration.wizard));
    expect(axes()).not.toBeChecked();
    expect(screen.queryByLabelText(de.configuration.estopReady)).not.toBeInTheDocument();
    expect(screen.getByText(de.configuration.onlyAfterActivation)).toBeInTheDocument();

    // Wieder derselbe Text: Es ist das Profil, das läuft, aber geprüft ist noch nichts.
    fireEvent.click(button(de.configuration.expert));
    fireEvent.change(editor(), { target: { value: profileToml } });
    fireEvent.click(button(de.configuration.wizard));
    expect(screen.getByLabelText(de.configuration.estopReady)).not.toBeChecked();
  });

  it('SAFETY: ordnet eine späte Antwort beim Speichern nicht dem nächsten Entwurf zu', async () => {
    // Danach ließ sich der vorige ohne Frage überschreiben, und der neue galt als fremd.
    const api = fakeApi([
      { name: 'alt', active: false, draft: true, changed_by_hand: false, file_missing: false },
      { name: 'neu', active: false, draft: true, changed_by_hand: false, file_missing: false },
    ]);
    render(<Page api={api} sendCommand={acceptedCommand} status={baseStatus} />);
    const name = await screen.findByLabelText(de.configuration.profileName);
    let answer: (descriptor: ProfileDescriptor) => void = () => undefined;
    api.save.mockImplementationOnce(() => new Promise((resolve) => (answer = resolve)));
    fireEvent.click(button(de.configuration.saveDraft));
    await waitFor(() => expect(api.save).toHaveBeenCalledTimes(1));
    const [, second] = screen.getAllByRole('button', { name: de.configuration.resume });
    fireEvent.click(second as HTMLElement);
    await waitFor(() => expect(name).toHaveValue('neu'));
    await act(async () =>
      answer({
        name: 'alt',
        active: false,
        draft: true,
        changed_by_hand: false,
        file_missing: false,
      }),
    );

    fireEvent.click(button(de.configuration.saveDraft));
    await waitFor(() => expect(api.save).toHaveBeenCalledTimes(2));
    expect(api.save.mock.lastCall?.[0]).toBe('neu');
    fireEvent.change(name, { target: { value: 'alt' } });
    fireEvent.click(button(de.configuration.saveDraft));
    expect(await screen.findByRole('alert')).toHaveTextContent('„alt“');
    expect(api.save).toHaveBeenCalledTimes(2);
  });

  it('SAFETY: holt keinen alten Text zurück, wenn der Entwurf inzwischen anders lautet', async () => {
    // Datei am Terminal berichtigt, Service neu gestartet: Hier stand noch der alte Text. Prüfen und
    // Aktivieren brachten die falschen Schritte je Millimeter zurück (B-228).
    const api = fakeApi([
      { name: 'fraese', active: false, draft: true, changed_by_hand: false, file_missing: false },
    ]);
    render(<Page api={api} sendCommand={acceptedCommand} status={baseStatus} />);
    await screen.findByText('1/6');
    fireEvent.click(button(de.configuration.expert));
    const editor = () => screen.getByRole('textbox', { name: de.configuration.expert });
    const corrected = `${profileToml}# berichtigt\n`;
    await api.save('fraese', corrected);
    fireEvent.click(button(de.configuration.validate));
    expect(await screen.findByRole('alert')).toHaveTextContent('an anderer Stelle geändert');
    expect(await api.read('fraese')).toBe(corrected);
    expect(api.validate).not.toHaveBeenCalled();

    fireEvent.click(button(de.configuration.resume));
    await waitFor(() => expect(editor()).toHaveValue(corrected));
    fireEvent.click(button(de.configuration.validate));
    expect(await screen.findByText(de.configuration.valid)).toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('hält einen eigenen Entwurf nicht für fremd, wenn die Antwort verloren ging', async () => {
    // Danach half nur noch ein anderer Name, und der Entwurf blieb auf einem alten Stand stehen.
    const api = fakeApi();
    const view = (isShown: boolean) => (
      <Page api={api} isShown={isShown} sendCommand={acceptedCommand} status={baseStatus} />
    );
    const { rerender } = render(view(true));
    fireEvent.change(await screen.findByLabelText(de.configuration.machineName), {
      target: { value: 'Neu' },
    });
    const keep = api.save.getMockImplementation();
    api.save.mockImplementationOnce(async (name, text) => {
      await keep?.(name, text);
      throw new Error('Keine Verbindung.');
    });
    fireEvent.click(button(de.configuration.saveDraft));
    expect(await screen.findByRole('alert')).toHaveTextContent('Keine Verbindung.');
    rerender(view(false));
    rerender(view(true));
    fireEvent.change(await screen.findByLabelText(de.configuration.machineName), {
      target: { value: 'Noch neuer' },
    });
    fireEvent.click(button(de.configuration.saveDraft));
    await waitFor(() => expect(api.save).toHaveBeenCalledTimes(2));
    expect(await api.read('draft-sim')).toContain('Noch neuer');
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('hält das eigene Speichern nicht für das eines anderen', async () => {
    // Der Text ist schon da, die Antwort noch unterwegs, und er kommt gerade in die Ansicht zurück.
    const api = fakeApi([
      { name: 'fraese', active: false, draft: true, changed_by_hand: false, file_missing: false },
    ]);
    const view = (isShown: boolean) => (
      <Page api={api} isShown={isShown} sendCommand={acceptedCommand} status={baseStatus} />
    );
    const { rerender } = render(view(true));
    fireEvent.change(await screen.findByLabelText(de.configuration.machineName), {
      target: { value: 'Neu' },
    });
    const keep = api.save.getMockImplementation();
    api.save.mockImplementationOnce(async (name, text) => {
      await keep?.(name, text);
      return new Promise(() => undefined);
    });
    fireEvent.click(button(de.configuration.saveDraft));
    await waitFor(() => expect(api.save).toHaveBeenCalledTimes(1));
    rerender(view(false));
    rerender(view(true));
    await screen.findByText('1/6');
    fireEvent.click(button(de.configuration.next));
    expect(await screen.findByText('2/6')).toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('hebt auf, was im Editor steht, wenn jemand die Ansicht wechselt', async () => {
    // Einschalten geht nur unter „Einrichten“. Danach war alles Geschriebene weg.
    const api = fakeApi();
    const view = (isShown: boolean) => (
      <Page api={api} isShown={isShown} sendCommand={acceptedCommand} status={baseStatus} />
    );
    const { rerender } = render(view(true));
    await screen.findByText('1/6');
    fireEvent.click(button(de.configuration.functionTests));
    await screen.findByText('3/6');
    fireEvent.click(screen.getByLabelText(de.configuration.estopReady));
    rerender(view(false));
    rerender(view(true));
    await screen.findByText('3/6');
    // SAFETY: Inzwischen kann an der Maschine alles anders sein.
    expect(screen.getByLabelText(de.configuration.estopReady)).not.toBeChecked();

    fireEvent.click(button(de.configuration.expert));
    fireEvent.change(screen.getByRole('textbox', { name: de.configuration.expert }), {
      target: { value: '# eine Stunde Arbeit' },
    });
    fireEvent.change(screen.getByLabelText(de.configuration.profileName), {
      target: { value: 'fraese' },
    });
    rerender(view(false));
    rerender(view(true));
    expect(await screen.findByRole('textbox', { name: de.configuration.expert })).toHaveValue(
      '# eine Stunde Arbeit',
    );
    expect(screen.getByLabelText(de.configuration.profileName)).toHaveValue('fraese');
  });

  it('hebt auch auf, was jemand ohne ein einziges Profil anfängt', async () => {
    // Die Liste war leer, der Entwurf angelegt und weiter berichtigt. Nach einem Wechsel der Ansicht
    // stand still der gespeicherte Stand da, mit den falschen Schritten je Millimeter (B-233).
    const api = fakeApi([]);
    const view = (isShown: boolean) => (
      <Page api={api} isShown={isShown} sendCommand={acceptedCommand} status={baseStatus} />
    );
    const { rerender } = render(view(true));
    await screen.findByText(de.configuration.noProfiles);
    fireEvent.click(button(de.configuration.expert));
    const editor = () => screen.findByRole('textbox', { name: de.configuration.expert });
    fireEvent.change(await editor(), { target: { value: 'steps_per_mm = 320' } });
    fireEvent.click(button(de.configuration.saveDraft));
    await waitFor(() => expect(api.save).toHaveBeenCalled());
    fireEvent.change(await editor(), { target: { value: 'steps_per_mm = 800' } });
    rerender(view(false));
    rerender(view(true));
    expect(await editor()).toHaveValue('steps_per_mm = 800');
  });

  it('SAFETY: legt nichts mehr in den Editor, wenn jemand die Ansicht verlassen hat', async () => {
    // Die Antwort auf „Entwurf fortsetzen“ kam erst danach und ersetzte, was inzwischen dastand.
    const api = fakeApi([
      { name: 'sim', active: true, draft: false, changed_by_hand: false, file_missing: false },
      { name: 'alt', active: false, draft: true, changed_by_hand: false, file_missing: false },
    ]);
    const view = (isShown: boolean) => (
      <Page api={api} isShown={isShown} sendCommand={acceptedCommand} status={baseStatus} />
    );
    const { rerender } = render(view(true));
    await screen.findByText('1/6');
    let answer: (text: string) => void = () => undefined;
    api.read.mockImplementationOnce(() => new Promise((resolve) => (answer = resolve)));
    fireEvent.click(button(de.configuration.resume));
    rerender(view(false));
    rerender(view(true));
    fireEvent.change(await screen.findByLabelText(de.configuration.machineName), {
      target: { value: 'Neu' },
    });
    await act(async () => answer('# spät'));
    expect(screen.getByLabelText(de.configuration.machineName)).toHaveValue('Neu');
  });

  it('SAFETY: legt nach dem Verlassen auch nicht den ersten Entwurf der Liste hinein', async () => {
    // Er war kurz da, ging und kam wieder. Die erste Liste traf ein, als er schon schrieb.
    const api = fakeApi([
      { name: 'alt', active: false, draft: true, changed_by_hand: false, file_missing: false },
    ]);
    const profiles = await api.list();
    let list: () => void = () => undefined;
    api.list.mockImplementationOnce(
      () => new Promise((resolve) => (list = () => resolve(profiles))),
    );
    const view = (isShown: boolean) => (
      <Page api={api} isShown={isShown} sendCommand={acceptedCommand} status={baseStatus} />
    );
    const { rerender } = render(view(true));
    await waitFor(() => expect(api.list).toHaveBeenCalledTimes(2));
    rerender(view(false));
    rerender(view(true));
    fireEvent.change(await screen.findByLabelText(de.configuration.machineName), {
      target: { value: 'Neu' },
    });
    const read = api.read.mock.calls.length;
    await act(async () => list());
    await waitFor(() => expect(api.read).toHaveBeenCalledTimes(read + 1));
    await act(async () => undefined);
    expect(screen.getByLabelText(de.configuration.machineName)).toHaveValue('Neu');
  });

  it('SAFETY: vergisst den geprüften Not-Aus, sobald die Steuerung neu startet', async () => {
    // Ein anderes Fenster aktivierte ein anderes Profil und dann wieder dieses. Der Haken stand noch
    // da, und eine offene Rückfrage fuhr danach die X-Achse.
    const api = fakeApi();
    const sendCommand = vi.fn<CommandSender>().mockImplementation(acceptedCommand);
    const view = (activation: ProfileActivationStatus | null, isRunning = true) => (
      <Page
        activation={activation}
        api={api}
        sendCommand={sendCommand}
        status={isRunning ? baseStatus : null}
      />
    );
    const { rerender } = render(view(null));
    await screen.findByText('1/6');
    fireEvent.click(button(de.configuration.functionTests));
    const estop = () => screen.findByLabelText(de.configuration.estopReady);
    const restarts = [
      () => {
        rerender(view({ name: 'fraese', state: 'ready', message: null }));
        rerender(view({ name: 'sim', state: 'ready', message: null }));
      },
      () => {
        rerender(view({ name: 'sim', state: 'ready', message: null }, false));
        rerender(view({ name: 'sim', state: 'ready', message: null }));
      },
    ];
    for (const restart of restarts) {
      fireEvent.click(await estop());
      fireEvent.click(button(de.configuration.directionTest));
      expect(await screen.findByRole('dialog')).toBeInTheDocument();
      restart();
      expect(await estop()).not.toBeChecked();
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    }
    expect(sendCommand).not.toHaveBeenCalled();
  });

  it('zeigt nach einem Neustart der Steuerung, welches Profil jetzt gilt', async () => {
    const api = fakeApi([
      { name: 'fraese', active: false, draft: true, changed_by_hand: false, file_missing: false },
    ]);
    const { rerender } = render(<Page api={api} sendCommand={acceptedCommand} status={null} />);
    await screen.findByText(de.configuration.draft);
    // Datei berichtigt, „Steuerung neu starten“ gedrückt: Der Service hat es selbst aktiviert.
    api.list.mockResolvedValue([
      { name: 'fraese', active: true, draft: false, changed_by_hand: false, file_missing: false },
    ]);
    rerender(<Page api={api} sendCommand={acceptedCommand} status={baseStatus} />);
    expect(await screen.findByText(de.configuration.active)).toBeInTheDocument();
    expect(screen.queryByText(de.configuration.draft)).not.toBeInTheDocument();
  });

  it('SAFETY: zeigt auch bei offener Ansicht das Profil, das die Störung nennt', async () => {
    // In der Liste stand nur das alte. Wer es für seine berichtigte Datei hielt, aktivierte wieder
    // die alten Werte (B-275).
    const api = fakeApi();
    const view = (failure: string | null, status: typeof baseStatus | null = null) => (
      <Page api={api} failure={failure} sendCommand={acceptedCommand} status={status} />
    );
    const { rerender } = render(view('Unter 10.9.9.9 antwortet keine Karte.'));
    await listed('sim');
    const loaded = api.list.mock.calls.length;
    const old = {
      name: 'sim',
      active: true,
      draft: false,
      changed_by_hand: false,
      file_missing: false,
    };
    api.list.mockResolvedValue([
      old,
      { name: 'sim-2', active: false, draft: true, changed_by_hand: false, file_missing: false },
    ]);
    rerender(view(null)); // „Steuerung neu starten“. Solange sie startet, fehlt der Grund.
    rerender(view('Der Inhalt der Datei liegt als Entwurf „sim-2“ bereit.'));
    await listed('sim-2');
    // Derselbe Grund noch einmal, etwa nach einem Abriss, ändert nichts.
    rerender(view(null));
    rerender(view('Der Inhalt der Datei liegt als Entwurf „sim-2“ bereit.'));
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 20));
    });
    expect(api.list).toHaveBeenCalledTimes(loaded + 1);
    // Lief die Steuerung dazwischen, ist es eine neue Frage.
    rerender(view(null, baseStatus));
    await waitFor(() => expect(api.list).toHaveBeenCalledTimes(loaded + 2));
    rerender(view('Der Inhalt der Datei liegt als Entwurf „sim-2“ bereit.'));
    await waitFor(() => expect(api.list).toHaveBeenCalledTimes(loaded + 3));
  });

  it('fragt, bevor Ungespeichertes verloren geht', async () => {
    const api = fakeApi([
      { name: 'sim', active: true, draft: false, changed_by_hand: false, file_missing: false },
      { name: 'alt', active: false, draft: true, changed_by_hand: false, file_missing: false },
    ]);
    render(<Page api={api} sendCommand={acceptedCommand} status={baseStatus} />);
    const name = await screen.findByLabelText(de.configuration.profileName);
    const type = (value: string) =>
      fireEvent.change(screen.getByLabelText(de.configuration.machineName), { target: { value } });
    type('Neu');
    fireEvent.click(button(de.configuration.newDraft));
    const dialog = await screen.findByRole('dialog', { name: de.configuration.discardTitle });
    expect(dialog).toHaveTextContent('In „alt“ ist etwas geändert');
    fireEvent.click(button(de.common.cancel));
    expect(name).toHaveValue('alt');
    expect(screen.getByLabelText(de.configuration.machineName)).toHaveValue('Neu');

    fireEvent.click(button(de.configuration.newDraft));
    fireEvent.click(await screen.findByRole('button', { name: de.configuration.discard }));
    await waitFor(() => expect(name).toHaveValue('draft-sim'));
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();

    // Gespeichert geht nichts verloren, also fragt auch niemand.
    type('Noch neuer');
    fireEvent.click(button(de.configuration.saveDraft));
    await waitFor(() => expect(api.save).toHaveBeenCalled());
    const [first] = screen.getAllByRole('button', { name: de.configuration.resume });
    fireEvent.click(first as HTMLElement);
    await waitFor(() => expect(name).toHaveValue('alt'));
  });

  it.each([
    ['', false],
    [' und dazwischen kurz in einer anderen Ansicht war', true],
  ])('SAFETY: überspringt nichts, wenn jemand zweimal „Weiter“ drückt%s', async (_, leaves) => {
    const api = fakeApi();
    const view = (isShown: boolean) => (
      <Page api={api} isShown={isShown} sendCommand={acceptedCommand} status={baseStatus} />
    );
    const { rerender } = render(view(true));
    await screen.findByText('1/6');
    fireEvent.click(button(de.configuration.next));
    await screen.findByText('2/6');
    // Der Service braucht einen Augenblick zum Speichern. Dann kam „Achsen & Antriebe“ nie dran.
    const answers: (() => void)[] = [];
    api.save.mockImplementation(
      (name) =>
        new Promise((resolve) => {
          answers.push(() =>
            resolve({
              name,
              active: false,
              draft: true,
              changed_by_hand: false,
              file_missing: false,
            }),
          );
        }),
    );
    fireEvent.click(button(de.configuration.next));
    if (leaves) {
      rerender(view(false));
      rerender(view(true));
      await screen.findByText('2/6');
    }
    fireEvent.click(button(de.configuration.next));
    await waitFor(() => expect(answers).toHaveLength(leaves ? 2 : 1));
    for (const answer of answers) await act(async () => answer());
    expect(screen.getByText('3/6')).toBeInTheDocument();
    expect(answers).toHaveLength(leaves ? 2 : 1);
  });

  it('SAFETY: bietet ohne Liste keinen Editor an', async () => {
    // Niemand weiß dann, welche Namen vergeben sind. Ein Entwurf war so mit zwei Zeilen überschrieben.
    const api = fakeApi();
    api.list.mockRejectedValueOnce(new Error('Keine Verbindung.'));
    render(<Page api={api} sendCommand={acceptedCommand} status={baseStatus} />);
    expect(await screen.findByRole('alert')).toHaveTextContent('Keine Verbindung.');
    expect(screen.queryByLabelText(de.configuration.profileName)).not.toBeInTheDocument();
    expect(screen.queryByText(de.configuration.noProfiles)).not.toBeInTheDocument();
    fireEvent.click(button(de.configuration.reload));
    expect(await screen.findByLabelText(de.configuration.profileName)).toHaveValue('draft-sim');
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('aktiviert nicht zweimal', async () => {
    const api = fakeApi();
    const view = (activation: ProfileActivationStatus | null) => (
      <Page activation={activation} api={api} sendCommand={acceptedCommand} status={baseStatus} />
    );
    const { rerender } = render(view(null));
    await screen.findByText('1/6');
    fireEvent.click(button(de.configuration.expert));
    fireEvent.click(button(de.configuration.validate));
    await screen.findByText(de.configuration.valid);
    let answer: (activation: ProfileActivation) => void = () => undefined;
    api.activate.mockImplementation(() => new Promise((resolve) => (answer = resolve)));
    // Vorher wird noch gespeichert und geprüft. Auch währenddessen zählt ein zweiter Druck nicht.
    const pressed = apply();
    fireEvent.click(pressed);
    expect(pressed).toBeDisabled();
    fireEvent.click(pressed);
    await waitFor(() => expect(api.activate).toHaveBeenCalledTimes(1));
    expect(apply()).toBeDisabled();
    // Bis der Status den Wechsel zeigt, vergeht ein Augenblick.
    await act(async () => {
      answer(activated('draft-sim'));
      await new Promise((resolve) => setTimeout(resolve, 50));
    });
    expect(apply()).toBeDisabled();
    rerender(view({ name: 'draft-sim', state: 'starting', message: null }));
    expect(apply()).toBeDisabled();
    rerender(view({ name: 'draft-sim', state: 'rolled_back', message: 'Pin fehlt.' }));
    expect(apply()).toBeEnabled();
  });

  it('löscht einen Entwurf erst nach einer Rückfrage, auch einen, der sich nicht öffnen lässt', async () => {
    // Er ließ sich weder öffnen noch ersetzen. Es blieb nur ein anderer Name.
    const api = fakeApi([
      { name: 'sim', active: true, draft: false, changed_by_hand: false, file_missing: false },
      { name: 'kaputt', active: false, draft: true, changed_by_hand: false, file_missing: false },
    ]);
    api.read.mockImplementation(async (name) => {
      if (name === 'kaputt') throw new Error('kaputt.toml lässt sich nicht lesen.');
      return profileToml;
    });
    render(<Page api={api} sendCommand={acceptedCommand} status={baseStatus} />);
    await screen.findByText('kaputt');
    // Was gilt oder galt, bleibt: Zu ihm geht jemand zurück, wenn ein neues nicht taugt.
    expect(screen.getAllByRole('button', { name: de.configuration.delete })).toHaveLength(1);
    fireEvent.click(button(de.configuration.delete));
    expect(screen.getByRole('dialog')).toHaveTextContent('„kaputt“ endgültig gelöscht');
    expect(api.remove).not.toHaveBeenCalled();
    fireEvent.click(button(de.configuration.deleteConfirm));
    await waitFor(() => expect(screen.queryByText('kaputt')).not.toBeInTheDocument());
    expect(api.remove).toHaveBeenCalledExactlyOnceWith('kaputt');
  });

  it('SAFETY: sagt, wenn in der Datei etwas anderes steht, als die Maschine benutzt', async () => {
    // Die Seite zeigte die neuen Werte samt Funktionstests, und die Maschine fuhr mit den alten.
    const api = fakeApi([
      { name: 'sim', active: true, draft: false, changed_by_hand: true, file_missing: false },
    ]);
    api.readActivated.mockResolvedValue(profileToml.replace('Simulator', 'Von davor'));
    render(<Page api={api} sendCommand={acceptedCommand} status={baseStatus} />);
    expect(await screen.findByText('von Hand geändert')).toBeInTheDocument();
    // Prüfen und aktivieren lässt es sich, die Funktionstests gelten einer anderen Fassung.
    expect(
      screen.queryByRole('button', { name: de.configuration.functionTests }),
    ).not.toBeInTheDocument();
    fireEvent.click(button(de.configuration.reuse));
    fireEvent.click(await screen.findByRole('button', { name: de.configuration.validate }));
    expect(await screen.findByText(/so wie es zuletzt aktiviert wurde/)).toBeInTheDocument();
    expect(screen.queryByText(/genau wie es hier steht/)).not.toBeInTheDocument();
    fireEvent.click(await screen.findByRole('button', { name: /„sim“ aktivieren/ }));
    await waitFor(() => expect(api.activate).toHaveBeenCalledOnce());
  });

  it('SAFETY: vergleicht mit dem, womit die Maschine arbeitet, nicht mit der Datei', async () => {
    // „Keine Abweichung zum aktiven Profil“ stand da, während sie mit anderen Werten fuhr (B-301).
    const api = fakeApi([
      { name: 'sim', active: true, draft: false, changed_by_hand: true, file_missing: false },
    ]);
    api.readActivated.mockResolvedValue(profileToml.replace('Simulator', 'Von davor'));
    const rendered = render(<Page api={api} sendCommand={acceptedCommand} status={baseStatus} />);
    fireEvent.click(await screen.findByRole('button', { name: de.configuration.reuse }));
    fireEvent.click(button(de.configuration.expert));
    const section = () => screen.getByRole('region', { name: de.configuration.diff });
    await waitFor(() => expect(section()).toHaveTextContent('Von davor'));
    expect(section()).toHaveTextContent('Simulator');
    expect(api.readActivated).toHaveBeenCalledWith('sim');
    rendered.unmount();

    // Vor diesem Stand hob das niemand auf. Behauptet wird dann nichts.
    api.readActivated.mockResolvedValue(null);
    render(<Page api={api} sendCommand={acceptedCommand} status={baseStatus} />);
    fireEvent.click(await screen.findByRole('button', { name: de.configuration.reuse }));
    fireEvent.click(button(de.configuration.expert));
    await waitFor(() => expect(section()).toHaveTextContent(de.configuration.unknownDiff));
    expect(screen.queryByRole('button', { name: de.configuration.reload })).not.toBeInTheDocument();
  });

  it('SAFETY: sagt, wenn es die Datei des aktiven Profils nicht mehr gibt', async () => {
    // „Zurzeit gilt noch kein Profil. Die Steuerung bleibt aus“ stand da, und die Maschine war bereit
    // zu fahren (B-318).
    const api = fakeApi([
      { name: 'sim', active: true, draft: false, changed_by_hand: false, file_missing: true },
    ]);
    api.read.mockRejectedValue(new Error('Das Maschinenprofil wurde nicht gefunden.'));
    api.readActivated.mockResolvedValue(profileToml.replace('Simulator', 'Von davor'));
    render(<Page api={api} sendCommand={acceptedCommand} status={baseStatus} />);
    expect(await screen.findByText('Datei fehlt oder ist unlesbar')).toBeInTheDocument();
    fireEvent.click(button(de.configuration.expert));
    // Zurück kommt es als Entwurf, mit dem Wortlaut, mit dem es aktiviert ist.
    const editor = () => screen.getByRole('textbox', { name: de.configuration.expert });
    await waitFor(() => expect((editor() as HTMLTextAreaElement).value).toContain('Von davor'));
    expect(screen.getByText(de.configuration.noDiff)).toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    // Unter seinem Namen ist nichts mehr zu öffnen, auch nicht zum Prüfen der Achsen.
    for (const gone of [de.configuration.reuse, de.configuration.functionTests]) {
      expect(screen.queryByRole('button', { name: gone })).not.toBeInTheDocument();
    }
    fireEvent.click(button(de.configuration.newDraft));
    fireEvent.click(button(de.configuration.validate));
    expect(await screen.findByText(/Seine Datei fehlt oder ist unlesbar/)).toBeInTheDocument();
    expect(screen.queryByText(/gilt noch kein Profil/)).not.toBeInTheDocument();
    expect(api.save.mock.lastCall?.[0]).toBe('draft-sim');
    expect(api.read).not.toHaveBeenCalled();

    // Weiß auch das niemand mehr, behauptet die Seite nichts.
    cleanup();
    api.readActivated.mockResolvedValue(null);
    render(<Page api={api} sendCommand={acceptedCommand} status={baseStatus} />);
    fireEvent.click(await screen.findByRole('button', { name: de.configuration.expert }));
    await waitFor(() =>
      expect(screen.getByRole('region', { name: de.configuration.diff })).toHaveTextContent(
        de.configuration.unknownDiff,
      ),
    );
    // „Bitte ganz lesen“ hilft hier niemandem, denn es gibt nichts zu lesen.
    fireEvent.click(button(de.configuration.newDraft));
    expect(await screen.findByRole('alert')).toHaveTextContent(de.configuration.unknownText);
  });

  it('fragt nur dann danach, wenn die Datei anders lautet', async () => {
    const api = fakeApi();
    render(<Page api={api} sendCommand={acceptedCommand} status={baseStatus} />);
    await screen.findByRole('button', { name: de.configuration.functionTests });
    expect(api.readActivated).not.toHaveBeenCalled();
  });

  it.each([
    [
      { name: 'Meine Fräse', new: false, tools: 12, systems: ['g54', 'g59.1'] },
      'an der Maschine „Meine Fräse“ schon eingerichtet ist: 12 Werkzeuge, Nullpunkte in G54, G59.1.',
    ],
    [
      { name: 'Meine Fräse', new: false, tools: 1, systems: [] },
      'ist: 1 Werkzeug, kein Nullpunkt.',
    ],
    [
      { name: 'Meine Fräse', new: false, tools: null, systems: [] },
      'eine Werkzeugtabelle, die nicht zu lesen ist, kein Nullpunkt.',
    ],
    [
      { name: 'Neue', new: true, tools: 0, systems: [] },
      'An der Maschine „Neue“ ist noch nichts eingerichtet',
    ],
  ] as const)(
    'SAFETY: sagt vor dem Aktivieren, wessen Nullpunkte und Werkzeuge danach gelten (%#)',
    async (machine, says) => {
      const api = fakeApi();
      api.validate.mockImplementation(async (name) => ({
        ...valid(name),
        machine: { ...machine, systems: [...machine.systems] },
      }));
      render(<Page api={api} sendCommand={acceptedCommand} status={baseStatus} />);
      fireEvent.click(button(de.configuration.expert));
      fireEvent.click(await screen.findByRole('button', { name: de.configuration.validate }));
      expect(await screen.findByText(new RegExp(escaped(says)))).toBeInTheDocument();
    },
  );

  describe('nach „aktivieren“', () => {
    const view = (api: ReturnType<typeof fakeApi>, onNotActivated = vi.fn(), isShown = true) => (
      <Page
        api={api}
        isShown={isShown}
        onNotActivated={onNotActivated}
        sendCommand={acceptedCommand}
        status={baseStatus}
      />
    );
    const readyToActivate = async (api: ReturnType<typeof fakeApi>, onNotActivated = vi.fn()) => {
      const page = render(view(api, onNotActivated));
      await screen.findByText('1/6');
      fireEvent.click(button(de.configuration.expert));
      fireEvent.click(button(de.configuration.validate));
      await screen.findByText(de.configuration.valid);
      return page;
    };

    it('SAFETY: geht es durch, auch wenn jemand die Ansicht gleich verlässt', async () => {
      // Sonst gälte still das alte Profil weiter, und die Maschine ließe sich damit einschalten.
      const api = fakeApi();
      const { unmount } = await readyToActivate(api);
      let saved: () => void = () => undefined;
      api.save.mockImplementationOnce(
        (name) =>
          new Promise(
            (resolve) =>
              (saved = () =>
                resolve({
                  name,
                  active: false,
                  draft: true,
                  changed_by_hand: false,
                  file_missing: false,
                })),
          ),
      );
      fireEvent.click(apply());
      await waitFor(() => expect(api.save).toHaveBeenCalledTimes(2));
      unmount();
      await act(async () => saved());
      await waitFor(() => expect(api.activate).toHaveBeenCalledWith('draft-sim', profileToml, []));
    });

    it('SAFETY: nennt der Auftrag den Text von diesem Moment', async () => {
      // Die Platte klemmt, er verlässt die Ansicht, kommt wieder und speichert etwas anderes. Aktiv
      // wurde das, und niemand hatte es verlangt. Der Service vergleicht den Text (B-251).
      const api = fakeApi();
      const { rerender } = await readyToActivate(api);
      let saved: () => void = () => undefined;
      api.save.mockImplementationOnce(
        (name) =>
          new Promise(
            (resolve) =>
              (saved = () =>
                resolve({
                  name,
                  active: false,
                  draft: true,
                  changed_by_hand: false,
                  file_missing: false,
                })),
          ),
      );
      fireEvent.click(apply());
      await waitFor(() => expect(api.save).toHaveBeenCalledTimes(2));
      rerender(view(api, undefined, false));
      rerender(view(api));
      const later = `${profileToml}# danach\n`;
      await screen.findByText('Profil „draft-sim“ aktivieren');
      fireEvent.change(screen.getByRole('textbox', { name: de.configuration.expert }), {
        target: { value: later },
      });
      fireEvent.click(button(de.configuration.saveDraft));
      await waitFor(() => expect(api.save).toHaveBeenLastCalledWith('draft-sim', later));
      await act(async () => saved());
      await waitFor(() => expect(api.activate).toHaveBeenCalledWith('draft-sim', profileToml, []));
    });

    describe.each([
      ['der Bediener die Ansicht verlassen hat', true],
      ['er noch da ist', false],
    ])('auch wenn %s', (_where, leaves) => {
      it.each([
        [
          'der Service es ablehnt',
          (api: ReturnType<typeof fakeApi>) =>
            api.activate.mockResolvedValue({
              name: 'draft-sim',
              status: 'rejected',
              reason: 'wrong_mode',
              message: 'Die Maschine ist eingeschaltet.',
            }),
          'Die Maschine ist eingeschaltet.',
        ],
        [
          'es sich nicht speichern lässt',
          (api: ReturnType<typeof fakeApi>) =>
            api.save.mockRejectedValue(new Error('Platte voll.')),
          'Platte voll.',
        ],
        [
          'es inzwischen eine neue Warnung gibt',
          (api: ReturnType<typeof fakeApi>) =>
            api.validate.mockImplementation(async (name) => ({
              ...valid(name),
              warnings: [warning('normally_open')],
            })),
          de.configuration.hasNewWarnings,
        ],
        [
          'er danach noch etwas getippt hat',
          (api: ReturnType<typeof fakeApi>) => {
            // Der Klick wirkt sofort, gespeichert ist noch nichts.
            const keep = api.list.getMockImplementation();
            api.list.mockImplementationOnce(async () => {
              fireEvent.change(screen.getByRole('textbox', { name: de.configuration.expert }), {
                target: { value: `${profileToml}# noch etwas\n` },
              });
              return (await keep?.()) ?? [];
            });
          },
          de.configuration.changedMeanwhile,
        ],
      ])('SAFETY: sagt die Meldungszeile, wenn %s', async (_, prepare, reason) => {
        // Unter der Liste und dem ganzen Text war die Ablehnung selbst in der Ansicht nicht zu sehen.
        const api = fakeApi();
        const onNotActivated = vi.fn();
        const { unmount } = await readyToActivate(api, onNotActivated);
        prepare(api);
        fireEvent.click(apply());
        if (leaves) unmount();
        await waitFor(() => expect(onNotActivated).toHaveBeenCalledTimes(1));
        expect(onNotActivated.mock.calls[0]?.[0]).toContain('draft-sim');
        expect(onNotActivated.mock.calls[0]?.[0]).toContain(reason);
      });
    });
  });

  describe('SAFETY: sagt ohne Antwort nicht, das Profil sei nicht aktiviert', () => {
    // Der Service holte es nach, und oben stand weiter das Gegenteil (B-256).
    const pressed = async (cause: Error, onNotActivated = vi.fn()) => {
      const api = fakeApi();
      const view = (activation: ProfileActivationStatus | null) => (
        <Page
          activation={activation}
          api={api}
          onNotActivated={onNotActivated}
          sendCommand={acceptedCommand}
          status={baseStatus}
        />
      );
      const { rerender } = render(view(null));
      await screen.findByText('1/6');
      fireEvent.click(button(de.configuration.expert));
      fireEvent.click(button(de.configuration.validate));
      await screen.findByText(de.configuration.valid);
      api.activate.mockRejectedValueOnce(cause);
      fireEvent.click(apply());
      await screen.findByRole('alert');
      return { onNotActivated, show: (now: ProfileActivationStatus) => rerender(view(now)) };
    };
    const unanswered = new ProfileApiError('Keine Antwort.', 'internal_error', 0);
    const refused = new ProfileApiError('Belegt.', 'busy', 409);
    const ready = (name: string) => ({ name, state: 'ready', message: null }) as const;

    it.each([
      ['es kam keine', unanswered, 'ist offen', 'draft-sim'],
      ['es kam eine Absage', refused, 'ist nicht aktiviert', undefined],
    ])('%s', async (_, cause, text, open) => {
      const { onNotActivated } = await pressed(cause);
      expect(screen.getByRole('alert')).toHaveTextContent(text);
      expect(screen.getByRole('alert')).toHaveTextContent(cause.message);
      expect(onNotActivated).toHaveBeenCalledWith(expect.stringContaining(text), open);
    });

    it('und nimmt es zurück, sobald es doch gilt', async () => {
      const { show } = await pressed(unanswered);
      show(ready('anderes'));
      expect(screen.getByRole('alert')).toHaveTextContent('ist offen');
      // Dass es gescheitert ist, heißt nicht, dass es gilt.
      show({ name: 'draft-sim', state: 'rolled_back', message: 'Pin fehlt.' });
      expect(screen.getByRole('alert')).toHaveTextContent('ist offen');
      show(ready('draft-sim'));
      expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    });

    it('SAFETY: eine Absage nimmt es nicht zurück', async () => {
      // Das andere Fenster hat unter diesem Namen vielleicht andere Werte aktiviert (B-265).
      const { show } = await pressed(refused);
      show(ready('draft-sim'));
      expect(screen.getByRole('alert')).toHaveTextContent('ist nicht aktiviert');
    });
  });

  it('meldet, dass der Service einen Auftrag angenommen hat', async () => {
    // Was davor abgelehnt war, ist damit überholt, auch zu einem anderen Profil.
    const api = fakeApi();
    const [onAccepted, onNotActivated] = [vi.fn(), vi.fn()];
    const shared = { api, onAccepted, onNotActivated, sendCommand: acceptedCommand };
    render(<Page {...shared} status={baseStatus} />);
    await screen.findByText('1/6');
    api.activate.mockRejectedValueOnce(new Error('Belegt.'));
    await activateDraft(api);
    await waitFor(() => expect(onNotActivated).toHaveBeenCalledTimes(1));
    expect(onAccepted).not.toHaveBeenCalled();
    fireEvent.click(apply());
    await waitFor(() => expect(onAccepted).toHaveBeenCalledTimes(1));
  });

  describe('SAFETY: sagt neben der Taste, womit die Maschine arbeitet', () => {
    // Ob das Aktivieren ging, steht so auch da, wo er gerade hinsieht.
    const both = [
      { name: 'sim', active: true, draft: false, changed_by_hand: false, file_missing: false },
      { name: 'alt', active: false, draft: false, changed_by_hand: false, file_missing: false },
    ];
    const says = (text: string, name = 'sim') =>
      expect(screen.getByText(interpolate(text, { name }))).toBeInTheDocument();
    const { inForce, inForceAsHere, inForceButOther, noneInForce, wasInForce } = de.configuration;

    it('im Assistenten wie im Expertenmodus', async () => {
      render(<Page api={fakeApi(both)} sendCommand={acceptedCommand} status={baseStatus} />);
      await listed('alt');
      fireEvent.click(button(de.configuration.reuse));
      await screen.findByText('6/6');
      says(inForce);
      fireEvent.click(button(de.configuration.expert));
      says(inForce);
    });

    it('auch dass es gerade nicht läuft oder dass noch keines gilt', async () => {
      const api = fakeApi(both);
      const { unmount } = render(<Page api={api} sendCommand={acceptedCommand} status={null} />);
      await listed('alt');
      fireEvent.click(button(de.configuration.expert));
      says(wasInForce);
      unmount();
      const first = fakeApi([
        { name: 'neu', active: false, draft: true, changed_by_hand: false, file_missing: false },
      ]);
      render(<Page api={first} sendCommand={acceptedCommand} status={baseStatus} />);
      await listed('neu');
      fireEvent.click(button(de.configuration.expert));
      says(noneInForce);
    });

    it('und ob es dieselben Werte hat wie das im Editor', async () => {
      // Zwei Fenster, ein Name: Im Editor standen 801 Schritte, es liefen 640 (B-265).
      const api = fakeApi(both);
      render(<Page api={api} sendCommand={acceptedCommand} status={baseStatus} />);
      await listed('alt');
      fireEvent.click(button(de.configuration.functionTests));
      await screen.findByText('3/6');
      fireEvent.click(button(de.configuration.expert));
      says(inForceAsHere);
      fireEvent.click(button(de.configuration.validate));
      await screen.findByText(de.configuration.valid);
      // Bei eingeschalteter Maschine hieße es sonst, genau dieses Profil sei nicht aktiviert.
      expect(apply('sim')).toBeDisabled();
      fireEvent.change(screen.getByRole('textbox', { name: de.configuration.expert }), {
        target: { value: `${profileToml}# 801\n` },
      });
      says(inForceButOther);
    });

    it('auch wenn die Ablage es nicht weiß', async () => {
      // Die Platte war voll, als das neue schon lief.
      const activation = { name: 'alt', state: 'ready', message: 'Platte voll.' } as const;
      const shared = { activation, api: fakeApi(both), sendCommand: acceptedCommand };
      const { rerender } = render(<Page {...shared} status={baseStatus} />);
      await listed('alt');
      fireEvent.click(button(de.configuration.functionTests));
      await screen.findByText('3/6');
      fireEvent.click(button(de.configuration.expert));
      says(inForce, 'alt');
      // Mit welchen Werten es läuft, weiß dann niemand, auch wenn es im Editor steht.
      fireEvent.click(button(de.configuration.reuse));
      const name = screen.getByLabelText(de.configuration.profileName);
      await waitFor(() => expect(name).toHaveValue('alt'));
      says(inForce, 'alt');
      rerender(<Page {...shared} status={null} />);
      says(wasInForce, 'sim');
    });

    it('und nichts zu den Werten, solange es sie nicht kennt', async () => {
      // Einmal kam keine Antwort. Danach hieß es für immer, es gelte mit anderen Werten (B-277).
      const api = fakeApi(both);
      const view = (activation: ProfileActivationStatus | null) => (
        <Page activation={activation} api={api} sendCommand={acceptedCommand} status={baseStatus} />
      );
      const { rerender } = render(view(null));
      await listed('alt');
      fireEvent.click(button(de.configuration.functionTests));
      await screen.findByText('3/6');
      fireEvent.click(button(de.configuration.expert));
      says(inForceAsHere);
      expect(
        screen.queryByRole('button', { name: de.configuration.reload }),
      ).not.toBeInTheDocument();
      api.read.mockRejectedValueOnce(new Error('Zeit abgelaufen.'));
      rerender(view({ name: 'sim', state: 'ready', message: null }));
      expect(await screen.findByRole('alert')).toHaveTextContent('Zeit abgelaufen.');
      says(inForce);
      fireEvent.click(button(de.configuration.reload));
      await waitFor(() => says(inForceAsHere));
      expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    });
  });

  it('SAFETY: lässt das Profil, das gilt, noch einmal aktivieren, wenn es inzwischen anders lautet', async () => {
    // Von Hand in der Ablage geändert. Die Maschine arbeitet noch mit den alten Werten.
    const api = fakeApi();
    render(<Page api={api} sendCommand={acceptedCommand} status={baseStatus} />);
    await listed('sim');
    api.read.mockResolvedValue(`${profileToml}# 640\n`);
    fireEvent.click(button(de.configuration.functionTests));
    await waitFor(() =>
      expect(screen.queryByText(de.configuration.directionTest)).not.toBeInTheDocument(),
    );
    fireEvent.click(button(de.configuration.expert));
    expect(screen.getByRole('textbox', { name: de.configuration.expert })).toHaveValue(
      `${profileToml}# 640\n`,
    );
    fireEvent.click(button(de.configuration.validate));
    await screen.findByText(de.configuration.valid);
    expect(apply('sim')).toBeEnabled();
  });

  it.each(['wizard', 'expert'] as const)(
    'SAFETY: lässt auch das bisherige Profil wieder aktivieren, wenn die Steuerung nicht läuft (%s)',
    async (mode) => {
      // Nach einer geänderten Datei muss jemand entscheiden, ob es noch gilt (B-263).
      const api = fakeApi();
      render(<Page api={api} sendCommand={acceptedCommand} status={null} />);
      await listed('sim');
      expect(
        screen.queryByRole('button', { name: de.configuration.functionTests }),
      ).not.toBeInTheDocument();
      fireEvent.click(button(de.configuration.reuse));
      await screen.findByText('6/6');
      fireEvent.click(button(de.configuration[mode]));
      fireEvent.click(button(de.configuration.validate));
      await screen.findByText(de.configuration.valid);
      fireEvent.click(apply('sim'));
      await waitFor(() => expect(api.activate).toHaveBeenCalledWith('sim', profileToml, []));
      expect(api.save).not.toHaveBeenCalled();
    },
  );

  it('meldet jeden neuen Versuch, damit ein alter Fehlschlag verschwindet', async () => {
    const onAttempt = vi.fn();
    const shared = { api: fakeApi(), onAttempt, sendCommand: acceptedCommand, status: baseStatus };
    render(<Page {...shared} />);
    await screen.findByText('1/6');
    expect(onAttempt).not.toHaveBeenCalled();
    fireEvent.click(button(de.configuration.saveDraft));
    expect(onAttempt).toHaveBeenCalledTimes(1);
  });

  it('lässt stehen, warum nichts aktiviert ist, auch wenn eine neue Liste kommt', async () => {
    const api = fakeApi();
    const view = (activation: ProfileActivationStatus | null) => (
      <Page activation={activation} api={api} sendCommand={acceptedCommand} status={baseStatus} />
    );
    const { rerender } = render(view(null));
    await screen.findByText('1/6');
    fireEvent.click(button(de.configuration.expert));
    fireEvent.click(button(de.configuration.validate));
    await screen.findByText(de.configuration.valid);
    api.activate.mockRejectedValueOnce(new Error('Keine Verbindung.'));
    fireEvent.click(apply());
    expect(await screen.findByRole('alert')).toHaveTextContent('Keine Verbindung.');
    const asked = api.list.mock.calls.length;
    rerender(view({ name: 'anderes', state: 'ready', message: null }));
    await waitFor(() => expect(api.list.mock.calls.length).toBeGreaterThan(asked));
    await act(async () => undefined);
    expect(screen.getByRole('alert')).toHaveTextContent('Keine Verbindung.');
  });

  it('sagt auch in der Meldungszeile, warum es nicht weitergeht', async () => {
    const api = fakeApi();
    const onFailure = vi.fn();
    const shared = { api, onFailure, sendCommand: acceptedCommand, status: baseStatus };
    render(<Page {...shared} />);
    fireEvent.change(await screen.findByLabelText(de.configuration.profileName), {
      target: { value: ' ' },
    });
    fireEvent.click(button(de.configuration.next));
    await waitFor(() => expect(onFailure).toHaveBeenCalledWith(de.configuration.missing.names));
    expect(screen.getByRole('alert')).toHaveTextContent(de.configuration.missing.names);
  });

  it('nimmt keine zweite Anfrage an, solange die erste läuft', async () => {
    // Sie verglich mit einem alten Stand und hielt den eigenen Text für den eines anderen.
    const api = fakeApi();
    render(<Page api={api} sendCommand={acceptedCommand} status={baseStatus} />);
    const name = await screen.findByLabelText(de.configuration.profileName);
    fireEvent.click(button(de.configuration.saveDraft));
    await waitFor(() => expect(api.save).toHaveBeenCalledTimes(1));
    fireEvent.click(button(de.configuration.expert));
    const text = screen.getByRole('textbox', { name: de.configuration.expert });

    let list: () => void = () => undefined;
    const profiles = await api.list();
    api.list.mockImplementationOnce(
      () => new Promise((resolve) => (list = () => resolve(profiles))),
    );
    fireEvent.change(text, { target: { value: `${profileToml}# eins\n` } });
    fireEvent.click(button(de.configuration.saveDraft));
    fireEvent.change(text, { target: { value: `${profileToml}# eins\n# zwei\n` } });
    expect(button(de.configuration.validate)).toBeDisabled();
    expect(button(de.configuration.saveDraft)).toBeDisabled();
    await act(async () => list());
    await waitFor(() => expect(button(de.configuration.validate)).toBeEnabled());
    fireEvent.click(button(de.configuration.validate));
    expect(await screen.findByText(de.configuration.valid)).toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    expect(name).not.toBeInTheDocument();
  });

  it('zeigt die übrigen Profile auch, wenn sich das aktive nicht lesen lässt', async () => {
    // Nur mit einem anderen kommt die Maschine dann wieder in Gang.
    const api = fakeApi([
      { name: 'kaputt', active: true, draft: false, changed_by_hand: false, file_missing: false },
      { name: 'neu', active: false, draft: true, changed_by_hand: false, file_missing: false },
    ]);
    const read = api.read.getMockImplementation();
    api.read.mockImplementation(async (name) => {
      if (name === 'kaputt') throw new Error('Die Datei ist beschädigt.');
      return (await read?.(name)) ?? '';
    });
    render(<Page api={api} sendCommand={acceptedCommand} status={baseStatus} />);
    expect(await screen.findByRole('alert')).toHaveTextContent('Die Datei ist beschädigt.');
    await listed('neu');
    fireEvent.click(button(de.configuration.resume));
    expect(await screen.findByLabelText(de.configuration.profileName)).toHaveValue('neu');
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it.each(['list', 'read'] as const)(
    'SAFETY: zeigt nur, was auf die letzte Frage kam (%s)',
    async (slow) => {
      // Die Antwort von davor kam als letzte. Dann fehlte der Entwurf, den die Störung nennt, oder
      // der Richtungstest ging nach den alten Werten (B-281).
      const api = fakeApi();
      const view = (name: string) => (
        <Page
          activation={{ name, state: 'ready', message: null }}
          api={api}
          sendCommand={acceptedCommand}
          status={baseStatus}
        />
      );
      const { rerender } = render(view('eins'));
      await listed('sim');
      fireEvent.click(button(de.configuration.functionTests));
      await screen.findByText(de.configuration.directionTest);
      const before = await api.list();
      const late: (() => void)[] = [];
      if (slow === 'list') {
        api.list.mockImplementationOnce(
          () => new Promise((resolve) => late.push(() => resolve(before))),
        );
      } else {
        api.read.mockImplementationOnce(
          () => new Promise((resolve) => late.push(() => resolve(profileToml))),
        );
      }
      rerender(view('zwei'));
      await waitFor(() => expect(late).toHaveLength(1));

      api.list.mockResolvedValue([
        ...before,
        { name: 'sim-2', active: false, draft: true, changed_by_hand: false, file_missing: false },
      ]);
      api.read.mockResolvedValue(`${profileToml}# 640\n`);
      rerender(view('drei'));
      await listed('sim-2');
      const isUpToDate = () => {
        expect(screen.getByText('sim-2')).toBeInTheDocument();
        expect(screen.queryByText(de.configuration.directionTest)).not.toBeInTheDocument();
      };
      await waitFor(isUpToDate);
      await act(async () => late[0]?.());
      isUpToDate();
    },
  );

  it('nennt keinen Fehler mehr, wenn die Liste inzwischen da ist', async () => {
    const api = fakeApi();
    const view = (name: string) => (
      <Page
        activation={{ name, state: 'ready', message: null }}
        api={api}
        sendCommand={acceptedCommand}
        status={baseStatus}
      />
    );
    const { rerender } = render(view('eins'));
    await listed('sim');
    let fail: () => void = () => undefined;
    api.list.mockImplementationOnce(
      () => new Promise((_, reject) => (fail = () => reject(new Error('Zeit abgelaufen.')))),
    );
    const asked = api.list.mock.calls.length;
    rerender(view('zwei'));
    await waitFor(() => expect(api.list).toHaveBeenCalledTimes(asked + 1));
    rerender(view('drei'));
    await waitFor(() => expect(api.list).toHaveBeenCalledTimes(asked + 2));
    await act(async () => fail());
    expect(await listed('sim')).toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('SAFETY: zeigt auch nach dem Speichern keine Liste von davor', async () => {
    // Während er speicherte, blieb die Steuerung aus und nannte einen neuen Entwurf.
    const api = fakeApi();
    const view = (failure: string | null) => (
      <Page api={api} failure={failure} sendCommand={acceptedCommand} status={null} />
    );
    const { rerender } = render(view(null));
    await listed('sim');
    const before = await api.list();
    let late: () => void = () => undefined;
    const asked = api.list.mock.calls.length;
    api.list.mockImplementationOnce(() => new Promise((resolve) => (late = () => resolve(before))));
    fireEvent.click(button(de.configuration.saveDraft));
    await waitFor(() => expect(api.list).toHaveBeenCalledTimes(asked + 1));
    api.list.mockResolvedValue([
      ...before,
      { name: 'sim-2', active: false, draft: true, changed_by_hand: false, file_missing: false },
    ]);
    rerender(view('Der Inhalt der Datei liegt als Entwurf „sim-2“ bereit.'));
    await listed('sim-2');
    await act(async () => late());
    await waitFor(() => expect(api.save).toHaveBeenCalled());
    await listed('draft-sim');
    expect(screen.getByText('sim-2')).toBeInTheDocument();
  });

  it('tut nach dem Speichern nicht so, als gäbe es nur den eigenen Entwurf', async () => {
    // Während er speicherte, ließ sich die neue Liste nicht lesen.
    const api = fakeApi();
    const view = (failure: string | null) => (
      <Page api={api} failure={failure} sendCommand={acceptedCommand} status={null} />
    );
    const { rerender } = render(view(null));
    await listed('sim');
    let save: () => void = () => undefined;
    const draft = {
      name: 'draft-sim',
      active: false,
      draft: true,
      changed_by_hand: false,
      file_missing: false,
    };
    api.save.mockImplementationOnce(() => new Promise((resolve) => (save = () => resolve(draft))));
    fireEvent.click(button(de.configuration.saveDraft));
    await waitFor(() => expect(api.save).toHaveBeenCalled());
    api.list.mockRejectedValueOnce(new Error('Zeit abgelaufen.'));
    rerender(view('Die Karte antwortet nicht.'));
    expect(await screen.findByRole('alert')).toHaveTextContent('Zeit abgelaufen.');
    await act(async () => save());
    expect(document.querySelectorAll('.profiles__name')).toHaveLength(0);
    fireEvent.click(button(de.configuration.reload));
    expect(await listed('sim')).toBeInTheDocument();
  });

  it.each(['list', 'read'] as const)(
    'SAFETY: glaubt nichts Altem, wenn das Neue nicht zu haben ist (%s)',
    async (missing) => {
      // Ein anderes Gerät hat gewechselt. Der Richtungstest ginge an dessen Achsen.
      const api = fakeApi();
      const view = (activation: ProfileActivationStatus | null) => (
        <Page activation={activation} api={api} sendCommand={acceptedCommand} status={baseStatus} />
      );
      const { rerender } = render(view(null));
      await listed('sim');
      fireEvent.click(button(de.configuration.functionTests));
      await screen.findByText(de.configuration.directionTest);

      api[missing].mockRejectedValueOnce(new Error('Zeit abgelaufen.'));
      rerender(view({ name: 'fremd', state: 'ready', message: null }));
      expect(await screen.findByRole('alert')).toHaveTextContent('Zeit abgelaufen.');
      expect(screen.queryByText(de.configuration.directionTest)).not.toBeInTheDocument();
      fireEvent.click(button(de.configuration.reload));
      expect(await screen.findByText(de.configuration.directionTest)).toBeInTheDocument();
    },
  );

  it('sagt nicht mehr, dass die Liste fehlt, sobald sie von allein wieder da ist', async () => {
    const api = fakeApi();
    const view = (activation: ProfileActivationStatus | null) => (
      <Page activation={activation} api={api} sendCommand={acceptedCommand} status={baseStatus} />
    );
    const { rerender } = render(view(null));
    await listed('sim');
    api.list.mockRejectedValueOnce(new Error('Zeit abgelaufen.'));
    rerender(view({ name: 'fremd', state: 'ready', message: null }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Zeit abgelaufen.');
    rerender(view({ name: 'sim', state: 'ready', message: null }));
    await listed('sim');
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('lässt Haken und Ergebnis stehen, wenn jemand dasselbe noch einmal wählt', async () => {
    const api = fakeApi();
    render(<Page api={api} sendCommand={acceptedCommand} status={baseStatus} />);
    await listed('sim');
    fireEvent.click(button(de.configuration.next));
    await screen.findByText('2/6');
    fireEvent.click(button(de.configuration.detect));
    const answer = await screen.findByText(detected('draft-sim').controller.message);
    fireEvent.click(screen.getByText(de.configuration.controllerSim));
    expect(answer).toBeInTheDocument();
    fireEvent.click(screen.getByText(de.configuration.controllerMesa));
    expect(answer).not.toBeInTheDocument();
  });

  it('SAFETY: fragt bei einem anderen Profil nach jeder Warnung neu', async () => {
    const api = fakeApi([
      { name: 'sim', active: true, draft: false, changed_by_hand: false, file_missing: false },
      {
        name: 'draft-xyz',
        active: false,
        draft: true,
        changed_by_hand: false,
        file_missing: false,
      },
    ]);
    const open = warning('normally_open');
    api.validate.mockImplementation(async (name) => ({ ...valid(name), warnings: [open] }));
    render(<Page api={api} sendCommand={acceptedCommand} status={baseStatus} />);
    await listed('draft-xyz');
    fireEvent.click(button(de.configuration.expert));
    fireEvent.click(button(de.configuration.validate));
    fireEvent.click(await screen.findByRole('checkbox', { name: open.message }));
    expect(apply('draft-xyz')).toBeEnabled();

    fireEvent.click(button(de.configuration.newDraft));
    await waitFor(() =>
      expect(screen.getByLabelText(de.configuration.profileName)).toHaveValue('draft-sim'),
    );
    fireEvent.click(button(de.configuration.validate));
    expect(await screen.findByRole('checkbox', { name: open.message })).not.toBeChecked();
    expect(apply()).toBeDisabled();
  });

  it('SAFETY: führt zurück zum vorigen Profil, ohne es anzurühren', async () => {
    // Wer dessen Namen eintippte, überschrieb es beim Prüfen mit dem Versuch (B-218).
    const api = fakeApi([
      {
        name: 'spindelprobe',
        active: true,
        draft: false,
        changed_by_hand: false,
        file_missing: false,
      },
      { name: 'fraese', active: false, draft: false, changed_by_hand: false, file_missing: false },
    ]);
    const right = `${profileToml}# die richtige\n`;
    api.read.mockImplementation(async (name) => (name === 'fraese' ? right : profileToml));
    render(<Page api={api} sendCommand={acceptedCommand} status={baseStatus} />);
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
    fireEvent.click(apply('fraese'));
    await waitFor(() => expect(api.activate).toHaveBeenCalledWith('fraese', right, []));
    expect(api.save).not.toHaveBeenCalled();
  });

  it('öffnet das vorige Profil im Assistenten gleich bei der Prüfung', async () => {
    const api = fakeApi([
      { name: 'sim', active: true, draft: false, changed_by_hand: false, file_missing: false },
      { name: 'fraese', active: false, draft: false, changed_by_hand: false, file_missing: false },
    ]);
    render(<Page api={api} sendCommand={acceptedCommand} status={baseStatus} />);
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
      {
        name: 'draft-sim',
        active: true,
        draft: false,
        changed_by_hand: false,
        file_missing: false,
      },
      {
        name: 'draft-sim-2',
        active: false,
        draft: false,
        changed_by_hand: false,
        file_missing: false,
      },
    ]);
    render(<Page api={api} sendCommand={acceptedCommand} status={baseStatus} />);
    expect(await screen.findByLabelText(de.configuration.profileName)).toHaveValue('draft-sim-3');
  });

  it('geht nach dem Aktivieren weiter, ohne noch einmal zu speichern', async () => {
    const api = fakeApi();
    const view = (activation: ProfileActivationStatus | null) => (
      <Page activation={activation} api={api} sendCommand={acceptedCommand} status={baseStatus} />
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
      { name: 'sim', active: true, draft: false, changed_by_hand: false, file_missing: false },
      {
        name: 'draft-xyz',
        active: false,
        draft: true,
        changed_by_hand: false,
        file_missing: false,
      },
    ]);
    render(<Page api={api} sendCommand={acceptedCommand} status={baseStatus} />);

    await listed('draft-xyz');
    fireEvent.click(screen.getByRole('button', { name: de.configuration.resume }));

    await waitFor(() => expect(api.read).toHaveBeenCalledWith('draft-xyz'));
  });
});

/** Die Seite hebt auf, was im Editor steht, auch während jemand eine andere Ansicht ansieht. */
function Page({
  isShown = true,
  ...props
}: Omit<
  ComponentProps<typeof ConfigurationView>,
  'draft' | 'onAccepted' | 'onAttempt' | 'onDraft' | 'onFailure' | 'onNotActivated'
> & {
  isShown?: boolean;
  onAccepted?: () => void;
  onAttempt?: () => void;
  onFailure?: (message: string) => void;
  onNotActivated?: (message: string, open?: string) => void;
}) {
  const [draft, setDraft] = useState<ProfileDraft | null>(null);
  const nothing = () => undefined;
  const silent = {
    onAccepted: nothing,
    onAttempt: nothing,
    onFailure: nothing,
    onNotActivated: nothing,
  };
  const shown = { ...silent, ...props, draft, onDraft: setDraft };
  return isShown ? <ConfigurationView {...shown} /> : null;
}

const button = (name: string) => screen.getByRole('button', { name });

/** Die Taste, die dieses Profil aktiviert. Für ein anderes gibt es sie dann nicht. */
const apply = (name = 'draft-sim') => button(interpolate(de.configuration.apply, { name }));

/** Die Zeile eines Profils in der Liste. */
const listed = (name: string) => screen.findByText(name, { selector: '.profiles__name strong' });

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
  fireEvent.click(apply());
  await waitFor(() => expect(api.activate).toHaveBeenCalled());
}

const escaped = (text: string) => text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');

function fakeApi(
  initial: ProfileDescriptor[] = [
    { name: 'sim', active: true, draft: false, changed_by_hand: false, file_missing: false },
  ],
) {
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
    readActivated: vi.fn<ProfileApi['readActivated']>().mockResolvedValue(profileToml),
    save: vi.fn<ProfileApi['save']>().mockImplementation(async (name, content) => {
      toml.set(name, content);
      const descriptor = {
        name,
        active: false,
        draft: true,
        changed_by_hand: false,
        file_missing: false,
      };
      profiles = [...profiles.filter((profile) => profile.name !== name), descriptor];
      return descriptor;
    }),
    remove: vi.fn<ProfileApi['remove']>().mockImplementation(async (name) => {
      profiles = profiles.filter((profile) => profile.name !== name);
    }),
    validate: vi.fn<ProfileApi['validate']>().mockImplementation(async (name) => valid(name)),
    activate: vi.fn<ProfileApi['activate']>().mockImplementation(async (name, content) => {
      if (toml.get(name) !== content) {
        const message = `„${name}“ lautet inzwischen anders.`;
        return { name, status: 'rejected', reason: 'confirmation_required', message };
      }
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

/** Der Service gibt jeden Text erst her, wenn der Test es sagt. */
function answersOnDemand(api: ReturnType<typeof fakeApi>) {
  const waiting = new Map<string, (text: string) => void>();
  const given = new Map<string, string>();
  api.read.mockImplementation((name) => {
    const text = given.get(name);
    if (text !== undefined) return Promise.resolve(text);
    return new Promise((resolve) => waiting.set(name, resolve));
  });
  return {
    give: async (name: string, text: string) => {
      await waitFor(() => expect(waiting.has(name)).toBe(true));
      given.set(name, text);
      await act(async () => waiting.get(name)?.(text));
    },
  };
}

function valid(name: string): ProfileValidation {
  return { name, valid: true, errors: [], warnings: [], machine: null };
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
