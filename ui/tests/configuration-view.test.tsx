import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { useState, type ComponentProps } from 'react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { ProfileApiError, type ProfileDescriptor } from '../src/api/profile-api';
import type { ProfileActivation, ProfileValidation } from '../src/api/profile-api';
import type { ProfileActivationStatus, StatusData } from '../src/api/protocol';
import type { StorageApi } from '../src/api/storage-api';
import type { ProfileDraft } from '../src/features/profile/draft';
import type { CommandSender } from '../src/features/setup/use-continuous-jog';
import { de, interpolate } from '../src/i18n/de';
import { ConfigurationView } from '../src/views/configuration-view';
import { fakeStorage, plan } from './fake-storage';
import { baseStatus } from './fixtures';
import {
  accepted,
  active,
  answersOnDemand,
  descriptor,
  fakeProfiles,
  former,
  profileToml,
  valid,
  warning,
  type FakeProfiles,
} from './profile-service';
import { stored, versionOf } from './stored';

afterEach(cleanup);

const texts = de.configuration;

describe('Was der Bediener schreibt', () => {
  it('macht aus jeder Eingabe einen Namen, den der Service annimmt', async () => {
    // Zu „Meine Fräse 2“ hieß es nur, das Profil sei nicht gültig.
    const api = fakeProfiles();
    await opened(api, 'expert');
    const typed = async (value: string, stored: string) => {
      type(nameField(), value);
      expect(screen.getByText(stored, { selector: '.profile-form__name' })).toBeInTheDocument();
      press(texts.saveDraft);
      await waitFor(() => expect(api.save.mock.lastCall?.[0]).toBe(stored));
    };
    await typed('Meine Fräse 2', 'meine-fraese-2');
    await typed(' Fra\u0308se/groß! ', 'fraese-gross');
    await typed('7i95', 'draft-7i95');
    // Was der Service schon kennt, bekommt keinen neuen Namen.
    await typed('alt--neu-', 'alt--neu-');
    await typed('x'.repeat(70), 'x'.repeat(64));
  });

  it('SAFETY: lässt im Expertenmodus jedes Zeichen stehen', async () => {
    // Aus einem Profil für eine Karte wurde still eines für den Simulator, samt „gültig“.
    const api = fakeProfiles();
    await opened(api, 'expert');
    const text = `# Meine Fräse
[machine]
name = "Meine \\"Große\\""  # mit Kommentar

[ controller ]
type = 'mesa'
board = "7i95"
ip = "10.0.0.5"
`;
    type(editor(), text);
    await check();
    expect(api.save.mock.calls).toEqual([['draft-sim', text, null]]);
    // Gelesen hat ihn der Service, geändert nicht.
    expect(api.edit.mock.calls.flatMap(([, changes]) => changes)).toEqual([]);
    press(texts.expert);
    expect(await screen.findByRole('textbox', { name: texts.expert })).toHaveValue(text);
  });

  it('zeigt vor der Aktivierung, was anders ist', async () => {
    await opened(fakeProfiles(), 'expert');
    type(editor(), `# neu\n${profileToml}`);
    await check();
    // Nur diese Zeile. Alle anderen sind verschoben, aber nicht geändert.
    expect(differences()).toHaveTextContent(new RegExp(`^${texts.diff}\\+ # neu$`));
  });

  it('SAFETY: sagt nichts zu einem Text, der sich während der Prüfung geändert hat', async () => {
    const api = fakeProfiles();
    let answer: (result: ProfileValidation) => void = () => undefined;
    api.validate.mockImplementation(() => new Promise((resolve) => (answer = resolve)));
    await opened(api, 'check');
    await waitFor(() => expect(api.validate).toHaveBeenCalledTimes(1));
    press(texts.expert);
    await screen.findByRole('textbox', { name: texts.expert });
    type(editor(), `${profileToml}max_velocity_mm_min = 90000\n`);
    await act(async () => answer(valid('draft-sim')));
    expect(screen.getByRole('alert')).toHaveTextContent(texts.changedMeanwhile);

    // Auf der Prüfseite steht dann nichts von eben, sondern es wird neu gefragt.
    press(texts.validate);
    await waitFor(() => expect(api.validate).toHaveBeenCalledTimes(2));
    expect(screen.queryByText(texts.valid)).not.toBeInTheDocument();
    expect(apply()).toBeDisabled();
    expect(api.save.mock.lastCall?.[1]).toContain('90000');
    await act(async () => answer(valid('draft-sim')));
    expect(screen.getByText(texts.valid)).toBeInTheDocument();
    expect(apply()).toBeEnabled();

    // Ebenso der Name: „gültig“ gälte sonst einem anderen Profil.
    press(texts.expert);
    await screen.findByRole('textbox', { name: texts.expert });
    type(nameField(), 'anderes');
    press(texts.validate);
    await waitFor(() => expect(api.validate).toHaveBeenLastCalledWith('anderes'));
    expect(screen.queryByText(texts.valid)).not.toBeInTheDocument();
    expect(apply('anderes')).toBeDisabled();
  });

  it('prüft jeden Text von selbst, aber nur einmal', async () => {
    const api = fakeProfiles();
    // Wie im Betrieb braucht die Antwort einen Moment, und so lange fragt die Seite sichtbar.
    api.validate.mockImplementation(async () => {
      await new Promise((resolve) => setTimeout(resolve, 5));
      throw new Error('Zeit abgelaufen.');
    });
    await opened(api, 'check');
    expect(await screen.findByRole('alert')).toHaveTextContent('Zeit abgelaufen.');
    for (let look = 0; look < 3; look += 1) await settled();
    expect(api.validate).toHaveBeenCalledTimes(1);
    expect(screen.getByText(texts.notChecked)).toBeInTheDocument();
    api.validate.mockImplementation(async (name) => valid(name));
    press(texts.checkAgain);
    expect(await screen.findByText(texts.valid)).toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('nimmt beim Wechsel der Seite mit, was eben erst ins Feld getippt ist', async () => {
    const api = fakeProfiles();
    await opened(api, 'form');
    const machine = await screen.findByLabelText(de.profile.fields['machine.name']);
    let answer: () => void = () => undefined;
    const calculate = api.edit.getMockImplementation()!;
    api.edit.mockImplementationOnce(async (...request) => {
      await new Promise<void>((resolve) => (answer = resolve));
      return calculate(...request);
    });
    type(machine, 'Neue Fräse');
    fireEvent.blur(machine);
    press(texts.expert);
    await settled();
    expect(screen.queryByRole('textbox', { name: texts.expert })).not.toBeInTheDocument();
    await act(async () => answer());
    await waitFor(() =>
      expect(editor()).toHaveValue(profileToml.replace('Simulator', 'Neue Fräse')),
    );
  });

  it('SAFETY: bleibt auf der Seite, solange dort eine unbrauchbare Zahl steht', async () => {
    // Gespeichert und aktiviert wäre die alte, und niemand wüsste es.
    const api = fakeProfiles();
    await opened(api, 'form');
    fireEvent.click(await screen.findByRole('button', { name: /^Achsen/ }));
    const travel = await screen.findByLabelText('X, Größte Stelle');
    type(travel, '40o');
    fireEvent.blur(travel);
    const reason = interpolate(de.profile.noNumberAt, { label: 'X: Größte Stelle' });
    for (const key of [texts.validate, texts.expert]) {
      press(key);
      expect(await screen.findByRole('alert')).toHaveTextContent(reason);
      expect(travel).toBeInTheDocument();
    }
    press(texts.saveDraft);
    await settled();
    expect(screen.getByRole('alert')).toHaveTextContent(reason);
    expect(api.save).not.toHaveBeenCalled();
    type(travel, '400');
    fireEvent.blur(travel);
    press(texts.validate);
    await waitFor(() => expect(api.save.mock.lastCall?.[1]).toContain('travel_max_mm = 400'));
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('hebt auf, was im Editor steht, wenn jemand die Ansicht wechselt', async () => {
    // Einschalten geht nur unter „Einrichten“. Danach war alles Geschriebene weg.
    const api = fakeProfiles();
    const { leave, back } = await opened(api, 'expert');
    type(editor(), '# eine Stunde Arbeit');
    type(nameField(), 'fraese');
    leave();
    back();
    expect(await screen.findByRole('textbox', { name: texts.expert })).toHaveValue(
      '# eine Stunde Arbeit',
    );
    expect(nameField()).toHaveValue('fraese');
  });

  it('hebt auch auf, was jemand ohne ein einziges Profil anfängt', async () => {
    // Die Liste war leer, der Entwurf angelegt und weiter berichtigt. Nach einem Wechsel der Ansicht
    // stand still der gespeicherte Stand da, mit den falschen Schritten je Millimeter (B-233).
    const api = fakeProfiles([]);
    const { leave, back } = await opened(api, 'list');
    expect(screen.getByText(texts.noProfiles)).toBeInTheDocument();
    press(texts.newProfile);
    await waitFor(() => expect(button(texts.expert)).toBeEnabled());
    press(texts.expert);
    await screen.findByRole('textbox', { name: texts.expert });
    type(editor(), 'steps_per_mm = 320');
    press(texts.saveDraft);
    await waitFor(() => expect(api.save).toHaveBeenCalled());
    type(editor(), 'steps_per_mm = 800');
    leave();
    back();
    expect(await screen.findByRole('textbox', { name: texts.expert })).toHaveValue(
      'steps_per_mm = 800',
    );
    await settled();
    expect(editor()).toHaveValue('steps_per_mm = 800');
  });

  it('lässt ungespeicherten Text stehen, wenn ein anderes Gerät ein Profil aktiviert', async () => {
    const api = fakeProfiles();
    const { show } = await opened(api, 'expert', { status: null });
    type(editor(), `${profileToml}# eine Stunde Arbeit\n`);
    const asked = api.list.mock.calls.length;
    show({ activation: activation('fremd', 'starting') });
    show({ activation: activation('fremd', 'ready') });
    await waitFor(() => expect(api.list).toHaveBeenCalledTimes(asked + 1));
    await settled();
    expect(editor()).toHaveValue(`${profileToml}# eine Stunde Arbeit\n`);
  });

  it('fragt, bevor Ungespeichertes verloren geht', async () => {
    const api = fakeProfiles([active(), descriptor('alt')]);
    await opened(api, 'expert');
    type(editor(), '# Neu');
    await toList();
    press(texts.newDraft);
    const dialog = await screen.findByRole('dialog', { name: texts.discardTitle });
    expect(dialog).toHaveTextContent('In „alt“ ist etwas geändert');
    press(de.common.cancel);
    press(texts.expert);
    await waitFor(() => expect(editor()).toHaveValue('# Neu'));

    await toList();
    press(texts.newDraft);
    press(texts.discard);
    await waitFor(() => expect(name(de.profile.fields.name)).toBe('draft-sim'));
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();

    // Gespeichert geht nichts verloren, also fragt auch niemand.
    press(texts.expert);
    await screen.findByRole('textbox', { name: texts.expert });
    type(editor(), '# Noch neuer');
    press(texts.saveDraft);
    await waitFor(() => expect(api.save).toHaveBeenCalled());
    await toList();
    press(texts.resume, 0);
    await waitFor(() => expect(name(de.profile.fields.name)).toBe('alt'));
  });

  it('fragt nicht nach einem neuen Profil, in dem noch nichts steht', async () => {
    const api = fakeProfiles([active(), descriptor('alt')]);
    await opened(api, 'list');
    press(texts.newProfile);
    await waitFor(() => expect(api.edit).toHaveBeenCalledWith(null, []));
    expect(name(de.profile.fields.name)).toBe('draft-maschine');
    await toList();
    press(texts.resume);
    await waitFor(() => expect(name(de.profile.fields.name)).toBe('alt'));
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });
});

describe('Welcher Text zu welchem Profil gehört', () => {
  it('SAFETY: legt nie den Text eines anderen Profils neben ein „gültig“', async () => {
    // Geprüft war das eine, dann kam der erste Entwurf der Liste an und nahm seinen Platz ein. Das
    // „gültig“ blieb stehen, und „Aktivieren“ nahm den falschen (B-221).
    const api = fakeProfiles([active(), descriptor('alt'), descriptor('neu')]);
    const answers = answersOnDemand(api);
    render(<Page api={api} sendCommand={acceptedCommand} status={baseStatus} />);
    await listed('neu');
    await answers.give('sim', profileToml);
    // Bis ein Text da ist, gibt es nichts zu ändern und nichts zu prüfen.
    press(texts.resume, 0);
    for (const key of needingDraft) expect(starting(key)).toBeDisabled();

    press(texts.resume, 1);
    await answers.give('neu', `${profileToml}# neu\n`);
    await check();
    await answers.give('alt', `${profileToml}# alt\n`);
    expect(screen.getByText(texts.valid)).toBeInTheDocument();
    fireEvent.click(apply('neu'));
    await waitFor(() =>
      expect(api.activate).toHaveBeenCalledWith('neu', `${profileToml}# neu\n`, [], undefined),
    );
    const neu = `${profileToml}# neu\n`;
    expect(api.save.mock.lastCall).toEqual(['neu', neu, versionOf(neu)]);
  });

  it('öffnet, was zuletzt gedrückt wurde, auch wenn es zuerst ankommt', async () => {
    const api = fakeProfiles([descriptor('alt'), descriptor('neu')]);
    await opened(api, 'list');
    const answers = answersOnDemand(api);
    press(texts.resume, 0);
    press(texts.resume, 1);
    await answers.give('neu', '# neu');
    await answers.give('alt', '# alt');
    press(texts.expert);
    await waitFor(() => expect(editor()).toHaveValue('# neu'));
    expect(nameField()).toHaveValue('neu');
  });

  it('überschreibt keinen anderen Entwurf, dessen Name eingetippt wird', async () => {
    const api = fakeProfiles([active(), descriptor('alt'), descriptor('neu')]);
    await opened(api, 'expert');
    expect(nameField()).toHaveValue('alt');
    press(texts.saveDraft);
    await waitFor(() => expect(api.save).toHaveBeenCalledTimes(1));
    await waitFor(() => expect(button(texts.saveDraft)).toBeEnabled());
    type(nameField(), 'Neu');
    press(texts.saveDraft);
    expect(await screen.findByRole('alert')).toHaveTextContent('„neu“');
    expect(api.save).toHaveBeenCalledTimes(1);

    // Unter einem neuen Namen gespeichert, ist es der eigene.
    type(nameField(), 'dritter');
    for (const times of [2, 3]) {
      await waitFor(() => expect(button(texts.saveDraft)).toBeEnabled());
      press(texts.saveDraft);
      await waitFor(() => expect(api.save).toHaveBeenCalledTimes(times));
    }
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('überschreibt auch keinen Entwurf, den ein anderes Gerät inzwischen angelegt hat', async () => {
    // Die Liste auf dieser Seite ist vielleicht Stunden alt.
    const api = fakeProfiles();
    await opened(api, 'expert');
    await api.save('neu', 'title = "Vom anderen Gerät"\n', null);
    api.save.mockClear();
    type(nameField(), 'neu');
    press(texts.saveDraft);
    expect(await screen.findByRole('alert')).toHaveTextContent('„neu“');
    expect(api.save).not.toHaveBeenCalled();
    await toList();
    expect(await listed('neu')).toBeInTheDocument();
  });

  it('SAFETY: ordnet eine späte Antwort beim Speichern nicht dem nächsten Entwurf zu', async () => {
    // Danach ließ sich der vorige ohne Frage überschreiben, und der neue galt als fremd.
    const api = fakeProfiles([descriptor('alt'), descriptor('neu')]);
    await opened(api, 'expert');
    let answer: (saved: ProfileDescriptor) => void = () => undefined;
    api.save.mockImplementationOnce(() => new Promise((resolve) => (answer = resolve)));
    press(texts.saveDraft);
    await waitFor(() => expect(api.save).toHaveBeenCalledTimes(1));
    await toList();
    press(texts.resume, 1);
    await waitFor(() => expect(name(de.profile.fields.name)).toBe('neu'));
    await act(async () => answer(descriptor('alt')));

    press(texts.expert);
    await screen.findByRole('textbox', { name: texts.expert });
    press(texts.saveDraft);
    await waitFor(() => expect(api.save).toHaveBeenCalledTimes(2));
    expect(api.save.mock.lastCall?.[0]).toBe('neu');
    await waitFor(() => expect(button(texts.saveDraft)).toBeEnabled());
    type(nameField(), 'alt');
    press(texts.saveDraft);
    expect(await screen.findByRole('alert')).toHaveTextContent('„alt“');
    expect(api.save).toHaveBeenCalledTimes(2);
  });

  it('SAFETY: holt keinen alten Text zurück, wenn der Entwurf inzwischen anders lautet', async () => {
    // Datei am Terminal berichtigt, Service neu gestartet: Hier stand noch der alte Text. Prüfen und
    // Aktivieren brachten die falschen Schritte je Millimeter zurück (B-228).
    const api = fakeProfiles([descriptor('fraese')]);
    await opened(api, 'form');
    const corrected = `${profileToml}# berichtigt\n`;
    api.shelf.becomes('fraese', corrected);
    press(texts.validate);
    expect(await screen.findByRole('alert')).toHaveTextContent('an anderer Stelle geändert');
    expect(api.shelf.text('fraese')).toBe(corrected);
    expect(api.validate).not.toHaveBeenCalled();

    await toList();
    press(texts.resume);
    await screen.findByRole('navigation', { name: de.profile.title });
    await check();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    expect(api.save.mock.lastCall).toEqual(['fraese', corrected, versionOf(corrected)]);
  });

  it('SAFETY: überschreibt auch nichts, was jemand in genau diesem Augenblick speichert', async () => {
    // Zwischen dem Lesen und dem Speichern lagen einige Millisekunden. Jetzt vergleicht der Service.
    const api = fakeProfiles([descriptor('fraese')]);
    await opened(api, 'form');
    const corrected = `${profileToml}# berichtigt\n`;
    const read = api.read.getMockImplementation();
    api.read.mockImplementation(async (name) => {
      const answer = await read!(name);
      api.shelf.becomes('fraese', corrected);
      return answer;
    });
    press(texts.validate);
    expect(await screen.findByRole('alert')).toHaveTextContent('an anderer Stelle geändert');
    expect(api.shelf.text('fraese')).toBe(corrected);
    expect(api.validate).not.toHaveBeenCalled();
  });

  it('hält einen eigenen Entwurf nicht für fremd, wenn die Antwort verloren ging', async () => {
    // Danach half nur noch ein anderer Name, und der Entwurf blieb auf einem alten Stand stehen.
    const api = fakeProfiles();
    const { leave, back } = await opened(api, 'expert');
    type(editor(), '# Neu');
    const keep = api.save.getMockImplementation();
    api.save.mockImplementationOnce(async (...args) => {
      await keep?.(...args);
      throw new Error('Keine Verbindung.');
    });
    press(texts.saveDraft);
    expect(await screen.findByRole('alert')).toHaveTextContent('Keine Verbindung.');
    leave();
    back();
    await screen.findByRole('textbox', { name: texts.expert });
    type(editor(), '# Noch neuer');
    press(texts.saveDraft);
    await waitFor(() => expect(api.save).toHaveBeenCalledTimes(2));
    await waitFor(() => expect(api.shelf.text('draft-sim')).toBe('# Noch neuer'));
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('hält das eigene Speichern nicht für das eines anderen', async () => {
    // Der Text ist schon da, die Antwort noch unterwegs, und er kommt gerade in die Ansicht zurück.
    const api = fakeProfiles([descriptor('fraese')]);
    const { leave, back } = await opened(api, 'expert');
    type(editor(), '# Neu');
    const keep = api.save.getMockImplementation();
    api.save.mockImplementationOnce(async (...args) => {
      await keep?.(...args);
      return new Promise(() => undefined);
    });
    press(texts.saveDraft);
    await waitFor(() => expect(api.save).toHaveBeenCalledTimes(1));
    leave();
    back();
    await screen.findByRole('textbox', { name: texts.expert });
    await check();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('SAFETY: legt nichts mehr in den Editor, wenn jemand die Ansicht verlassen hat', async () => {
    // Die Antwort auf „Entwurf fortsetzen“ kam erst danach und ersetzte, was inzwischen dastand.
    const api = fakeProfiles([active(), descriptor('alt')]);
    const { leave, back } = await opened(api, 'list');
    let answer: (text: string) => void = () => undefined;
    api.read.mockImplementationOnce(
      () => new Promise((resolve) => (answer = (text) => resolve(stored(text)))),
    );
    press(texts.resume);
    leave();
    back();
    await screen.findByRole('button', { name: texts.newDraft });
    press(texts.newDraft);
    await waitFor(() => expect(button(texts.expert)).toBeEnabled());
    press(texts.expert);
    await screen.findByRole('textbox', { name: texts.expert });
    type(editor(), '# Neu');
    await act(async () => answer('# spät'));
    expect(editor()).toHaveValue('# Neu');
  });

  it('SAFETY: öffnet von selbst nichts, weder das geltende Profil noch einen alten Entwurf', async () => {
    // Frisch installiert standen unter „Angaben“ die Werte des Simulators, alle „vollständig“. Und
    // wer nur die Parkstelle eintrug, brachte mit einem alten Entwurf 800 statt 640 Schritte zurück
    // (B-424).
    const api = fakeProfiles([active(), descriptor('alt')]);
    const { leave, back } = await opened(api, 'list');
    await settled();
    leave();
    back();
    await screen.findByText(texts.chooseHint);
    for (const key of needingDraft) {
      expect(starting(key)).toBeDisabled();
      expect(starting(key)).toHaveTextContent(texts.chooseFirst);
    }
    expect(api.read.mock.calls.flat()).not.toContain('alt');

    press(texts.newDraft);
    await waitFor(() => expect(button(texts.expert)).toBeEnabled());
    await toList();
    expect(screen.queryByText(texts.chooseHint)).not.toBeInTheDocument();
  });

  it('nimmt keine zweite Anfrage an, solange die erste läuft', async () => {
    // Sie verglich mit einem alten Stand und hielt den eigenen Text für den eines anderen.
    const api = fakeProfiles();
    await opened(api, 'expert');
    press(texts.saveDraft);
    await waitFor(() => expect(api.save).toHaveBeenCalledTimes(1));
    await waitFor(() => expect(button(texts.saveDraft)).toBeEnabled());

    let list: () => void = () => undefined;
    const profiles = await api.list();
    api.list.mockImplementationOnce(
      () => new Promise((resolve) => (list = () => resolve(profiles))),
    );
    type(editor(), `${profileToml}# eins\n`);
    press(texts.saveDraft);
    type(editor(), `${profileToml}# eins\n# zwei\n`);
    expect(button(texts.saveDraft)).toBeDisabled();
    press(texts.validate);
    await screen.findByRole('region', { name: texts.diff });
    await settled();
    expect(button(texts.checkAgain)).toBeDisabled();
    expect(api.validate).not.toHaveBeenCalled();
    await act(async () => list());
    expect(await screen.findByText(texts.valid)).toBeInTheDocument();
    expect(api.save.mock.lastCall?.[1]).toBe(`${profileToml}# eins\n# zwei\n`);
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('SAFETY: führt zurück zum vorigen Profil, ohne es anzurühren', async () => {
    // Wer dessen Namen eintippte, überschrieb es beim Prüfen mit dem Versuch (B-218).
    const api = fakeProfiles([active('spindelprobe'), former('fraese')]);
    const right = `${profileToml}# die richtige\n`;
    api.read.mockImplementation(async (name) => stored(name === 'fraese' ? right : profileToml));
    await opened(api, 'expert');
    type(nameField(), 'fraese');
    press(texts.validate);
    expect(await screen.findByRole('alert')).toHaveTextContent('„fraese“');
    expect(api.save).not.toHaveBeenCalled();
    expect(api.validate).not.toHaveBeenCalled();

    await toList();
    press(texts.reuse);
    await screen.findByText(texts.valid);
    fireEvent.click(apply('fraese'));
    await waitFor(() => expect(api.activate).toHaveBeenCalledWith('fraese', right, [], undefined));
    expect(api.save).not.toHaveBeenCalled();
  });

  it('nimmt für einen neuen Entwurf nie den Namen eines anderen Profils', async () => {
    // Der erste Entwurf ist inzwischen aktiv gewesen und schreibgeschützt.
    await opened(fakeProfiles([active('draft-sim'), former('draft-sim-2')]), 'expert');
    expect(nameField()).toHaveValue('draft-sim-3');
  });

  it('SAFETY: beginnt jedes geöffnete Profil auf der ersten Seite', async () => {
    const api = fakeProfiles([active(), descriptor('alt'), descriptor('neu')]);
    await opened(api, 'list');
    press(texts.resume, 0);
    const pages = await screen.findByRole('navigation', { name: de.profile.title });
    fireEvent.click(within(pages).getByRole('button', { name: /^Spindel/ }));
    await screen.findByText(`${de.profile.title}: ${de.profile.pages.spindle}`);
    await toList();
    press(texts.resume, 1);
    await screen.findByText(`${de.profile.title}: ${de.profile.pages.machine}`);
  });
});

describe('Die Liste der Profile', () => {
  it('zeigt jeden Stand der Aktivierung und lädt danach die Liste neu', async () => {
    const api = fakeProfiles();
    const { show } = await opened(api, 'list', { status: null });
    const asked = api.list.mock.calls.length;

    show({ activation: activation('neu', 'starting') });
    expect(screen.getByText(/Profil „neu“ wird aktiviert/)).toBeInTheDocument();
    expect(api.list).toHaveBeenCalledTimes(asked);

    show({ activation: activation('neu', 'ready') });
    expect(screen.getByText(/Profil „neu“ ist aktiv/)).toBeInTheDocument();
    await waitFor(() => expect(api.list).toHaveBeenCalledTimes(asked + 1));

    show({ activation: activation('neu', 'rolled_back', 'Pin fehlt.') });
    expect(screen.getByText(/Pin fehlt. Das vorherige Profil läuft wieder/)).toBeInTheDocument();

    show({ activation: activation('neu', 'failed', 'Pin fehlt.') });
    expect(screen.getByRole('alert')).toHaveTextContent('keine Steuerung ist aktiv');
  });

  it('lädt auch neu, wenn die Verbindung während der Aktivierung abriss', async () => {
    const api = fakeProfiles();
    const { show } = await opened(api, 'list', { status: null });
    const asked = api.list.mock.calls.length;
    show({ activation: activation('neu', 'starting') });
    show({ activation: null });
    show({ activation: activation('neu', 'ready') });
    await waitFor(() => expect(api.list).toHaveBeenCalledTimes(asked + 1));

    // Dieselbe Nachricht noch einmal, etwa nach einem weiteren Abriss, ändert nichts.
    show({ activation: null });
    show({ activation: activation('neu', 'ready') });
    await settled();
    expect(api.list).toHaveBeenCalledTimes(asked + 1);
  });

  it('zeigt nach einem Neustart der Steuerung, welches Profil jetzt gilt', async () => {
    const api = fakeProfiles([descriptor('fraese')]);
    const { show } = await opened(api, 'list', { status: null });
    expect(screen.getByText(texts.draft)).toBeInTheDocument();
    // Datei berichtigt, „Steuerung neu starten“ gedrückt: Der Service hat es selbst aktiviert.
    api.list.mockResolvedValue([active('fraese')]);
    show({ status: baseStatus });
    expect(await screen.findByText(texts.active)).toBeInTheDocument();
    expect(screen.queryByText(texts.draft)).not.toBeInTheDocument();
  });

  it('SAFETY: zeigt auch bei offener Ansicht das Profil, das die Störung nennt', async () => {
    // In der Liste stand nur das alte. Wer es für seine berichtigte Datei hielt, aktivierte wieder
    // die alten Werte (B-275).
    const api = fakeProfiles();
    const named = 'Der Inhalt der Datei liegt als Entwurf „sim-2“ bereit.';
    const { show } = await opened(api, 'list', {
      failure: 'Unter 10.9.9.9 antwortet keine Karte.',
      status: null,
    });
    const asked = api.list.mock.calls.length;
    api.list.mockResolvedValue([active(), descriptor('sim-2')]);
    show({ failure: null }); // „Steuerung neu starten“. Solange sie startet, fehlt der Grund.
    show({ failure: named });
    await listed('sim-2');
    // Derselbe Grund noch einmal, etwa nach einem Abriss, ändert nichts.
    show({ failure: null });
    show({ failure: named });
    await settled();
    expect(api.list).toHaveBeenCalledTimes(asked + 1);
    // Lief die Steuerung dazwischen, ist es eine neue Frage.
    show({ failure: null, status: baseStatus });
    await waitFor(() => expect(api.list).toHaveBeenCalledTimes(asked + 2));
    show({ failure: named, status: null });
    await waitFor(() => expect(api.list).toHaveBeenCalledTimes(asked + 3));
  });

  it('SAFETY: bietet ohne Liste keinen Editor an', async () => {
    // Niemand weiß dann, welche Namen vergeben sind. Ein Entwurf war so mit zwei Zeilen überschrieben.
    const api = fakeProfiles();
    api.list.mockRejectedValueOnce(new Error('Keine Verbindung.'));
    render(<Page api={api} sendCommand={acceptedCommand} status={baseStatus} />);
    expect(await screen.findByRole('alert')).toHaveTextContent('Keine Verbindung.');
    for (const key of needingDraft) expect(starting(key)).toBeDisabled();
    expect(screen.queryByRole('button', { name: texts.newProfile })).not.toBeInTheDocument();
    expect(screen.queryByText(texts.noProfiles)).not.toBeInTheDocument();
    press(texts.reload);
    await screen.findByRole('button', { name: texts.newDraft });
    press(texts.newDraft);
    await waitFor(() => expect(button(texts.expert)).toBeEnabled());
    press(texts.expert);
    await waitFor(() => expect(nameField()).toHaveValue('draft-sim'));
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('SAFETY: lässt von der alten Liste nichts stehen, wenn keine neue kommt', async () => {
    // Inzwischen gilt vielleicht ein anderes Profil.
    const api = fakeProfiles([active('sim'), former('fraese')]);
    const { show } = await opened(api, 'list', { activation: activation('sim', 'ready') });
    expect(await listed('fraese')).toBeInTheDocument();
    api.list.mockRejectedValue(new Error('Keine Verbindung.'));
    show({ activation: activation('fraese', 'ready') });
    expect(await screen.findByRole('alert')).toHaveTextContent('Keine Verbindung.');
    expect(document.querySelectorAll('.profiles__name')).toHaveLength(0);
  });

  it('löscht einen Entwurf erst nach einer Rückfrage, auch einen, der sich nicht öffnen lässt', async () => {
    // Er ließ sich weder öffnen noch ersetzen. Es blieb nur ein anderer Name.
    const api = fakeProfiles([active(), descriptor('kaputt')]);
    api.read.mockImplementation(async (name) => {
      if (name === 'kaputt') throw new Error('kaputt.toml lässt sich nicht lesen.');
      return stored(profileToml);
    });
    render(<Page api={api} sendCommand={acceptedCommand} status={baseStatus} />);
    await listed('kaputt');
    // Was gilt oder galt, bleibt: Zu ihm geht jemand zurück, wenn ein neues nicht taugt.
    expect(screen.getAllByRole('button', { name: texts.delete })).toHaveLength(1);
    await waitFor(() => expect(button(texts.delete)).toBeEnabled());
    press(texts.delete);
    expect(screen.getByRole('dialog')).toHaveTextContent('„kaputt“ endgültig gelöscht');
    expect(api.remove).not.toHaveBeenCalled();
    press(texts.deleteConfirm);
    await waitFor(() => expect(screen.queryByText('kaputt')).not.toBeInTheDocument());
    expect(api.remove).toHaveBeenCalledExactlyOnceWith('kaputt', versionOf(profileToml));
  });

  it('löscht keinen Entwurf ungesehen, den inzwischen jemand geändert hat', async () => {
    // In der Liste stand er noch wie am Morgen, und eine Stunde Arbeit war weg.
    const api = fakeProfiles([active(), descriptor('fraese')]);
    render(<Page api={api} sendCommand={acceptedCommand} status={baseStatus} />);
    await listed('fraese');
    api.shelf.becomes('fraese', '# eine Stunde Arbeit');
    const remove = async () => {
      await waitFor(() => expect(button(texts.delete)).toBeEnabled());
      press(texts.delete);
      await waitFor(() => expect(button(texts.deleteConfirm)).toBeEnabled());
      press(texts.deleteConfirm);
    };
    await remove();
    const question = interpolate(texts.deleteChanged, { name: 'fraese' });
    expect(await screen.findByText(question)).toBeInTheDocument();
    press(de.common.cancel);
    expect(api.shelf.text('fraese')).toBe('# eine Stunde Arbeit');
    // Die Liste ist inzwischen neu, und wer jetzt löscht, weiß, was er tut.
    await remove();
    await waitFor(() => expect(screen.queryByText('fraese')).not.toBeInTheDocument());
    expect(api.shelf.text('fraese')).toBeUndefined();
  });

  it('nimmt aus der Liste, was es nicht mehr gibt', async () => {
    const api = fakeProfiles([active(), descriptor('fraese')]);
    render(<Page api={api} sendCommand={acceptedCommand} status={baseStatus} />);
    await listed('fraese');
    api.remove.mockRejectedValueOnce(new ProfileApiError('Fehlt.', 'not_found', 404));
    api.list.mockResolvedValue([active()]);
    await waitFor(() => expect(button(texts.delete)).toBeEnabled());
    press(texts.delete);
    await waitFor(() => expect(button(texts.deleteConfirm)).toBeEnabled());
    press(texts.deleteConfirm);
    await waitFor(() => expect(screen.queryByText('fraese')).not.toBeInTheDocument());
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('zeigt die übrigen Profile auch, wenn sich das aktive nicht lesen lässt', async () => {
    // Nur mit einem anderen kommt die Maschine dann wieder in Gang.
    const api = fakeProfiles([active('kaputt'), descriptor('neu')]);
    const read = api.read.getMockImplementation();
    api.read.mockImplementation(async (name) => {
      if (name === 'kaputt') throw new Error('Die Datei ist beschädigt.');
      return read!(name);
    });
    render(<Page api={api} sendCommand={acceptedCommand} status={baseStatus} />);
    expect(await screen.findByRole('alert')).toHaveTextContent('Die Datei ist beschädigt.');
    await listed('neu');
    press(texts.resume);
    await waitFor(() => expect(name(de.profile.fields.name)).toBe('neu'));
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('SAFETY: sagt, wenn es die Datei des aktiven Profils nicht mehr gibt', async () => {
    // „Zurzeit gilt noch kein Profil. Die Steuerung bleibt aus“ stand da, und die Maschine war bereit
    // zu fahren (B-318).
    const api = fakeProfiles([active('sim', { file_missing: true })]);
    api.read.mockRejectedValue(new Error('Das Maschinenprofil wurde nicht gefunden.'));
    api.readActivated.mockResolvedValue(profileToml.replace('Simulator', 'Von davor'));
    await opened(api, 'list');
    expect(screen.getByText(texts.fileMissing)).toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    // Unter seinem Namen ist nichts mehr zu öffnen. Zurück kommt es als Entwurf, mit dem Wortlaut,
    // mit dem es aktiviert ist.
    expect(screen.queryByRole('button', { name: texts.reuse })).not.toBeInTheDocument();
    press(texts.newDraft);
    await waitFor(() => expect(name(de.profile.fields.name)).toBe('draft-sim'));
    await check();
    expect(api.save.mock.lastCall?.[0]).toBe('draft-sim');
    expect(api.save.mock.lastCall?.[1]).toContain('Von davor');
    expect(screen.getByText(texts.noDiff)).toBeInTheDocument();
    expect(screen.getByText(/Seine Datei fehlt oder ist unlesbar/)).toBeInTheDocument();
    expect(screen.queryByText(/gilt noch kein Profil/)).not.toBeInTheDocument();
    expect(api.read).not.toHaveBeenCalled();

    // Läuft die Steuerung nicht, ist zu entscheiden, was gelten soll. Auch dann ist es nicht mehr da.
    cleanup();
    await opened(api, 'list', { status: null });
    expect(screen.queryByRole('button', { name: texts.reuse })).not.toBeInTheDocument();

    // Weiß auch das niemand mehr, behauptet die Seite nichts.
    cleanup();
    api.readActivated.mockResolvedValue(null);
    await opened(api, 'list');
    press(texts.newDraft);
    expect(await screen.findByRole('alert')).toHaveTextContent(texts.unknownText);
  });

  it('fragt nur dann nach dem Wortlaut von davor, wenn die Datei anders lautet', async () => {
    const api = fakeProfiles();
    await opened(api, 'list');
    expect(api.readActivated).not.toHaveBeenCalled();
  });

  it('nennt keinen Fehler mehr, wenn die Liste inzwischen da ist', async () => {
    const api = fakeProfiles();
    const { show } = await opened(api, 'list', { activation: activation('eins', 'ready') });
    let fail: () => void = () => undefined;
    api.list.mockImplementationOnce(
      () => new Promise((_, reject) => (fail = () => reject(new Error('Zeit abgelaufen.')))),
    );
    const asked = api.list.mock.calls.length;
    show({ activation: activation('zwei', 'ready') });
    await waitFor(() => expect(api.list).toHaveBeenCalledTimes(asked + 1));
    show({ activation: activation('drei', 'ready') });
    await waitFor(() => expect(api.list).toHaveBeenCalledTimes(asked + 2));
    await act(async () => fail());
    expect(await listed('sim')).toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('sagt nicht mehr, dass die Liste fehlt, sobald sie von allein wieder da ist', async () => {
    const api = fakeProfiles();
    const { show } = await opened(api, 'list');
    api.list.mockRejectedValueOnce(new Error('Zeit abgelaufen.'));
    show({ activation: activation('fremd', 'ready') });
    expect(await screen.findByRole('alert')).toHaveTextContent('Zeit abgelaufen.');
    show({ activation: activation('sim', 'ready') });
    await listed('sim');
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('SAFETY: zeigt auch nach dem Speichern keine Liste von davor', async () => {
    // Während er speicherte, blieb die Steuerung aus und nannte einen neuen Entwurf.
    const api = fakeProfiles();
    const { show } = await opened(api, 'expert', { status: null });
    const before = await api.list();
    let late: () => void = () => undefined;
    const asked = api.list.mock.calls.length;
    api.list.mockImplementationOnce(() => new Promise((resolve) => (late = () => resolve(before))));
    press(texts.saveDraft);
    await waitFor(() => expect(api.list).toHaveBeenCalledTimes(asked + 1));
    api.list.mockResolvedValue([...before, descriptor('sim-2')]);
    await toList();
    show({ failure: 'Der Inhalt der Datei liegt als Entwurf „sim-2“ bereit.' });
    await listed('sim-2');
    await act(async () => late());
    await waitFor(() => expect(api.save).toHaveBeenCalled());
    await listed('draft-sim');
    expect(screen.getByText('sim-2')).toBeInTheDocument();
  });

  it('tut nach dem Speichern nicht so, als gäbe es nur den eigenen Entwurf', async () => {
    // Während er speicherte, ließ sich die neue Liste nicht lesen.
    const api = fakeProfiles();
    const { show } = await opened(api, 'expert', { status: null });
    let save: () => void = () => undefined;
    api.save.mockImplementationOnce(
      () => new Promise((resolve) => (save = () => resolve(descriptor('draft-sim')))),
    );
    press(texts.saveDraft);
    await waitFor(() => expect(api.save).toHaveBeenCalled());
    api.list.mockRejectedValueOnce(new Error('Zeit abgelaufen.'));
    show({ failure: 'Die Karte antwortet nicht.' });
    expect(await screen.findByRole('alert')).toHaveTextContent('Zeit abgelaufen.');
    await act(async () => save());
    expect(document.querySelectorAll('.profiles__name')).toHaveLength(0);
    press(texts.reload);
    // Danach steht wieder da, woran er gerade schrieb.
    expect(await screen.findByRole('textbox', { name: texts.expert })).toHaveValue(profileToml);
    await toList();
    expect(await listed('sim')).toBeInTheDocument();
  });
});

describe('Prüfen und aktivieren', () => {
  it('nennt den Grund, wenn der Service die Aktivierung ablehnt', async () => {
    const api = fakeProfiles();
    const message = 'Aktivierung ist nur bei ausgeschalteter Maschine zulässig.';
    api.activate.mockResolvedValue({
      name: 'neu',
      status: 'rejected',
      reason: 'wrong_mode',
      message,
    });
    await opened(api, 'check');
    await screen.findByText(texts.valid);
    fireEvent.click(apply());
    expect(await screen.findByRole('alert')).toHaveTextContent(
      `Profil „draft-sim“ ist nicht aktiviert. ${message}`,
    );
  });

  it('SAFETY: aktiviert erst, wenn jede Warnung einzeln bestätigt ist', async () => {
    // Ein doppelt vergebener Eingang sieht aus wie Absicht. Wer ihn bestätigt, hat ihn gelesen.
    const api = fakeProfiles();
    const [first, second] = [warning('normally_open'), warning('no_limit_switch')];
    api.validate.mockImplementation(async (stored) => ({
      ...valid(stored),
      warnings: [first, second],
    }));
    await opened(api, 'check');
    const tick = async ({ message }: { message: string }) =>
      fireEvent.click(await screen.findByRole('checkbox', { name: message }));
    await tick(first);
    expect(screen.queryByText(texts.valid)).not.toBeInTheDocument();
    expect(apply()).toBeDisabled();
    await tick(second);
    expect(apply()).toBeEnabled();
    await tick(first);
    expect(apply()).toBeDisabled();
    await tick(first);

    fireEvent.click(apply());
    await waitFor(() => expect(api.activate).toHaveBeenCalled());
    expect(api.activate.mock.calls[0]?.[2]).toEqual([first.id, second.id]);
  });

  it('SAFETY: aktiviert nicht, wenn inzwischen eine andere Warnung dazugekommen ist', async () => {
    const api = fakeProfiles();
    const [seen, fresh] = [warning('normally_open'), warning('no_drive_fault')];
    const answers = [[seen], [seen, fresh]];
    api.validate.mockImplementation(async (stored) => ({
      ...valid(stored),
      warnings: answers.shift() ?? [],
    }));
    await opened(api, 'check');
    fireEvent.click(await screen.findByRole('checkbox', { name: seen.message }));
    fireEvent.click(apply());

    expect(await screen.findByRole('checkbox', { name: fresh.message })).not.toBeChecked();
    expect(screen.getByRole('checkbox', { name: seen.message })).toBeChecked();
    expect(screen.getByRole('alert')).toHaveTextContent(texts.hasNewWarnings);
    expect(apply()).toBeDisabled();
    expect(api.activate).not.toHaveBeenCalled();
  });

  it('zählt auf, was für das geltende Profil schon bestätigt ist, und fragt nur nach dem Rest', async () => {
    // Wer nur eine Klemme berichtigt, kreuzte sonst jedes Mal alles an und läse nichts mehr.
    const api = fakeProfiles();
    const known = warning('no_limit_switch', { confirmed: true });
    const fresh = warning('normally_open');
    api.validate.mockImplementation(async (stored) => ({
      ...valid(stored),
      warnings: [known, fresh],
    }));
    await opened(api, 'check');
    const list = await screen.findByRole('region', { name: texts.knownWarnings });
    expect(list).toHaveTextContent(known.message);
    expect(screen.getAllByRole('checkbox')).toHaveLength(1);
    expect(apply()).toBeDisabled();
    fireEvent.click(screen.getByRole('checkbox', { name: fresh.message }));
    fireEvent.click(apply());
    await waitFor(() => expect(api.activate).toHaveBeenCalled());
    expect(api.activate.mock.calls[0]?.[2]).toEqual([known.id, fresh.id]);
  });

  it('SAFETY: fragt bei einem anderen Profil nach jeder Warnung neu', async () => {
    const api = fakeProfiles([active(), descriptor('draft-xyz')]);
    const open = warning('normally_open');
    api.validate.mockImplementation(async (stored) => ({ ...valid(stored), warnings: [open] }));
    await opened(api, 'check');
    fireEvent.click(await screen.findByRole('checkbox', { name: open.message }));
    expect(apply('draft-xyz')).toBeEnabled();

    await toList();
    press(texts.newDraft);
    await waitFor(() => expect(name(de.profile.fields.name)).toBe('draft-sim'));
    press(texts.validate);
    expect(await screen.findByRole('checkbox', { name: open.message })).not.toBeChecked();
    expect(apply()).toBeDisabled();
  });

  it.each([
    ['sameMachine', true],
    ['otherMachine', false],
  ] as const)(
    'SAFETY: lässt den Bediener sagen, ob es dieselbe Maschine ist (%s)',
    async (answer, isSame) => {
      // Davon hängt ab, wessen Nullpunkte und Werkzeuge gelten. Vorbelegt ist deshalb nichts.
      const api = fakeProfiles();
      const identity = warning('other_machine', { asks_for_identity: true });
      api.validate.mockImplementation(async (stored) => ({
        ...valid(stored),
        machine: { name: 'Neue', new: true, tools: 0, systems: [], proofs: 0 },
        warnings: [identity],
      }));
      await opened(api, 'check');
      expect(await screen.findByText(identity.message)).toBeInTheDocument();
      // Was die neue Maschine schon hat, hängt noch an der Antwort.
      expect(screen.queryByText(/noch nichts eingerichtet/)).not.toBeInTheDocument();
      const keys = [texts.sameMachine, texts.otherMachine].map(button);
      for (const key of keys) expect(key).toHaveAttribute('aria-pressed', 'false');
      expect(apply()).toBeDisabled();
      press(texts[answer]);
      fireEvent.click(apply());
      await waitFor(() =>
        expect(api.activate).toHaveBeenCalledWith('draft-sim', profileToml, [identity.id], isSame),
      );
    },
  );

  it('SAFETY: merkt sich die Antwort zur Maschine nur für genau diesen Text', async () => {
    const api = fakeProfiles();
    const identity = warning('other_machine', { asks_for_identity: true });
    api.validate.mockImplementation(async (stored) => ({ ...valid(stored), warnings: [identity] }));
    await opened(api, 'check');
    await screen.findByText(identity.message);
    press(texts.sameMachine);
    expect(apply()).toBeEnabled();
    press(texts.expert);
    await screen.findByRole('textbox', { name: texts.expert });
    type(editor(), `${profileToml}# neu\n`);
    press(texts.validate);
    await screen.findByText(identity.message);
    await waitFor(() => expect(button(texts.checkAgain)).toBeEnabled());
    expect(button(texts.sameMachine)).toHaveAttribute('aria-pressed', 'false');
    expect(apply()).toBeDisabled();
  });

  it('führt bei einem Fehler im Text in den Expertenmodus und zeigt dort die Zeile', async () => {
    // „at line 3, column 5“ stand da, und wer dorthin wollte, zählte die Zeilen im Text ab.
    const api = fakeProfiles([active(), descriptor('fraese')]);
    const line = 3;
    const problem = { path: 'Zeile 3', expected: 'x', found: 'y', message: 'Kein TOML.', line };
    api.validate.mockImplementation(async (name) => ({
      ...valid(name),
      valid: false,
      errors: [problem],
    }));
    await opened(api, 'check');
    const list = await screen.findByRole('region', { name: texts.validation });
    expect(list).toHaveTextContent('Zeile 3');
    expect(within(list).getAllByRole('button')).toHaveLength(1);
    fireEvent.click(within(list).getByRole('button', { name: texts.expert }));
    expect(await screen.findByRole('textbox', { name: texts.expert })).toBeInTheDocument();
    expect(document.querySelector('[data-faulty]')).toHaveTextContent('3');
    // Nur für genau den Text, der geprüft ist.
    type(editor(), '# ganz anders');
    expect(document.querySelector('[data-faulty]')).not.toBeInTheDocument();
  });

  it('sucht und ersetzt auch im Expertenmodus', async () => {
    const api = fakeProfiles([active(), descriptor('fraese')]);
    await opened(api, 'expert');
    expect(screen.queryByLabelText(de.program.search)).not.toBeInTheDocument();
    press(de.program.searchAndReplace);
    type(screen.getByLabelText(de.program.search), 'Simulator');
    type(screen.getByLabelText(de.program.replace), 'Fräse');
    press(de.program.replaceAll);
    expect(editor()).toHaveValue(profileToml.replace('Simulator', 'Fräse'));
  });

  it('sagt, was noch fehlt, und führt zu der Seite, auf der es steht', async () => {
    const api = fakeProfiles();
    api.validate.mockImplementation(async (name) => ({
      ...valid(name),
      valid: false,
      errors: [
        {
          path: 'axes.y.drive.step_channel',
          expected: '',
          found: 'nichts',
          message: 'Fehlt.',
          line: null,
        },
        {
          path: 'spindle.max_rpm',
          expected: 'mindestens 1000',
          found: '5',
          message: 'Zu klein.',
          line: null,
        },
      ],
    }));
    await opened(api, 'check');
    const list = await screen.findByRole('region', { name: texts.validation });
    expect(list).toHaveTextContent(de.profile.stillMissing);
    expect(list).toHaveTextContent('mindestens 1000');
    expect(list).toHaveTextContent('Zu klein.');
    expect(within(list).getAllByRole('button')).toHaveLength(2);
    expect(apply()).toBeDisabled();
    fireEvent.click(within(list).getByRole('button', { name: de.profile.pages.drives }));
    await screen.findByText(`${de.profile.title}: ${de.profile.pages.drives}`);
  });

  it('aktiviert nicht zweimal', async () => {
    const api = fakeProfiles();
    const { show } = await opened(api, 'check');
    await screen.findByText(texts.valid);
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
      answer(accepted('draft-sim'));
      await new Promise((resolve) => setTimeout(resolve, 50));
    });
    expect(apply()).toBeDisabled();
    show({ activation: activation('draft-sim', 'starting') });
    expect(apply()).toBeDisabled();
    show({ activation: activation('draft-sim', 'rolled_back', 'Pin fehlt.') });
    expect(apply()).toBeEnabled();
  });

  it.each([
    [
      { name: 'Meine Fräse', new: false, tools: 12, systems: ['g54', 'g59.1'], proofs: 31 },
      'an der Maschine „Meine Fräse“ schon eingerichtet ist: 12 Werkzeuge, Nullpunkte in G54, G59.1, 31 Nachweise der Inbetriebnahme.',
    ],
    [
      { name: 'Meine Fräse', new: false, tools: 1, systems: [], proofs: 0 },
      'ist: 1 Werkzeug, kein Nullpunkt.',
    ],
    [
      { name: 'Meine Fräse', new: false, tools: null, systems: [], proofs: 0 },
      'eine Werkzeugtabelle, die nicht zu lesen ist, kein Nullpunkt.',
    ],
    [
      { name: 'Neue', new: true, tools: 0, systems: [], proofs: 0 },
      'An der Maschine „Neue“ ist noch nichts eingerichtet',
    ],
  ] as const)(
    'SAFETY: sagt vor dem Aktivieren, wessen Nullpunkte und Werkzeuge danach gelten (%#)',
    async (machine, says) => {
      const api = fakeProfiles();
      api.validate.mockImplementation(async (stored) => ({
        ...valid(stored),
        machine: { ...machine, systems: [...machine.systems] },
      }));
      await opened(api, 'check');
      expect(await screen.findByText(new RegExp(escaped(says)))).toBeInTheDocument();
    },
  );

  it('SAFETY: vergleicht mit dem, womit die Maschine arbeitet, nicht mit der Datei', async () => {
    // „Keine Abweichung zum aktiven Profil“ stand da, während sie mit anderen Werten fuhr (B-301).
    const api = fakeProfiles([active('sim', { changed_by_hand: true })]);
    api.readActivated.mockResolvedValue(profileToml.replace('Simulator', 'Von davor'));
    await opened(api, 'list');
    expect(screen.getByText(texts.changedByHand)).toBeInTheDocument();
    press(texts.reuse);
    await screen.findByText(texts.valid);
    expect(differences()).toHaveTextContent('- name = "Von davor"');
    expect(differences()).toHaveTextContent('+ name = "Simulator"');
    expect(api.readActivated).toHaveBeenCalledWith('sim');
    expect(screen.getByText(/so wie es zuletzt aktiviert wurde/)).toBeInTheDocument();
    expect(screen.queryByText(/genau wie es hier steht/)).not.toBeInTheDocument();
    fireEvent.click(apply('sim'));
    await waitFor(() => expect(api.activate).toHaveBeenCalledOnce());
    cleanup();

    // Vor diesem Stand hob das niemand auf. Behauptet wird dann nichts.
    api.readActivated.mockResolvedValue(null);
    api.list.mockResolvedValue([active('sim', { changed_by_hand: true })]);
    await opened(api, 'list');
    press(texts.reuse);
    await screen.findByText(texts.valid);
    expect(differences()).toHaveTextContent(texts.unknownDiff);
    await toList();
    await listed('sim');
    expect(screen.queryByRole('button', { name: texts.reload })).not.toBeInTheDocument();
  });

  it('SAFETY: lässt auch das bisherige Profil wieder aktivieren, wenn die Steuerung nicht läuft', async () => {
    // Nach einer geänderten Datei muss jemand entscheiden, ob es noch gilt (B-263).
    const api = fakeProfiles();
    await opened(api, 'list', { status: null });
    press(texts.reuse);
    await screen.findByText(texts.valid);
    fireEvent.click(apply('sim'));
    await waitFor(() =>
      expect(api.activate).toHaveBeenCalledWith('sim', profileToml, [], undefined),
    );
    expect(api.save).not.toHaveBeenCalled();
  });

  it.each([
    ['genau so', profileToml, false],
    ['anders', `${profileToml}# anders\n`, true],
    ['niemand weiß, wie', null, true],
  ])('SAFETY: weiß, ob der Text im Editor der ist, der gilt (%s)', async (_, inForce, canApply) => {
    // Die Maschine arbeitet mit dem Text, mit dem jemand ihn an einem anderen Gerät aktiviert hat.
    const api = fakeProfiles([active('sim'), descriptor('draft-sim')]);
    const { show } = await opened(api, 'check', { activation: activation('sim', 'ready') });
    await screen.findByText(texts.valid);
    api.list.mockResolvedValue([active('draft-sim')]);
    if (inForce === null) api.read.mockRejectedValue(new Error('Die Platte antwortet nicht.'));
    else api.read.mockResolvedValue(stored(inForce));
    show({ activation: activation('draft-sim', 'ready') });
    await waitFor(() => expect(api.read).toHaveBeenLastCalledWith('draft-sim'));
    await settled();

    if (canApply) expect(apply()).toBeEnabled();
    else expect(apply()).toBeDisabled();
  });

  it('öffnet das vorige Profil gleich bei der Prüfung', async () => {
    const api = fakeProfiles([active(), former('fraese')]);
    await opened(api, 'list');
    // Was gerade gilt, gibt es nicht noch einmal zu aktivieren.
    expect(screen.getAllByRole('button', { name: texts.reuse })).toHaveLength(1);
    press(texts.reuse);
    await screen.findByText(texts.valid);
    expect(apply('fraese')).toBeEnabled();
    // Ändern lässt es sich nur als Entwurf, und den gibt es von jedem Profil.
    await toList();
    press(texts.newDraft, 1);
    await waitFor(() => expect(name(de.profile.fields.name)).toBe('draft-fraese'));
  });

  it('meldet jeden neuen Versuch, damit ein alter Fehlschlag verschwindet', async () => {
    const onAttempt = vi.fn();
    await opened(fakeProfiles(), 'expert', { onAttempt });
    expect(onAttempt).not.toHaveBeenCalled();
    press(texts.saveDraft);
    expect(onAttempt).toHaveBeenCalledTimes(1);
  });

  it('sagt auch in der Meldungszeile, warum etwas nicht ging', async () => {
    const api = fakeProfiles([active(), descriptor('alt'), descriptor('neu')]);
    const onFailure = vi.fn();
    await opened(api, 'expert', { onFailure });
    type(nameField(), 'neu');
    press(texts.saveDraft);
    const reason = interpolate(texts.isTaken, { name: 'neu' });
    await waitFor(() => expect(onFailure).toHaveBeenCalledWith(reason));
    expect(screen.getByRole('alert')).toHaveTextContent(reason);
  });

  it('lässt stehen, warum nichts aktiviert ist, auch wenn eine neue Liste kommt', async () => {
    const api = fakeProfiles();
    const { show } = await opened(api, 'check');
    await screen.findByText(texts.valid);
    api.activate.mockRejectedValueOnce(new Error('Keine Verbindung.'));
    fireEvent.click(apply());
    expect(await screen.findByRole('alert')).toHaveTextContent('Keine Verbindung.');
    const asked = api.list.mock.calls.length;
    show({ activation: activation('anderes', 'ready') });
    await waitFor(() => expect(api.list.mock.calls.length).toBeGreaterThan(asked));
    await settled();
    expect(screen.getByRole('alert')).toHaveTextContent('Keine Verbindung.');
  });

  it('meldet, dass der Service einen Auftrag angenommen hat', async () => {
    // Was davor abgelehnt war, ist damit überholt, auch zu einem anderen Profil.
    const api = fakeProfiles();
    const [onAccepted, onNotActivated] = [vi.fn(), vi.fn()];
    await opened(api, 'check', { onAccepted, onNotActivated });
    await screen.findByText(texts.valid);
    api.activate.mockRejectedValueOnce(new Error('Belegt.'));
    fireEvent.click(apply());
    await waitFor(() => expect(onNotActivated).toHaveBeenCalledTimes(1));
    expect(onAccepted).not.toHaveBeenCalled();
    await waitFor(() => expect(apply()).toBeEnabled());
    fireEvent.click(apply());
    await waitFor(() => expect(onAccepted).toHaveBeenCalledTimes(1));
  });
});

describe('Nach „aktivieren“', () => {
  const readyToActivate = async (
    api: FakeProfiles,
    onNotActivated: (message: string, open?: string) => void = vi.fn(),
  ) => {
    const page = await opened(api, 'check', { onNotActivated });
    await screen.findByText(texts.valid);
    return page;
  };
  /** Das nächste Speichern dauert, bis der Test es sagt. */
  const slowly = (api: FakeProfiles) => {
    let saved: () => void = () => undefined;
    api.save.mockImplementationOnce(
      (stored) => new Promise((resolve) => (saved = () => resolve(descriptor(stored)))),
    );
    return () => act(async () => saved());
  };

  it('SAFETY: geht es durch, auch wenn jemand die Ansicht gleich verlässt', async () => {
    // Sonst gälte still das alte Profil weiter, und die Maschine ließe sich damit einschalten.
    const api = fakeProfiles();
    const { leave } = await readyToActivate(api);
    const finish = slowly(api);
    fireEvent.click(apply());
    await waitFor(() => expect(api.save).toHaveBeenCalledTimes(2));
    leave();
    await finish();
    await waitFor(() =>
      expect(api.activate).toHaveBeenCalledWith('draft-sim', profileToml, [], undefined),
    );
  });

  it('SAFETY: nennt der Auftrag den Text von diesem Moment', async () => {
    // Die Platte klemmt, er verlässt die Ansicht, kommt wieder und speichert etwas anderes. Aktiv
    // wurde das, und niemand hatte es verlangt. Der Service vergleicht den Text (B-251).
    const api = fakeProfiles();
    const { back, leave } = await readyToActivate(api);
    const finish = slowly(api);
    fireEvent.click(apply());
    await waitFor(() => expect(api.save).toHaveBeenCalledTimes(2));
    leave();
    back();
    const later = `${profileToml}# danach\n`;
    await screen.findByText('Profil „draft-sim“ aktivieren');
    press(texts.expert);
    await screen.findByRole('textbox', { name: texts.expert });
    type(editor(), later);
    await waitFor(() => expect(button(texts.saveDraft)).toBeEnabled());
    press(texts.saveDraft);
    const seen = versionOf(profileToml);
    await waitFor(() => expect(api.save).toHaveBeenLastCalledWith('draft-sim', later, seen));
    await finish();
    await waitFor(() =>
      expect(api.activate).toHaveBeenCalledWith('draft-sim', profileToml, [], undefined),
    );
  });

  describe.each([
    ['der Bediener die Ansicht verlassen hat', true],
    ['er noch da ist', false],
  ])('auch wenn %s', (_where, leaves) => {
    it.each([
      [
        'der Service es ablehnt',
        (api: FakeProfiles) =>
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
        (api: FakeProfiles) => api.save.mockRejectedValue(new Error('Platte voll.')),
        'Platte voll.',
      ],
      [
        'es inzwischen eine neue Warnung gibt',
        (api: FakeProfiles) =>
          api.validate.mockImplementation(async (stored) => ({
            ...valid(stored),
            warnings: [warning('normally_open')],
          })),
        de.configuration.hasNewWarnings,
      ],
    ])('SAFETY: sagt die Meldungszeile, wenn %s', async (_, prepare, reason) => {
      // Unter der Liste und dem ganzen Text war die Ablehnung selbst in der Ansicht nicht zu sehen.
      const api = fakeProfiles();
      const onNotActivated = vi.fn();
      const { leave } = await readyToActivate(api, onNotActivated);
      prepare(api);
      fireEvent.click(apply());
      if (leaves) leave();
      await waitFor(() => expect(onNotActivated).toHaveBeenCalledTimes(1));
      expect(onNotActivated.mock.calls[0]?.[0]).toContain('draft-sim');
      expect(onNotActivated.mock.calls[0]?.[0]).toContain(reason);
    });
  });

  it('SAFETY: aktiviert nichts, wenn er danach noch etwas getippt hat', async () => {
    // Der Klick wirkt sofort, gespeichert ist noch nichts.
    const api = fakeProfiles();
    const onNotActivated = vi.fn();
    await readyToActivate(api, onNotActivated);
    const finish = slowly(api);
    fireEvent.click(apply());
    await waitFor(() => expect(api.save).toHaveBeenCalledTimes(2));
    press(texts.expert);
    await screen.findByRole('textbox', { name: texts.expert });
    type(editor(), `${profileToml}# noch etwas\n`);
    await finish();
    await waitFor(() => expect(onNotActivated).toHaveBeenCalledTimes(1));
    expect(onNotActivated.mock.calls[0]?.[0]).toContain(texts.changedMeanwhile);
    expect(api.activate).not.toHaveBeenCalled();
  });
});

describe('SAFETY: sagt ohne Antwort nicht, das Profil sei nicht aktiviert', () => {
  // Der Service holte es nach, und oben stand weiter das Gegenteil (B-256).
  const pressed = async (cause: Error, onNotActivated = vi.fn()) => {
    const api = fakeProfiles();
    const { show } = await opened(api, 'check', { onNotActivated });
    await screen.findByText(texts.valid);
    api.activate.mockRejectedValueOnce(cause);
    fireEvent.click(apply());
    await screen.findByRole('alert');
    return { onNotActivated, show };
  };
  const unanswered = new ProfileApiError('Keine Antwort.', 'internal_error', 0);
  const refused = new ProfileApiError('Belegt.', 'busy', 409);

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
    show({ activation: activation('anderes', 'ready') });
    expect(screen.getByRole('alert')).toHaveTextContent('ist offen');
    // Dass es gescheitert ist, heißt nicht, dass es gilt.
    show({ activation: activation('draft-sim', 'rolled_back', 'Pin fehlt.') });
    expect(screen.getByRole('alert')).toHaveTextContent('ist offen');
    show({ activation: activation('draft-sim', 'ready') });
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('SAFETY: eine Absage nimmt es nicht zurück', async () => {
    // Das andere Fenster hat unter diesem Namen vielleicht andere Werte aktiviert (B-265).
    const { show } = await pressed(refused);
    show({ activation: activation('draft-sim', 'ready') });
    expect(screen.getByRole('alert')).toHaveTextContent('ist nicht aktiviert');
  });
});

describe('SAFETY: sagt neben der Taste, womit die Maschine arbeitet', () => {
  // Ob das Aktivieren ging, steht so auch da, wo er gerade hinsieht.
  const both = [active(), former('alt')];
  const says = (text: string, stored = 'sim') =>
    expect(screen.getByText(interpolate(text, { name: stored }))).toBeInTheDocument();
  const { inForce, inForceAsHere, inForceButOther, noneInForce, wasInForce } = texts;
  /** Legt das aktive Profil unter seinem eigenen Namen in den Editor und prüft es. */
  const openActive = async (text = profileToml) => {
    if (screen.queryAllByRole('button', { name: texts.newDraft }).length > 0) {
      press(texts.newDraft, 0);
      await waitFor(() => expect(button(texts.expert)).toBeEnabled());
    }
    press(texts.expert);
    await screen.findByRole('textbox', { name: texts.expert });
    type(nameField(), 'sim');
    type(editor(), text);
    press(texts.validate);
    await screen.findByRole('region', { name: texts.diff });
  };

  it('in der Liste wie bei der Prüfung', async () => {
    await opened(fakeProfiles(both), 'list');
    says(inForce);
    press(texts.reuse);
    await screen.findByText(texts.valid);
    says(inForce);
  });

  it('auch dass es gerade nicht läuft oder dass noch keines gilt', async () => {
    await opened(fakeProfiles(both), 'check', { status: null });
    says(wasInForce);
    cleanup();
    await opened(fakeProfiles([descriptor('neu')]), 'check');
    says(noneInForce);
  });

  it('und ob es dieselben Werte hat wie das im Editor', async () => {
    // Zwei Fenster, ein Name: Im Editor standen 801 Schritte, es liefen 640 (B-265).
    await opened(fakeProfiles(both), 'list');
    await openActive();
    await screen.findByText(texts.valid);
    says(inForceAsHere);
    // Bei eingeschalteter Maschine hieße es sonst, genau dieses Profil sei nicht aktiviert.
    expect(apply('sim')).toBeDisabled();
    await openActive(`${profileToml}# 801\n`);
    says(inForceButOther);
  });

  it('auch wenn die Ablage es nicht weiß', async () => {
    // Die Platte war voll, als das neue schon lief.
    const { show } = await opened(fakeProfiles(both), 'list', {
      activation: activation('alt', 'ready', 'Platte voll.'),
    });
    await openActive();
    says(inForce, 'alt');
    // Mit welchen Werten es läuft, weiß dann niemand, auch wenn es im Editor steht.
    await toList();
    press(texts.reuse);
    await screen.findByText('alt', { selector: '.profile-form__name' });
    says(inForce, 'alt');
    show({ status: null });
    says(wasInForce, 'sim');
  });

  it('und nichts zu den Werten, solange es sie nicht kennt', async () => {
    // Einmal kam keine Antwort. Danach hieß es für immer, es gelte mit anderen Werten (B-277).
    const api = fakeProfiles(both);
    const { show } = await opened(api, 'list');
    await openActive();
    await screen.findByText(texts.valid);
    says(inForceAsHere);
    api.read.mockRejectedValueOnce(new Error('Zeit abgelaufen.'));
    show({ activation: activation('sim', 'ready') });
    expect(await screen.findByRole('alert')).toHaveTextContent('Zeit abgelaufen.');
    says(inForce);
    await toList();
    press(texts.reload);
    await waitFor(() => says(inForceAsHere));
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it.each(['list', 'read'] as const)('und nur, was auf die letzte Frage kam (%s)', async (slow) => {
    // Die Antwort von davor kam als letzte. Dann fehlte der Entwurf, den die Störung nennt, oder
    // es hieß, die Maschine arbeite mit den alten Werten (B-281).
    const api = fakeProfiles();
    const { show } = await opened(api, 'list', { activation: activation('sim', 'ready') });
    await openActive();
    await screen.findByText(texts.valid);
    says(inForceAsHere);
    const before = await api.list();
    const late: (() => void)[] = [];
    if (slow === 'list') {
      api.list.mockImplementationOnce(
        () => new Promise((resolve) => late.push(() => resolve(before))),
      );
    } else {
      api.read.mockImplementationOnce(
        () => new Promise((resolve) => late.push(() => resolve(stored(profileToml)))),
      );
    }
    show({ activation: activation('sim', 'rolled_back') });
    show({ activation: activation('sim', 'ready') });
    await waitFor(() => expect(late).toHaveLength(1));

    api.list.mockResolvedValue([...before, descriptor('sim-2')]);
    api.read.mockResolvedValue(stored(`${profileToml}# 640\n`));
    show({ activation: activation('sim', 'rolled_back') });
    show({ activation: activation('sim', 'ready') });
    await waitFor(() => says(inForceButOther));
    await act(async () => late[0]?.());
    says(inForceButOther);
    await toList();
    expect(await listed('sim-2')).toBeInTheDocument();
  });

  it.each(['list', 'read'] as const)(
    'und glaubt nichts Altem, wenn das Neue nicht zu haben ist (%s)',
    async (missing) => {
      // Ein anderes Gerät hat gewechselt.
      const api = fakeProfiles();
      const { show } = await opened(api, 'list');
      await openActive();
      await screen.findByText(texts.valid);
      says(inForceAsHere);
      api[missing].mockRejectedValueOnce(new Error('Zeit abgelaufen.'));
      show({ activation: activation('sim', 'ready') });
      expect(await screen.findByRole('alert')).toHaveTextContent('Zeit abgelaufen.');
      expect(
        screen.queryByText(interpolate(inForceAsHere, { name: 'sim' })),
      ).not.toBeInTheDocument();
      expect(screen.queryByText(texts.noDiff)).not.toBeInTheDocument();
    },
  );
});

describe('Inbetriebnahme', () => {
  it('geht auch, wenn keine Profile zu lesen sind', async () => {
    const api = fakeProfiles();
    api.list.mockRejectedValue(new Error('Keine Verbindung.'));
    render(<Page api={api} sendCommand={acceptedCommand} status={baseStatus} />);
    await screen.findByRole('alert');
    press(de.commissioning.title);
    expect(
      await screen.findByRole('navigation', { name: de.commissioning.title }),
    ).toBeInTheDocument();
  });

  it('SAFETY: geht auch weiter, während die Steuerung ausfällt', async () => {
    // Beim Netzwerkkabel soll sie das. Ihre Werte fehlen dann, der Auftrag nicht.
    const { show } = await opened(fakeProfiles(), 'commissioning');
    show({ service: baseStatus, status: null });
    expect(screen.getByRole('navigation', { name: de.commissioning.title })).toBeInTheDocument();
  });

  const corrections = [
    {
      proof: 'direction.x',
      path: 'axes.x.drive.reverse',
      value: true,
      before: false,
      text: 'X läuft andersherum.',
    },
  ];
  const spindle = { lowest_rpm: 0, highest_rpm: 24000, is_fixed: false };
  const found: CommandSender = async (action) => ({
    v: 1,
    type: 'command.response',
    id: 'found',
    status: 'accepted',
    ...(action === 'commissioning.get'
      ? { data: { revision: 0, machine: 'Simulator', proofs: [], corrections, spindle } }
      : {}),
  });

  it('SAFETY: berichtigt das Profil, das gilt, in einem neuen Entwurf und prüft ihn gleich', async () => {
    // Im Editor liegt vielleicht etwas ganz anderes.
    const api = fakeProfiles([active(), descriptor('alt')]);
    api.shelf.becomes('alt', '# etwas anderes\n');
    await opened(api, 'commissioning', { sendCommand: found });
    fireEvent.click(await screen.findByRole('button', { name: de.commissioning.correct }));
    await screen.findByText(texts.valid);
    const changes = corrections.map(({ path, value }) => ({ path, value }));
    expect(api.edit).toHaveBeenCalledWith(profileToml, changes);
    const [name, text] = api.save.mock.lastCall ?? [];
    expect(name).toBe('draft-sim');
    expect(text).toContain('reverse = true');
    expect(text).toContain('name = "Simulator"');
    expect(apply()).toBeEnabled();
  });

  it('fragt, bevor dafür Ungespeichertes verloren geht', async () => {
    // 412 und 333 waren eingetragen, und danach standen wieder 400 und 300 da (B-426).
    const api = fakeProfiles();
    await opened(api, 'expert', { sendCommand: found });
    type(editor(), '# eine Stunde Arbeit');
    press(de.commissioning.title);
    const correct = await screen.findByRole('button', { name: de.commissioning.correct });
    fireEvent.click(correct);
    const question = () => within(screen.getByRole('dialog', { name: texts.discardTitle }));
    fireEvent.click(question().getByRole('button', { name: de.common.cancel }));
    expect(api.save).not.toHaveBeenCalled();
    press(texts.expert);
    await waitFor(() => expect(editor()).toHaveValue('# eine Stunde Arbeit'));

    press(de.commissioning.title);
    fireEvent.click(await screen.findByRole('button', { name: de.commissioning.correct }));
    fireEvent.click(question().getByRole('button', { name: texts.discard }));
    await screen.findByText(texts.valid);
    expect(api.save.mock.lastCall?.[1]).toContain('reverse = true');
  });

  it('SAFETY: verliert die Berichtigung nicht, wenn sie sich nicht speichern ließ', async () => {
    const api = fakeProfiles();
    await opened(api, 'commissioning', { sendCommand: found });
    api.save.mockRejectedValue(new Error('Platte voll.'));
    fireEvent.click(await screen.findByRole('button', { name: de.commissioning.correct }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Platte voll.');
    await toList();
    press(texts.newDraft);
    expect(await screen.findByRole('dialog', { name: texts.discardTitle })).toBeInTheDocument();
  });
});

describe('Sicherung', () => {
  it('liegt auf einer eigenen Seite und stört den Entwurf im Editor nicht', async () => {
    const storage = fakeStorage();
    storage.check.mockResolvedValue(plan);
    storage.restore.mockRejectedValue(new Error('Die Maschine ist noch eingeschaltet.'));
    const onFailure = vi.fn<(message: string) => void>();
    await opened(fakeProfiles(), 'expert', { onFailure, storage });
    type(editor(), 'noch nicht gespeichert');

    press(de.backup.title);
    await waitFor(() => expect(button(de.backup.save)).toBeEnabled());
    fireEvent.change(screen.getByLabelText(de.backup.restore, { selector: 'input' }), {
      target: { files: { item: () => new File(['x'], 'a.xoriancnc.tar.gz') } },
    });
    const confirm = await screen.findByRole('button', { name: de.backup.confirm });
    await waitFor(() => expect(confirm).toBeEnabled());
    fireEvent.click(confirm);

    // SAFETY: Woran es scheitert, steht auch dann da, wenn jemand schon woanders ist.
    await waitFor(() =>
      expect(onFailure).toHaveBeenCalledWith('Die Maschine ist noch eingeschaltet.'),
    );
    press(texts.expert);
    await waitFor(() => expect(editor()).toHaveValue('noch nicht gespeichert'));
  });
});

type PageProps = Omit<
  ComponentProps<typeof ConfigurationView>,
  'draft' | 'onAccepted' | 'onAttempt' | 'onDraft' | 'onFailure' | 'onNotActivated' | 'storage'
> & {
  isShown?: boolean;
  onAccepted?: () => void;
  onAttempt?: () => void;
  onFailure?: (message: string) => void;
  onNotActivated?: (message: string, open?: string) => void;
  storage?: StorageApi;
};

/** Die App hebt auf, was im Editor steht, auch während jemand eine andere Ansicht ansieht. */
function Page({ isShown = true, ...props }: PageProps) {
  const [draft, setDraft] = useState<ProfileDraft | null>(null);
  const nothing = () => undefined;
  const silent = {
    onAccepted: nothing,
    onAttempt: nothing,
    onFailure: nothing,
    onNotActivated: nothing,
    storage: fakeStorage(),
  };
  const shown = { ...silent, service: props.status, ...props, draft, onDraft: setDraft };
  return isShown ? <ConfigurationView {...shown} /> : null;
}

const keyOf = {
  form: de.profile.title,
  expert: texts.expert,
  check: texts.validate,
  commissioning: de.commissioning.title,
} as const;

/**
 * Öffnet die Ansicht und geht auf diese Seite. Von selbst steht nichts im Editor. Wer dorthin will,
 * setzt den ersten Entwurf fort oder macht aus dem Profil, das gilt, einen.
 */
async function opened(
  api: FakeProfiles,
  page: 'list' | keyof typeof keyOf,
  props: Partial<PageProps> = {},
) {
  let shown: PageProps = {
    api,
    sendCommand: acceptedCommand,
    status: baseStatus as StatusData | null,
    ...props,
  };
  const { rerender } = render(<Page {...shown} />);
  const show = (changes: Partial<PageProps>) => {
    shown = { ...shown, ...changes };
    rerender(<Page {...shown} />);
  };
  await screen.findByRole('button', { name: texts.newProfile });
  if (page !== 'list' && page !== 'commissioning') {
    press(screen.queryAllByText(texts.resume).length > 0 ? texts.resume : texts.newDraft, 0);
    await waitFor(() => expect(button(texts.expert)).toBeEnabled());
  }
  if (page !== 'list') {
    press(keyOf[page]);
    await waitFor(() => expect(button(keyOf[page])).toHaveAttribute('aria-pressed', 'true'));
  }
  return {
    show,
    leave: () => show({ isShown: false }),
    back: () => show({ isShown: true }),
  };
}

const activation = (
  name: string,
  state: ProfileActivationStatus['state'],
  message: string | null = null,
): ProfileActivationStatus => ({ name, state, message });

/** Geht zur Liste der Profile. */
async function toList(): Promise<void> {
  press(texts.profilesKey);
  await waitFor(() => expect(button(texts.profilesKey)).toHaveAttribute('aria-pressed', 'true'));
}

const button = (label: string) => screen.getByRole('button', { name: label });
/** Auch mit dem, was klein darunter steht, solange sie nichts tut. */
const starting = (label: string) => screen.getByRole('button', { name: new RegExp(`^${label}`) });
/** Hier geht es um das Profil im Editor. */
const needingDraft = [de.profile.title, texts.expert, texts.validate] as const;
/** `index`, wenn die Taste in der Liste mehrmals vorkommt. */
const press = (label: string, index?: number) =>
  fireEvent.click(
    index === undefined
      ? button(label)
      : (screen.getAllByRole('button', { name: label })[index] as HTMLElement),
  );
const type = (field: HTMLElement, value: string) => fireEvent.change(field, { target: { value } });
const editor = () => screen.getByRole('textbox', { name: texts.expert });
const nameField = () => screen.getByLabelText(texts.profileName);
/** Was in einem Feld steht, auch wenn die Seite gerade erst aufgeht. */
const name = (label: string) => screen.queryByLabelText<HTMLInputElement>(label)?.value;

/** Geht zur Prüfseite und wartet auf „gültig“. */
async function check(): Promise<void> {
  press(texts.validate);
  await screen.findByText(texts.valid);
}

/** Die Taste, die dieses Profil aktiviert. Für ein anderes gibt es sie dann nicht. */
const apply = (stored = 'draft-sim') => button(interpolate(texts.apply, { name: stored }));

/** Die Zeile eines Profils in der Liste. */
const listed = (stored: string) =>
  screen.findByText(stored, { selector: '.profiles__name strong' });

const differences = () => screen.getByRole('region', { name: texts.diff });

/** Lässt alles zu Ende kommen, was gerade noch unterwegs ist. */
const settled = () => act(async () => new Promise((resolve) => setTimeout(resolve, 20)));

const escaped = (text: string) => text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');

const acceptedCommand: CommandSender = () =>
  Promise.resolve({
    v: 1,
    type: 'command.response',
    id: 'configuration-test',
    status: 'accepted',
  });
