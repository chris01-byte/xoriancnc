import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { useState } from 'react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { mesaBoards } from '../src/api/profile-api';
import type {
  ProfileApi,
  ProfileChange,
  ProfileValidationError,
  ProfileValues,
} from '../src/api/profile-api';
import type { Position } from '../src/api/protocol';
import { ProfileFormPane } from '../src/features/profile/form';
import { formPages, pageOf, type FormPageId } from '../src/features/profile/form-pages';
import { labelOf } from '../src/features/profile/labels';
import { useProfileForm } from '../src/features/profile/use-profile-form';
import { de, interpolate } from '../src/i18n/de';
import { missingIn } from './profile-service';

afterEach(cleanup);

const field = de.profile.fields;

describe('Was im Profil steht', () => {
  it('SAFETY: rät nichts. Was fehlt, ist leer und heißt „fehlt“', async () => {
    // Ein Beispielwert sähe aus wie eine Angabe, die jemand gemacht hat.
    await opened({ values: { controller: { type: 'mesa' } } });
    for (const label of [field['machine.name'], field['controller.ip']]) {
      expect(input(label)).toHaveValue('');
      expect(input(label)).toHaveAttribute('placeholder', de.profile.stillMissing);
      expect(input(label)).toHaveAttribute('data-state', 'missing');
    }
    for (const board of mesaBoards) {
      expect(key(de.configuration.boards[board])).toHaveAttribute('aria-pressed', 'false');
    }
    expect(key(de.profile.controllers.mesa)).toHaveAttribute('aria-pressed', 'true');
  });

  it('sagt auch dann bei jedem Feld „fehlt“, wenn der ganze Abschnitt fehlt', async () => {
    const errors = [problem('machine', 'nichts'), problem('controller', 'nichts')];
    await opened({ errors, values: {} });
    expect(input(field['machine.name'])).toHaveAttribute('data-state', 'missing');
    cleanup();
    // Was falsch ist, sieht anders aus als das, was fehlt.
    await opened({ errors: [problem('machine.name', '5')], values: { machine: { name: 'x' } } });
    expect(input(field['machine.name'])).toHaveAttribute('data-state', 'wrong');
    expect(input(field['machine.name'])).toBeInvalid();
  });

  it('SAFETY: zeigt „Simulator“ nur, wenn es wirklich dasteht', async () => {
    // Zu einem gültigen Profil für eine Karte stand „Simulator“ da (B-217).
    await opened({ values: {} });
    for (const name of Object.values(de.profile.controllers)) {
      expect(key(name)).toHaveAttribute('aria-pressed', 'false');
    }
  });

  it('SAFETY: zeigt keine leeren Felder, wenn sich der Text nicht lesen lässt', async () => {
    // Sie sähen aus, als fehle alles, und die erste Eingabe ginge in einen Text, den niemand versteht.
    const reason = 'In Zeile 3 fehlt ein Anführungszeichen.';
    await opened({ unreadable: reason });
    expect(screen.getByRole('alert')).toHaveTextContent(reason);
    expect(screen.queryByRole('textbox')).not.toBeInTheDocument();
  });

  it('SAFETY: zeigt kein Feld, bevor der Text gelesen ist', async () => {
    // Es wäre leer, als fehle alles.
    let arrives: () => void = () => undefined;
    const isRead = new Promise<void>((resolve) => {
      arrives = resolve;
    });
    const opening = opened({ isRead, values: { machine: { name: 'Fräse' } } });
    expect(await screen.findByText(de.profile.reading)).toBeInTheDocument();
    await settled();
    expect(screen.queryByRole('textbox')).not.toBeInTheDocument();
    arrives();
    await opening;
    expect(input(field['machine.name'])).toHaveValue('Fräse');
  });

  it('zeigt Zeiten in Mikrosekunden und trägt sie in Nanosekunden ein', async () => {
    const { edits } = await opened({ page: 'drives', values: withDrive({ pulse_ns: 2500 }) });
    const pulse = input('X, Puls mindestens');
    expect(pulse).toHaveValue('2,5');
    enter(pulse, '1,9');
    await waitFor(() => expect(edits()).toEqual([[change('axes.x.drive.pulse_ns', 1900)]]));
    await waitFor(() => expect(pulse).toHaveValue('1,9'));
  });
});

describe('Eintragen', () => {
  it('gilt, sobald jemand das Feld verlässt, mit Komma oder Punkt', async () => {
    const { edits } = await opened({ page: 'axes', values: cardValues });
    const travel = input('X, Größte Stelle');
    fireEvent.change(travel, { target: { value: '400,5' } });
    await settled();
    expect(edits()).toEqual([]);
    fireEvent.blur(travel);
    await waitFor(() => expect(edits()).toEqual([[change('axes.x.travel_max_mm', 400.5)]]));
    enter(input('Y, Größte Stelle'), '300.25', 'Enter');
    await waitFor(() => expect(edits()).toHaveLength(2));
    expect(edits()[1]).toEqual([change('axes.y.travel_max_mm', 300.25)]);
    // Unverändert verlassen ist keine Änderung.
    fireEvent.change(input('Y, Größte Stelle'), { target: { value: '300' } });
    enter(input('Y, Größte Stelle'), '300,25');
    await settled();
    expect(edits()).toHaveLength(2);
  });

  it('leert eine Angabe, statt eine Null einzutragen', async () => {
    const { edits } = await opened({
      page: 'axes',
      values: { ...cardValues, axes: { x: { travel_max_mm: 400 } } },
    });
    enter(input('X, Größte Stelle'), ' ');
    await waitFor(() => expect(edits()).toEqual([[change('axes.x.travel_max_mm', null)]]));
  });

  it.each([
    ['axes', 'X, Größte Stelle', '40o'],
    ['drives', 'X, Schrittkanal', '1,5'],
  ] as const)(
    'SAFETY: trägt nichts ein, womit sich nicht rechnen lässt, und vergisst es auch nicht (%s)',
    async (page, label, text) => {
      // Die alte Zahl gälte weiter, und wer die neue getippt hat, wüsste es nicht.
      const { edits, settle } = await opened({ page, values: cardValues });
      enter(input(label), text);
      await settled();
      expect(edits()).toEqual([]);
      expect(input(label)).toHaveValue(text);
      expect(input(label)).toHaveAttribute('data-state', 'wrong');
      const [axis, name] = label.split(', ');
      await expect(settle()).rejects.toThrow(
        interpolate(de.profile.noNumberAt, { label: `${axis}: ${name}` }),
      );
      enter(input(label), '7');
      await waitFor(() => expect(edits()).toHaveLength(1));
      await waitFor(async () => expect(await settle()).toContain('7'));
    },
  );

  it('SAFETY: rechnet eine Änderung nach der anderen, jede auf dem Ergebnis der vorigen', async () => {
    // Zwei zugleich begännen beide mit dem alten Text, und die erste wäre still weg.
    const answers: (() => void)[] = [];
    const { api, text } = await opened({ page: 'axes', values: cardValues });
    const calculate = api.edit.getMockImplementation()!;
    api.edit.mockImplementation(async (content, changes) => {
      await new Promise<void>((resolve) => answers.push(resolve));
      return calculate(content, changes);
    });
    enter(input('X, Größte Stelle'), '400');
    enter(input('Y, Größte Stelle'), '300');
    await settled();
    expect(answers).toHaveLength(1);
    // Bis die Antwort da ist, bleibt stehen, was er getippt hat.
    expect(input('X, Größte Stelle')).toHaveValue('400');
    await act(async () => answers[0]?.());
    await waitFor(() => expect(answers).toHaveLength(2));
    await act(async () => answers[1]?.());
    await waitFor(() => expect(text()).toContain('300'));
    expect(text()).toContain('400');
  });

  it('SAFETY: lässt stehen, was inzwischen weitergetippt ist', async () => {
    let answer: () => void = () => undefined;
    const { api, edits } = await opened({ page: 'axes', values: cardValues });
    const calculate = api.edit.getMockImplementation()!;
    api.edit.mockImplementationOnce(async (content, changes) => {
      await new Promise<void>((resolve) => (answer = resolve));
      return calculate(content, changes);
    });
    const travel = input('X, Größte Stelle');
    enter(travel, '400');
    await waitFor(() => expect(edits()).toHaveLength(1));
    fireEvent.change(travel, { target: { value: '4005' } });
    await act(async () => answer());
    await settled();
    expect(travel).toHaveValue('4005');
    fireEvent.blur(travel);
    await waitFor(() => expect(edits()[1]).toEqual([change('axes.x.travel_max_mm', 4005)]));
  });

  it('SAFETY: legt eine späte Antwort nicht in ein anderes Profil', async () => {
    let answer: () => void = () => undefined;
    const { api, edits, replace, text } = await opened({ page: 'axes', values: cardValues });
    const calculate = api.edit.getMockImplementation()!;
    api.edit.mockImplementationOnce(async (content, changes) => {
      await new Promise<void>((resolve) => (answer = resolve));
      return calculate(content, changes);
    });
    enter(input('X, Größte Stelle'), '400');
    enter(input('Y, Größte Stelle'), '300');
    await waitFor(() => expect(edits()).toHaveLength(1));
    const other = JSON.stringify({ machine: { name: 'Andere' } });
    replace(other);
    await act(async () => answer());
    await settled();
    expect(text()).toBe(other);
    // Auch nicht die zweite, die noch wartete.
    expect(edits()).toHaveLength(1);
  });

  it('sagt, wenn der Service etwas nicht eintragen kann', async () => {
    const { api, problem } = await opened({ page: 'axes', values: cardValues });
    api.edit.mockRejectedValueOnce(new Error('Zeit abgelaufen.'));
    enter(input('X, Größte Stelle'), '400');
    await waitFor(() => expect(problem()).toBe('Zeit abgelaufen.'));
  });

  it('SAFETY: wählt beim ersten Tippen alles aus, damit die neue Zahl die alte ersetzt', async () => {
    // Wer neben eine 0 tippte und „-3“ schrieb, hatte „-30“.
    await opened({ page: 'axes', values: { ...cardValues, axes: { x: { travel_min_mm: 0 } } } });
    const travel = input('X, Kleinste Stelle');
    const selected = () => [travel.selectionStart, travel.selectionEnd];
    travel.focus();
    travel.setSelectionRange(1, 1);
    fireEvent.click(travel);
    expect(selected()).toEqual([0, 1]);
    // Beim zweiten will er an eine bestimmte Stelle.
    travel.setSelectionRange(1, 1);
    fireEvent.click(travel);
    expect(selected()).toEqual([1, 1]);
  });

  it('nimmt die letzte Änderung zurück, auch wenn sie einen ganzen Abschnitt geleert hat', async () => {
    // Ein Tippen daneben, auf „Simulator“ statt auf „Mesa-Karte“, leert Antriebe und Schalter.
    const values = {
      ...withDrive({ channel: 3, reverse: true }),
      safety: { estop_feedback: { input: 0, contact: 'normally_closed' } },
    };
    const { text } = await opened({ values });
    const before = text();
    expect(key(de.profile.takeBack)).toBeDisabled();
    fireEvent.click(key(de.profile.controllers.sim));
    await waitFor(() => expect(JSON.parse(text())).toMatchObject({ controller: { type: 'sim' } }));
    const left = JSON.parse(text()) as { axes: { x: object }; safety?: object };
    expect(left.safety).toBeUndefined();
    expect(left.axes.x).not.toHaveProperty('drive');
    fireEvent.click(key(de.profile.takeBack));
    await waitFor(() => expect(text()).toBe(before));
    await waitFor(() => expect(key(de.profile.takeBack)).toBeDisabled());
    expect(key(de.profile.controllers.mesa)).toHaveAttribute('aria-pressed', 'true');
  });

  it('SAFETY: nimmt nur zurück, was gerade erst eingetippt ist', async () => {
    // Der Finger auf der Taste verlässt zuerst das Feld. Zurückgenommen war dann die Änderung davor,
    // auf einer Seite, die niemand sah, und die Zahl gleich mit (B-425).
    const { text } = await opened({ page: 'axes', values: cardValues });
    const speed = 'X, Schnellste Fahrt';
    enter(input(speed), '3000');
    await waitFor(() => expect(text()).toContain('3000'));
    const before = text();
    const field = input(speed);
    fireEvent.change(field, { target: { value: '3500' } });
    fireEvent.blur(field);
    fireEvent.click(key(de.profile.takeBack));
    await act(async () => undefined);
    await waitFor(() => expect(field).toHaveValue('3000'));
    expect(text()).toBe(before);
    fireEvent.click(key(de.profile.takeBack));
    await waitFor(() => expect(text()).not.toContain('3000'));
  });

  it('SAFETY: nimmt zuerst weg, womit sich nichts anfangen lässt', async () => {
    const { edits, text } = await opened({ page: 'axes', values: cardValues });
    const speed = 'X, Schnellste Fahrt';
    enter(input(speed), '3000');
    await waitFor(() => expect(edits()).toHaveLength(1));
    const before = text();
    enter(input(speed), 'schnell');
    expect(input(speed)).toHaveAttribute('aria-invalid', 'true');
    fireEvent.click(key(de.profile.takeBack));
    await waitFor(() => expect(input(speed)).toHaveValue('3000'));
    expect(text()).toBe(before);
  });

  it.each([
    ['24.000', false],
    ['1.600', false],
    ['-1.600', false],
    ['24000', true],
    ['1,600', true],
    ['1.6', true],
    ['0.125', true],
  ])('SAFETY: nimmt %s nicht als Zahl, wenn es zweierlei heißen kann', async (typed, isClear) => {
    // „24.000“ U/min waren danach 24, und die Prüfung fand nichts daran (B-427).
    const { edits } = await opened({ page: 'axes', values: cardValues });
    const speed = 'X, Schnellste Fahrt';
    enter(input(speed), typed);
    await act(async () => undefined);
    expect(edits()).toHaveLength(isClear ? 1 : 0);
    const warning = interpolate(de.profile.ambiguous, { text: typed });
    expect(screen.queryByText(warning) === null).toBe(isClear);
  });

  it('SAFETY: nennt die Pulszeiten in der Einheit des Felds', async () => {
    // Auf 2500 im Feld für µs stand da: „höchstens 160000 … 2,5 µs sind 2500“ (B-428).
    const at = 'axes.x.drive.pulse_ns';
    const errors = [
      { ...problem(at, '2500000', '2,5 µs sind 2500.'), expected: 'höchstens 160000' },
    ];
    await opened({ errors, page: 'drives', values: cardValues });
    const note = screen.getByText(/Stimmt noch nicht/);
    expect(note).toHaveTextContent('Erwartet: höchstens 160 µs.');
    expect(note).not.toHaveTextContent('2500');
  });

  it('sagt, ob alles gespeichert ist', async () => {
    await opened({ isStored: true, page: 'axes', values: cardValues });
    expect(screen.getByText('draft-fraese').parentElement).toHaveTextContent(
      `draft-fraese ${de.configuration.stored}`,
    );
    // Was noch im Feld steht, ist es nicht.
    fireEvent.change(input('X, Schnellste Fahrt'), { target: { value: '12' } });
    expect(screen.getByText(new RegExp(de.configuration.notStored))).toBeInTheDocument();
  });
});

describe('Klemmen', () => {
  const min = 'X, Endschalter minus';
  const path = 'axes.x.switches.min';

  it('SAFETY: beginnen als Öffner. Nur an ihm fällt ein abgerissener Draht auf', async () => {
    const { edits } = await opened({ page: 'switches', values: cardValues });
    enter(input(min), '4');
    await waitFor(() =>
      expect(edits()).toEqual([[change(path, { input: 4, contact: 'normally_closed' })]]),
    );
    expect(await screen.findByRole('button', { name: `${min}, Öffner` })).toBeInTheDocument();
  });

  it('behalten ihren Kontakt, wenn sich nur die Nummer ändert, und umgekehrt', async () => {
    const values = withSwitch({ input: 4, contact: 'normally_open' });
    const { edits } = await opened({ page: 'switches', values });
    enter(input(min), '5');
    await waitFor(() => expect(edits()).toHaveLength(1));
    expect(edits()[0]).toEqual([change(path, { input: 5, contact: 'normally_open' })]);
    fireEvent.click(key(`${min}, Schließer`));
    await waitFor(() => expect(edits()).toHaveLength(2));
    expect(edits()[1]).toEqual([change(path, { input: 5, contact: 'normally_closed' })]);
  });

  it('sind leer nicht angeschlossen', async () => {
    const values = withSwitch({ input: 4, contact: 'normally_closed' });
    const { edits } = await opened({ page: 'switches', values });
    enter(input(min), '');
    await waitFor(() => expect(edits()).toEqual([[change(path, null)]]));
    await waitFor(() =>
      expect(screen.queryByRole('button', { name: `${min}, Öffner` })).not.toBeInTheDocument(),
    );
  });

  it('haben am Freigabe-Ausgang statt des Kontakts eine Umkehrung', async () => {
    const enable = 'X, Freigabe-Ausgang';
    const { edits } = await opened({ page: 'drives', values: cardValues });
    enter(input(enable), '2');
    await waitFor(() => expect(edits()).toHaveLength(1));
    expect(edits()[0]).toEqual([change('axes.x.drive.enable', { output: 2, inverted: false })]);
    fireEvent.click(await screen.findByRole('button', { name: `${enable}, normal` }));
    await waitFor(() => expect(edits()).toHaveLength(2));
    expect(edits()[1]).toEqual([change('axes.x.drive.enable', { output: 2, inverted: true })]);
    // SAFETY: Ohne die Umkehrung hätte der Motor Strom, solange die Maschine aus ist.
    await screen.findByRole('button', { name: `${enable}, umgekehrt` });
    enter(input(enable), '3');
    await waitFor(() => expect(edits()).toHaveLength(3));
    expect(edits()[2]).toEqual([change('axes.x.drive.enable', { output: 3, inverted: true })]);
  });

  it('haben an mancher Karte einen Namen statt einer Nummer', async () => {
    const values = { controller: { type: 'mesa', board: '7i76e' } };
    const { edits } = await opened({ page: 'spindle', values });
    fireEvent.click(screen.getAllByRole('button', { name: 'SPINENA' })[0]!);
    await waitFor(() =>
      expect(edits()).toEqual([[change('spindle.enable', { output: 'spinena' })]]),
    );
    cleanup();
    await opened({
      page: 'spindle',
      values: { controller: { type: 'mesa', board: '7i95' } },
    });
    expect(screen.queryByRole('button', { name: 'SPINENA' })).not.toBeInTheDocument();
  });
});

describe('Auswahl', () => {
  it('trägt jede Karte so ein, wie der Service sie kennt', async () => {
    const { edits } = await opened({ values: { controller: { type: 'mesa' } } });
    for (const [index, board] of mesaBoards.entries()) {
      fireEvent.click(key(de.configuration.boards[board]));
      await waitFor(() => expect(edits()).toHaveLength(index + 1));
      expect(edits()[index]).toEqual([change('controller.board', board)]);
    }
    // Dasselbe noch einmal ändert nichts.
    fireEvent.click(key(de.configuration.boards['7i96s']));
    await settled();
    expect(edits()).toHaveLength(mesaBoards.length);
  });

  it('gibt jeder Achse einen Antrieb, sobald es eine Karte gibt', async () => {
    const { edits } = await opened({ values: {} });
    fireEvent.click(key(de.profile.controllers.mesa));
    await waitFor(() => expect(edits()).toHaveLength(1));
    expect(edits()[0]).toEqual([
      change('controller.type', 'mesa'),
      ...['x', 'y', 'z'].map((axis) => change(`axes.${axis}.drive.type`, 'step_dir')),
    ]);
  });

  it('SAFETY: sagt „unbekannt“, solange niemand weiß, ob Z ohne Strom stehen bleibt', async () => {
    const { edits } = await opened({ page: 'axes', values: cardValues });
    expect(key(de.profile.unknown)).toHaveAttribute('aria-pressed', 'true');
    fireEvent.click(key(de.profile.no));
    await waitFor(() => expect(edits()).toEqual([[change(holds, false)]]));
    await waitFor(() => expect(key(de.profile.no)).toHaveAttribute('aria-pressed', 'true'));
    fireEvent.click(key(de.profile.unknown));
    await waitFor(() => expect(edits()[1]).toEqual([change(holds, null)]));
  });

  it('SAFETY: lässt bei der Referenzfahrt nichts stehen, was zur anderen Art gehört', async () => {
    const homing = { method: 'switch', sequence: 1, direction: 'minus', velocity_mm_min: 600 };
    const { edits } = await opened({
      page: 'homing',
      values: { ...cardValues, axes: { x: { homing } } },
    });
    fireEvent.click(screen.getAllByRole('button', { name: de.profile.homing.manual })[0]!);
    await waitFor(() => expect(edits()).toHaveLength(1));
    expect(edits()[0]).toEqual([
      change('axes.x.homing.method', 'manual'),
      ...['sequence', 'direction', 'velocity_mm_min', 'backoff_mm'].map((name) =>
        change(`axes.x.homing.${name}`, null),
      ),
    ]);
    // Eine Marke gibt es nur von Hand, eine Suchrichtung nur mit Schalter.
    await waitFor(() => expect(input('X, Marke steht bei')).toBeInTheDocument());
    expect(screen.queryByLabelText('X, Sucht mit')).not.toBeInTheDocument();
    expect(screen.queryByLabelText('Y, Marke steht bei')).not.toBeInTheDocument();
  });
});

describe('Was nicht jede Maschine hat', () => {
  const section = (title: string) => within(screen.getByRole('region', { name: title }));

  it('beginnt leer und ist auf einen Druck wieder weg', async () => {
    const { edits } = await opened({ page: 'extras', values: cardValues });
    const parking = section(de.profile.sections.parking);
    expect(screen.queryByLabelText(labelOf('parking.z_mm'))).not.toBeInTheDocument();
    fireEvent.click(parking.getByRole('button', { name: de.profile.yes }));
    // SAFETY: Nur mit leerer Spindel, bis jemand etwas anderes sagt.
    await waitFor(() =>
      expect(edits()[0]).toEqual([change('parking', {}), change('parking.max_tool_mm', 0)]),
    );
    expect(await screen.findByLabelText(labelOf('parking.z_mm'))).toHaveValue('');
    fireEvent.click(parking.getByRole('button', { name: de.profile.no }));
    await waitFor(() => expect(edits()[1]).toEqual([change('parking', null)]));
    await waitFor(() =>
      expect(screen.queryByLabelText(labelOf('parking.z_mm'))).not.toBeInTheDocument(),
    );
  });

  it('SAFETY: übernimmt die jetzige Stelle nur mit Referenz', async () => {
    const values = { ...cardValues, parking: { max_tool_mm: 0 } };
    const { edits } = await opened({ page: 'extras', values });
    const take = () => key(new RegExp(`^${de.profile.here}`));
    expect(take()).toBeDisabled();
    cleanup();
    const here = { x: 380.00049, y: 20, z: -95.5 };
    const second = await opened({ here, page: 'extras', values });
    expect(take()).toHaveTextContent('Z -95,5');
    fireEvent.click(take());
    await waitFor(() =>
      expect(second.edits()).toEqual([
        [change('parking.x_mm', 380), change('parking.y_mm', 20), change('parking.z_mm', -95.5)],
      ]),
    );
    expect(edits()).toEqual([]);
  });

  it('braucht im Simulator keinen Eingang', async () => {
    const { edits } = await opened({
      page: 'feelers',
      values: { controller: { type: 'sim' } },
    });
    fireEvent.click(
      section(de.profile.sections.probe).getByRole('button', { name: de.profile.yes }),
    );
    await waitFor(() => expect(edits()).toHaveLength(1));
    expect(edits()[0]).toContainEqual(
      change('probe.input', { input: 0, contact: 'normally_closed' }),
    );
    expect(screen.queryByLabelText(labelOf('probe.input'))).not.toBeInTheDocument();
  });
});

describe('Schritte je Millimeter', () => {
  const open = async () => {
    const shown = await opened({ page: 'drives', values: cardValues });
    fireEvent.click(key('Berechnen, Y'));
    const dialog = within(screen.getByRole('dialog'));
    const fill = (label: string, value: string) =>
      fireEvent.change(dialog.getByLabelText(label), { target: { value } });
    const take = () => dialog.getByRole('button', { name: de.profile.stepsDialog.take });
    return { ...shown, dialog, fill, take };
  };
  const { pitch, pulses, ratio } = de.profile.stepsDialog;

  it('rechnet der Dialog aus Antrieb, Übersetzung und Steigung aus', async () => {
    const { dialog, edits, fill, take } = await open();
    fill(pulses, '1600');
    fill(pitch, '5');
    expect(dialog.getByRole('status')).toHaveTextContent('320');
    fill(ratio, '2,5');
    expect(dialog.getByRole('status')).toHaveTextContent('800');
    fireEvent.click(take());
    await waitFor(() => expect(edits()).toEqual([[change('axes.y.drive.steps_per_mm', 800)]]));
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it.each([
    ['ohne Steigung', '1600', ''],
    ['mit der Steigung null', '1600', '0'],
    ['mit einer negativen', '1600', '-5'],
    ['ohne Impulse', '', '5'],
  ])('SAFETY: übernimmt nichts %s', async (_, steps, rise) => {
    const { fill, take } = await open();
    fill(pulses, steps);
    fill(pitch, rise);
    expect(take()).toBeDisabled();
  });
});

describe('Die Seiten', () => {
  it('sagen in ihrem Namen, wie weit sie sind, nicht nur mit Farbe', async () => {
    const errors = [
      problem('machine.name', 'nichts'),
      problem('axes.x.travel_max_mm', '5'),
      problem('axes.x.travel_min_mm', 'nichts'),
    ];
    const { done, missing, unused, wrong } = de.profile.pageState;
    await opened({ errors, values: { controller: { type: 'sim' } } });
    const states = within(screen.getByRole('navigation'))
      .getAllByRole('button')
      .map((button) => button.getAttribute('aria-label')?.split(', ')[1]);
    expect(states).toEqual([missing, wrong, unused, unused, done, done, done, done]);
  });

  it('nennen, was auf ihnen nicht stimmt, auch wenn es an keinem Feld hängt', async () => {
    const errors = [problem('axes.x', '5', 'X und Y teilen sich einen Kanal.')];
    await opened({ errors, page: 'axes', values: cardValues });
    expect(screen.getByRole('status')).toHaveTextContent('X und Y teilen sich einen Kanal.');
    fireEvent.click(key(/^Spindel/));
    await waitFor(() => expect(screen.queryByRole('status')).not.toBeInTheDocument());
  });

  it('gehen der Reihe nach auf, und nach der letzten kommt die Prüfung', async () => {
    const { checks } = await opened({ values: cardValues });
    const title = (page: FormPageId) => `${de.profile.title}: ${de.profile.pages[page]}`;
    expect(key(de.configuration.previous)).toBeDisabled();
    for (const page of formPages.slice(1)) {
      fireEvent.click(key(de.configuration.next));
      expect(await screen.findByText(title(page))).toBeInTheDocument();
    }
    fireEvent.click(key(de.configuration.validate));
    expect(checks).toHaveBeenCalledTimes(1);
    fireEvent.click(key(de.configuration.previous));
    expect(await screen.findByText(title('feelers'))).toBeInTheDocument();
  });

  it('erklären jedes Feld, sobald jemand es antippt', async () => {
    // Wer keinen Code liest, hat sonst nur ein Wort und ein leeres Feld.
    const values = {
      controller: { type: 'mesa', board: '7i95' },
      axes: { x: { homing: { method: 'manual' } } },
      spindle: { output: 'step_dir' },
      probe: {},
      toolsetter: {},
      parking: {},
    };
    const unexplained: string[] = [];
    let fields = 0;
    for (const page of formPages) {
      cleanup();
      await opened({ page, values });
      const help = () => document.querySelector('.profile-form__help')!.textContent;
      for (const one of screen.getAllByRole('textbox')) {
        fireEvent.focus(one);
        fields += 1;
        if (help() === de.profile.help.intro) unexplained.push(one.getAttribute('aria-label')!);
      }
    }
    expect(unexplained).toEqual([]);
    expect(fields).toBeGreaterThan(60);
  });

  it.each([
    [false, 'danger'],
    [true, null],
    [null, null],
  ])('sagen, ob die gefundene Karte zum Profil passt (%s)', async (fits, tone) => {
    const message = 'Unter 192.168.1.121 meldet sich eine 7I95T.';
    await opened({ detected: { fits, message }, values: cardValues });
    expect(screen.getByText(message).getAttribute('data-tone')).toBe(tone);
  });
});

describe('Wohin eine Meldung der Prüfung gehört', () => {
  it.each<[string, FormPageId, string]>([
    ['machine.name', 'machine', field['machine.name']],
    ['controller.ip', 'machine', field['controller.ip']],
    ['safety.estop_feedback.input', 'machine', field['safety.estop_feedback']],
    ['axes.x.travel_max_mm', 'axes', `X: ${field['axes.*.travel_max_mm']}`],
    ['axes.y.drive.pulse_ns', 'drives', `Y: ${field['axes.*.drive.pulse_ns']}`],
    ['axes.z.switches.home.contact', 'switches', `Z: ${field['axes.*.switches.home']}`],
    ['axes.z.homing.direction', 'homing', `Z: ${field['axes.*.homing.direction']}`],
    ['spindle.enable.output', 'spindle', field['spindle.enable']],
    // „Gibt nach um“ gibt es zweimal.
    ['probe.overtravel_mm', 'feelers', `Taster: ${field['probe.overtravel_mm']}`],
    ['toolsetter.overtravel_mm', 'feelers', `Messtaster: ${field['toolsetter.overtravel_mm']}`],
    ['parking.z_mm', 'extras', `Parkstelle: ${field['parking.z_mm']}`],
    ['coolant.mist', 'extras', field['coolant.mist']],
    // Was niemand kennt, steht so da, wie der Service es nennt, und geht nicht verloren.
    ['etwas.neues', 'machine', 'etwas.neues'],
  ])('%s', (path, page, label) => {
    expect(pageOf(path)).toBe(page);
    expect(labelOf(path)).toBe(label);
  });
});

const holds = 'axes.z.holds_without_power';
const cardValues: ProfileValues = { controller: { type: 'mesa', board: '7i95' } };
const withDrive = (drive: object): ProfileValues => ({ ...cardValues, axes: { x: { drive } } });
const withSwitch = (min: object): ProfileValues => ({
  ...cardValues,
  axes: { x: { switches: { min } } },
});

const change = (path: string, value: ProfileChange['value']): ProfileChange => ({ path, value });
const problem = (path: string, found: string, message = 'Falsch.'): ProfileValidationError => ({
  path,
  expected: 'etwas anderes',
  found,
  message,
  line: null,
});

interface Opening {
  detected?: { fits: boolean | null; message: string };
  errors?: ProfileValidationError[];
  here?: Position;
  /** So lange kennt der Service den Text noch nicht. */
  isRead?: Promise<void>;
  isStored?: boolean;
  page?: FormPageId;
  unreadable?: string;
  values?: ProfileValues;
}

const required = ['machine.name', 'controller.type', 'controller.board', 'controller.ip'];

/**
 * Öffnet eine Seite zum Ausfüllen. Der Text des Profils ist hier JSON: Die Oberfläche darf ihn nur
 * weiterreichen und nichts davon verstehen.
 */
async function opened({
  detected,
  errors,
  here,
  isRead,
  isStored = false,
  page: first = 'machine',
  unreadable,
  values = {},
}: Opening) {
  const edit = vi.fn<ProfileApi['edit']>().mockImplementation(async (content, changes) => {
    const next = changes.reduce(changed, JSON.parse(content ?? '{}') as ProfileValues);
    await isRead;
    return {
      content: changes.length === 0 ? (content ?? '{}') : JSON.stringify(next),
      values: unreadable === undefined ? next : {},
      unreadable: unreadable ?? null,
      errors: errors ?? missingIn(next, required),
    };
  });
  const checks = vi.fn();
  let latest = { text: JSON.stringify(values), problem: null as string | null };
  let replace: (text: string) => void = () => undefined;
  let settle: () => Promise<string> = () => Promise.resolve('');
  function Form() {
    const [text, setText] = useState(latest.text);
    const [page, setPage] = useState(first);
    const [problemNow, setProblem] = useState<string | null>(null);
    const { form, settle: now } = useProfileForm({
      api: { edit } as unknown as ProfileApi,
      onProblem: setProblem,
      onText: setText,
      text,
    });
    latest = { text, problem: problemNow };
    replace = setText;
    settle = now;
    return (
      <ProfileFormPane
        detected={detected ?? null}
        form={form}
        here={here ?? null}
        isBusy={false}
        isStored={isStored}
        name="draft-fraese"
        onCheck={checks}
        onDetect={() => undefined}
        onName={() => undefined}
        onPage={setPage}
        onSave={() => undefined}
        page={page}
        storedName="draft-fraese"
      />
    );
  }
  render(<Form />);
  await waitFor(() => expect(edit).toHaveBeenCalled());
  await act(async () => {
    await edit.mock.results[0]!.value;
  });
  return {
    api: { edit },
    checks,
    /** Jede Änderung, die der Service ausrechnen sollte. */
    edits: () => edit.mock.calls.map(([, changes]) => changes).filter(({ length }) => length > 0),
    problem: () => latest.problem,
    replace: (text: string) => act(() => replace(text)),
    settle: () => settle(),
    text: () => latest.text,
  };
}

/** Trägt eine Angabe ein, wie es der Service tut: Fehlende Abschnitte kommen dazu. */
function changed(values: ProfileValues, { path, value }: ProfileChange): ProfileValues {
  const [name = '', ...rest] = path.split('.');
  const inner = (values[name] ?? {}) as ProfileValues;
  const others = Object.fromEntries(Object.entries(values).filter(([key]) => key !== name));
  if (rest.length > 0) {
    if (value === null && values[name] === undefined) return values;
    return { ...others, [name]: changed(inner, { path: rest.join('.'), value }) };
  }
  return value === null ? others : { ...others, [name]: value };
}

const input = (label: string) => screen.getByLabelText<HTMLInputElement>(label);
const key = (name: string | RegExp) => screen.getByRole('button', { name });

/** Tippt etwas ein und verlässt das Feld. */
function enter(element: HTMLElement, value: string, by: 'Tab' | 'Enter' = 'Tab'): void {
  fireEvent.change(element, { target: { value } });
  if (by === 'Enter') fireEvent.keyDown(element, { key: 'Enter' });
  else fireEvent.blur(element);
}

const settled = () => act(async () => new Promise((resolve) => setTimeout(resolve, 20)));
